from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from smart_immigration import orchestrator
from smart_immigration.accounts import db as dbm
from smart_immigration.accounts import security
from smart_immigration.accounts.models import AuditLog, ImmigrationRequest, OrchestrationTask, RequestDocument, RequestPdf, User
from smart_immigration.api import app
from smart_immigration.knowledge.controller import Verdict
from smart_immigration.orchestrator import resume, start

BLUE = "What is the Blue Card salary threshold in Germany?"
JAPAN = {"question": "Japan highly skilled professional points system", "country": "DE"}


def add_user(db, email, role):
    user = User(email=email, full_name="SPÉCIMEN", role=role, password_hash="x", identity_status="verified", email_verified=True)
    db.add(user)
    db.commit()
    return user.id


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)


@pytest.fixture()
def engine(tmp_path):
    engine = dbm.configure(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    yield engine
    engine.dispose()


@pytest.fixture()
def db(engine):
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture()
def people(db):
    return {"cand": add_user(db, "cand@example.com", "candidate"), "other": add_user(db, "other@example.com", "candidate"),
            "cons": add_user(db, "cons@example.com", "consultant")}


def as_user(user_id, role):
    return TestClient(app, cookies={security.COOKIE: security.make_token(user_id, role)})


@pytest.fixture()
def clients(people):
    return {name: as_user(uid, "consultant" if name == "cons" else "candidate") for name, uid in people.items()}


# ---------- Le graphe ----------
def test_sure_answer_needs_no_pause(db, people):
    out = start(db, people["cand"], BLUE, "DE")
    assert out.status == "draft_ready" and out.waiting is None
    assert "50,700" in out.report["answer"] and out.report["sources"]
    assert [s["agent"] for s in out.report["steps"]] == ["knowledge.researcher", "knowledge.controller"]
    assert "rien n'a ete soumis" in out.report["notice"].lower()


def test_answer_written_by_the_llm_is_labelled(db, people, monkeypatch):
    class FakeLLM:
        model = "faux-llm"

        def chat_json(self, system, user, schema):
            if "question_en" in schema["properties"]:
                return {"question_en": BLUE}
            if "supported" in schema["properties"]:
                return {"supported": True}
            before, _, quote = user.partition("For the EU Blue Card in Germany, the standard")
            quote = "For the EU Blue Card in Germany, the standard" + quote.split(" euros")[0] + " euros"
            source = before.count("\n[")
            return {"answered": True, "statements": [{"text": "Le seuil de salaire est de 50 700 euros.", "source": source, "quote": quote}]}

    monkeypatch.setattr(orchestrator, "get_llm", FakeLLM)
    out = start(db, people["cand"], "Quel salaire pour la Carte bleue ?", "DE")
    assert out.status == "draft_ready" and out.report["written_by"] == "faux-llm"
    assert out.report["answer"].startswith("Le seuil de salaire est de 50 700 euros. [")
    assert out.state["results"][0]["model_version"] == "faux-llm"


def test_abstention_pauses_then_human_closes_without_answer(db, people):
    out = start(db, people["cand"], JAPAN["question"], "DE")
    assert out.status == "waiting_for_human" and out.waiting["why"]
    done = resume(db, out.id, people["cons"], True, "vu")
    assert done.status == "completed_without_answer" and done.report["answer"] is None
    assert done.decided_by == people["cons"] and done.decided_at and done.waiting is None
    with pytest.raises(RuntimeError):  # une tache terminee ne se reprend pas
        resume(db, out.id, people["cons"], False)
    db.refresh(done)
    assert done.status == "completed_without_answer"
    with pytest.raises(KeyError):
        resume(db, "inconnue", people["cons"], True)


def test_blocked_answer_is_never_shown_even_if_human_approves(monkeypatch, clients):
    monkeypatch.setattr(orchestrator, "review", lambda resp, country=None: Verdict(status="blocked", reasons=["test"]))
    started = clients["cand"].post("/orchestrate", json={"question": BLUE, "country": "DE"})
    [pending] = clients["cons"].get("/orchestrate").json()
    assert pending["status"] == "waiting_for_human"
    assert pending["proposal"]["answer"] is None and pending["proposal"]["sources"] == []
    done = clients["cons"].post(f"/orchestrate/{pending['task_id']}/resume", json={"approved": True, "note": "vu avec soin"})
    assert done.json()["status"] == "completed_without_answer"
    assert done.json()["report"]["answer"] is None and done.json()["report"]["sources"] == []
    assert not any("50,700" in r.text for r in (started, done, clients["cand"].get("/orchestrate")))


def test_dossier_always_pauses_and_human_can_reject(db, people):
    out = start(db, people["cand"], BLUE, "DE", dossier={"profile": {}})
    assert out.status == "waiting_for_human"
    assert {a["agent"] for a in out.waiting["agents"]} >= {"knowledge.researcher", "dossier.checker"}
    done = resume(db, out.id, people["cons"], False, "dossier incomplet")
    assert done.status == "rejected_by_human" and done.report["answer"] is None
    assert done.report["human"] == {"approved": False, "note": "dossier incomplet"}


def test_dossier_unknowns_are_reported_not_guessed(db, people):
    out = start(db, people["cand"], dossier={"profile": {}})
    done = resume(db, out.id, people["cons"], True)
    assert done.status == "draft_ready"
    verdicts = {r["verdict"] for r in done.report["dossier"]["assessment"]["results"]}
    assert verdicts == {"UNKNOWN"}


def test_needs_a_question_or_a_dossier(db, people):
    with pytest.raises(ValueError):
        start(db, people["cand"])


def test_paused_task_survives_a_restart_without_rerunning_agents(engine, people, monkeypatch):
    with Session(engine) as before, before.begin():
        task_id = start(before, people["cand"], BLUE, "DE", dossier={"profile": {}}).id
    url = engine.url
    engine.dispose()

    def must_not_run(*args, **kwargs):
        raise AssertionError("les agents ne doivent pas etre relances")

    for name in ("run_researcher", "review", "check_dossier"):
        monkeypatch.setattr(orchestrator, name, must_not_run)
    with Session(dbm.configure(url.render_as_string())) as after, after.begin():
        done = resume(after, task_id, people["cons"], True, "relu")
        assert done.status == "draft_ready" and "50,700" in done.report["answer"]
        assert [s["agent"] for s in done.report["steps"]] == ["knowledge.researcher", "knowledge.controller", "dossier.checker"]


# ---------- Les droits ----------
def test_routes_require_login(engine):
    anonymous = TestClient(app)
    assert anonymous.post("/orchestrate", json=JAPAN).status_code == 401
    assert anonymous.get("/orchestrate").status_code == 401
    assert anonymous.post("/orchestrate/x/resume", json={"approved": True, "note": "vu avec soin"}).status_code == 401


def test_candidate_cannot_decide_nor_see_others(clients):
    task = clients["cand"].post("/orchestrate", json=JAPAN).json()["task_id"]
    decision = {"approved": True, "note": "je me valide"}
    assert clients["cand"].post(f"/orchestrate/{task}/resume", json=decision).status_code == 403
    assert clients["other"].get("/orchestrate").json() == []
    assert clients["cons"].post("/orchestrate", json=JAPAN).status_code == 403


def test_uncertain_answer_is_shown_to_consultant_only_until_decision(monkeypatch, clients):
    monkeypatch.setattr(orchestrator, "review", lambda resp, country=None: Verdict(status="review", reasons=["a relire"]))
    started = clients["cand"].post("/orchestrate", json={"question": BLUE, "country": "DE"})
    assert started.json()["waiting"]["why"] == ["a relire"]
    assert "50,700" not in started.text and "50,700" not in clients["cand"].get("/orchestrate").text
    [pending] = clients["cons"].get("/orchestrate?status=waiting_for_human").json()
    assert "50,700" in pending["proposal"]["answer"] and pending["proposal"]["sources"]
    clients["cons"].post(f"/orchestrate/{pending['task_id']}/resume", json={"approved": True, "note": "Réponse vérifiée."})
    [mine] = clients["cand"].get("/orchestrate").json()
    assert mine["status"] == "draft_ready" and "50,700" in mine["report"]["answer"]


def test_api_flow(clients, db):
    r = clients["cand"].post("/orchestrate", json=JAPAN)
    assert r.status_code == 200 and r.json()["status"] == "waiting_for_human"
    path = f"/orchestrate/{r.json()['task_id']}/resume"
    assert clients["cons"].post(path, json={"approved": True, "note": "  "}).status_code == 422
    r = clients["cons"].post(path, json={"approved": True, "note": "Consultez l'ambassade du Japon."})
    assert r.json()["status"] == "completed_without_answer"
    assert clients["cons"].post(path, json={"approved": False, "note": "trop tard"}).status_code == 409
    assert clients["cons"].post("/orchestrate/inconnue/resume", json={"approved": True, "note": "vu avec soin"}).status_code == 404
    assert clients["cand"].post("/orchestrate", json={}).status_code == 422
    [mine] = clients["cand"].get("/orchestrate").json()
    assert mine["created_at"].endswith("+00:00")  # sinon le navigateur affiche une heure fausse
    assert mine["report"]["human"]["note"] == "Consultez l'ambassade du Japon."
    assert len(db.scalars(select(OrchestrationTask)).all()) == 1
    actions = db.scalars(select(AuditLog.action)).all()
    assert actions == ["orchestration_started", "orchestration_decided"]


# ---------- Le Lecteur de documents ----------
SPECIMENS = Path(__file__).resolve().parents[1] / "data" / "synthetic"


def add_request(db, user_id, profile, kind="financial", content=None, destination="CA"):
    extracted = {"extracted_document": {"document_type": kind}} if kind else {}
    req = ImmigrationRequest(user_id=user_id, motive="study", destination=destination, profile={**profile, **extracted})
    if kind:
        req.original_pdf = RequestPdf(filename="specimen.pdf", content=content or (SPECIMENS / f"{kind}.pdf").read_bytes())
    db.add(req)
    db.commit()
    return req.id


def confirmed(task, **corrections):
    return [{"document_id": f["document_id"], "field_name": f["field_name"], "value": corrections.get(f["field_name"], f["value"])}
            for d in task["proposal"]["documents"] for f in d["fields"]]


def test_reader_fields_count_only_after_human_confirmation(clients, db, people):
    request_id = add_request(db, people["cand"], {"family_size": 1})
    r = clients["cons"].post(f"/orchestrate/requests/{request_id}")
    assert r.status_code == 200, r.text
    task = r.json()
    assert task["status"] == "waiting_for_human" and task["request_id"] == request_id
    assert [a["agent"] for a in task["waiting"]["agents"]] == ["dossier.reader", "dossier.checker"]
    assert {f["field_name"]: f["value"] for f in confirmed(task)}["amount"] == "45000.00"
    assert task["proposal"]["dossier"]["funds_from_documents_cad"] is None  # lu mais pas encore confirme
    db.expire_all()
    assert db.get(OrchestrationTask, task["task_id"]).state["upload"] is None  # le PDF n'est pas recopie dans la tache
    done = clients["cons"].post(f"/orchestrate/{task['task_id']}/resume",
                                json={"approved": True, "note": "Champs relus.", "fields": confirmed(task)}).json()
    report = done["report"]["dossier"]
    assert report["funds_from_documents_cad"] == 45000 and report["pending_fields"] == 0 and report["can_validate"]
    assert [s["agent"] for s in done["report"]["steps"]] == ["dossier.reader", "dossier.checker", "dossier.checker"]


def test_correction_reveals_a_contradiction_with_the_profile(clients, db, people):
    request_id = add_request(db, people["cand"], {"funds_available_cad": 45000})
    task = clients["cons"].post(f"/orchestrate/requests/{request_id}").json()
    done = clients["cons"].post(f"/orchestrate/{task['task_id']}/resume", json={
        "approved": True, "note": "Montant corrigé.", "fields": confirmed(task, amount="12000")}).json()
    report = done["report"]["dossier"]
    assert [c["field_name"] for c in report["contradictions"]] == ["funds_available_cad"] and not report["can_validate"]


def test_empty_or_rejected_fields_are_not_confirmed(clients, db, people):
    request_id = add_request(db, people["cand"], {})
    first, second = (clients["cons"].post(f"/orchestrate/requests/{request_id}").json() for _ in range(2))
    partial = clients["cons"].post(f"/orchestrate/{first['task_id']}/resume", json={
        "approved": True, "note": "Montant illisible.", "fields": confirmed(first, amount=" ")}).json()
    assert partial["report"]["dossier"]["pending_fields"] == 1
    assert partial["report"]["dossier"]["funds_from_documents_cad"] is None
    refused = clients["cons"].post(f"/orchestrate/{second['task_id']}/resume", json={
        "approved": False, "note": "Mauvaise pièce.", "fields": confirmed(second)}).json()
    assert refused["status"] == "rejected_by_human"
    assert refused["report"]["dossier"]["funds_from_documents_cad"] is None


def test_unknown_field_is_refused_and_task_stays_open(clients, db, people):
    request_id = add_request(db, people["cand"], {})
    task = clients["cons"].post(f"/orchestrate/requests/{request_id}").json()
    path, forged = f"/orchestrate/{task['task_id']}/resume", [{"document_id": "autre", "field_name": "amount", "value": "1"}]
    assert clients["cons"].post(path, json={"approved": True, "note": "essai", "fields": forged}).status_code == 422
    assert clients["cons"].post(path, json={"approved": True, "note": "essai", "fields": []}).status_code == 200


def test_unreadable_or_missing_pdf_still_checks_the_profile(clients, db, people):
    broken = add_request(db, people["cand"], {}, content=b"pas un pdf")
    without = add_request(db, people["cand"], {}, kind=None)
    task = clients["cons"].post(f"/orchestrate/requests/{broken}").json()
    assert {a["agent"]: a["status"] for a in task["waiting"]["agents"]}["dossier.reader"] == "error"
    assert task["proposal"]["documents"] == [] and task["proposal"]["dossier"]["assessment"]["results"]
    task = clients["cons"].post(f"/orchestrate/requests/{without}").json()
    assert [a["agent"] for a in task["waiting"]["agents"]] == ["dossier.checker"]


def test_only_a_consultant_can_run_agents_on_a_covered_request(clients, db, people):
    request_id = add_request(db, people["cand"], {})
    assert clients["cand"].post(f"/orchestrate/requests/{request_id}").status_code == 403
    assert clients["cons"].post("/orchestrate/requests/9999").status_code == 404
    other = add_request(db, people["cand"], {"nationality": "Maroc"}, kind=None, destination="BE")
    refused = clients["cons"].post(f"/orchestrate/requests/{other}")  # aucun parcours code : pas de verdict invente
    assert refused.status_code == 422 and "indéterminée" in refused.json()["detail"]
    foreign = add_request(db, people["cand"], {"nationality": "Algérie"}, kind=None, destination="FR")
    assert "marocains" in clients["cons"].post(f"/orchestrate/requests/{foreign}").json()["detail"]
    clients["cons"].post(f"/orchestrate/requests/{request_id}")
    assert clients["cand"].get("/orchestrate").json() == []  # la relecture reste chez le consultant


# ---------- Les autres parcours (data/pathways) ----------
FRANCE = {"nationality": "Maroc", "departure": "2027-09-01", "project_description": "texte personnel",
          "criteria": {"is_adult": True, "fr_funds_monthly": 900, "fr_passport_conditions": True}}


def verdicts(dossier):
    return {r["rule_id"]: r["verdict"] for r in dossier["assessment"]["results"]}


def run_on(clients, request_id):
    r = clients["cons"].post(f"/orchestrate/requests/{request_id}")
    assert r.status_code == 200, r.text
    return r.json()


def test_agents_review_a_request_for_france(clients, db, people):
    request_id = add_request(db, people["cand"], FRANCE, kind=None, destination="FR")
    request = db.get(ImmigrationRequest, request_id)
    request.documents.append(RequestDocument(kind="passport", filename="specimen.pdf", media_type="application/pdf", content=b"%PDF-"))
    db.commit()
    task = run_on(clients, request_id)
    assert task["status"] == "waiting_for_human" and [a["agent"] for a in task["waiting"]["agents"]] == ["dossier.checker"]
    assert verdicts(task["proposal"]["dossier"])["FR-ST-06"] == "MEETS"
    [missing] = task["proposal"]["dossier"]["unproven"]  # le passeport est joint, pas la preuve des ressources
    assert missing.startswith("Ressources mensuelles") and missing in task["waiting"]["why"]
    form = {q["key"]: q["value"] for q in task["proposal"]["criteria"]}
    assert form["fr_funds_monthly"] == 900 and form["accommodation_proof"] is None and "departure" not in form
    db.expire_all()
    assert "texte personnel" not in str(db.get(OrchestrationTask, task["task_id"]).state)


def test_consultant_correction_recomputes_the_criteria(clients, db, people):
    task = run_on(clients, add_request(db, people["cand"], FRANCE, kind=None, destination="FR"))
    path = f"/orchestrate/{task['task_id']}/resume"
    invalid = {"approved": True, "note": "essai", "criteria": {"fr_funds_monthly": "beaucoup"}}
    assert clients["cons"].post(path, json=invalid).status_code == 422  # la tache reste ouverte
    done = clients["cons"].post(path, json={"approved": True, "note": "Relevé bancaire lu.",
                                            "criteria": {"fr_funds_monthly": 400, "accommodation_proof": True}}).json()
    found = verdicts(done["report"]["dossier"])
    assert (found["FR-ST-06"], found["FR-ST-07"], found["FR-ST-01"]) == ("DOES_NOT_MEET", "MEETS", "UNKNOWN")
    assert done["status"] == "draft_ready"
    assert db.scalars(select(ImmigrationRequest)).one().status == "awaiting_review"  # la decision reste une action a part


def test_rejected_review_keeps_the_first_calculation(clients, db, people):
    task = run_on(clients, add_request(db, people["cand"], FRANCE, kind=None, destination="FR"))
    done = clients["cons"].post(f"/orchestrate/{task['task_id']}/resume", json={
        "approved": False, "note": "À refaire.", "criteria": {"fr_funds_monthly": 1}}).json()
    assert done["status"] == "rejected_by_human" and verdicts(done["report"]["dossier"])["FR-ST-06"] == "MEETS"


def test_criteria_are_refused_on_a_question(clients):
    task = clients["cand"].post("/orchestrate", json=JAPAN).json()["task_id"]
    r = clients["cons"].post(f"/orchestrate/{task}/resume", json={"approved": True, "note": "essai", "criteria": {}})
    assert r.status_code == 422


def test_every_coded_pathway_can_be_reviewed(clients, db, people):
    from smart_immigration.knowledge.pathways import load_pathways, questions
    from smart_immigration.accounts.verifier import PROOF

    assert PROOF.keys() <= questions().keys()
    for pathway in load_pathways():
        request_id = add_request(db, people["cand"], {"nationality": "Maroc"}, kind=None, destination=pathway["destinations"][0])
        db.get(ImmigrationRequest, request_id).motive = pathway["motive"]
        db.commit()
        dossier = run_on(clients, request_id)["proposal"]["dossier"]
        assert dossier["assessment"]["pathway"] == pathway["id"] and set(verdicts(dossier).values()) == {"UNKNOWN"}
