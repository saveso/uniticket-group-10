"""Il modello di chat dell'agente.

Di base è Ollama (sul Mac o sul server, tramite il tunnel). Con LLM_API_KEY si usa invece un'API compatibile con
OpenAI, come OpenRouter:
- LLM_MODEL è il modello, LLM_BASE_URL l'indirizzo dell'API (vuoto: OpenRouter);
- LLM_PROVIDER fissa chi serve il modello su OpenRouter, senza ripieghi su altri: stesso servizio a ogni richiesta,
  quindi risultati confrontabili, e solo provider che non tengono i dati;
- LLM_REASONING è quanto ragiona il modello ("none", "low", "high"...; vuoto: come decide il provider).
"""
import os
from collections.abc import Mapping

from langchain_core.language_models import BaseChatModel

TIMEOUT = 120
OPENROUTER = "https://openrouter.ai/api/v1"


def request_body(provider: str, reasoning: str) -> dict:
    """I campi che OpenRouter aggiunge alla richiesta di OpenAI: chi serve il modello e quanto ragiona."""
    body = {}
    if provider:
        body["provider"] = {"order": [provider], "allow_fallbacks": False,
                            "require_parameters": True, "data_collection": "deny"}
    if reasoning:
        body["reasoning"] = {"effort": reasoning}
    return body


def make_llm(env: Mapping[str, str] = os.environ) -> BaseChatModel:
    if key := env.get("LLM_API_KEY", ""):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=env.get("LLM_MODEL") or "qwen/qwen4-35b-a3b",
            base_url=env.get("LLM_BASE_URL") or OPENROUTER,
            api_key=key,
            temperature=0,
            timeout=TIMEOUT,
            extra_body=request_body(env.get("LLM_PROVIDER", ""), env.get("LLM_REASONING", "")) or None,
        )
    from langchain_ollama import ChatOllama
    return ChatOllama(
        model=env.get("OLLAMA_MODEL", "qwen3.5:9b"),
        base_url=env.get("OLLAMA_BASE_URL", "http://host.docker.internal:11434"),
        temperature=0,
        client_kwargs={"timeout": TIMEOUT},
    )


llm = make_llm()
