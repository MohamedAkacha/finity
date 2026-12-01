"""From raw extracted data to a reviewable result: normalize, validate, locate,
score and propose entries. Pure Python, used by the worker and re-run after
every correction in the review page."""
from dataclasses import dataclass, field

from app.engine.common import EntryContext, EntryDraft, Issue
from app.engine.doctypes import get_doctype
from app.engine.quality import Word, document_confidence, field_confidence, locate_value


@dataclass
class Analysis:
    doc_type: str
    data: dict
    fields: dict  # name -> {value, confidence, page, bbox}
    issues: list[Issue]
    confidence: float
    entries: list[EntryDraft] = field(default_factory=list)
    duplicate_key: str | None = None
    partner_tax_id: str | None = None


def _issues_for(name: str, issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.field and (i.field == name or i.field.startswith(name + "."))]


def analyze(
    doc_type: str,
    raw: dict,
    source: str,
    ctx: EntryContext,
    tax: dict,
    words: list[Word] | None = None,
    previous_fields: dict | None = None,
) -> Analysis:
    dt = get_doctype(doc_type)
    words = words or []
    data = dt.normalize(raw)
    data = dt.fix_with_words(data, words)
    issues = dt.validate(data, tax, ctx)
    if source in STRUCTURED:
        issues = [_soften(i) for i in issues]
    previous_fields = previous_fields or {}

    fields: dict = {}
    for name, value in data.items():
        prev = previous_fields.get(name, {})
        has_value = value not in (None, "", [])
        if prev.get("corrected"):
            # A human typed this value: full trust unless a rule still fails
            conf = 1.0 - 0.4 * len([i for i in _issues_for(name, issues) if i.severity == "error"])
            fields[name] = {**prev, "value": value, "confidence": round(max(conf, 0.0), 2)}
            continue
        located = None
        if has_value and not isinstance(value, (list, dict)):
            located = locate_value(value, words, field=name)
        conf = field_confidence(source, located, has_value, _issues_for(name, issues))
        if isinstance(value, list) and has_value:
            conf = field_confidence(source if source in ("teif", "tabular") else "digital_pdf", None, True,
                                    _issues_for(name, issues))
        fields[name] = {
            "value": value,
            "confidence": conf,
            "page": located.page if located else prev.get("page"),
            "bbox": list(located.bbox) if located else prev.get("bbox"),
            "corrected": False,
        }

    scores = {k: v["confidence"] for k, v in fields.items() if not isinstance(v["value"], list)}
    critical = dt.critical_fields
    if source in STRUCTURED:  # read from the file itself: only the values present count
        scores = {k: v for k, v in scores.items() if fields[k]["value"] not in (None, "", [])} or {"_": 1.0}
        critical = [f for f in critical if f in scores]
    confidence = document_confidence(scores, critical, issues)

    entries = dt.build_entries(data, ctx)
    for e in entries:
        if not e.is_balanced():
            d, c = e.totals()
            issues.append(Issue("entry_unbalanced", "error", f"Écriture déséquilibrée : débit {d} ≠ crédit {c}"))

    return Analysis(
        doc_type=doc_type,
        data=data,
        fields=fields,
        issues=issues,
        confidence=confidence,
        entries=entries,
        duplicate_key=dt.duplicate_key(data, ctx),
        partner_tax_id=dt.partner_tax_id(data, ctx),
    )


STRUCTURED = ("teif", "tabular")
OPTIONAL_IN_FILES = {"opening_balance", "closing_balance"}  # a CSV/Excel export often has no balance line


def _soften(issue: Issue) -> Issue:
    if issue.rule == "required" and issue.field in OPTIONAL_IN_FILES:
        return Issue("balance_absent", "warning",
                     "Solde absent du fichier : le contrôle « solde initial + opérations = solde final » est impossible",
                     issue.field)
    return issue


def needs_stronger_model(a: Analysis) -> bool:
    """Automatique mode: try a stronger model when a control fails or the reading is not sure."""
    return any(i.severity == "error" for i in a.issues) or a.confidence < 0.8


def score(a: Analysis) -> tuple:
    return (-sum(1 for i in a.issues if i.severity == "error"), a.confidence)


def data_from_fields(fields: dict) -> dict:
    return {k: v.get("value") for k, v in fields.items()}
