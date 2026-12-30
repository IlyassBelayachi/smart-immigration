"""Tableau de bord : des comptages exacts, sans donnée personnelle."""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from smart_immigration.accounts import db as dbm
from smart_immigration.accounts.stats import summarize
from smart_immigration.api import app

from .conftest import filled, login, register_consultant, verified_candidate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from create_demo_requests import COUNT, create_demo_requests, delete_demo_requests  # noqa: E402


def consultant():
    c = TestClient(app)
    register_consultant(c)
    login(c, "cons@example.com")
    return c


def rows(*days, motive="study", destination="FR", status="approved"):
    return [(datetime(*d, 12, tzinfo=timezone.utc), motive, destination, status) for d in days]


def test_counts_by_day_month_and_year_keep_empty_periods():
    data = summarize(rows((2027, 1, 6), (2027, 1, 6), (2027, 1, 2), (2026, 11, 3), (2025, 5, 1))
                     + rows((2026, 12, 31), motive="visit", destination="ES", status="awaiting_review"), date(2027, 1, 6))
    assert (data["total"], data["today"], data["this_month"], data["waiting"]) == (6, 2, 3, 1)
    assert len(data["by_day"]) == 30 and data["by_day"][-1] == {"key": "2027-01-06", "count": 2}
    assert [m["key"] for m in data["by_month"]][:1] + [m["key"] for m in data["by_month"]][-1:] == ["2026-02", "2027-01"]
    assert {m["key"]: m["count"] for m in data["by_month"]}["2026-10"] == 0
    assert data["by_year"] == [{"key": "2025", "count": 1}, {"key": "2026", "count": 2}, {"key": "2027", "count": 3}]
    assert data["destinations"] == [{"key": "FR", "count": 5}, {"key": "ES", "count": 1}]
    assert summarize([], date(2027, 1, 6))["by_year"] == [{"key": "2027", "count": 0}]


def test_dashboard_is_for_consultants_and_contains_no_personal_data(client):
    verified_candidate(client)
    client.post("/requests", json={"motive": "family", "destination": "FR", "profile": filled("family")})
    assert client.get("/consultant/stats").status_code == 403
    response = consultant().get("/consultant/stats")
    assert response.json()["total"] == 1 and response.json()["today"] == 1 and response.json()["fictitious"] == 0
    assert "example.com" not in response.text


def test_demo_requests_are_counted_replaced_and_removed_without_touching_real_ones(client):
    verified_candidate(client)
    client.post("/requests", json={"motive": "family", "destination": "FR", "profile": filled("family")})
    cons = consultant()
    for expected in (COUNT, COUNT, 0):  # créer, recréer, supprimer
        with dbm._factory() as db:
            (create_demo_requests if expected else delete_demo_requests)(db)
            db.commit()
        data = cons.get("/consultant/stats").json()
        assert (data["total"], data["fictitious"]) == (expected + 1, expected)
        assert len(cons.get("/consultant/requests").json()) == expected + 1
