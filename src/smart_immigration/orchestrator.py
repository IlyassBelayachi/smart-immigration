"""Chef d'orchestre : enchaine les agents et met en pause pour la validation humaine (LangGraph).

        question ──► Chercheur ──► Controleur ──┐
        dossier  ──► Verificateur de criteres ──┴──► validation humaine ──► rapport brouillon

Regles du projet :
- les etapes sont deterministes (aucun modele de langage ne decide du chemin) ;
- chaque agent rend un `AgentResult` (contrat commun) ; une reponse bloquee par le Controleur n'est jamais montree ;
- tout ce qui est incertain (abstention, doute, verdict a confirmer) OU tout dossier arrete le graphe : un humain valide ;
- le rapport est un BROUILLON : rien n'est soumis, la decision revient toujours a un consultant ;
- les taches sont gardees en memoire (perdues au redemarrage du serveur) : acceptable pour la demo.
"""
from __future__ import annotations

import uuid
from typing import Any, TypedDict

from fastapi import APIRouter, HTTPException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from .dossier.agents import check_dossier
from .dossier.routes import DossierRequest
from .knowledge.controller import review
from .knowledge.qa import answer
from .knowledge.routes import get_index
from .schemas import AgentResult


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
    from .schemas import AskResponse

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


_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


# ---------------------------------------------------------------- API
class Outcome(BaseModel):
    task_id: str
    status: str  # waiting_for_human | draft_ready | completed_without_answer | rejected_by_human
    waiting: dict | None = Field(default=None, description="Ce que l'humain doit valider (si en pause)")
    report: dict | None = None


def _outcome(task_id: str, out: dict) -> Outcome:
    if out.get("__interrupt__"):
        return Outcome(task_id=task_id, status="waiting_for_human", waiting=out["__interrupt__"][0].value)
    return Outcome(task_id=task_id, status=out["report"]["status"], report=out["report"])


def start(question: str | None = None, country: str | None = None, pathway: str | None = None,
          dossier: dict | None = None) -> Outcome:
    if not question and not dossier:
        raise ValueError("Fournir une question ou un dossier.")
    task_id = uuid.uuid4().hex
    out = get_graph().invoke({"task_id": task_id, "question": question, "country": country, "pathway": pathway,
                              "dossier": dossier, "results": []}, {"configurable": {"thread_id": task_id}})
    return _outcome(task_id, out)


def resume(task_id: str, approved: bool, note: str = "") -> Outcome:
    config = {"configurable": {"thread_id": task_id}}
    snapshot = get_graph().get_state(config)
    if not snapshot.values or "human_gate" not in snapshot.next:
        raise KeyError(task_id)
    return _outcome(task_id, get_graph().invoke(Command(resume={"approved": approved, "note": note}), config))


class StartBody(BaseModel):
    question: str | None = Field(default=None, min_length=3, max_length=1000)
    country: str | None = Field(default=None, max_length=20)
    pathway: str | None = Field(default=None, max_length=40)
    dossier: DossierRequest | None = None


class ResumeBody(BaseModel):
    approved: bool
    note: str = Field(default="", max_length=500)


router = APIRouter(tags=["orchestrateur"])


@router.post("/orchestrate", response_model=Outcome)
def orchestrate(body: StartBody) -> Outcome:
    try:
        return start(body.question, body.country, body.pathway, body.dossier.model_dump(mode="json") if body.dossier else None)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err


@router.post("/orchestrate/{task_id}/resume", response_model=Outcome)
def orchestrate_resume(task_id: str, body: ResumeBody) -> Outcome:
    try:
        return resume(task_id, body.approved, body.note)
    except KeyError as err:
        raise HTTPException(404, "Tache inconnue ou deja terminee.") from err
