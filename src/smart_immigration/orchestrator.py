"""Chef d'orchestre : enchaine les agents et met en pause pour la validation humaine (LangGraph).

        question ──► Chercheur ──► Controleur ───────────────┐
        piece ──► Lecteur ──► Verificateur de criteres ──────┴──► validation humaine ──► rapport brouillon
                                       ▲                                 │
                                       └── recalcul, champs confirmes ◄──┘

Regles du projet :
- les etapes sont deterministes : un LLM peut traduire et rediger (Chercheur), il ne decide jamais du chemin ;
- chaque agent rend un `AgentResult` (contrat commun) ; une reponse bloquee par le Controleur n'est jamais montree ;
- tout ce qui est incertain (abstention, doute, verdict a confirmer) OU tout dossier arrete le graphe : un humain valide ;
- le rapport est un BROUILLON : rien n'est soumis, la decision revient toujours a un consultant ;
- les taches sont gardees en base : un redemarrage du serveur pendant la pause ne perd rien ;
- une valeur lue dans une piece ne compte dans les criteres qu'apres confirmation par un humain ;
- un candidat connecte lance une tache et ne voit que les siennes ; seul un consultant connecte decide.
"""
from __future__ import annotations

import uuid
from datetime import timezone
from typing import Any, TypedDict

from fastapi import APIRouter, Depends, HTTPException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .accounts.common import audit, current_user, require
from .accounts.db import get_session
from .accounts.models import ImmigrationRequest, OrchestrationTask, RequestPdf, User, now
from .accounts.verifier import application_state, check_application, criteria_form, uncovered_reason, with_criteria
from .dossier.agents import check_dossier, read_document
from .dossier.routes import DossierRequest
from .knowledge.controller import review
from .knowledge.llm import get_llm
from .knowledge.researcher import research_once as run_researcher
from .knowledge.routes import get_index
from .schemas import AgentResult, AskResponse


class State(TypedDict, total=False):
    task_id: str
    question: str | None
    country: str | None
    pathway: str | None
    request_id: int | None  # demande d'immigration relue (tache lancee par un consultant)
    upload: dict | list[dict] | None  # piece a lire {content, kind, media_type} ; retiree de l'etat des qu'elle est lue
    dossier: dict | None  # permis d'etudes canadien
    application: dict | None  # autre parcours : demande a verifier avec data/pathways (voir accounts/verifier.py)
    response: dict | None  # reponse du Chercheur (AskResponse en dict)
    results: list[dict]  # AgentResult en dict, dans l'ordre des etapes
    human: dict | None  # decision humaine {approved, note}
    confirmed_fields: list[dict]  # champs confirmes ou corriges par l'humain {document_id, field_name, value}
    confirmed_criteria: dict | None  # reponses confirmees ou corrigees par l'humain {question: valeur}
    report: dict | None


def _add(state: State, result: AgentResult) -> list[dict]:
    return [*state.get("results", []), result.model_dump(mode="json")]


# ---------------------------------------------------------------- etapes
def read_upload(state: State) -> dict:
    """Agent Lecteur (Dossier) : releve les champs de la piece. Le contenu est une donnee, jamais une instruction."""
    upload = state.get("upload")
    if not upload:
        return {}
    results = list(state.get("results", []))
    documents = []
    for item in upload if isinstance(upload, list) else [upload]:
        result = read_document(state["task_id"], item["content"], item["kind"], item["media_type"])
        results.append(result.model_dump(mode="json"))
        if document := result.data.get("document"):
            documents.append(document)
    update: dict[str, Any] = {"upload": None, "results": results}
    if documents:
        update["dossier"] = {**(state.get("dossier") or {"profile": {}}), "documents": documents}
    return update


def research(state: State) -> dict:
    """Agent Chercheur : cherche dans les sources officielles, ou s'abstient."""
    if not state.get("question"):
        return {}
    resp = run_researcher(get_index(), state["question"], 3, state.get("country"), state.get("pathway"), llm=get_llm())
    result = AgentResult(
        task_id=state["task_id"], agent="knowledge.researcher",
        status="ok" if resp.answered else "abstained",
        data={"answer": resp.answer, "abstention_reason": resp.abstention_reason},
        evidence=resp.evidence,
        model_version=(resp.retrieval.get("llm") or {}).get("model"),
        warnings=[] if resp.answered else [resp.abstention_reason or "Aucun passage fiable."],
    )
    return {"response": resp.model_dump(mode="json"), "results": _add(state, result)}


