"""Chef d'orchestre : enchaine les agents et met en pause pour la validation humaine (LangGraph).

        question ──► Chercheur ──► Controleur ──┐
        dossier  ──► Verificateur de criteres ──┴──► validation humaine ──► rapport brouillon

Regles du projet :
- les etapes sont deterministes (aucun modele de langage ne decide du chemin) ;
- chaque agent rend un `AgentResult` (contrat commun) ; une reponse bloquee par le Controleur n'est jamais montree ;
- tout ce qui est incertain (abstention, doute, verdict a confirmer) OU tout dossier arrete le graphe : un humain valide ;
- le rapport est un BROUILLON : rien n'est soumis, la decision revient toujours a un consultant ;
- les taches sont gardees en base : un redemarrage du serveur pendant la pause ne perd rien ;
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
from .accounts.models import OrchestrationTask, User, now
from .dossier.agents import check_dossier
from .dossier.routes import DossierRequest
from .knowledge.controller import review
from .knowledge.qa import answer
from .knowledge.routes import get_index
from .schemas import AgentResult, AskResponse


class State(TypedDict, total=False):
    task_id: str
    question: str | None
    country: str | None
    pathway: str | None
    dossier: dict | None
    response: dict | None  # reponse du Chercheur (AskResponse en dict)
    results: list[dict]  # AgentResult en dict, dans l'ordre des etapes
    human: dict | None  # decision humaine {approved, note}
    report: dict | None


def _add(state: State, result: AgentResult) -> list[dict]:
    return [*state.get("results", []), result.model_dump(mode="json")]


# ---------------------------------------------------------------- etapes
def research(state: State) -> dict:
    """Agent Chercheur : cherche dans les sources officielles, ou s'abstient."""
    if not state.get("question"):
        return {}
    resp = answer(get_index(), state["question"], 3, state.get("country"), state.get("pathway"))
    result = AgentResult(
        task_id=state["task_id"], agent="knowledge.researcher",
        status="ok" if resp.answered else "abstained",
        data={"answer": resp.answer, "abstention_reason": resp.abstention_reason},
        evidence=resp.evidence,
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
    """Agent Verificateur de criteres (Dossier) : regles en code appliquees au dossier."""
    if not state.get("dossier"):
        return {}
    result = check_dossier(state["task_id"], DossierRequest.model_validate(state["dossier"]))
    return {"results": _add(state, result)}


def human_gate(state: State) -> dict:
    """Pause : le graphe s'arrete ici jusqu'a la decision d'un humain. Un dossier est toujours relu."""
    results = state.get("results", [])
    uncertain = [r for r in results if r["status"] != "ok"]
    if not uncertain and not state.get("dossier"):
        return {"human": None}  # reponse sure, rien de sensible : pas de pause
    decision = interrupt({
        "task_id": state["task_id"],
        "why": [w for r in uncertain for w in r["warnings"]] or ["Un dossier doit toujours etre relu avant d'aller plus loin."],
        "agents": [{"agent": r["agent"], "status": r["status"]} for r in results],
        "expects": {"approved": "bool", "note": "str (facultatif)"},
    })
    return {"human": {"approved": bool(decision.get("approved")), "note": str(decision.get("note", ""))[:500]}}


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
    show_answer = bool(response.get("answered")) and not blocked and status != "rejected_by_human"
    if status == "draft_ready" and not show_answer and not by_agent.get("dossier.checker"):
        status = "completed_without_answer"  # abstention ou reponse bloquee, et rien d'autre a montrer
    report = {
        "task_id": state["task_id"],
        "status": status,
        "answer": response.get("answer") if show_answer else None,
        "sources": [{"title": e["title"], "url": e["url"], "retrieved_at": e["retrieved_at"]} for e in response.get("evidence", [])] if show_answer else [],
        "dossier": by_agent.get("dossier.checker", {}).get("data") or None,
        "human": human,
        "steps": [{"agent": r["agent"], "status": r["status"], "warnings": r["warnings"]} for r in results],
        "notice": "Brouillon : rien n'a ete soumis. La decision revient a un consultant humain.",
    }
    return {"report": report}


def build_graph():
    g = StateGraph(State)
    for name, fn in (("research", research), ("control", control), ("check_criteria", check_criteria),
                     ("human_gate", human_gate), ("finalize", finalize)):
        g.add_node(name, fn)
    g.add_edge(START, "research")
    g.add_edge("research", "control")
    g.add_edge("control", "check_criteria")
    g.add_edge("check_criteria", "human_gate")
    g.add_edge("human_gate", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=InMemorySaver())


# ---------------------------------------------------------------- execution et enregistrement
def _outcome_fields(out: dict) -> dict:
    if out.get("__interrupt__"):
        return {"status": "waiting_for_human", "waiting": out["__interrupt__"][0].value, "report": None}
    return {"status": out["report"]["status"], "waiting": None, "report": out["report"]}


def start(db: Session, user_id: int, question: str | None = None, country: str | None = None,
          pathway: str | None = None, dossier: dict | None = None) -> OrchestrationTask:
    if not question and not dossier:
        raise ValueError("Fournir une question ou un dossier.")
    task_id = uuid.uuid4().hex
    state: State = {"task_id": task_id, "question": question, "country": country, "pathway": pathway,
                    "dossier": dossier, "results": []}
    out = build_graph().invoke(state, {"configurable": {"thread_id": task_id}})
    saved = {key: value for key, value in out.items() if key != "__interrupt__"}
    task = OrchestrationTask(id=task_id, user_id=user_id, state=saved, **_outcome_fields(out))
    db.add(task)
    db.flush()
    return task


def resume(db: Session, task_id: str, consultant_id: int, approved: bool, note: str = "") -> OrchestrationTask:
    """Reprend une tache en pause a partir de ce qui est enregistre en base (sans relancer les agents)."""
    task = db.get(OrchestrationTask, task_id)
    if task is None:
        raise KeyError(task_id)
    graph, config = build_graph(), {"configurable": {"thread_id": task_id}}
    graph.update_state(config, task.state, as_node="check_criteria")  # on se replace juste avant la pause
    graph.invoke(None, config)
    fields = _outcome_fields(graph.invoke(Command(resume={"approved": approved, "note": note}), config))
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
    return {key: draft[key] for key in ("answer", "sources", "dossier")}


def _view(task: OrchestrationTask, viewer: User) -> Outcome:
    to_review = viewer.role == "consultant" and task.status == "waiting_for_human"
    created = task.created_at if task.created_at.tzinfo else task.created_at.replace(tzinfo=timezone.utc)  # SQLite perd le fuseau
    return Outcome(task_id=task.id, status=task.status, created_at=created.isoformat(),
                   **{key: task.state.get(key) for key in ("question", "country", "pathway")},
                   waiting=task.waiting, report=task.report, proposal=_proposal(task.state) if to_review else None)


class StartBody(BaseModel):
    question: str | None = Field(default=None, min_length=3, max_length=1000)
    country: str | None = Field(default=None, max_length=20)
    pathway: str | None = Field(default=None, max_length=40)
    dossier: DossierRequest | None = None


class ResumeBody(BaseModel):
    approved: bool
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
        task = resume(db, task_id, user.id, body.approved, body.note)
    except KeyError as err:
        raise HTTPException(404, "Tâche inconnue.") from err
    except RuntimeError as err:
        raise HTTPException(409, "Cette tâche a déjà été traitée.") from err
    audit(db, user.id, "orchestration_decided", f"{task.id}:{'approved' if body.approved else 'rejected'}")
    return _view(task, user)
