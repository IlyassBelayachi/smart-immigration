"""Profil réutilisable : rempli une fois, repris dans chaque demande, visible du seul candidat concerné."""
from fastapi.testclient import TestClient

from smart_immigration.accounts import profile as profile_module
from smart_immigration.api import app

from .conftest import filled, img, login, register_consultant, verified_candidate

PDF = b"%PDF-1.4\n% SPECIMEN\n%%EOF"
FAMILY = {"motive": "family", "destination": "FR", "profile": filled("family")}


def upload(c, kind="diploma", filename="diplôme.pdf", content=PDF):
    return c.post("/profile/documents", data={"kind": kind}, files={"file": (filename, content, "application/pdf")})


def test_profile_starts_empty_then_is_saved_and_replaced(client):
    verified_candidate(client)
    empty = client.get("/profile").json()
    assert empty["values"] == {} and empty["documents"] == []
    assert client.put("/profile", json={"values": {"nationality": " Maroc ", "education": "Licence", "career": "  "}}).status_code == 200
    assert client.get("/profile").json()["values"] == {"nationality": "Maroc", "education": "Licence"}
    client.put("/profile", json={"values": {"nationality": "Maroc"}})
    assert client.get("/profile").json()["values"] == {"nationality": "Maroc"}


def test_every_profile_field_exists_in_a_request_form(client):
    verified_candidate(client)
    options = client.get("/requests/form-options").json()
    known = options["common"] | {k: v for fields in options["by_motive"].values() for k, v in fields.items()}
    fields = client.get("/profile").json()["fields"]
    assert fields and all(known[key] == label for key, label in fields.items())


def test_project_specific_unknown_or_too_long_fields_are_refused(client):
    verified_candidate(client)
    for values in ({"departure": "2030-01-01"}, {"role": "consultant"}, {"career": "x" * 1201}):
        assert client.put("/profile", json={"values": values}).status_code == 422
    assert client.get("/profile").json()["values"] == {}


def test_documents_can_be_added_downloaded_and_deleted(client):
    verified_candidate(client)
    added = upload(client)
    assert added.status_code == 201
    url = f"/profile/documents/{added.json()['id']}"
    downloaded = client.get(url)
    assert downloaded.content == PDF and downloaded.headers["content-disposition"].startswith("attachment")
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404 and client.get("/profile").json()["documents"] == []


def test_document_type_comes_from_content_and_limits_apply(client, monkeypatch):
    verified_candidate(client)
    assert upload(client, "photo", "photo.pdf", img()).json()["media_type"] == "image/png"
    assert upload(client, content=b"<script>alert(1)</script>").status_code == 422
    assert upload(client, kind="inconnu").status_code == 422
    monkeypatch.setattr(profile_module, "MAX_DOCUMENT_BYTES", len(PDF) - 1)
    assert upload(client).status_code == 413
    monkeypatch.setattr(profile_module, "MAX_DOCUMENTS", 1)
    assert upload(client).status_code == 409


def test_request_keeps_its_own_copy_and_only_consultant_downloads_it(client):
    verified_candidate(client)
    document_id = upload(client).json()["id"]
    created = client.post("/requests", json={**FAMILY, "profile_document_ids": [document_id, document_id]})
    assert created.status_code == 201
    request = created.json()
    assert [d["filename"] for d in request["documents"]] == ["diplôme.pdf"]
    client.delete(f"/profile/documents/{document_id}")
    url = f"/consultant/requests/{request['id']}/documents/{request['documents'][0]['id']}"
    assert client.get(url).status_code == 403
    consultant = TestClient(app)
    assert consultant.get(url).status_code == 401
    register_consultant(consultant)
    login(consultant, "cons@example.com")
    assert consultant.get(url).content == PDF
    other = client.post("/requests", json=FAMILY).json()
    assert other["documents"] == []
    assert consultant.get(f"/consultant/requests/{other['id']}/documents/{request['documents'][0]['id']}").status_code == 404


def test_answers_are_kept_in_profile_only_when_asked(client):
    verified_candidate(client)
    client.put("/profile", json={"values": {"nationality": "Maroc", "residence": "Rabat"}})
    answers = filled("family", nationality="Maroc", residence="Casablanca", languages="Français B2")
    client.post("/requests", json={**FAMILY, "profile": answers})
    assert client.get("/profile").json()["values"]["residence"] == "Rabat"
    client.post("/requests", json={**FAMILY, "profile": answers, "save_to_profile": True})
    assert client.get("/profile").json()["values"] == {
        "nationality": "Maroc", "residence": "Casablanca", "languages": "Français B2",
        "situation": "SPÉCIMEN", "funding": "SPÉCIMEN", "budget": "1000 MAD"}


def test_profile_is_private(client):
    assert client.get("/profile").status_code == 401
    verified_candidate(client)
    client.put("/profile", json={"values": {"nationality": "Maroc"}})
    document_id = upload(client).json()["id"]
    other = TestClient(app)
    verified_candidate(other, "autre@example.com")
    assert other.get("/profile").json()["values"] == {}
    assert other.get(f"/profile/documents/{document_id}").status_code == 404
    assert other.delete(f"/profile/documents/{document_id}").status_code == 404
    assert other.post("/requests", json={**FAMILY, "profile_document_ids": [document_id]}).status_code == 404
    assert other.get("/requests").json() == []
    consultant = TestClient(app)
    register_consultant(consultant)
    login(consultant, "cons@example.com")
    assert consultant.get("/profile").status_code == 403
