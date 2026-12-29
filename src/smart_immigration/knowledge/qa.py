"""Question -> reponse sourcee, ou abstention explicite.

Reponse extractive (aucun LLM ici, donc aucune invention possible).
L'agent Chercheur (`researcher.py`) utilise ce module comme outil et y ajoute le LLM.
"""
from __future__ import annotations

import re

from . import french
from .retrieval import Hit, content_tokens, tokenize
from ..schemas import AskResponse, Evidence

# Seuils provisoires, a calibrer sur le jeu de questions annote (S3).
MIN_SCORE = 0.5
MIN_COVERAGE = 0.5
MIN_IDEAS = 0.6  # question en francais : part des idees a retrouver dans le passage
POOL = 10  # passages relus pour une question en francais, avant de garder les meilleurs


def _best_sentences(text: str, query: str, ideas: list, n: int = 2) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    q = set(content_tokens(query))

    def common(sentence: str) -> float:
        tokens = set(content_tokens(sentence))
        return french.coverage(ideas, tokens) if ideas else len(q & tokens)

    ranked = sorted(sentences, key=common, reverse=True)
    keep = [s for s in ranked[:n] if common(s)]
    # on remet les phrases dans l'ordre d'origine
    return " ".join(s for s in sentences if s in keep)


def _evidence(hit: Hit, query: str, ideas: list) -> Evidence:
    c = hit.chunk
    return Evidence(
        source_id=c.source_id,
        url=c.url,
        title=c.title,
        chunk_id=c.chunk_id,
        section=c.section,
        retrieved_at=c.retrieved_at,
        page_modified=c.page_modified,
        excerpt=_best_sentences(c.text, query, ideas) or c.text[:300],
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
    "CA": {"canada", "canadian", "canadians", "quebec", "canadien", "canadienne", "canadiens", "canadiennes"},
    "US": {"usa", "american", "america", "states", "unis", "amerique", "americain", "americaine", "americains", "americaines"},
    "SCHENGEN": {"schengen"},
    # « francais » seul designe souvent la langue : voir _LANGUAGE.
    "FR": {"france", "french", "francais", "francaise", "francaises"},
    "DE": {"germany", "german", "germans", "allemagne", "allemand", "allemande", "allemands", "allemandes"},
    "ES": {"spain", "spanish", "espagne", "espagnol", "espagnole", "espagnols", "espagnoles"},
    "IT": {"italy", "italian", "italians", "italie", "italien", "italienne", "italiens", "italiennes"},
    "CN": {"china", "chinese", "chine", "chinois", "chinoise", "chinoises"},
}
# « parler francais », « test de francais » : une langue, pas un pays.
_LANGUAGE = re.compile(r"\b(?:parle\w*|langue|niveau|cours|test|en|apprendre|maitrise\w*)(?: (?:de|d|le|l|bien))* "
                       r"(?:francais|allemand|espagnol|italien|chinois)\b")


# Pays absents du corpus : les nommer doit mener a une abstention, pas aux regles du pays choisi dans l'ecran.
UNCOVERED = {
    "japon", "japan", "australie", "australia", "angleterre", "england", "uk", "britain", "turquie", "turkey", "emirats",
    "emirates", "dubai", "qatar", "arabie", "saudi", "coree", "korea", "bresil", "brazil", "russie", "russia", "inde", "india",
    "mexique", "mexico", "malaisie", "malaysia", "singapour", "singapore", "zealand", "zelande",
}


def _other_country(question: str, country: str | None) -> str | None:
    if not country:
        return None
    words = set(_LANGUAGE.sub(" ", " ".join(tokenize(question))).split())
    here = country.strip().upper()
    if words & COUNTRY_WORDS.get(here, set()):
        return None
    for code, names in COUNTRY_WORDS.items():
        if code != here and words & names:
            return code
    return None


def _search_ideas(index, ideas: list, k: int, country: str | None, pathway: str | None) -> list[Hit]:
    """Cherche avec les traductions du lexique, puis classe selon le nombre d'idees de la question retrouvees."""
    hits = index.search(" ".join(sorted(french.terms(ideas))), k=max(k, POOL), country=country, pathway=pathway)
    for hit in hits:
        c = hit.chunk
        hit.coverage = french.coverage(ideas, set(content_tokens(f"{c.title} {c.section or ''} {c.text}")))
    kept: list[Hit] = []
    for hit in sorted(hits, key=lambda h: (-h.coverage, -h.score)):
        # Deux passages par page au plus : sinon une seule page occupe toutes les places.
        if sum(h.chunk.source_id == hit.chunk.source_id for h in kept) < 2:
            kept.append(hit)
    return kept[:k]


def answer(index, question: str, top_k: int = 3, country: str | None = None, pathway: str | None = None,
           min_coverage: float = MIN_COVERAGE) -> AskResponse:
    other = _other_country(question, country)
    if other:
        return AskResponse(
            question=question, answered=False, answer=None, evidence=[],
            abstention_reason=f"La question parle de {other}, mais la recherche est limitée à {country.upper()}.",
            retrieval={"filters": {"country": country, "pathway": pathway}, "question_country": other},
        )
    if missing := sorted(UNCOVERED & set(tokenize(question))):
        return AskResponse(
            question=question, answered=False, answer=None, evidence=[],
            abstention_reason=f"Pays absent du corpus officiel : {', '.join(missing)}.",
            retrieval={"filters": {"country": country, "pathway": pathway}, "uncovered_country": missing},
        )
    if french.asks_for_a_prediction(question):
        return AskResponse(
            question=question, answered=False, answer=None, evidence=[],
            abstention_reason="Personne ne peut prédire la décision de l'administration. "
                              "Demandez plutôt les conditions ou les documents exigés.",
            retrieval={"filters": {"country": country, "pathway": pathway}, "prediction": True},
        )
    ideas = french.concepts(question, COUNTRY_WORDS, country) if french.is_french(question) else []
    if ideas:
        hits = _search_ideas(index, ideas, top_k, country, pathway)
        min_coverage = max(min_coverage, MIN_IDEAS)
    else:
        hits = index.search(question, k=top_k, country=country, pathway=pathway)
    meta = {
        "method": getattr(index, "method", "bm25"),
        "filters": {"country": country, "pathway": pathway},
        "language": "fr" if ideas else "en",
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
            abstention_reason=f"Aucun passage suffisamment pertinent dans le corpus officiel indexé{scope}.",
            retrieval=meta,
        )
    evidence = [_evidence(h, question, ideas) for h in good]
    return AskResponse(question=question, answered=True, answer=evidence[0].excerpt, evidence=evidence, retrieval=meta)
