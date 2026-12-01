"""LLM Provider Layer: the rest of the system never imports a vendor SDK.

To add a provider, implement LlmProvider and register it in get_provider().
"""
import json
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Protocol

from app.config import get_settings

# Shared instructions for every provider
SYSTEM = (
    "Tu es un assistant de saisie comptable pour des cabinets tunisiens. "
    "Tu lis des documents (français ou arabe) et tu rends des données structurées via l'outil fourni. "
    "Règles : ne jamais inventer une valeur absente du document ; recopier les numéros exactement ; "
    "dates au format YYYY-MM-DD ; montants avec le point comme séparateur décimal, sans séparateur de milliers."
)

SPLIT_PROMPT = (
    "Ce fichier peut contenir plusieurs documents comptables scannés ensemble (factures, tickets, certificats…). "
    "Donne la liste des numéros de page où COMMENCE un nouveau document (la page 1 en fait toujours partie). "
    "Une page qui continue le document précédent (suite des lignes, même numéro de facture, totaux) n'est pas un début."
)


# USD per million tokens (input, output) — public list prices, to update with LLM_PRICES_JSON in .env
DEFAULT_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "gemini-flash-lite-latest": (0.25, 1.50),
}


@dataclass
class LlmResult:
    data: dict
    provider: str
    model: str
    purpose: str
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def cost_usd(self) -> Decimal:
        prices = {**DEFAULT_PRICES, **json.loads(get_settings().llm_prices_json or "{}")}.get(self.model)
        if not prices:
            return Decimal("0")
        p_in, p_out = (Decimal(str(x)) for x in prices)
        return (Decimal(self.input_tokens) * p_in + Decimal(self.output_tokens) * p_out) / Decimal(1_000_000)


@dataclass
class PageImage:
    png: bytes
    page: int


class LlmProvider(Protocol):
    name: str

    def classify(self, text: str, images: list[PageImage], choices: dict[str, str]) -> LlmResult:
        """Return data={"doc_type": <one of choices or "other">}."""

    def extract(self, prompt: str, schema: dict, text: str, images: list[PageImage], strong: bool = False,
                tier: str | None = None) -> LlmResult:
        """Return data matching `schema`. tier: fast | main | strong (model level)."""

    def split(self, page_texts: list[str]) -> LlmResult:
        """Return data={"starts": [first page of each document]} for a multi-page file."""


@lru_cache
def get_provider() -> LlmProvider:
    name = get_settings().llm_provider
    if name == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider()
    if name == "gemini":
        from app.llm.gemini_provider import GeminiProvider

        return GeminiProvider()
    if name == "fake":
        from app.llm.fake_provider import FakeProvider

        return FakeProvider()
    raise ValueError(f"Unknown LLM provider: {name}")
