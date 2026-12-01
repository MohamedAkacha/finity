"""Google Gemini provider (Google AI Studio key — has a free tier, useful for a first trial).

Talks to the REST API with httpx (already installed as a dependency of the Anthropic SDK),
so no new package is needed. The free tier is rate-limited: on HTTP 429/503 we wait and retry.
Free-tier requests may be used by Google to improve its products — use fictional test
documents only until the data terms are reviewed.
"""
import base64
import json
import re
import time
from collections.abc import Callable

import httpx

from app.config import get_settings
from app.llm.base import SPLIT_PROMPT, SYSTEM, LlmResult, PageImage

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 503}


def parse_json(text: str) -> dict:
    """Read the JSON object the model returned (tolerates ```json fences and text around it)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Réponse Gemini sans JSON") from None
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Réponse Gemini inattendue")
    return data


def retry_delay(resp: httpx.Response, attempt: int) -> float:
    """Seconds to wait before retrying: the server's Retry-After, else 10 s, 20 s, 40 s…"""
    try:
        return min(float(resp.headers.get("retry-after", "")), 90.0)
    except ValueError:
        return min(10.0 * 2**attempt, 90.0)


class GeminiProvider:
    name = "gemini"

    def __init__(self, client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        s = get_settings()
        if not s.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY manquant")
        self.settings = s
        self.client = client or httpx.Client(timeout=180)
        self.sleep = sleep

    def _parts(self, text: str, images: list[PageImage]) -> list[dict]:
        parts: list[dict] = []
        if self.settings.llm_send_images:
            for img in images[: self.settings.llm_max_image_pages]:
                parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(img.png).decode()}})
        parts.append({"text": f"Texte lu par OCR (peut contenir des erreurs) :\n\n{text[:60000]}"})
        return parts

    def _call(self, model: str, purpose: str, instruction: str, schema: dict, text: str,
              images: list[PageImage]) -> LlmResult:
        body = {
            "system_instruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{
                "role": "user",
                "parts": [
                    *self._parts(text, images),
                    {"text": f"{instruction}\n\nRéponds uniquement avec un objet JSON conforme à ce schéma :\n"
                             f"{json.dumps(schema, ensure_ascii=False)}"},
                ],
            }],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8000},
        }
        started = time.monotonic()
        attempts = self.settings.gemini_max_retries
        fallback = self.settings.gemini_model_fallback
        used = model
        for attempt in range(attempts + 1):
            resp = self.client.post(API.format(model=used), json=body,
                                    headers={"x-goog-api-key": self.settings.gemini_api_key})
            if resp.status_code not in RETRY_STATUS or attempt == attempts:
                break
            if fallback and used != fallback and resp.status_code in (429, 503):
                used = fallback  # the main model is overloaded or out of quota: switch at once
                continue
            self.sleep(retry_delay(resp, attempt))
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini HTTP {resp.status_code}: {resp.text[:300]}")
        payload = resp.json()
        candidates = payload.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
        answer = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        usage = payload.get("usageMetadata", {})
        return LlmResult(
            data=parse_json(answer),
            provider=self.name,
            model=used,
            purpose=purpose,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)) + int(usage.get("thoughtsTokenCount", 0)),
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def classify(self, text: str, images: list[PageImage], choices: dict[str, str]) -> LlmResult:
        options = "\n".join(f"- {code}: {hint}" for code, hint in choices.items())
        schema = {
            "type": "object",
            "properties": {"doc_type": {"type": "string", "enum": [*choices.keys(), "other"]}},
            "required": ["doc_type"],
        }
        return self._call(self.settings.gemini_model, "classify",
                          f"Quel est le type de ce document ?\n{options}\n- other: autre document", schema,
                          text[:6000], images[:1])

    def extract(self, prompt: str, schema: dict, text: str, images: list[PageImage], strong: bool = False,
                tier: str | None = None) -> LlmResult:
        strong = strong or tier == "strong"  # Gemini: one model for fast and main, the strong one for strong
        model = (self.settings.gemini_model_strong or self.settings.gemini_model) if strong else self.settings.gemini_model
        return self._call(model, "extract", prompt, schema, text, images)

    def split(self, page_texts: list[str]) -> LlmResult:
        """Several documents scanned into one PDF? Return data={"starts": [first page of each document]}."""
        text = "\n".join(f"--- Page {i} ---\n{t[:3000]}" for i, t in enumerate(page_texts, start=1))
        schema = {"type": "object", "properties": {"starts": {"type": "array", "items": {"type": "integer"}}},
                  "required": ["starts"]}
        return self._call(self.settings.gemini_model, "split", SPLIT_PROMPT, schema, text, [])
