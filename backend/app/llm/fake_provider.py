"""Offline provider for development and tests: keyword classification, empty extraction.
Documents still go through the whole pipeline and land in review with missing fields."""
import re

from app.engine.splitting import guess_starts
from app.llm.base import LlmResult, PageImage

KEYWORDS = [
    ("utility_bill", r"\bsteg\b|\bsonede\b|tunisie\s*t[ée]l[ée]com|ooredoo|\borange\b"),
    ("receipt", r"ticket\s+de\s+caisse|\bre[çc]u\b|carburant|station"),
    ("credit_note", r"\bavoir\b|note de cr[ée]dit"),
    ("withholding", r"retenue\s+[àa]\s+la\s+source|الخصم من المورد"),
    ("bank_statement", r"relev[ée]\s+de\s+compte|extrait\s+de\s+compte|ancien\s+solde|nouveau\s+solde"),
    ("invoice", r"facture|invoice|فاتورة"),
]


class FakeProvider:
    name = "fake"

    def classify(self, text: str, images: list[PageImage], choices: dict[str, str]) -> LlmResult:
        found = next((code for code, rx in KEYWORDS if re.search(rx, text, re.I) and code in choices), "invoice")
        return LlmResult(data={"doc_type": found}, provider=self.name, model="fake", purpose="classify")

    def extract(self, prompt: str, schema: dict, text: str, images: list[PageImage], strong: bool = False,
                tier: str | None = None) -> LlmResult:
        return LlmResult(data={}, provider=self.name, model="fake", purpose="extract")

    def split(self, page_texts: list[str]) -> LlmResult:
        return LlmResult(data={"starts": guess_starts(page_texts)}, provider=self.name, model="fake", purpose="split")
