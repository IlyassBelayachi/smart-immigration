from datetime import datetime, timezone

from fastapi.testclient import TestClient

from smart_immigration.api import app
from smart_immigration.knowledge import routes

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["chunks"] > 0


def test_ask_endpoint():
    r = client.post("/ask", json={"question": "Is the biometrics fee required when I submit?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answered"] and body["evidence"][0]["url"].startswith("https://")


def test_ask_validation():
    assert client.post("/ask", json={"question": "a"}).status_code == 422


def test_controlled_answer_and_abstention():
    answer = client.post("/ask/controlled", json={
        "question": "Do I need a provincial attestation letter to apply for a study permit?", "country": "CA",
    }).json()
    assert answer["verdict"]["status"] in {"ok", "review"}
    assert answer["response"]["answered"]
    assert all(source["country"] == "CA" for source in answer["response"]["evidence"])

    abstention = client.post("/ask/controlled", json={
        "question": "What is the best pizza restaurant in Casablanca?", "country": "CA",
    }).json()
    assert abstention["verdict"]["status"] == "ok"
    assert not abstention["response"]["answered"]
    assert abstention["response"]["abstention_reason"]


def test_controlled_answer_flags_stale_sources_and_hides_blocked_content(monkeypatch):
    payload = {"question": "Is the biometrics fee required when I submit?", "country": "CA"}
    answer = routes.ask(routes.AskRequest(**payload))
    assert answer.answered
    for source in answer.evidence:
        source.retrieved_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(routes, "research_once", lambda *args, **kwargs: answer)

    needs_review = client.post("/ask/controlled", json=payload).json()
    assert needs_review["verdict"]["status"] == "review"
    assert needs_review["response"]["answer"] == answer.answer

    answer.evidence[0].url = "https://example.test/unofficial"
    blocked = client.post("/ask/controlled", json=payload).json()
    assert blocked["verdict"]["status"] == "blocked"
    assert not blocked["response"]["answered"]
    assert blocked["response"]["answer"] is None
    assert blocked["response"]["evidence"] == []