def control(state: State) -> dict:
    """Agent Controleur : relit la reponse du Chercheur avant qu'elle soit montree."""
    if not state.get("response") or not state["response"]["answered"]:
        return {}
    verdict = review(AskResponse.model_validate(state["response"]), state.get("country"))
    status = {"ok": "ok", "review": "needs_human", "blocked": "error"}[verdict.status]
    result = AgentResult(task_id=state["task_id"], agent="knowledge.controller", status=status,
                         data={"verdict": verdict.model_dump(mode="json")}, warnings=verdict.reasons)
    return {"results": _add(state, result)}


def check_criteria(state: State) -> dict:
    """Agent Verificateur de criteres : regles en code appliquees au dossier ou a la demande."""
    if state.get("application"):
        return {"results": _add(state, check_application(state["task_id"], state["application"]))}
    if not state.get("dossier"):
        return {}
    result = check_dossier(state["task_id"], DossierRequest.model_validate(state["dossier"]))
    return {"results": _add(state, result)}


def human_gate(state: State) -> dict:
    """Pause : le graphe s'arrete ici jusqu'a la decision d'un humain. Un dossier est toujours relu."""
    results = state.get("results", [])
    uncertain = [r for r in results if r["status"] != "ok"]
    if not uncertain and not state.get("dossier") and not state.get("application"):
        return {"human": None}  # reponse sure, rien de sensible : pas de pause
    decision = interrupt({
        "task_id": state["task_id"],
        "why": [w for r in uncertain for w in r["warnings"]] or ["Un dossier doit toujours etre relu avant d'aller plus loin."],
        "agents": [{"agent": r["agent"], "status": r["status"]} for r in results],
        "expects": {"approved": "bool", "note": "str (facultatif)"},
    })
    return {"human": {"approved": bool(decision.get("approved")), "note": str(decision.get("note", ""))[:500]},
            "confirmed_fields": decision.get("fields") or [], "confirmed_criteria": decision.get("criteria")}


def apply_confirmation(dossier: dict, fields: list[dict]) -> dict:
    """Marque comme relus les seuls champs confirmes par l'humain. Un champ laisse vide reste a confirmer."""
    values = {(f["document_id"], f["field_name"]): (f["value"] or "").strip() for f in fields}
    known = {(f["document_id"], f["field_name"]) for d in dossier.get("documents", []) for f in d["fields"]}
    if not values.keys() <= known:
        raise ValueError("Un champ confirmé ne correspond à aucune pièce lue.")
    documents = [{**d, "fields": [
        {**f, "value": value, "reviewed_by_human": True} if (value := values.get((f["document_id"], f["field_name"]))) else f
        for f in d["fields"]]} for d in dossier.get("documents", [])]
    return DossierRequest.model_validate({**dossier, "documents": documents}).model_dump(mode="json")


def recheck(state: State) -> dict:
    """Verificateur, second passage : refait les calculs avec les champs confirmes par l'humain."""
    human = state.get("human")
    if not human or not human["approved"]:
        return {}
    if state.get("application") and state.get("confirmed_criteria") is not None:
        application = with_criteria(state["application"], state["confirmed_criteria"])
        return {"application": application, **check_criteria({**state, "application": application})}
    if not state.get("confirmed_fields"):
        return {}
    dossier = apply_confirmation(state["dossier"], state["confirmed_fields"])
    return {"dossier": dossier, **check_criteria({**state, "dossier": dossier})}


def finalize(state: State) -> dict:
    """Rapport BROUILLON. Ne soumet rien. La reponse bloquee par le Controleur n'y figure jamais."""
    results = state.get("results", [])
    by_agent = {r["agent"]: r for r in results}
    blocked = by_agent.get("knowledge.controller", {}).get("status") == "error"
    human = state.get("human")
    if human and not human["approved"]:
        status = "rejected_by_human"
    else:
        status = "draft_ready"
    response = state.get("response") or {}
    llm = response.get("retrieval", {}).get("llm") or {}
    show_answer = bool(response.get("answered")) and not blocked and status != "rejected_by_human"
    if status == "draft_ready" and not show_answer and not by_agent.get("dossier.checker"):
        status = "completed_without_answer"  # abstention ou reponse bloquee, et rien d'autre a montrer
    report = {
        "task_id": state["task_id"],
        "status": status,
        "answer": response.get("answer") if show_answer else None,
        "written_by": llm["model"] if show_answer and llm.get("status") == "written" else None,
        "sources": [{"title": e["title"], "url": e["url"], "retrieved_at": e["retrieved_at"]} for e in response.get("evidence", [])] if show_answer else [],
        "dossier": by_agent.get("dossier.checker", {}).get("data") or None,
        "human": human,
        "steps": [{"agent": r["agent"], "status": r["status"], "warnings": r["warnings"]} for r in results],
        "notice": "Brouillon : rien n'a ete soumis. La decision revient a un consultant humain.",
    }
    return {"report": report}


