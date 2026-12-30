"""Paiement en ligne d'une consultation : SIMULÉ, aucun argent ne circule.

Aucun numéro de carte n'est demandé ni reçu : le candidat choisit une carte de test, acceptée ou refusée.
Pour un vrai encaissement, remplacer `charge` et `refund` par les appels d'un prestataire (contrat marchand nécessaire).
"""
from __future__ import annotations

import secrets
from typing import Literal

CONSULTATION_FEE_MAD = 300  # tarif de la plateforme, fixé par l'équipe ; ce n'est pas un frais officiel
TestCard = Literal["test_accepted", "test_refused"]


class PaymentRefused(Exception):
    """La banque (simulée) a refusé la carte."""


def charge(card: TestCard, amount_mad: int) -> str:
    """Renvoie la référence du paiement, ou lève PaymentRefused."""
    if card != "test_accepted" or amount_mad <= 0:
        raise PaymentRefused
    return f"TEST-{secrets.token_hex(4).upper()}"


def refund(reference: str) -> None:
    """Simulé : rien à rendre, car rien n'a été débité."""
