"""Routes de la chaîne CONNAISSANCE (propriétaire : Personne 1)."""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import APIRouter
from pydantic import BaseModel

from ..schemas import AskRequest, AskResponse
from .chat import ChatReply, ChatRequest, chat
from .controller import Verdict, review
from .llm import get_llm
from .qa import answer
from .researcher import research_once
from .retrieval import CORPUS_PATH, LexicalIndex, load_chunks

router = APIRouter(tags=["connaissance"])


@lru_cache(maxsize=1)
def get_index():
    """BM25 par defaut. Avec RAG_EMBEDDINGS=1 (et `pip install fastembed`) : recherche hybride mots-cles + sens."""
    lexical = LexicalIndex(load_chunks())
    if os.getenv("RAG_EMBEDDINGS") == "1":
        try:
            from .vectors import HybridIndex, VectorIndex, fastembed_embedder

            cache = CORPUS_PATH.parent / "vectors.npy"
            return HybridIndex(lexical, VectorIndex(lexical.chunks, fastembed_embedder(), cache))
        except ImportError:
            print("[RAG] fastembed absent : recherche par mots-cles seulement (pip install fastembed)")
    return lexical


@router.get("/health")
def health() -> dict:
    index = get_index()
    coverage = list_coverage()
    llm = get_llm()
    return {"status": "ok", "chunks": len(index.chunks), "method": index.method,
            "countries": list(coverage), "pathways": coverage, "llm": llm.model if llm else None,
            "llm_status": llm.status() if llm else "off"}


def list_coverage() -> dict[str, list[str]]:
    """Liste les pays et les parcours disponibles dans le corpus."""
    coverage: dict[str, set[str]] = {}
    for chunk in get_index().chunks:
        coverage.setdefault(chunk.country, set()).add(chunk.pathway)
    return {country: sorted(paths) for country, paths in sorted(coverage.items())}


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    """Extrait officiel tel quel, sans LLM ni Controleur."""
    return answer(get_index(), req.question, req.top_k, req.country, req.pathway)


class ControlledAnswer(BaseModel):
    response: AskResponse
    verdict: Verdict


@router.post("/ask/controlled", response_model=ControlledAnswer)
def ask_controlled(req: AskRequest) -> ControlledAnswer:
    return _controlled(req)


def _controlled(req: AskRequest, simple: bool = False) -> ControlledAnswer:
    response = research_once(get_index(), req.question, req.top_k, req.country, req.pathway, llm=get_llm(), simple=simple)
    verdict = review(response, req.country)
    if verdict.status == "blocked":
        response = AskResponse(
            question=response.question, answered=False, answer=None, evidence=[],
            abstention_reason="Le Contrôleur a bloqué cette réponse. Une vérification humaine est nécessaire.",
        )
    return ControlledAnswer(response=response, verdict=verdict)


@router.post("/chat", response_model=ChatReply)
def chat_turn(req: ChatRequest) -> ChatReply:
    """Un tour de conversation. Toute regle d'immigration passe par `_controlled` : Chercheur, puis Controleur."""
    def research(question: str, country: str | None, pathway: str | None, simple: bool) -> tuple[AskResponse, Verdict]:
        checked = _controlled(AskRequest(question=question[:1000], country=country, pathway=pathway), simple)
        return checked.response, checked.verdict

    def searchable(question: str, country: str | None) -> bool:
        return answer(get_index(), question, country=country).answered

    return chat(req, list(list_coverage()), research, searchable, get_llm())