def build_graph():
    g = StateGraph(State)
    for name, fn in (("read_upload", read_upload), ("research", research), ("control", control), ("check_criteria", check_criteria),
                     ("human_gate", human_gate), ("recheck", recheck), ("finalize", finalize)):
        g.add_node(name, fn)
    g.add_edge(START, "read_upload")
    g.add_edge("read_upload", "research")
    g.add_edge("research", "control")
    g.add_edge("control", "check_criteria")
    g.add_edge("check_criteria", "human_gate")
    g.add_edge("human_gate", "recheck")
    g.add_edge("recheck", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=InMemorySaver())


# ---------------------------------------------------------------- execution et enregistrement
def _outcome_fields(out: dict) -> dict:
    if out.get("__interrupt__"):
        return {"status": "waiting_for_human", "waiting": out["__interrupt__"][0].value, "report": None}
    return {"status": out["report"]["status"], "waiting": None, "report": out["report"]}


def start(db: Session, user_id: int, question: str | None = None, country: str | None = None,
          pathway: str | None = None, dossier: dict | None = None, upload: dict | list[dict] | None = None,
          request_id: int | None = None, application: dict | None = None) -> OrchestrationTask:
    if not question and not dossier and not application:
        raise ValueError("Fournir une question ou un dossier.")
    task_id = uuid.uuid4().hex
    state: State = {"task_id": task_id, "question": question, "country": country, "pathway": pathway,
                    "dossier": dossier, "upload": upload, "request_id": request_id, "application": application, "results": []}
    out = build_graph().invoke(state, {"configurable": {"thread_id": task_id}})
    saved = {key: value for key, value in out.items() if key != "__interrupt__"}
    task = OrchestrationTask(id=task_id, user_id=user_id, state=saved, **_outcome_fields(out))
    db.add(task)
    db.flush()
    return task


def resume(db: Session, task_id: str, consultant_id: int, approved: bool, note: str = "",
           fields: list[dict] | None = None, criteria: dict | None = None) -> OrchestrationTask:
    """Reprend une tache en pause a partir de ce qui est enregistre en base (sans relancer les agents)."""
    task = db.get(OrchestrationTask, task_id)
    if task is None:
        raise KeyError(task_id)
    if approved and fields:
        apply_confirmation(task.state.get("dossier") or {}, fields)  # refuse avant de reprendre le graphe
    if approved and criteria is not None:
        if not task.state.get("application"):
            raise ValueError("Cette tâche n'a pas de critères à confirmer.")
        with_criteria(task.state["application"], criteria)
    graph, config = build_graph(), {"configurable": {"thread_id": task_id}}
    graph.update_state(config, task.state, as_node="check_criteria")  # on se replace juste avant la pause
    graph.invoke(None, config)
    fields = _outcome_fields(graph.invoke(Command(resume={"approved": approved, "note": note, "fields": fields or [], "criteria": criteria}), config))
    # Mise a jour conditionnelle : si deux consultants repondent en meme temps, un seul est pris en compte.
    changed = db.execute(update(OrchestrationTask).where(
        OrchestrationTask.id == task_id, OrchestrationTask.status == "waiting_for_human"
    ).values(decided_by=consultant_id, decided_at=now(), **fields)).rowcount
    if not changed:
        raise RuntimeError("deja traitee")
    db.refresh(task)
    return task


# ---------------------------------------------------------------- API
class Outcome(BaseModel):
    task_id: str
    status: str  # waiting_for_human | draft_ready | completed_without_answer | rejected_by_human
    request_id: int | None = None
    question: str | None = None
    country: str | None = None
    pathway: str | None = None
    created_at: str
    waiting: dict | None = Field(default=None, description="Ce que l'humain doit valider (si en pause)")
    proposal: dict | None = Field(default=None, description="Consultant seulement : ce que les agents proposent")
    report: dict | None = None


def _proposal(state: dict) -> dict:
    """Ce que le consultant relit avant de decider. Une reponse bloquee reste masquee, meme pour lui."""
    draft = finalize({**state, "human": None})["report"]
    return {**{key: draft[key] for key in ("answer", "written_by", "sources", "dossier")},
            "documents": (state.get("dossier") or {}).get("documents", []),
            "criteria": criteria_form(state["application"]) if state.get("application") else []}


def _view(task: OrchestrationTask, viewer: User) -> Outcome:
    to_review = viewer.role == "consultant" and task.status == "waiting_for_human"
    created = task.created_at if task.created_at.tzinfo else task.created_at.replace(tzinfo=timezone.utc)  # SQLite perd le fuseau
    return Outcome(task_id=task.id, status=task.status, created_at=created.isoformat(),
                   **{key: task.state.get(key) for key in ("request_id", "question", "country", "pathway")},
                   waiting=task.waiting, report=task.report, proposal=_proposal(task.state) if to_review else None)


