"""Demandes vers d'autres pays que le Canada : les réponses du formulaire arrivent jusqu'aux verdicts."""
from .conftest import filled, login, register_consultant, verified_candidate


def request(motive, destination, criteria=None, **answers):
    profile = filled(motive, nationality="Maroc", **answers)
    return {"motive": motive, "destination": destination, "profile": profile | ({} if criteria is None else {"criteria": criteria})}


def test_france_study_request_gets_sourced_verdicts(client):
    verified_candidate(client)
    created = client.post("/requests", json=request("study", "FR", {"fr_funds_monthly": 500, "is_adult": True, "us_i20": True}))
    assert created.status_code == 201
    rec = created.json()["recommendation"]
    found = {r["rule_id"]: r for r in rec["results"]}
    assert rec["coverage"] == "full" and rec["counts"] == {"MEETS": 1, "DOES_NOT_MEET": 1, "UNKNOWN": 5}
    assert found["FR-ST-06"]["verdict"] == "DOES_NOT_MEET" and found["FR-ST-06"]["source_urls"]
    assert created.json()["profile"]["criteria"] == {"fr_funds_monthly": 500, "is_adult": True}  # rien d'un autre parcours
    register_consultant(client)
    login(client, "cons@example.com")
    assert client.get("/consultant/requests").json()[0]["recommendation"]["results"] == rec["results"]


def test_departure_date_of_the_form_is_reused(client):
    verified_candidate(client)
    body = request("visit", "DE", {"stay_end": "2030-01-20", "application_date": "2029-12-01"})
    found = {r["rule_id"]: r["verdict"] for r in client.post("/requests", json=body).json()["recommendation"]["results"]}
    assert found["SC-VI-01"] == found["SC-VI-02"] == "MEETS"
    body["profile"]["departure"] = "au printemps"
    found = {r["rule_id"]: r["verdict"] for r in client.post("/requests", json=body).json()["recommendation"]["results"]}
    assert found["SC-VI-01"] == "UNKNOWN"


def test_request_without_criteria_is_accepted_and_unknown(client):
    verified_candidate(client)
    rec = client.post("/requests", json=request("study", "CN")).json()["recommendation"]
    assert set(rec["counts"]) == {"UNKNOWN"}


def test_invalid_criteria_are_refused(client):
    verified_candidate(client)
    for criteria in ({"is_adult": "oui"}, ["is_adult"]):
        assert client.post("/requests", json=request("study", "FR", criteria)).status_code == 422
    assert client.get("/requests").json() == []


def test_rules_checked_for_moroccans_are_not_applied_to_another_nationality(client):
    verified_candidate(client)
    body = request("study", "FR", {"is_adult": True})
    body["profile"]["nationality"] = "Algérie"
    rec = client.post("/requests", json=body).json()["recommendation"]
    assert rec["coverage"] == "not_covered" and rec["results"] == [] and "marocains" in rec["summary"]


def test_form_receives_the_pathways(client):
    verified_candidate(client)
    pathways = client.get("/requests/form-options").json()["pathways"]
    assert {"FR-STUDY", "US-STUDY", "CN-STUDY", "SCHENGEN-VISIT"} <= {p["id"] for p in pathways}
