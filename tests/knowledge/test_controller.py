from datetime import datetime, timedelta, timezone

import pytest

from smart_immigration.knowledge.controller import OFFICIAL_HOSTS, review
from smart_immigration.knowledge.qa import answer
from smart_immigration.knowledge.retrieval import LexicalIndex, load_chunks


@pytest.fixture(scope="module")
def index():
    return LexicalIndex(load_chunks())


def good(index, country="DE"):
    r = answer(index, "What is the Blue Card salary threshold in Germany?", country=country)
    assert r.answered
    return r


def test_good_answer_passes(index):
    v = review(good(index), "DE", now=datetime(2026, 12, 6, tzinfo=timezone.utc))
    assert v.status == "ok" and all(c.passed for c in v.checks)


def test_abstention_is_safe_and_incoherent_abstention_is_blocked(index):
    r = answer(index, "Japan highly skilled professional points system", country="DE")
    assert not r.answered and review(r, "DE").status == "ok"
    r.evidence = good(index).evidence
    assert review(r, "DE").status == "blocked"


def test_answer_without_source_is_blocked(index):
    r = good(index)
    r.evidence = []
    assert review(r).status == "blocked"


def test_wrong_country_is_blocked(index):
    assert review(good(index), "ES").status == "blocked"


def test_unofficial_url_is_blocked(index):
    r = good(index)
    r.evidence[0].url = "https://blog-immigration.example.com/blue-card"
    v = review(r, "DE")
    assert v.status == "blocked" and any("officielle" in x for x in v.reasons)


def test_invented_number_is_blocked(index):
    r = good(index)
    r.answer = r.answer + " The fee is 777 euros."
    r.evidence[0].excerpt = r.evidence[0].excerpt  # source inchangee
    assert review(r, "DE").status == "blocked"


def test_number_formats_are_compared_without_separators(index):
    r = good(index)
    r.evidence[0].excerpt = "Threshold 50 700 euros."
    r.answer = "Threshold 50,700 euros."
    assert "aucun chiffre invente" in [c.name for c in review(r, "DE").checks if c.passed]


def test_altered_answer_is_blocked(index):
    r = good(index)
    r.answer = "Everyone gets a Blue Card automatically."
    assert review(r, "DE").status == "blocked"


def test_old_source_needs_human_review_but_is_not_blocked(index):
    v = review(good(index), "DE", now=datetime(2027, 12, 6, tzinfo=timezone.utc))
    assert v.status == "review" and v.reasons


def test_every_corpus_country_has_official_hosts():
    assert {c.country for c in load_chunks()} <= set(OFFICIAL_HOSTS)


def test_every_seed_chunk_passes_official_host_rule():
    for c in load_chunks():
        assert c.url.startswith(OFFICIAL_HOSTS[c.country]), c.chunk_id


def test_api_controlled_endpoint():
    from fastapi.testclient import TestClient

    from smart_immigration.api import app

    r = TestClient(app).post("/ask/controlled", json={"question": "What is the Blue Card salary threshold in Germany?", "country": "DE"})
    assert r.status_code == 200 and r.json()["verdict"]["status"] in {"ok", "review"}
    r = TestClient(app).post("/ask/controlled", json={"question": "What is the Blue Card salary threshold in Germany?", "country": "ES"})
    assert r.json()["response"]["answered"] is False and r.json()["verdict"]["status"] == "ok"
