"""A document type = schema + extraction prompt + validation rules + entry template.

Adding a new type means adding one module here and registering it; the
pipeline, review page and export do not change.
"""
from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, ConfigDict

from app.engine.common import EntryContext, EntryDraft, Issue


class SchemaBase(BaseModel):
    """Amounts are kept as strings (exact decimals); numbers from the LLM are accepted."""

    model_config = ConfigDict(coerce_numbers_to_str=True, extra="ignore")


class DocType(ABC):
    code: ClassVar[str]
    label: ClassVar[str]
    schema_version: ClassVar[str] = "1"
    schema: ClassVar[type[BaseModel]]
    # Fields that are always shown for human review, whatever the confidence
    critical_fields: ClassVar[list[str]] = []
    # Short hint used by the classifier
    hint: ClassVar[str] = ""
    prompt: ClassVar[str] = ""

    @classmethod
    def json_schema(cls) -> dict:
        return cls.schema.model_json_schema()

    @classmethod
    def normalize(cls, data: dict) -> dict:
        """Coerce raw extracted data through the schema (drops unknown keys)."""
        return cls.schema.model_validate(data).model_dump(mode="json")

    @classmethod
    def fix_with_words(cls, data: dict, words: list) -> dict:
        """Correct the reading with the text of the page when a doc type knows a frequent mistake."""
        return data

    @classmethod
    @abstractmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]: ...

    @classmethod
    @abstractmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]: ...

    @classmethod
    def partner_tax_id(cls, data: dict, ctx: EntryContext) -> str | None:
        return None

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        return None
