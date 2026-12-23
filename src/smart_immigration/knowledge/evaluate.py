"""Evalue la recherche sur les questions annotees (data/eval/questions.jsonl).

    python -m smart_immigration.knowledge.evaluate          # depuis src/ ; ajouter RAG_EMBEDDINGS=1 pour comparer BM25 / hybride

Mesures : la bonne source est-elle dans les 3 premiers resultats (hit@3), et le systeme s'abstient-il
quand il n'y a rien dans le corpus (questions hors sujet).

    python -m smart_immigration.knowledge.evaluate --fr     # questions en francais, sans puis avec LLM (LLM_PROVIDER=ollama)
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

from .controller import review
from .llm import LLM, get_llm
from .qa import answer
from .researcher import research
from .retrieval import LexicalIndex, load_chunks

QUESTIONS = Path(__file__).resolve().parents[3] / "data" / "eval" / "questions.jsonl"
QUESTIONS_FR = QUESTIONS.with_name("questions_fr.jsonl")


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(index, questions: list[dict], use_country: bool = False) -> dict:
    hit = abstain_ok = n_in = n_out = 0
    misses = []
    for q in questions:
        if q.get("filtered_only") and not use_country:
            continue  # question qui n'a de sens qu'avec le filtre pays (fuite entre pays)
        r = answer(index, q["q"], 3, q["country"] if use_country else None)
        if q["expect"] is None:
            n_out += 1
            abstain_ok += not r.answered
            if r.answered:
                misses.append((q["q"], "devait s'abstenir"))
        else:
            n_in += 1
            found = r.answered and q["expect"] in [e.source_id for e in r.evidence]
            hit += found
            if not found:
                got = [e.source_id for e in r.evidence] if r.answered else "abstention"
                misses.append((q["q"], f"attendu {q['expect']}, obtenu {got}"))
    return {"hit@3": f"{hit}/{n_in}", "abstentions correctes": f"{abstain_ok}/{n_out}", "ratees": misses}


def evaluate_french(index, questions: list[dict], llm: LLM | None) -> dict:
    """Meme mesure sur des questions en francais, avec le detail de ce que le LLM a produit."""
    rows = []
    for q in questions:
        start = time.perf_counter()
        r = research(index, q["q"], 3, q["country"], llm=llm)
        trace = r.retrieval.get("llm") or {}
        ok = q["expect"] in [e.source_id for e in r.evidence] if q["expect"] else not r.answered
        rows.append({"q": q["q"], "in_corpus": bool(q["expect"]), "ok": ok, "seconds": round(time.perf_counter() - start, 1),
                     "llm": trace.get("status"), "verdict": review(r, q["country"]).status,
                     "answer": r.answer or r.abstention_reason, "problems": trace.get("problems") or trace.get("reason"),
                     "search_question": trace.get("search_question")})
        if llm:
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    inside, outside = [r for r in rows if r["in_corpus"]], [r for r in rows if not r["in_corpus"]]
    return {"bonne source": f"{sum(r['ok'] for r in inside)}/{len(inside)}",
            "abstentions correctes": f"{sum(r['ok'] for r in outside)}/{len(outside)}",
            "reponses redigees par le LLM": sum(r["llm"] == "written" for r in rows),
            "textes du LLM refuses par le Controleur": sum(r["llm"] == "rejected" for r in rows),
            "secondes par question (mediane)": statistics.median(r["seconds"] for r in rows)}


def main_french() -> None:
    """« held_out » : questions ecrites apres les reglages, jamais utilisees pour ajuster le code. C'est la mesure a citer."""
    questions, index, llm = load_questions(QUESTIONS_FR), LexicalIndex(load_chunks()), get_llm()
    for held_out, name in ((True, "questions nouvelles"), (False, "questions de reglage")):
        group = [q for q in questions if q.get("held_out", False) == held_out]
        for label, model in (("sans LLM", None), *([(llm.model, llm)] if llm else [])):
            print(f"== {name}, {label} ==", json.dumps(evaluate_french(index, group, model), ensure_ascii=False, indent=1), flush=True)


def main() -> None:
    from .routes import get_index

    qs = load_questions()
    base = LexicalIndex(load_chunks())
    print("== BM25, tous pays ==", evaluate(base, qs))
    print("== BM25, filtre pays ==", evaluate(base, qs, use_country=True))
    if os.getenv("RAG_EMBEDDINGS") == "1":
        hybrid = get_index()
        print("== Hybride, tous pays ==", evaluate(hybrid, qs))
        print("== Hybride, filtre pays ==", evaluate(hybrid, qs, use_country=True))


if __name__ == "__main__":
    main_french() if "--fr" in sys.argv else main()
