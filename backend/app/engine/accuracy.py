"""How good is the AI extraction? Pure Python (unit-tested).

1. From real work: every field the accountant had to correct before approving counts as an AI miss.
2. From a labeled test set ("golden set"): compare the extraction with the expected values.
"""
import re
from collections import defaultdict

from app.engine.common import normalize_tax_id, to_date, to_decimal

AMOUNT_HINTS = ("total", "amount", "stamp", "fodec", "discount", "balance", "taxes", "rate", "gross", "net", "withheld")


def _norm(name: str, value):
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, (list, dict)):
        return value
    if "tax_id" in name:
        return normalize_tax_id(str(value))
    if "date" in name or name in ("period_start", "period_end"):
        d = to_date(value)
        return d.isoformat() if d else str(value).strip()
    if any(h in name for h in AMOUNT_HINTS):
        d = to_decimal(value)
        return d.normalize() if d is not None else str(value).strip()
    return re.sub(r"[\s.,'’\-]+", " ", str(value)).strip().casefold()


def same_value(name: str, expected, got) -> bool:
    """Equal after normalization: '1 191,000' == '1191', '12/11/2026' == '2026-11-12', case and spaces ignored."""
    e, g = _norm(name, expected), _norm(name, got)
    if isinstance(e, list) and isinstance(g, list):
        return len(e) == len(g) and all(
            all(same_value(k, a.get(k), b.get(k)) for k in a) for a, b in zip(e, g, strict=True)
            if isinstance(a, dict) and isinstance(b, dict))
    return e == g


def compare_fields(expected: dict, got: dict) -> dict[str, bool]:
    """Field -> correct? Only the fields present in the expected answer are judged."""
    return {name: same_value(name, value, got.get(name)) for name, value in expected.items()}


def summarize(results: list[dict[str, bool]]) -> dict:
    """Accuracy per field and overall, from many compare_fields() results."""
    per_field: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in results:
        for name, ok in r.items():
            per_field[name][0] += int(ok)
            per_field[name][1] += 1
    total = sum(n for _, n in per_field.values())
    good = sum(g for g, _ in per_field.values())
    fields = sorted(({"field": f, "correct": g, "total": n, "accuracy": round(g / n, 4)} for f, (g, n) in per_field.items()),
                    key=lambda x: (x["accuracy"], x["field"]))
    perfect = sum(1 for r in results if r and all(r.values()))
    return {"documents": len(results), "perfect_documents": perfect, "fields_checked": total,
            "accuracy": round(good / total, 4) if total else None, "fields": fields}


def corrections_quality(records: list[tuple[str | None, str | None, dict]]) -> list[dict]:
    """records = [(model, doc_type, extraction.fields), …] for approved documents read by the AI.
    A field counts as an AI miss when the accountant corrected it (wrong or missing value)."""
    groups: dict[str, list] = defaultdict(list)
    for model, doc_type, fields in records:
        groups[model or "?"].append((doc_type, fields or {}))
    out = []
    for model, docs in groups.items():
        per_type: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # docs, fields, corrected
        per_field: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # corrected, total
        untouched = 0
        for doc_type, fields in docs:
            judged = {k: v for k, v in fields.items()
                      if isinstance(v, dict) and (v.get("value") not in (None, "", []) or v.get("corrected"))}
            corrected = [k for k, v in judged.items() if v.get("corrected")]
            t = per_type[doc_type or "?"]
            t[0] += 1
            t[1] += len(judged)
            t[2] += len(corrected)
            untouched += not corrected
            for k in judged:
                per_field[k][1] += 1
                per_field[k][0] += k in corrected
        fields_total = sum(t[1] for t in per_type.values())
        fields_corrected = sum(t[2] for t in per_type.values())
        out.append({
            "model": model,
            "documents": len(docs),
            "documents_without_correction": untouched,
            "fields": fields_total,
            "corrected": fields_corrected,
            "accuracy": round(1 - fields_corrected / fields_total, 4) if fields_total else None,
            "by_type": [{"doc_type": k, "documents": v[0], "fields": v[1], "corrected": v[2],
                         "accuracy": round(1 - v[2] / v[1], 4) if v[1] else None} for k, v in sorted(per_type.items())],
            "most_corrected": [{"field": k, "corrected": c, "total": n} for k, (c, n) in
                               sorted(per_field.items(), key=lambda x: (-x[1][0], x[0])) if c][:8],
        })
    return sorted(out, key=lambda x: -x["documents"])
