"""Agent Controleur (chaine CONNAISSANCE, proprietaire : Personne 1).

Il relit la reponse du Chercheur AVANT qu'elle ne soit montree, avec des regles fixes (pas de prompt) :
sources presentes, sources officielles du bon pays, aucun chiffre invente, extrait fidele, sources pas trop vieilles.
Resultat : `ok` (on montre), `review` (on montre avec avertissement, un humain doit relire) ou
`blocked` (on ne montre pas : un humain tranche). Il ne corrige jamais la reponse, il ne fait que la juger.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import AskResponse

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

    excerpt = _norm(resp.evidence[0].excerpt)
    add("extrait fidele", bool(resp.answer) and _norm(resp.answer) in excerpt,
        "Le texte de la reponse n'est pas l'extrait de la source.")

    cited = set().union(*(_numbers(e.excerpt) for e in resp.evidence))
    invented = sorted(_numbers(resp.answer or "") - cited)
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
