from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from app.llm import MAX_RETRIES, OPENROUTER, make_llm, request_body


def test_without_key_uses_ollama():
    llm = make_llm({"OLLAMA_MODEL": "qwen3.8:27b-mlx", "OLLAMA_BASE_URL": "http://localhost:11435"})
    assert isinstance(llm, ChatOllama)
    assert llm.model == "qwen3.8:27b-mlx"
    assert llm.base_url == "http://localhost:11435"


def test_empty_key_uses_ollama():
    assert isinstance(make_llm({"LLM_API_KEY": "", "LLM_MODEL": "qwen/qwen4-35b-a3b"}), ChatOllama)


def test_with_key_uses_openrouter():
    llm = make_llm({"LLM_API_KEY": "chiave", "LLM_MODEL": "qwen/qwen3.8-27b"})
    assert isinstance(llm, ChatOpenAI)
    assert llm.model_name == "qwen/qwen3.8-27b"
    assert llm.openai_api_base == OPENROUTER
    assert llm.openai_api_key.get_secret_value() == "chiave"
    assert llm.temperature == 0
    assert llm.extra_body is None
    # un 429 passa di solito in qualche secondo: i 2 tentativi di default non bastavano
    assert llm.root_async_client.max_retries == MAX_RETRIES > 2


def test_provider_is_fixed_without_fallbacks():
    llm = make_llm({"LLM_API_KEY": "chiave", "LLM_PROVIDER": "alibaba", "LLM_REASONING": "low",
                    "LLM_BASE_URL": "https://esempio.it/v1"})
    assert llm.openai_api_base == "https://esempio.it/v1"
    assert llm.model_name == "qwen/qwen4-35b-a3b"
    assert llm.extra_body == {
        "provider": {"order": ["alibaba"], "allow_fallbacks": False, "require_parameters": True,
                     "data_collection": "deny"},
        "reasoning": {"effort": "low"},
    }


def test_request_body_only_has_what_is_set():
    assert request_body("", "") == {}
    assert request_body("", "none") == {"reasoning": {"effort": "none"}}
    assert set(request_body("alibaba", "")) == {"provider"}
