"""Compte candidat de démonstration : garde DEMO_MODE, compte utilisable, relance sans danger."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from smart_immigration.accounts import db as dbm
from smart_immigration.accounts import security
from smart_immigration.accounts.models import IdentityCheck, IdentityDocument, User

from .conftest import filled, login, signup

PASSWORD = "demo-motdepasse"
_path = Path(__file__).resolve().parents[2] / "scripts" / "create_demo_candidate.py"
_spec = importlib.util.spec_from_file_location("create_demo_candidate", _path)
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)


@pytest.fixture()
def run(client, monkeypatch):
    """Lance le script sur la base en mémoire du client de test, confirmation d'email active comme en vrai."""
    engine = dbm._engine
    monkeypatch.setattr(dbm, "configure", lambda: engine)
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    monkeypatch.setenv("REQUIRE_EMAIL_CONFIRMATION", "1")
    return demo.main


def users():
    with Session(dbm._engine) as db:
        return list(db.scalars(select(User)))


@pytest.mark.parametrize("value", [None, "", "0", "true"])
def test_refuses_without_demo_mode(run, monkeypatch, capsys, value):
    if value is None:
        monkeypatch.delenv("DEMO_MODE")
    else:
        monkeypatch.setenv("DEMO_MODE", value)
    monkeypatch.setattr(dbm, "configure", lambda: pytest.fail("la base ne doit pas être ouverte"))
    assert run() == 1
    assert "DEMO_MODE" in capsys.readouterr().err
    assert users() == []


def test_demo_candidate_can_log_in_and_create_request(run, client):
    assert run() == 0
    r = login(client, demo.DEMO_EMAIL, PASSWORD)
    assert r.status_code == 200, r.text
    assert r.json()["identity_status"] == "verified"
    r = client.post("/requests", json={"motive": "visit", "destination": "CA", "profile": filled("visit")})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "awaiting_review"


def test_password_hashed_and_trace_says_demo(run):
    run()
    [user] = users()
    assert user.password_hash.startswith("$argon2")
    assert demo.DEMO_CIN not in user.cin_enc and security.decrypt(user.cin_enc) == demo.DEMO_CIN
    with Session(dbm._engine) as db:
        [check] = db.scalars(select(IdentityCheck))
        assert check.agent == "demo_script" and check.details == {"demo": True}
        assert db.scalar(select(IdentityDocument)) is None


def test_second_run_resets_same_account(run, client, monkeypatch):
    run()
    for _ in range(security.MAX_FAILED):
        login(client, demo.DEMO_EMAIL, "mauvais-mot-de-passe")
    assert login(client, demo.DEMO_EMAIL, PASSWORD).status_code == 429
    monkeypatch.setenv("DEMO_PASSWORD", "nouveau-motdepasse")
    assert run() == 0
    assert len(users()) == 1
    assert login(client, demo.DEMO_EMAIL, "nouveau-motdepasse").status_code == 200


def test_never_touches_someone_elses_account(run, client):
    assert signup(client, demo.DEMO_EMAIL).status_code == 201
    [before] = users()
    assert run() == 1
    [after] = users()
    assert after.password_hash == before.password_hash


def test_refuses_short_password(run, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "court")
    assert run() == 1
    assert users() == []


def test_random_password_is_printed_and_works(run, client, monkeypatch, capsys):
    monkeypatch.delenv("DEMO_PASSWORD")
    assert run() == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("Mot de passe"))
    assert login(client, demo.DEMO_EMAIL, line.split(":", 1)[1].strip()).status_code == 200


def test_old_database_gives_clear_message(run, capsys):
    with dbm._engine.begin() as c:
        c.execute(text("ALTER TABLE users DROP COLUMN email_verified"))
    assert run() == 1
    assert "ancienne version" in capsys.readouterr().err