class StartBody(BaseModel):
    question: str | None = Field(default=None, min_length=3, max_length=1000)
    country: str | None = Field(default=None, max_length=20)
    pathway: str | None = Field(default=None, max_length=40)
    dossier: DossierRequest | None = None


class ConfirmedField(BaseModel):
    document_id: str = Field(max_length=64)
    field_name: str = Field(max_length=40)
    value: str | None = Field(default=None, max_length=160)


class ResumeBody(BaseModel):
    approved: bool
    fields: list[ConfirmedField] = Field(default_factory=list, max_length=30, description="Champs lus, confirmés ou corrigés")
    criteria: dict[str, Any] | None = Field(default=None, description="Réponses confirmées ou corrigées (parcours hors Canada–Études)")
    note: str = Field(max_length=500, description="Message du consultant, lu par le candidat")

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("Écrivez un message pour le candidat (3 caractères minimum).")
        return value.strip()


router = APIRouter(tags=["orchestrateur"])


@router.post("/orchestrate", response_model=Outcome)
def orchestrate(body: StartBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)) -> Outcome:
    dossier = body.dossier.model_dump(mode="json") if body.dossier else None
    try:
        task = start(db, user.id, body.question, body.country, body.pathway, dossier)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    audit(db, user.id, "orchestration_started", task.id)
    return _view(task, user)


@router.post("/orchestrate/requests/{request_id}", response_model=Outcome)
def orchestrate_request(request_id: int, user: User = Depends(require("consultant")), db: Session = Depends(get_session)) -> Outcome:
    """Le consultant lance les agents sur une demande : lecture du PDF original, puis verification des criteres."""
    req = db.get(ImmigrationRequest, request_id)
    if req is None:
        raise HTTPException(404, "Demande introuvable.")
    if (req.destination, req.motive) != ("CA", "study"):
        return _orchestrate_application(req, user, db)
    pdf, extracted = db.get(RequestPdf, request_id), req.profile.get("extracted_document")
    upload = {"content": pdf.content, "kind": extracted["document_type"], "media_type": "application/pdf"} if pdf and extracted else None
    if readings := req.profile.get("extracted_documents"):
        upload = [{"content": doc.content, "kind": doc.kind, "media_type": doc.media_type}
                  for doc in req.documents[:len(readings)]]
    try:
        dossier = DossierRequest.model_validate({"profile": req.profile}).model_dump(mode="json")
    except ValueError as err:
        raise HTTPException(422, "Le profil de cette demande est invalide.") from err
    task = start(db, user.id, dossier=dossier, upload=upload, request_id=req.id)
    audit(db, user.id, "orchestration_started", f"{task.id}:request:{req.id}")
    return _view(task, user)


def _orchestrate_application(req: ImmigrationRequest, user: User, db: Session) -> Outcome:
    try:
        application = application_state(req)
    except ValueError as err:
        raise HTTPException(422, "Les réponses de cette demande sont invalides.") from err
    if reason := uncovered_reason(application):
        raise HTTPException(422, reason)
    task = start(db, user.id, application=application, request_id=req.id)
    audit(db, user.id, "orchestration_started", f"{task.id}:request:{req.id}")
    return _view(task, user)


@router.get("/orchestrate", response_model=list[Outcome])
def orchestrate_list(status: str | None = None, user: User = Depends(current_user),
                     db: Session = Depends(get_session)) -> list[Outcome]:
    """Le candidat voit ses taches ; le consultant voit celles de tous les candidats."""
    query = select(OrchestrationTask).order_by(OrchestrationTask.created_at.desc())
    if user.role != "consultant":
        query = query.where(OrchestrationTask.user_id == user.id)
    if status:
        query = query.where(OrchestrationTask.status == status)
    return [_view(task, user) for task in db.scalars(query)]


@router.post("/orchestrate/{task_id}/resume", response_model=Outcome)
def orchestrate_resume(task_id: str, body: ResumeBody, user: User = Depends(require("consultant")),
                       db: Session = Depends(get_session)) -> Outcome:
    try:
        task = resume(db, task_id, user.id, body.approved, body.note, [f.model_dump() for f in body.fields], body.criteria)
    except KeyError as err:
        raise HTTPException(404, "Tâche inconnue.") from err
    except ValueError as err:
        raise HTTPException(422, "Champs confirmés invalides : vérifiez les valeurs saisies.") from err
    except RuntimeError as err:
        raise HTTPException(409, "Cette tâche a déjà été traitée.") from err
    audit(db, user.id, "orchestration_decided", f"{task.id}:{'approved' if body.approved else 'rejected'}")
    return _view(task, user)
