import pytest
from fastapi.testclient import TestClient

from smart_immigration import orchestrator
from smart_immigration.knowledge.controller import Verdict
from smart_immigration.orchestrator import resume, start

BLUE = "What is the Blue Card salary threshold in Germany?"


def test_sure_answer_needs_no_pause():
    out = start(BLUE, "DE")
    assert out.status == "draft_ready" and out.waiting is None
    assert "50,700" in out.report["answer"] and out.report["sources"]
    assert [s["agent"] for s in out.report["steps"]] == ["knowledge.researcher", "knowledge.controller"]
    assert "rien n'a ete soumis" in out.report["notice"].lower()


def test_abstention_pauses_then_human_closes_without_answer():
    out = start("Japan highly skilled professional points system", "DE")
    assert out.status == "waiting_for_human" and out.waiting["why"]
    done = resume(out.task_id, True, "vu")
    assert done.status == "completed_without_answer" and done.report["answer"] is None
    with pytest.raises(KeyError):  # une tache terminee ne se reprend pas
        resume(out.task_id, True)


def test_blocked_answer_is_never_shown_even_if_human_approves(monkeypatch):
    monkeypatch.setattr(orchestrator, "review", lambda resp, country=None: Verdict(status="blocked", reasons=["test"]))
    out = start(BLUE, "DE")
    assert out.status == "waiting_for_human"
    done = resume(out.task_id, True)
    assert done.status == "completed_without_answer"
    assert done.report["answer"] is None and done.report["sources"] == []


def test_dossier_always_pauses_and_human_can_reject():
    out = start(BLUE, "DE", dossier={"profile": {}})
    assert out.status == "waiting_for_human"
    assert {a["agent"] for a in out.waiting["agents"]} >= {"knowledge.researcher", "dossier.checker"}
    done = resume(out.task_id, False, "dossier incomplet")
    assert done.status == "rejected_by_human" and done.report["answer"] is None
    assert done.report["human"] == {"approved": False, "note": "dossier incomplet"}


def test_dossier_unknowns_are_reported_not_guessed():
    out = start(dossier={"profile": {}})
    done = resume(out.task_id, True)
    assert done.status == "draft_ready"
    verdicts = {r["verdict"] for r in done.report["dossier"]["assessment"]["results"]}
    assert verdicts == {"UNKNOWN"}


def test_needs_a_question_or_a_dossier():
    with pytest.raises(ValueError):
        start()


def test_api_flow():
    client = TestClient(__import__("smart_immigration.api", fromlist=["app"]).app)
    r = client.post("/orchestrate", json={"question": "Japan highly skilled professional points system", "country": "DE"})
    assert r.status_code == 200 and r.json()["status"] == "waiting_for_human"
    task = r.json()["task_id"]
    r = client.post(f"/orchestrate/{task}/resume", json={"approved": True})
    assert r.json()["status"] == "completed_without_answer"
    assert client.post(f"/orchestrate/{task}/resume", json={"approved": True}).status_code == 404
    assert client.post("/orchestrate", json={}).status_code == 422
