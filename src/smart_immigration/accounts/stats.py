"""Tableau de bord du consultant : des comptages sur les demandes enregistrées, sans nom ni donnée de candidat."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from .common import require
from .db import get_session
from .models import ImmigrationRequest, User

router = APIRouter(tags=["tableau de bord"])
DAYS, MONTHS = 30, 12
DEMO_STATS_EMAIL = "statistiques.demo@example.com"  # compte des demandes fictives, voir scripts/create_demo_requests.py


def _local_day(moment: datetime) -> date:
    moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)  # SQLite perd le fuseau
    return moment.astimezone().date()


def _months_back(today: date, count: int) -> list[str]:
    index = today.year * 12 + today.month - 1
    return [f"{i // 12}-{i % 12 + 1:02d}" for i in range(index - count + 1, index + 1)]


def _ranked(counter: Counter) -> list[dict]:
    return [{"key": key, "count": n} for key, n in sorted(counter.items(), key=lambda item: (-item[1], item[0]))]


def summarize(rows: list[tuple[datetime, str, str, str]], today: date) -> dict:
    """rows = (date de création, motif, destination, statut). Les périodes sans demande valent 0 : elles restent visibles."""
    days = Counter(_local_day(row[0]) for row in rows)
    by_month, by_year = Counter(), Counter()
    for day, n in days.items():
        by_month[f"{day.year}-{day.month:02d}"] += n
        by_year[str(day.year)] += n
    first_year = min((day.year for day in days), default=today.year)
    status = Counter(row[3] for row in rows)
    last_days = [today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]
    return {
        "total": len(rows), "today": days[today], "this_month": by_month[f"{today.year}-{today.month:02d}"],
        "waiting": status["awaiting_review"],
        "by_day": [{"key": d.isoformat(), "count": days[d]} for d in last_days],
        "by_month": [{"key": m, "count": by_month[m]} for m in _months_back(today, MONTHS)],
        "by_year": [{"key": str(y), "count": by_year[str(y)]} for y in range(first_year, today.year + 1)],
        "destinations": _ranked(Counter(row[2] for row in rows)), "motives": _ranked(Counter(row[1] for row in rows)),
        "statuses": _ranked(status),
    }


@router.get("/consultant/stats")
def stats(user: User = Depends(require("consultant")), db: Session = Depends(get_session)):
    r = ImmigrationRequest
    rows = db.execute(select(r.created_at, r.motive, r.destination, r.status, User.email).join(User, User.id == r.user_id)).all()
    return {**summarize([tuple(row[:4]) for row in rows], datetime.now().date()),
            "fictitious": sum(row[4] == DEMO_STATS_EMAIL for row in rows)}
