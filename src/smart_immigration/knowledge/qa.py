"""Question -> reponse sourcee, ou abstention explicite.

Reponse extractive (aucun LLM ici, donc aucune invention possible).
L'agent Chercheur (`researcher.py`) utilise ce module comme outil et y ajoute le LLM.
"""
from __future__ import annotations

import re

from .retrieval import Hit, content_tokens, tokenize
from ..schemas import AskResponse, Evidence

# Seuils provisoires, a calibrer sur le jeu de questions annote (S3).
MIN_SCORE = 0.5
MIN_COVERAGE = 0.5


def _best_sentences(text: str, query: str, n: int = 2) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    q = set(content_tokens(query))
    ranked = sorted(sentences, key=lambda s: len(q & set(content_tokens(s))), reverse=True)
    keep = [s for s in ranked[:n] if q & set(content_tokens(s))]
    # on remet les phrases dans l'ordre d'origine
    return " ".join(s for s in sentences if s in keep)


def _evidence(hit: Hit, query: str) -> Evidence:
    c = hit.chunk
    return Evidence(
        source_id=c.source_id,
        url=c.url,
        title=c.title,
        chunk_id=c.chunk_id,
        section=c.section,
        retrieved_at=c.retrieved_at,
        page_modified=c.page_modified,
        excerpt=_best_sentences(c.text, query) or c.text[:300],
        country=c.country,
    )


def _passes(h: Hit, named: set[str], min_coverage: float) -> bool:
    # La porte reste lexicale : les vecteurs aident a CLASSER mais ne suffisent pas a repondre.
    # 1) assez de mots de la question dans le passage ; 2) si la question contient un sigle ou un numero
    # (ex. « SEVIS », « VLS-TS »), le passage doit en contenir au moins un : des mots courants (« fee », « student »)
    # ne suffisent pas a repondre pour un autre pays. Seuils provisoires, a calibrer sur de vraies questions.
    if h.score < MIN_SCORE or h.coverage < min_coverage:
        return False
    if not named:
        return True
    c = h.chunk
    return bool(named & set(content_tokens(f"{c.title} {c.section or ''} {c.text}")))


# Mots qui designent un pays ou une zone dans une question. Si la recherche est limitee a un pays
# et que la question en nomme un autre, on ne repond pas avec les regles du mauvais pays.
COUNTRY_WORDS = {
    "CA": {"canada", "canadian", "canadians", "quebec"},
    "US": {"usa", "american", "america", "states", "unis", "amerique"},
    "SCHENGEN": {"schengen"},
    "FR": {"france", "french"},
    "DE": {"germany", "german", "germans", "allemagne"},
    "ES": {"spain", "spanish", "espagne"},
    "IT": {"italy", "italian", "italians", "italie"},
    "CN": {"china", "chinese", "chine"},
}


def _other_country(question: str, country: str | None) -> str | None:
    if not country:
        return None
    words = set(tokenize(question))
    here = country.strip().upper()
    if words & COUNTRY_WORDS.get(here, set()):
        return None
    for code, names in COUNTRY_WORDS.items():
        if code != here and words & names:
            return code
    return None


def answer(index, question: str, top_k: int = 3, country: str | None = None, pathway: str | None = None,
           min_coverage: float = MIN_COVERAGE) -> AskResponse:
    other = _other_country(question, country)
    if other:
        return AskResponse(
            question=question, answered=False, answer=None, evidence=[],
            abstention_reason=f"La question parle de {other}, mais la recherche est limitee a {country.upper()}.",
            retrieval={"filters": {"country": country, "pathway": pathway}, "question_country": other},
        )
    hits = index.search(question, k=top_k, country=country, pathway=pathway)
    meta = {
        "method": getattr(index, "method", "bm25"),
        "filters": {"country": country, "pathway": pathway},
        "top_scores": [round(h.score, 3) for h in hits],
        "top_coverage": [round(h.coverage, 2) for h in hits],
    }
    if any(h.cosine is not None for h in hits):
        meta["top_cosine"] = [round(h.cosine or 0.0, 3) for h in hits]
    lexical = getattr(index, "lexical", index)
    named = lexical.named_terms(question)
    meta["named_terms"] = sorted(named)
    good = [h for h in hits if _passes(h, named, min_coverage)]
    if not good:
        scope = f" pour {country.upper()}" if country else ""
        return AskResponse(
            question=question,
            answered=False,
            answer=None,
            evidence=[],
            abstention_reason=f"Aucun passage suffisamment pertinent dans le corpus officiel indexe{scope}.",
            retrieval=meta,
        )
    evidence = [_evidence(h, question) for h in good]
    return AskResponse(question=question, answered=True, answer=evidence[0].excerpt, evidence=evidence, retrieval=meta)
