"""Critères des parcours pays × motif, en code et en données (aucun modèle de langage ici).

Les règles sont décrites dans data/pathways/<pays>.yaml : chaque règle a sa page officielle et sa date de lecture.
Ce module les applique aux réponses du candidat. Principes :
- une réponse absente donne UNKNOWN, jamais une supposition ;
- un montant périmé, ou lu il y a trop longtemps, donne UNKNOWN : il faut relire la page officielle ;
- un parcours sans règle n'est pas évalué (abstention).
Le permis d'études canadien reste dans rules/study_permit_ca.yaml et dossier/rules.py.
"""
from __future__ import annotations

import math
from calendar import monthrange
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..schemas import AssessmentReport, RuleResult, Verdict
from .controller import MAX_AGE_DAYS

FOLDER = Path(__file__).resolve().parents[3] / "data" / "pathways"
NOT_REQUIRED = "not_required"
MAX_AMOUNT = 1_000_000_000
DISCLAIMER = ("Évaluation indicative, non juridique. Elle ne remplace ni l'administration du pays ni un conseil qualifié. "
              "Vérifiez chaque règle sur la page officielle citée.")


# ---------------------------------------------------------------- lecture des fichiers
@lru_cache(maxsize=1)
def questions() -> dict[str, dict]:
    return yaml.safe_load((FOLDER / "questions.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_pathways() -> tuple[dict, ...]:
    loaded = []
    for path in sorted(FOLDER.glob("*.yaml")):
        if path.name == "questions.yaml":
            continue
        content = yaml.safe_load(path.read_text(encoding="utf-8"))
        for pathway in content["pathways"]:
            rules = [{**rule, "source_urls": [content["sources"][name] for name in rule["sources"]]}
                     for rule in [*pathway.get("common_rules", []), *pathway["rules"]]]
            loaded.append({**pathway, "rules": rules})
    return tuple(loaded)


def find_pathway(motive: str, destination: str) -> dict | None:
    return next((p for p in load_pathways() if p["motive"] == motive and destination in p["destinations"]), None)


def _rule_fields(rule: dict) -> list[str]:
    """Champs lus par une règle, dans l'ordre où il est logique de les demander."""
    condition = rule.get("applies_if", {}).get("field")
    return [name for name in (condition, rule.get("minimum_by"), rule.get("field"), rule.get("reference"),
                              rule.get("plus"), rule.get("alternative")) if name]


def pathway_fields(pathway: dict) -> list[str]:
    return list(dict.fromkeys(name for rule in pathway["rules"] for name in _rule_fields(rule)))


def form_pathways() -> list[dict]:
    """Ce dont le formulaire a besoin : les questions de chaque parcours, avec leur condition d'affichage."""
    catalogue = questions()
    result = []
    for pathway in load_pathways():
        conditions = {rule["field"]: rule["applies_if"] for rule in pathway["rules"] if "applies_if" in rule}
        result.append({
            **{key: pathway[key] for key in ("id", "title", "motive", "destinations", "reviewed")},
            "questions": [{"key": key, **catalogue[key], "show_if": conditions.get(key)} for key in pathway_fields(pathway)],
        })
    return result


# ---------------------------------------------------------------- réponses du candidat
def _clean(key: str, value: Any) -> Any:
    question = questions()[key]
    kind = question["type"]
    if kind == "flag" and (isinstance(value, bool) or (value == NOT_REQUIRED and question.get("not_required"))):
        return value
    if kind == "choice" and isinstance(value, str) and value in question["options"]:
        return value
    if kind == "date" and isinstance(value, str):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    if kind == "amount" and isinstance(value, (int, float)) and not isinstance(value, bool) \
            and math.isfinite(value) and 0 <= value <= MAX_AMOUNT:
        return value
    raise ValueError(f"Réponse invalide : {question['label']}")


def clean_answers(pathway: dict, answers: Any) -> dict[str, Any]:
    """Garde les réponses utiles à ce parcours et refuse celles qui n'ont pas le bon type."""
    if not isinstance(answers, dict):
        raise ValueError("Les réponses aux critères sont invalides.")
    return {key: _clean(key, answers[key]) for key in pathway_fields(pathway) if answers.get(key) not in (None, "")}


# ---------------------------------------------------------------- calculs
def add_months(day: date, months: int) -> date:
    """Même jour, `months` mois plus tard (dernier jour du mois si ce jour n'existe pas)."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def _day(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def _money(value: float) -> str:
    text = f"{value:,.2f}".replace(",", " ").replace(".", ",")
    return text.removesuffix(",00")


def _flag(rule: dict, a: dict, today: date) -> tuple[Verdict, str]:
    if a[rule["field"]] == NOT_REQUIRED:
        return Verdict.MEETS, "Déclaré non demandé : à confirmer."
    if a[rule["field"]]:
        return Verdict.MEETS, "Déclaré par le candidat, à prouver avec le document."
    return Verdict.DOES_NOT_MEET, "Déclaré manquant."


def _valid_after(rule: dict, a: dict, today: date) -> tuple[Verdict, str]:
    expiry = date.fromisoformat(a[rule["field"]])
    needed = add_months(date.fromisoformat(a[rule["reference"]]), rule["months"])
    detail = f"Valide jusqu’au {_day(expiry)}, au moins le {_day(needed)} demandé."
    return (Verdict.MEETS if expiry >= needed else Verdict.DOES_NOT_MEET), detail


def _max_stay(rule: dict, a: dict, today: date) -> tuple[Verdict, str]:
    days = (date.fromisoformat(a[rule["field"]]) - date.fromisoformat(a[rule["reference"]])).days + 1
    if days < 1:
        return Verdict.UNKNOWN, "La fin du séjour précède le départ : corrigez les dates."
    return (Verdict.MEETS if days <= rule["days"] else Verdict.DOES_NOT_MEET), f"Séjour prévu : {days} jours, maximum {rule['days']}."


def _window(rule: dict, a: dict, today: date) -> tuple[Verdict, str]:
    departure = date.fromisoformat(a[rule["reference"]])
    first, last = add_months(departure, -rule["max_months"]), departure - timedelta(days=rule["min_days"])
    ok = first <= date.fromisoformat(a[rule["field"]]) <= last
    return (Verdict.MEETS if ok else Verdict.DOES_NOT_MEET), f"Dépôt possible du {_day(first)} au {_day(last)}."


def _minimum(rule: dict, a: dict, today: date) -> tuple[Verdict, str]:
    if a.get(rule.get("alternative")) is True:
        return Verdict.MEETS, "Autre financement accepté déclaré, à prouver avec le document."
    if "valid_until" in rule and today > date.fromisoformat(rule["valid_until"]):
        return Verdict.UNKNOWN, f"Le montant connu était valable jusqu’au {_day(date.fromisoformat(rule['valid_until']))} : relisez la page officielle."
    minimum = rule["minimum"][a[rule["minimum_by"]]] if "minimum_by" in rule else rule["minimum"]
    required = minimum + a.get(rule.get("plus"), 0)
    unit = questions()[rule["field"]]["unit"]
    per = f" {rule['per']}" if "per" in rule else ""
    detail = f"Minimum {_money(required)} {unit}{per}, déclaré {_money(a[rule['field']])} {unit}."
    return (Verdict.MEETS if a[rule["field"]] >= required else Verdict.DOES_NOT_MEET), detail


EVALUATORS = {"flag": _flag, "valid_after": _valid_after, "max_stay": _max_stay, "window": _window, "minimum": _minimum}


def _missing(rule: dict, answers: dict) -> list[str]:
    needed = [rule.get(key) for key in ("minimum_by", "field", "reference", "plus")]
    if answers.get(rule.get("alternative")) is True:
        return []  # une bourse ou une prise en charge remplace le montant
    return [name for name in needed if name and name not in answers]


def _evaluate(rule: dict, answers: dict, reviewed: date, today: date) -> tuple[Verdict, str, list[str]] | None:
    """None = la règle ne concerne pas ce candidat."""
    if condition := rule.get("applies_if"):
        if condition["field"] not in answers:
            return Verdict.UNKNOWN, "", [condition["field"]]
        if answers[condition["field"]] not in condition["in"]:
            return None
    if rule["type"] == "manual":
        return Verdict.UNKNOWN, "À vérifier par le consultant.", []
    if missing := _missing(rule, answers):
        return Verdict.UNKNOWN, "", missing
    if (today - reviewed).days > MAX_AGE_DAYS:
        return Verdict.UNKNOWN, f"Règle lue le {_day(reviewed)} : trop ancienne, relisez la page officielle.", []
    return *EVALUATORS[rule["type"]](rule, answers, today), []


def assess_pathway(pathway: dict, answers: dict[str, Any], today: date | None = None) -> AssessmentReport:
    """Verdict de chaque règle du parcours. `answers` vient de clean_answers."""
    today, reviewed = today or date.today(), date.fromisoformat(pathway["reviewed"])
    results = []
    for rule in pathway["rules"]:
        outcome = _evaluate(rule, answers, reviewed, today)
        if outcome is None:
            continue
        verdict, detail, missing = outcome
        if missing:
            detail = "À préciser : " + ", ".join(questions()[name]["label"].rstrip(" ?") for name in missing) + "."
        results.append(RuleResult(
            rule_id=rule["id"], title=rule["title"], verdict=verdict, rule_version=pathway["reviewed"],
            explanation=" ".join(part for part in (detail, rule.get("note")) if part),
            source_urls=rule["source_urls"], missing_inputs=missing))
    return AssessmentReport(pathway=pathway["id"], rule_version=pathway["reviewed"], results=results, disclaimer=DISCLAIMER)
