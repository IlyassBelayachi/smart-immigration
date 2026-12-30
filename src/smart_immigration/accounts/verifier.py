"""Agent Vérificateur pour les parcours de data/pathways : refait les calculs sur une demande et signale ce qui n'est pas prouvé.

Le permis d'études canadien garde son propre vérificateur (dossier/agents.py), qui lit aussi les pièces.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from ..knowledge.pathways import clean_answers, find_pathway, pathway_fields, questions
from ..schemas import AgentResult, Verdict
from .models import ImmigrationRequest
from .profile import DOCUMENT_KINDS
from .recommend import assess_request

# Réponse du candidat -> catégorie de document qui permettrait de la prouver. Rangement de notre application,
# pas une liste officielle de pièces. Une question sans catégorie adaptée n'est pas dans ce tableau.
PROOF = {
    "passport_expiry": "passport", "passport_blank_pages": "passport", "fr_passport_conditions": "passport",
    "funding_proof": "financial", "fr_funds_monthly": "financial", "de_blocked_funds": "financial",
    "it_funds_yearly": "financial", "language_proof": "language_test", "de_degree": "diploma",
    "cn_kinship_proof": "civil_status",
}


def application_state(req: ImmigrationRequest) -> dict:
    """Ce dont l'agent a besoin, et rien de plus : ni l'identité ni le texte du projet du candidat."""
    pathway = find_pathway(req.motive, req.destination)
    return {"motive": req.motive, "destination": req.destination,
            "profile": {key: req.profile.get(key) for key in ("nationality", "departure")},
            "criteria": clean_answers(pathway, req.profile.get("criteria") or {}) if pathway else {},
            "document_kinds": sorted({d.kind for d in req.documents})}


def _assess(application: dict, today: date | None = None):
    return assess_request(application["motive"], application["destination"],
                          {**application["profile"], "criteria": application["criteria"]}, today)


def uncovered_reason(application: dict) -> str | None:
    """Pourquoi aucun calcul n'est possible pour cette demande, ou None s'il est possible."""
    report, reason = _assess(application)
    return None if report else reason


def unproven(application: dict, met: set[str]) -> list[str]:
    """Critères déclarés remplis alors qu'aucun document de la bonne catégorie n'est joint."""
    pathway = find_pathway(application["motive"], application["destination"])
    messages = []
    for rule in pathway["rules"]:
        kind = PROOF.get(rule.get("field"))
        if rule["id"] in met and kind and kind not in application["document_kinds"] \
                and application["criteria"].get(rule["field"]) != "not_required":
            messages.append(f"{rule['title']} : aucun document « {DOCUMENT_KINDS[kind]} » joint.")
    return messages


def check_application(task_id: str, application: dict, today: date | None = None) -> AgentResult:
    """Un humain relit toujours : l'agent ne rend jamais une décision."""
    report, reason = _assess(application, today)
    if report is None:
        return AgentResult(task_id=task_id, agent="dossier.checker", status="abstained", warnings=[reason])
    missing_proof = unproven(application, {r.rule_id for r in report.results if r.verdict == Verdict.MEETS})
    return AgentResult(
        task_id=task_id, agent="dossier.checker", status="needs_human", source_version=report.rule_version,
        data={"assessment": report.model_dump(mode="json"), "unproven": missing_proof},
        warnings=["Le consultant examine les verdicts et décide de la suite.", *missing_proof])


def criteria_form(application: dict) -> list[dict]:
    """Les réponses déclarées, à confirmer ou corriger par le consultant après lecture des documents."""
    pathway = find_pathway(application["motive"], application["destination"])
    if pathway is None:
        return []
    conditions = {rule["field"]: rule["applies_if"] for rule in pathway["rules"] if "applies_if" in rule}
    return [{"key": key, **questions()[key], "show_if": conditions.get(key), "value": application["criteria"].get(key)}
            for key in pathway_fields(pathway) if key != "departure"]


def with_criteria(application: dict, criteria: dict[str, Any]) -> dict:
    """Même demande avec les réponses confirmées. Une réponse vide redevient une information manquante."""
    pathway = find_pathway(application["motive"], application["destination"])
    return {**application, "criteria": clean_answers(pathway, criteria)}
