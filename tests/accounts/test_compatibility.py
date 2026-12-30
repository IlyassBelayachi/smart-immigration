"""Compatibilité : une part de critères remplis, jamais une prédiction."""
from fastapi.testclient import TestClient

from smart_immigration.accounts.recommend import compatibility
from smart_immigration.api import app

from .conftest import filled, login, register_consultant, verified_candidate


def consultant():
    c = TestClient(app)
    register_consultant(c)
    login(c, "cons@example.com")
    return c


def test_compatibility_counts_missing_information_as_not_met():
    verdicts = lambda *names: [{"verdict": name} for name in names]  # noqa: E731
    assert compatibility(verdicts("MEETS", "MEETS", "UNKNOWN")) == {"met": 2, "failed": 0, "unknown": 1, "total": 3, "percent": 66}
    assert compatibility(verdicts(*["MEETS"] * 199, "DOES_NOT_MEET"))["percent"] == 99  # jamais 100 si un critère manque
    assert compatibility([]) is None


def test_consultant_sees_compatibility_and_the_candidate_does_not(client):
    verified_candidate(client)
    base = {"nationality": "Maroc", "criteria": {"is_adult": True, "fr_eef_attestation": False}}
    covered = client.post("/requests", json={"motive": "study", "destination": "FR", "profile": {**filled("study"), **base}})
    assert covered.status_code == 201 and "compatibility" not in covered.json()
    client.post("/requests", json={"motive": "other", "destination": "BE", "profile": filled("other")})
    cons = consultant()
    first, second = cons.get("/consultant/requests").json()
    score = first["compatibility"]
    assert score["met"] >= 1 and score["failed"] >= 1 and score["met"] + score["failed"] + score["unknown"] == score["total"]
    assert score["confirmed"] is False and second["compatibility"] is None

    task = cons.post(f"/orchestrate/requests/{first['id']}").json()
    done = cons.post(f"/orchestrate/{task['task_id']}/resume", json={
        "approved": True, "note": "Relu avec le candidat", "fields": [], "criteria": {"is_adult": True, "fr_eef_attestation": True}})
    assert done.status_code == 200, done.text
    after = cons.get("/consultant/requests").json()[0]["compatibility"]
    assert after["confirmed"] and after["met"] == score["met"] + 1 and after["failed"] == score["failed"] - 1
