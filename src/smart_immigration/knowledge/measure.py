"""Mesures de la partie Connaissance, pour le chapitre « Résultats » du rapport. Aucun LLM, moins d'une minute.

    python -m smart_immigration.knowledge.measure        # depuis src/ ; écrit eval/knowledge/resultats.md

1. Recherche : la bonne page est-elle première (P@1), dans les trois premières (hit@3), et à quel rang (MRR) ?
2. Abstention : l'application se tait-elle quand le corpus n'a pas la réponse ?
3. Seuil : ce que l'on gagne et perd en le changeant.
4. Contrôleur : on abîme exprès des phrases correctes et on compte celles qu'il refuse.
"""
from __future__ import annotations

import re
import statistics
import time
from pathlib import Path

from . import qa
from .controller import _NEGATION, Statement, check_statements
from .evaluate import QUESTIONS, load_questions
from .retrieval import LexicalIndex, load_chunks
from ..schemas import Evidence

OUTPUT = Path(__file__).resolve().parents[3] / "eval" / "knowledge" / "resultats.md"
SETS = {"Anglais": "questions.jsonl", "Français, série 1": "questions_fr.jsonl", "Français, série 2": "questions_fr_2.jsonl"}
THRESHOLDS = (0.4, 0.5, 0.6, 0.7, 0.8)


def measure_search(index, questions: list[dict]) -> dict:
    ranks, silent, times = [], [], []
    for q in questions:
        start = time.perf_counter()
        r = qa.answer(index, q["q"], 3, q["country"])
        times.append((time.perf_counter() - start) * 1000)
        if q["expect"] is None:
            silent.append(not r.answered)
        else:
            pages = [e.source_id for e in r.evidence]
            ranks.append(pages.index(q["expect"]) + 1 if q["expect"] in pages else 0)
    return {"p1": sum(r == 1 for r in ranks), "hit3": sum(r > 0 for r in ranks), "n_in": len(ranks),
            "mrr": sum(1 / r for r in ranks if r) / len(ranks), "abstained": sum(silent), "n_out": len(silent),
            "ms": statistics.median(times)}


def measure_threshold(index, questions: list[dict]) -> list[tuple[float, dict]]:
    current, rows = qa.MIN_IDEAS, []
    try:
        for value in THRESHOLDS:
            qa.MIN_IDEAS = value
            rows.append((value, measure_search(index, questions)))
    finally:
        qa.MIN_IDEAS = current
    return rows


def _damage(sentence: str) -> dict[str, dict]:
    """Versions fausses d'une phrase vraie : ce qu'un LLM pourrait écrire de travers."""
    number = re.search(r"\d+", sentence)
    changed = {
        "Montant ou durée modifié": number and sentence[:number.start()] + str(int(number.group()) + 7) + sentence[number.end():],
        "Devise changée": re.sub(r"\beuros?\b", "dollars", sentence, flags=re.IGNORECASE),
        "Unité de durée changée": re.sub(r"\bdays\b", "weeks", sentence),
        "Négation retirée": _NEGATION.sub("", sentence),
    }
    cases = {name: {"text": text} for name, text in changed.items() if text and text != sentence}
    cases["Citation inventée"] = {"quote": "Moroccan applicants never need any document for this procedure."}
    return cases


def measure_controller(chunks) -> tuple[dict[str, list[int]], list[int]]:
    """({type d'erreur: [refusées, total]}, [phrases correctes refusées à tort, total])."""
    caught: dict[str, list[int]] = {}
    false_alarms = [0, 0]
    for c in chunks:
        source = Evidence(source_id=c.source_id, url=c.url, title=c.title, chunk_id=c.chunk_id,
                          retrieved_at=c.retrieved_at, excerpt=c.text, country=c.country)
        for sentence in re.split(r"(?<=[.!?])\s+", c.text.strip()):
            if not 15 <= len(sentence) <= 600:
                continue
            true = {"text": sentence, "source": 1, "quote": sentence}
            false_alarms[0] += bool(check_statements([Statement(**true)], [source]))
            false_alarms[1] += 1
            for name, change in _damage(sentence).items():
                score = caught.setdefault(name, [0, 0])
                score[0] += bool(check_statements([Statement(**{**true, **change})], [source]))
                score[1] += 1
    return caught, false_alarms


def _share(good: int, total: int) -> str:
    return f"{good}/{total} ({100 * good / total:.0f} %)"


def report() -> str:
    chunks = load_chunks()
    index = LexicalIndex(chunks)
    lines = ["# Résultats mesurés (partie Connaissance)", "",
             "Fichier produit par `python -m smart_immigration.knowledge.measure` (depuis `src/`), sans LLM. Ne pas le modifier à la main.",
             f"Corpus : {len(chunks)} passages, {len({c.source_id for c in chunks})} pages officielles.", "",
             "## Recherche et abstention", "",
             "| Questions | Bonne page en premier (P@1) | Bonne page dans les 3 (hit@3) | MRR | Abstention correcte | Temps médian |",
             "|---|---|---|---|---|---|"]
    french = []
    for name, file in SETS.items():
        questions = load_questions(QUESTIONS.with_name(file))
        french += questions if name.startswith("Français") else []
        m = measure_search(index, questions)
        lines.append(f"| {name} | {_share(m['p1'], m['n_in'])} | {_share(m['hit3'], m['n_in'])} | {m['mrr']:.2f} "
                     f"| {_share(m['abstained'], m['n_out'])} | {m['ms']:.0f} ms |")
    lines += ["", "La série 1 a servi à écrire le lexique et la série 2 à le corriger : ces chiffres sont optimistes. "
              "Premier essai sur la série 2, avant correction : 15/18 bonnes pages et 7/8 abstentions.",
              "", "## Choix du seuil (questions en français)", "",
              "Le seuil est la part des idées de la question à retrouver dans un passage pour oser répondre.", "",
              "| Seuil | Bonne page dans les 3 | Abstention correcte |", "|---|---|---|"]
    for value, m in measure_threshold(index, french):
        chosen = " (choisi)" if value == qa.MIN_IDEAS else ""
        lines.append(f"| {value}{chosen} | {_share(m['hit3'], m['n_in'])} | {_share(m['abstained'], m['n_out'])} |")
    caught, alarms = measure_controller(chunks)
    lines += ["", "## Contrôleur : erreurs introduites exprès", "",
              "Chaque phrase du corpus est abîmée par un programme, puis donnée au Contrôleur comme si un LLM l'avait écrite. "
              "Ce sont des erreurs simples et en anglais : une vraie erreur de sens peut passer.", "",
              "| Erreur introduite | Phrases refusées |", "|---|---|"]
    lines += [f"| {name} | {_share(*score)} |" for name, score in caught.items()]
    lines.append(f"| Aucune (phrase correcte refusée à tort) | {_share(*alarms)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    text = report()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
