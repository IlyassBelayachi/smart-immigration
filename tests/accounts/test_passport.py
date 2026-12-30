"""Lecture du passeport : tout chiffre douteux est refusé, et rien n'est enregistré sans confirmation."""
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smart_immigration.accounts.passport import PassportError, check_digit, parse
from smart_immigration.api import app
from smart_immigration.knowledge.pathways import form_pathways

from .conftest import verified_candidate

ROOT = Path(__file__).resolve().parents[2]
SPECIMEN = ROOT / "data" / "demo" / "passeport_specimen.pdf"
sys.path.insert(0, str(ROOT / "scripts"))
from create_specimen_passport import mrz  # noqa: E402

LINE_1, LINE_2 = mrz()
TODAY = date(2027, 1, 6)


def read(line_2=LINE_2, *before, name="SPÉCIMEN Candidat", today=TODAY):
    return parse(["SPÉCIMEN", *before, LINE_1, line_2], name, today)


def test_check_digit_follows_the_icao_example():
    assert (check_digit("L898902C3"), check_digit("740812"), check_digit("120415")) == (6, 2, 9)


def test_number_expiry_and_name_are_read():
    result = read()
    assert (result.number, result.expiry, result.expired, result.name_matches) == ("ZZ0000000", date(2031, 6, 20), False, True)
    assert read(name="Autre Personne").name_matches is False
    assert read(today=date(2031, 6, 21)).expired


def test_usual_ocr_confusions_are_repaired_only_where_a_digit_is_required():
    assert read(LINE_2.replace("3106202", "31O62O2")).expiry == date(2031, 6, 20)
    assert read(LINE_2.replace("UTO", "UT0")).number == "ZZ0000000"
    with pytest.raises(PassportError):  # dans le numéro, « O » et « 0 » existent tous les deux : on ne devine pas
        read(LINE_2.replace("ZZ0000000", "ZZ000000O"))


@pytest.mark.parametrize("position", [*range(10), *range(13, 20), *range(21, 28)])
def test_any_wrong_digit_is_refused(position):
    wrong = "8" if LINE_2[position] != "8" else "3"
    with pytest.raises(PassportError):
        read(LINE_2[:position] + wrong + LINE_2[position + 1:])


def test_missing_lines_two_passports_or_no_specimen_mention_are_refused():
    other = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
    for lines in (["SPÉCIMEN"], ["SPÉCIMEN", LINE_2, other], [LINE_1, LINE_2]):
        with pytest.raises(PassportError):
            parse(lines)


def upload(client, content=None, kind="passport", filename="passeport.pdf"):
    content = SPECIMEN.read_bytes() if content is None else content
    return client.post("/profile/documents", data={"kind": kind}, files={"file": (filename, content, "application/pdf")}).json()["id"]


@pytest.mark.parametrize("filename", ["passeport_specimen.pdf", "passeport_specimen.png"])
def test_reading_the_demo_file_saves_nothing_until_confirmed(client, filename):
    pytest.importorskip("rapidocr_onnxruntime")
    verified_candidate(client)
    document_id = upload(client, SPECIMEN.with_name(filename).read_bytes())
    reading = client.post(f"/profile/documents/{document_id}/passport")
    assert reading.status_code == 200, reading.text
    assert reading.json()["number"] == "ZZ0000000" and reading.json()["expiry"] == "2031-06-20"
    assert client.get("/profile").json()["passport"] == {"expiry": None} and not client.get("/auth/me").json()["has_passport"]

    saved = client.put("/profile/passport", json={"number": "zz 0000000", "expiry": "2031-06-20"})
    assert saved.json() == {"expiry": "2031-06-20"}
    assert client.get("/profile").json()["passport"] == {"expiry": "2031-06-20"} and client.get("/auth/me").json()["has_passport"]


def test_unreadable_or_misfiled_document_asks_for_manual_entry(client):
    verified_candidate(client)
    broken = client.post(f"/profile/documents/{upload(client, b'%PDF-1.4 vide')}/passport")
    assert broken.status_code == 422 and "vous-même" in broken.json()["detail"]
    assert client.post(f"/profile/documents/{upload(client, kind='diploma')}/passport").status_code == 422


def test_another_candidate_cannot_read_the_passport(client):
    verified_candidate(client)
    document_id = upload(client)
    stranger = TestClient(app)
    assert stranger.post(f"/profile/documents/{document_id}/passport").status_code == 401
    verified_candidate(stranger, "autre@example.com")
    assert stranger.post(f"/profile/documents/{document_id}/passport").status_code == 404
    client.post("/auth/logout")
    assert client.post(f"/profile/documents/{document_id}/passport").status_code == 401
    assert client.put("/profile/passport", json={"number": "ZZ0000000", "expiry": "2031-06-20"}).status_code == 401


@pytest.mark.parametrize("body", [
    {"number": "??", "expiry": "2031-06-20"}, {"number": "ZZ0000000", "expiry": "2999-01-01"}, {"number": "ZZ0000000"}])
def test_invalid_confirmation_is_refused(client, body):
    verified_candidate(client)
    assert client.put("/profile/passport", json=body).status_code == 422
    assert client.get("/profile").json()["passport"] == {"expiry": None}


def test_the_question_filled_from_the_profile_still_exists():
    assert any(q["key"] == "passport_expiry" and q["type"] == "date" for p in form_pathways() for q in p["questions"])
