"""Ajoute des demandes FICTIVES, réparties sur 14 mois, pour montrer le tableau de bord. Réservé à la démo (DEMO_MODE=1).

PowerShell, à la racine :  $env:DEMO_MODE = "1"; python scripts/create_demo_requests.py
Pour les retirer :         python scripts/create_demo_requests.py --supprimer
Elles appartiennent à un compte à part, dont personne ne connaît le mot de passe. Le tableau de bord indique leur nombre.
"""
from __future__ import annotations

import os
import random
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smart_immigration.accounts import db as dbm  # noqa: E402
from smart_immigration.accounts import security  # noqa: E402
from smart_immigration.accounts.models import Decision, ImmigrationRequest, OrchestrationTask, User  # noqa: E402
from smart_immigration.accounts.recommend import recommend  # noqa: E402
from smart_immigration.accounts.stats import DEMO_STATS_EMAIL  # noqa: E402
from smart_immigration.knowledge.pathways import find_pathway, pathway_fields, questions  # noqa: E402

COUNT, DAYS = 80, 420
# Parts inventées pour la démonstration : elles ne décrivent pas l'immigration réelle.
CASES = [("study", "FR", 8), ("study", "CA", 6), ("visit", "ES", 4), ("study", "DE", 4), ("visit", "FR", 3), ("study", "US", 3),
         ("study", "ES", 2), ("visit", "CA", 2), ("work", "DE", 2), ("study", "IT", 2), ("study", "CN", 1), ("family", "FR", 1)]


def delete_demo_requests(db: Session) -> int:
    user = db.scalar(select(User).where(User.email == DEMO_STATS_EMAIL))
    if user is None:
        return 0
    requests = db.scalars(select(ImmigrationRequest).where(ImmigrationRequest.user_id == user.id)).all()
    ids = {r.id for r in requests}
    for task in db.scalars(select(OrchestrationTask)):
        if task.state.get("request_id") in ids:
            db.delete(task)
    for request in requests:
        for decision in request.decisions:
            db.delete(decision)
    db.flush()
    for request in requests:
        db.delete(request)
    return len(requests)


def create_demo_requests(db: Session, today: datetime | None = None) -> int:
    """Relancer remplace les anciennes demandes fictives, sans toucher aux autres."""
    delete_demo_requests(db)
    user = db.scalar(select(User).where(User.email == DEMO_STATS_EMAIL))
    if user is None:
        user = User(email=DEMO_STATS_EMAIL, full_name="SPÉCIMEN Statistiques", role="candidate", email_verified=True,
                    identity_status="verified", password_hash=security.hash_password(secrets.token_urlsafe(32)))
        db.add(user)
        db.flush()
    rng, now = random.Random(2027), today or datetime.now(timezone.utc)
    for _ in range(COUNT):
        motive, destination, _weight = rng.choices(CASES, weights=[case[2] for case in CASES])[0]
        age = int(DAYS * rng.random() ** 1.8)  # plus de demandes récentes que d'anciennes
        created = now - timedelta(days=age, minutes=rng.randrange(0, 600))
        profile = {"project_description": "SPÉCIMEN : demande fictive pour le tableau de bord.", "nationality": "Maroc"}
        if pathway := find_pathway(motive, destination):
            known = questions()
            profile["criteria"] = {key: rng.random() < 0.85 for key in pathway_fields(pathway)
                                   if known[key]["type"] == "flag" and rng.random() < 0.8}
        status = "awaiting_review" if age < 4 else rng.choices(["approved", "rejected", "needs_info"], weights=[6, 3, 1])[0]
        request = ImmigrationRequest(user_id=user.id, motive=motive, destination=destination, profile=profile, status=status,
                                     recommendation=recommend(motive, destination, profile), created_at=created)
        if status != "awaiting_review":
            request.decisions.append(Decision(consultant_id=user.id, decision=status, created_at=created + timedelta(days=2),
                                              reason="SPÉCIMEN : décision fictive."))
        db.add(request)
    return COUNT


def main() -> int:
    if os.environ.get("DEMO_MODE") != "1":
        print("Refusé : ce script crée des données fictives. Définir DEMO_MODE=1 pour la démonstration.")
        return 1
    dbm.configure()
    for db in dbm.get_session():
        if "--supprimer" in sys.argv[1:]:
            print(f"{delete_demo_requests(db)} demandes fictives supprimées.")
        else:
            print(f"{create_demo_requests(db)} demandes fictives ajoutées.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
