"""Gemini provider: request shape, JSON parsing and free-tier retries (no network: httpx MockTransport)."""
import json

import httpx
import pytest

from app.config import get_settings
from app.llm.base import PageImage, get_provider
from app.llm.gemini_provider import GeminiProvider, parse_json, retry_delay


@pytest.fixture
def gemini_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-flash")
    monkeypatch.setenv("GEMINI_MODEL_FALLBACK", "")
    get_settings.cache_clear()
    get_provider.cache_clear()
    yield
    get_settings.cache_clear()
    get_provider.cache_clear()


def answer(data: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 5},
    })


def test_parse_json_accepts_fences_and_surrounding_text():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json('Voici le résultat : {"a": 3} merci') == {"a": 3}
    with pytest.raises(ValueError):
        parse_json("pas de json")


def test_retry_delay_uses_retry_after_then_backoff():
    assert retry_delay(httpx.Response(429, headers={"retry-after": "7"}), 0) == 7.0
    assert retry_delay(httpx.Response(429), 0) == 10.0
    assert retry_delay(httpx.Response(429), 1) == 20.0
    assert retry_delay(httpx.Response(429), 9) == 90.0


def test_registered_and_needs_a_key(gemini_env, monkeypatch):
    assert isinstance(get_provider(), GeminiProvider)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        GeminiProvider()


def test_extract_sends_images_text_and_schema(gemini_env):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return answer({"number": "FA-1", "total_ttc": "1191.000"})

    p = GeminiProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = p.extract("Extrais la facture.", {"type": "object"}, "FACTURE FA-1", [PageImage(b"png-bytes", 1)])

    assert r.data == {"number": "FA-1", "total_ttc": "1191.000"}
    assert (r.provider, r.model, r.purpose) == ("gemini", "gemini-test-flash", "extract")
    assert (r.input_tokens, r.output_tokens) == (120, 35)
    assert "models/gemini-test-flash:generateContent" in seen["url"]
    assert seen["key"] == "test-key"
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/png"
    assert "FACTURE FA-1" in parts[1]["text"]
    assert "Extrais la facture." in parts[2]["text"] and '"type": "object"' in parts[2]["text"]
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"


def test_classify_returns_doc_type(gemini_env):
    p = GeminiProvider(client=httpx.Client(transport=httpx.MockTransport(lambda r: answer({"doc_type": "utility_bill"}))))
    r = p.classify("STEG", [], {"invoice": "Facture", "utility_bill": "STEG"})
    assert r.data["doc_type"] == "utility_bill"
    assert r.purpose == "classify"


def test_free_tier_limit_is_retried(gemini_env):
    calls, waits = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"retry-after": "1"}, json={"error": {"message": "quota"}})
        return answer({"doc_type": "invoice"})

    p = GeminiProvider(client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=waits.append)
    assert p.classify("x", [], {"invoice": "Facture"}).data == {"doc_type": "invoice"}
    assert len(calls) == 3 and waits == [1.0, 1.0]


def test_error_after_retries_is_raised(gemini_env):
    p = GeminiProvider(client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, text="bad"))))
    with pytest.raises(RuntimeError, match="Gemini HTTP 400"):
        p.classify("x", [], {"invoice": "Facture"})


def test_overloaded_model_switches_to_fallback_at_once(gemini_env, monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_FALLBACK", "gemini-test-lite")
    get_settings.cache_clear()
    urls, waits = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if "gemini-test-flash" in str(request.url):
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return answer({"doc_type": "invoice"})

    p = GeminiProvider(client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=waits.append)
    r = p.classify("x", [], {"invoice": "Facture"})
    assert r.data == {"doc_type": "invoice"} and r.model == "gemini-test-lite"
    assert len(urls) == 2 and waits == []  # no waiting: the fallback answered right away
