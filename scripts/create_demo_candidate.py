"""Crée (ou remet à neuf) un compte candidat de démonstration, sans caméra ni photo de CIN.

Réservé à la démo : refuse de s'exécuter si DEMO_MODE n'est pas égal à 1. Données entièrement fictives.
PowerShell, à la racine du projet :  $env:DEMO_MODE = "1"; python scripts/create_demo_candidate.py
Mot de passe : variable DEMO_PASSWORD (10 caractères minimum), sinon généré au hasard et affiché une fois.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smart_immigration.accounts import db as dbm  # noqa: E402
from smart_immigration.accounts import security  # noqa: E402
from smart_immigration.accounts.common import audit, clean_cin  # noqa: E402
from smart_immigration.accounts.models import IdentityCheck, User  # noqa: E402

DEMO_EMAIL = "candidat.demo@example.com"  # example.com : domaine réservé aux exemples, aucun vrai destinataire
DEMO_NAME = "SPÉCIMEN Candidat Démo"
DEMO_CIN = "ZZZ000000"  # CIN fictive : bon format, numéro volontairement tout à zéro
MIN_PASSWORD, MAX_PASSWORD = 10, 128  # mêmes limites que l'inscription normale


def create_demo_candidate(db: Session, password: str) -> tuple[User, bool]:
    """Renvoie (compte, créé ?). Relancer ne crée pas de doublon : mot de passe et blocage sont remis à neuf."""
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError(f"Le mot de passe doit faire entre {MIN_PASSWORD} et {MAX_PASSWORD} caractères.")
    cin = clean_cin(DEMO_CIN)
    cin_hash = security.fingerprint(cin)
    user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if user is not None and (user.role != "candidate" or user.cin_hash != cin_hash):
        raise ValueError(f"{DEMO_EMAIL} existe déjà mais n'a pas la CIN de démonstration (autre compte, ou clé "
                         "DATA_ENCRYPTION_KEY changée). Rien n'a été modifié.")
    created = user is None
    if user is None:
        user = User(email=DEMO_EMAIL, full_name=DEMO_NAME, role="candidate", cin_hash=cin_hash,
                    cin_enc=security.encrypt(cin))
        db.add(user)
    user.password_hash = security.hash_password(password)
    user.identity_status = "verified"
    user.email_verified = True
    user.failed_attempts, user.locked_until = 0, None
    db.flush()
    if created:
        # Trace honnête : aucun agent n'a comparé de visage pour ce compte.
        db.add(IdentityCheck(user_id=user.id, agent="demo_script", outcome="verified",
                             reasons=["Compte de démonstration : aucune vérification réelle."], details={"demo": True}))
    audit(db, user.id, "demo_candidate_created" if created else "demo_candidate_reset")
    return user, created


def main() -> int:
    if os.environ.get("DEMO_MODE") != "1":
        print('Refusé : ce script est réservé à la démo. Dans PowerShell : $env:DEMO_MODE = "1"', file=sys.stderr)
        return 1
    password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(12)
    try:
        engine = dbm.configure()
        with Session(engine) as db, db.begin():
            _, created = create_demo_candidate(db, password)
    except ValueError as error:
        print(f"Refusé : {error}", file=sys.stderr)
        return 1
    except DBAPIError as error:  # create_all n'ajoute pas les colonnes manquantes à une ancienne base
        print(f"Refusé : base injoignable ou créée par une ancienne version du projet ({error.orig}).\n"
              "Pour une base SQLite locale : arrêtez le serveur, renommez data/private/app.sqlite3, puis relancez.",
              file=sys.stderr)
        return 1
    print("Compte de démonstration", "créé." if created else "déjà présent : mot de passe remis à neuf.")
    print("Base         :", engine.url.render_as_string(hide_password=True))
    print("Email        :", DEMO_EMAIL)
    print("Mot de passe :", password)
    return 0


if __name__ == "__main__":
    sys.exit(main())
