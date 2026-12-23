"""Agent Controleur (chaine CONNAISSANCE, proprietaire : Personne 1).

Il relit la reponse du Chercheur AVANT qu'elle ne soit montree, avec des regles fixes (pas de prompt) :
sources presentes, sources officielles du bon pays, aucun chiffre invente, extrait fidele, sources pas trop vieilles.
Resultat : `ok` (on montre), `review` (on montre avec avertissement, un humain doit relire) ou
`blocked` (on ne montre pas : un humain tranche). Il relit aussi, phrase par phrase, ce que le LLM a redige. Il ne corrige jamais la reponse, il ne fait que la juger.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import AskResponse, Evidence

# Sites autorises par pays. Un lien hors de cette liste bloque la reponse.
OFFICIAL_HOSTS: dict[str, tuple[str, ...]] = {
    "CA": ("https://www.canada.ca/", "https://www.quebec.ca/"),
    "US": ("https://travel.state.gov/", "https://www.ice.gov/"),
    "SCHENGEN": ("https://home-affairs.ec.europa.eu/",),
    "CN": ("https://ma.china-embassy.gov.cn/",),
    "FR": ("https://france-visas.gouv.fr/", "https://www.campusfrance.org/", "https://www.maroc.campusfrance.org/",
           "https://www.service-public.gouv.fr/"),
    "DE": ("https://www.make-it-in-germany.com/", "https://www.auswaertiges-amt.de/", "https://www.bamf.de/"),
    "ES": ("https://www.inclusion.gob.es/", "https://www.exteriores.gob.es/"),
    "IT": (
        "https://www.esteri.it/",
        "https://lavoro.gov.it/",
        "https://prefettura.interno.gov.it/",
        "https://www.mimit.gov.it/",
    ),
}
MAX_AGE_DAYS = 180  # au-dela, les montants et regles ont pu changer : relecture humaine
_NUMBER = re.compile(r"\d[\d\s.,]*\d|\d")


# Une phrase du LLM est refusee si elle perd ou ajoute une negation par rapport a sa citation.
_NEGATION = re.compile(r"\b(?:not|no|cannot|never|without|neither|nor|none|ne|pas|non(?!-)|sans|aucune?|jamais|ni|impossible"
                       r"|interdite?s?|prohibited|forbidden)\b|n['’]t\b|\bn['’]", re.IGNORECASE)
# « no more than 30 days » et « pas plus de 30 jours » fixent une limite, ce ne sont pas des negations.
_LIMIT = re.compile(r"\b(?:no|not) (?:more|less|later|earlier|longer|fewer) than\b|\bpas plus d(?:e\b|['’])", re.IGNORECASE)
# Nombres ecrits en lettres, en anglais et en francais (« one / un » exclus : ce sont aussi des articles).
_NUMBER_WORDS = {
    word: str(value) for value, words in {
        2: "two deux", 3: "three trois", 4: "four quatre", 5: "five cinq", 6: "six", 7: "seven sept", 8: "eight huit",
        9: "nine neuf", 10: "ten dix", 11: "eleven onze", 12: "twelve douze", 15: "fifteen quinze", 20: "twenty vingt",
        30: "thirty trente", 60: "sixty soixante", 90: "ninety",
    }.items() for word in words.split()
}
# Unites de monnaie et de duree : « 90 days » ne doit pas devenir « 90 mois », ni des dollars des euros.
_UNITS = {
    "euro": r"€|\beuros?\b|\beur\b", "dollar": r"\$|\bdollars?\b|\b(?:cad|usd)\b", "dirham": r"\bdirhams?\b|\bmad\b",
    "yuan": r"\byuans?\b|\bcny\b|\brmb\b", "heure": r"\bhours?\b|\bheures?\b", "jour": r"\bdays?\b|\bjours?\b",
    "semaine": r"\bweek(?:s|ly)?\b|\bsemaines?\b", "mois": r"\bmonth(?:s|ly)?\b|\bmois\b|\bmensuel",
    "an": r"\byears?\b|\baged?\b|\bor (?:over|older)\b|\bannual|\byearly\b|\bans?\b|\bannées?\b|\bannuel",
}
# Sens d'une limite : « no more than 30 days early » ne doit devenir ni « au moins » ni « au plus tard ».
_BOUNDS = {
    "maximum": r"\b(?:no|not) (?:more|longer|later) than\b|\bup to\b|\bat most\b|\bmaximum\b|\bwithin\b"
               r"|\bau (?:plus|maximum)\b(?! t[oô]t| tard)|\bjusqu['’](?:à|au)|\bpas plus d(?:e\b|['’])",
    "minimum": r"\b(?:no|not) (?:less|fewer|earlier) than\b|\bat least\b|\bminimum\b|\bau moins\b",
    "date limite": r"\b(?:later than|latest|deadline|within|until)\b|\bau plus tard\b",
}
_CITATION = re.compile(r" \[\d+\]")
MIN_QUOTE = 15  # une citation de deux mots ne prouve rien


class Statement(BaseModel):
    """Phrase redigee par le LLM, avec la citation exacte qui la prouve."""

    text: str = Field(min_length=3, max_length=600)
    source: int = Field(ge=1, description="Numero du passage, a partir de 1")
    quote: str = Field(max_length=2000)


class Check(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class Verdict(BaseModel):
    status: Literal["ok", "review", "blocked"]
    checks: list[Check] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list, description="Pourquoi un humain doit regarder (vide si ok)")


def _numbers(text: str) -> set[str]:
    """Nombres du texte sans separateurs (« 11,904 » et « 11 904 » -> 11904) pour comparer reponse et sources."""
    return {re.sub(r"\D", "", m.group()) for m in _NUMBER.finditer(text)} - {""}


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _all_numbers(text: str) -> set[str]:
    return _numbers(text) | {_NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBER_WORDS}


def _found(patterns: dict[str, str], text: str) -> set[str]:
    return {name for name, pattern in patterns.items() if re.search(pattern, text, re.IGNORECASE)}


def _is_negative(text: str) -> bool:
    return bool(_NEGATION.search(_LIMIT.sub(" ", text)))


def render_statements(statements: list[Statement]) -> str:
    return " ".join(f"{s.text.strip()} [{s.source}]" for s in statements)


def quote_is_in_source(quote: str, source: Evidence) -> bool:
    return len(_norm(quote)) >= MIN_QUOTE and _norm(quote) in _norm(source.excerpt)


def check_statements(statements: list[Statement], evidence: list[Evidence]) -> dict[int, str]:
    """Phrases du LLM a refuser : {numero de la phrase: probleme}. Vide = tout est accepte. Regles fixes, sans LLM."""
    problems = {}
    for n, s in enumerate(statements, start=1):
        if s.source > len(evidence):
            problems[n] = "source inconnue."
            continue
        if not quote_is_in_source(s.quote, evidence[s.source - 1]):
            problems[n] = "la citation n'est pas dans la source."
        elif invented := sorted(_all_numbers(s.text) - _all_numbers(s.quote)):
            problems[n] = f"chiffres absents de la citation ({', '.join(invented)})."
        elif wrong := sorted(_found(_UNITS, s.text) - _found(_UNITS, s.quote)):
            problems[n] = f"unites absentes de la citation ({', '.join(wrong)})."
        elif wrong := sorted(_found(_BOUNDS, s.text) - _found(_BOUNDS, s.quote)):
            problems[n] = f"limite absente de la citation ({', '.join(wrong)})."
        elif _is_negative(s.text) != _is_negative(s.quote):
            problems[n] = "negation differente de la citation."
    return problems


def _written_by_llm(resp: AskResponse) -> list[Statement] | None:
    trace = resp.retrieval.get("llm") or {}
    return [Statement.model_validate(s) for s in trace["statements"]] if trace.get("status") == "written" else None


def review(resp: AskResponse, country: str | None = None, now: datetime | None = None) -> Verdict:
    """Juge une reponse du Chercheur. `country` = pays demande par l'utilisateur (filtre de l'interface)."""
    now = now or datetime.now(timezone.utc)
    checks: list[Check] = []
    hard: list[str] = []
    soft: list[str] = []

    def add(name: str, ok: bool, detail: str, *, blocking: bool = True) -> None:
        checks.append(Check(name=name, passed=ok, detail="" if ok else detail))
        if not ok:
            (hard if blocking else soft).append(detail)

    if not resp.answered:
        # Une abstention est toujours sure, mais elle doit etre propre : pas de preuve, une raison.
        add("abstention propre", not resp.evidence and bool(resp.abstention_reason),
            "Abstention incoherente (preuves presentes ou raison manquante).")
        return _verdict(checks, hard, soft)

    add("source presente", bool(resp.evidence) and bool(resp.answer), "Reponse sans source citee.")
    if not resp.evidence:
        return _verdict(checks, hard, soft)

    bad_hosts = [e.source_id for e in resp.evidence
                 if not e.url.startswith(OFFICIAL_HOSTS.get((e.country or "").upper(), ("\0",)))]
    add("sources officielles", not bad_hosts, f"Source hors liste officielle pour son pays : {', '.join(bad_hosts)}.")

    if country:
        wrong = [e.source_id for e in resp.evidence if (e.country or "").upper() != country.strip().upper()]
        add("bon pays", not wrong, f"Source d'un autre pays que {country.upper()} : {', '.join(wrong)}.")
    else:
        add("pays unique", len({e.country for e in resp.evidence}) == 1,
            "Sources de plusieurs pays melangees (pays non precise).")

    answer = resp.answer or ""
    if statements := _written_by_llm(resp):
        problems = [f"Phrase {n} : {why}" for n, why in check_statements(statements, resp.evidence).items()]
        if answer != render_statements(statements):
            problems.append("Le texte affiche n'est pas celui qui a ete verifie.")
        add("texte du LLM prouve par ses citations", not problems, " ".join(problems))
        answer = _CITATION.sub("", answer)  # les renvois [1] ne sont pas des chiffres de la reponse
    else:
        add("extrait fidele", bool(answer) and _norm(answer) in _norm(resp.evidence[0].excerpt),
            "Le texte de la reponse n'est pas l'extrait de la source.")

    cited = set().union(*(_all_numbers(e.excerpt) for e in resp.evidence))
    invented = sorted(_numbers(answer) - cited)
    add("aucun chiffre invente", not invented, f"Chiffres absents des sources : {', '.join(invented)}.")

    too_old = [e.source_id for e in resp.evidence if (now - _aware(e.retrieved_at)).days > MAX_AGE_DAYS]
    add("sources recentes", not too_old,
        f"Source lue il y a plus de {MAX_AGE_DAYS} jours : {', '.join(too_old)}.", blocking=False)
    return _verdict(checks, hard, soft)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _verdict(checks: list[Check], hard: list[str], soft: list[str]) -> Verdict:
    if hard:
        return Verdict(status="blocked", checks=checks, reasons=hard + soft)
    if soft:
        return Verdict(status="review", checks=checks, reasons=soft)
    return Verdict(status="ok", checks=checks)
