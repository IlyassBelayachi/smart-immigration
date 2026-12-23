"""Champs à remplir avant d'envoyer une demande au consultant.

C'est un choix de formulaire (un dossier assez complet pour être examiné), PAS une règle officielle d'immigration.
Les critères officiels (lettre d'acceptation, frais...) restent facultatifs : une réponse absente y vaut UNKNOWN.
"""
from __future__ import annotations

from .recommend import BY_MOTIVE, COMMON

_ALWAYS = ("project_description", "nationality", "residence", "situation")
_TRAVEL = ("departure", "funding", "budget")
_BACKGROUND = ("education", "languages")
REQUIRED = {
    "study": (*_ALWAYS, *_TRAVEL, *_BACKGROUND, "admission"),
    "work": (*_ALWAYS, *_TRAVEL, *_BACKGROUND, "occupation", "experience"),
    "skilled_work": (*_ALWAYS, *_TRAVEL, *_BACKGROUND, "occupation", "experience"),
    "family": (*_ALWAYS, *_TRAVEL, "relationship", "sponsor_status"),
    "entrepreneur": (*_ALWAYS, *_TRAVEL, "business", "investment"),
    "visit": (*_ALWAYS, *_TRAVEL, "visit_reason", "accommodation"),
    # Une personne qui cherche une protection n'a pas forcément de date, de budget ni de situation stable.
    "protection": ("project_description", "nationality", "residence"),
    "other": _ALWAYS,
}
_AMOUNTS = {"budget", "investment"}


def _is_filled(key: str, value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    return key not in _AMOUNTS or any(char.isdigit() for char in value)  # une devise seule n'est pas un montant


def missing_required(motive: str, profile: dict) -> list[str]:
    """Libellés des champs obligatoires encore vides, dans l'ordre du formulaire."""
    labels = COMMON | BY_MOTIVE[motive]
    return [labels[key] for key in REQUIRED[motive] if not _is_filled(key, profile.get(key))]
