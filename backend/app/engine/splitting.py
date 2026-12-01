"""Hard documents. Pure Python (unit-tested).

- One PDF holding several invoices (scanned together): find where each document starts.
- Long scanned bank statements: read a few pages at a time, then merge.
"""
import re

SPLITTABLE = ("invoice", "credit_note", "utility_bill", "receipt", "withholding")
STATEMENT_CHUNK_PAGES = 2
NUMBER_RE = re.compile(
    r"(?:facture|avoir|invoice|re[çc]u|ticket|certificat)\s*(?:n[°ºo]|num[ée]ro|no\.?)?\s*[:#]?\s*([A-Z0-9][A-Z0-9/\-.]{2,})",
    re.I)


def segments_from_starts(starts, pages: int) -> list[tuple[int, int]]:
    """Clean the first pages of each document (from the AI or a guess) -> [(first, last), …], 1-based.
    Page 1 always starts a document; invalid or duplicate numbers are ignored."""
    clean = sorted({int(s) for s in (starts or []) if str(s).strip().lstrip("-").isdigit() and 1 <= int(s) <= pages} | {1})
    return [(s, (clean[i + 1] - 1) if i + 1 < len(clean) else pages) for i, s in enumerate(clean)]


def guess_starts(page_texts: list[str]) -> list[int]:
    """Offline guess: a page starts a new document when it shows a document number different from the
    previous one. Pages without a number belong to the current document (continuation pages)."""
    starts, current = [1], None
    for i, text in enumerate(page_texts, start=1):
        m = NUMBER_RE.search(text or "")
        if not m:
            continue
        number = m.group(1).upper().rstrip(".")
        if current is not None and number != current:
            starts.append(i)
        current = number
    return starts


def page_chunks(pages: int, size: int = STATEMENT_CHUNK_PAGES) -> list[list[int]]:
    return [list(range(p, min(p + size, pages + 1))) for p in range(1, pages + 1, size)]


def merge_statement_chunks(parts: list[dict]) -> dict:
    """Bank statement read in parts: header from the first part, closing balance from the last part that has
    one, all operation lines in order (an operation repeated at a page break is kept once)."""
    if not parts:
        return {}
    merged = {k: v for k, v in parts[0].items() if k != "lines"}
    for p in parts[1:]:
        for k, v in p.items():
            if k != "lines" and merged.get(k) in (None, "") and v not in (None, ""):
                merged[k] = v
    for p in reversed(parts):
        if p.get("closing_balance") not in (None, ""):
            merged["closing_balance"] = p["closing_balance"]
            break
    lines, seen_tail = [], None
    for p in parts:
        chunk = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
        if chunk and seen_tail is not None and _same_line(chunk[0], seen_tail):
            chunk = chunk[1:]  # same operation read at the bottom of one page and the top of the next
        lines.extend(chunk)
        if lines:
            seen_tail = lines[-1]
    merged["lines"] = lines
    return merged


def _same_line(a: dict, b: dict) -> bool:
    keys = ("date", "label", "debit", "credit")
    return all(str(a.get(k) or "").strip() == str(b.get(k) or "").strip() for k in keys)
