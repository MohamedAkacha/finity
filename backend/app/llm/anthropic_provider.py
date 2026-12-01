import base64
import time

import anthropic

from app.config import get_settings
from app.llm.base import SPLIT_PROMPT, SYSTEM, LlmResult, PageImage


class AnthropicProvider:
    name = "anthropic"

    def __init__(self) -> None:
        s = get_settings()
        if not s.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY manquant")
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key, max_retries=2, timeout=120)
        self.settings = s

    def _content(self, text: str, images: list[PageImage]) -> list[dict]:
        content: list[dict] = []
        if self.settings.llm_send_images:
            for img in images[: self.settings.llm_max_image_pages]:
                content.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png",
                               "data": base64.b64encode(img.png).decode()},
                })
        content.append({"type": "text", "text": f"Texte lu par OCR (peut contenir des erreurs) :\n\n{text[:60000]}"})
        return content

    def _call(self, model: str, purpose: str, instruction: str, schema: dict, text: str,
              images: list[PageImage]) -> LlmResult:
        tool = {"name": "record", "description": "Enregistre les données extraites.", "input_schema": schema}
        started = time.monotonic()
        resp = self.client.messages.create(
            model=model,
            max_tokens=8000,
            system=SYSTEM,
            tools=[tool],
            tool_choice={"type": "tool", "name": "record"},
            messages=[{"role": "user", "content": [*self._content(text, images), {"type": "text", "text": instruction}]}],
        )
        data = next((b.input for b in resp.content if b.type == "tool_use"), {})
        return LlmResult(
            data=data,
            provider=self.name,
            model=model,
            purpose=purpose,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def classify(self, text: str, images: list[PageImage], choices: dict[str, str]) -> LlmResult:
        options = "\n".join(f"- {code}: {hint}" for code, hint in choices.items())
        schema = {
            "type": "object",
            "properties": {"doc_type": {"type": "string", "enum": [*choices.keys(), "other"]}},
            "required": ["doc_type"],
        }
        return self._call(self.settings.llm_model_fast, "classify",
                          f"Quel est le type de ce document ?\n{options}\n- other: autre document", schema,
                          text[:6000], images[:1])

    def extract(self, prompt: str, schema: dict, text: str, images: list[PageImage], strong: bool = False,
                tier: str | None = None) -> LlmResult:
        """tier: fast (Haiku) | main (Sonnet) | strong (Opus) — see the AI modes in engine.credits."""
        tier = tier or ("strong" if strong else "main")
        model = {"fast": self.settings.llm_model_fast, "main": self.settings.llm_model_main,
                 "strong": self.settings.llm_model_strong}.get(tier, self.settings.llm_model_main)
        return self._call(model, "extract", prompt, schema, text, images)

    def split(self, page_texts: list[str]) -> LlmResult:
        """Several documents scanned into one PDF? Return data={"starts": [first page of each document]}."""
        text = "\n".join(f"--- Page {i} ---\n{t[:3000]}" for i, t in enumerate(page_texts, start=1))
        schema = {"type": "object", "properties": {"starts": {"type": "array", "items": {"type": "integer"}}},
                  "required": ["starts"]}
        return self._call(self.settings.llm_model_fast, "split", SPLIT_PROMPT, schema, text, [])
