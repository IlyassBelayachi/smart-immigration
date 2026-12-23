"""Acces au modele de langage (LLM). Facultatif : sans reglage, l'application fonctionne sans LLM.

Reglages (variables d'environnement) :
    LLM_PROVIDER=ollama          active le LLM local (vide = pas de LLM)
    LLM_MODEL=qwen3.5:4b-q4_K_M           modele a utiliser (deja telecharge avec `ollama pull`)
    OLLAMA_URL=http://127.0.0.1:11434
    LLM_TIMEOUT=90               secondes, au-dela on repond sans LLM

Le LLM ne fait que comprendre et rediger du texte. Il ne calcule rien, ne decide rien et n'appelle aucun outil.
"""
from __future__ import annotations

import json
import os
from typing import Any, Protocol

import httpx


class LLMError(RuntimeError):
    """LLM arrete, trop lent, ou reponse inutilisable : l'appelant doit continuer sans lui."""


class LLM(Protocol):
    model: str

    def chat_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]: ...

    def status(self) -> str: ...


class OllamaLLM:
    """Modele execute sur cette machine par Ollama : ni compte, ni cle, ni envoi de donnees sur Internet."""

    def __init__(self, model: str, url: str, timeout: float = 90, transport: httpx.BaseTransport | None = None):
        self.model = model
        # trust_env=False : une question ne doit jamais partir vers un proxy.
        self._client = httpx.Client(base_url=url, timeout=timeout, transport=transport, trust_env=False)

    def chat_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.model, "stream": False, "think": False, "format": schema, "keep_alive": "30m",
            "options": {"temperature": 0, "seed": 0, "num_ctx": 8192, "num_predict": 900},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            reply = self._client.post("/api/chat", json=body)
            reply.raise_for_status()
            data = json.loads(reply.json()["message"]["content"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
            raise LLMError(f"LLM indisponible ({type(err).__name__})") from err
        if not isinstance(data, dict):
            raise LLMError("Reponse du LLM inattendue")
        return data


    def status(self) -> str:
        """`ready`, `unreachable` (Ollama arrete) ou `model_missing` (modele pas telecharge). Ne lance pas le modele."""
        try:
            reply = self._client.get("/api/tags", timeout=2)
            reply.raise_for_status()
            names = {m["name"] for m in reply.json()["models"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return "unreachable"
        return "ready" if names & {self.model, f"{self.model}:latest"} else "model_missing"


def get_llm() -> LLM | None:
    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    if not provider:
        return None
    if provider != "ollama":
        raise ValueError(f"LLM_PROVIDER inconnu : {provider} (valeur possible : ollama)")
    return OllamaLLM(os.getenv("LLM_MODEL", "qwen3.5:4b-q4_K_M"), os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"),
                     float(os.getenv("LLM_TIMEOUT", "90")))
