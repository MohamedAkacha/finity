"""Field location on the page and confidence scores. Pure Python."""
import re
from dataclasses import dataclass

from app.engine.common import Issue, to_decimal


@dataclass
class Word:
    text: str
    page: int
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in page-image pixels
    score: float = 1.0  # OCR confidence (1.0 for digital text)


def _norm_text(s: str) -> str:
    return re.sub(r"[\s:]", "", str(s)).lower()


def _merge(words: list[Word]) -> Word:
    return Word(
        text=" ".join(w.text for w in words),
        page=words[0].page,
        bbox=(min(w.bbox[0] for w in words), min(w.bbox[1] for w in words),
              max(w.bbox[2] for w in words), max(w.bbox[3] for w in words)),
        score=min(w.score for w in words),
    )


ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def date_variants(value) -> set[str]:
    """How an ISO date (2026-11-12) can be printed on a Tunisian document: 12/11/2026, 12-11-2026,
    12.11.2026, 12/11/26, 12112026… (normalized: no spaces, lower case)."""
    m = ISO_DATE.match(str(value or "").strip())
    if not m:
        return set()
    y, mo, d = m.groups()
    out = {f"{y}-{mo}-{d}", f"{d}{mo}{y}", f"{d}{mo}{y[2:]}"}
    for sep in "/-.":
        out |= {f"{d}{sep}{mo}{sep}{y}", f"{d}{sep}{mo}{sep}{y[2:]}", f"{int(d)}{sep}{int(mo)}{sep}{y}"}
    return out


# Words printed next to a field, to choose the right place when the same number appears several times
FIELD_LABELS = {
    "stamp_duty": r"timbre|طابع",
    "total_ttc": r"ttc|net\s*à\s*payer|à\s*payer|total\s*général|الجملي|المجموع\s*الجملي",
    "total_ht": r"hors|\bht\b|دون\s*أداء",
    "total_vat": r"tva|أداء\s*على\s*القيمة",
    "other_taxes": r"redevance|contribution|taxe",
    "fodec": r"fodec",
    "discount": r"remise|تخفيض",
    "opening_balance": r"initial|ancien|précédent|report",
    "closing_balance": r"final|nouveau",
}


def _same_line(a: Word, b: Word) -> bool:
    ha, hb = a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1]
    overlap = min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
    return a.page == b.page and overlap > 0.5 * min(ha, hb)


def has_label(found: Word, words: list[Word], pattern: str) -> bool:
    """Is one of the label words printed on the same line as `found`?"""
    rx = re.compile(pattern, re.I)
    line = " ".join(w.text for w in words if _same_line(w, found))
    return bool(rx.search(line))


def _matches(value, words: list[Word], max_span: int) -> list[Word]:
    target_num = to_decimal(value) if re.search(r"\d", str(value)) else None
    target_txt = _norm_text(value)
    out = []
    for span in range(1, max_span + 1):
        for i in range(len(words) - span + 1):
            group = words[i:i + span]
            if len({w.page for w in group}) > 1:
                continue
            joined = "".join(w.text for w in group)
            if target_num is not None and len(target_txt) >= 1:
                cand = to_decimal(joined)
                if cand is not None and cand == target_num and re.sub(r"\D", "", joined):
                    out.append(_merge(group))
                    continue
            if len(target_txt) >= 3 and _norm_text(joined) == target_txt:
                out.append(_merge(group))
    return out


def locate_value(value, words: list[Word], max_span: int = 4, field: str | None = None) -> Word | None:
    """Find where an extracted value appears on the page (to highlight it in review).
    Numbers are compared as decimals so '1 191,000' matches '1191.000'. When the value appears several
    times, prefer the one written as an amount (1,000 rather than a quantity 1) and printed next to the
    field's label (« Droit de timbre »)."""
    if value in (None, "") or not words:
        return None
    dates = date_variants(value)
    if dates:
        for span in range(1, max_span + 1):
            for i in range(len(words) - span + 1):
                group = words[i:i + span]
                if len({w.page for w in group}) == 1 and _norm_text("".join(w.text for w in group)) in dates:
                    return _merge(group)
        return None
    found = _matches(value, words, max_span)
    if len(found) <= 1:
        return found[0] if found else None
    label = FIELD_LABELS.get(field or "")

    def rank(k: int) -> tuple:
        w = found[k]
        as_amount = bool(re.search(r"\d[.,]\d", w.text))
        return (bool(label) and has_label(w, words, label), as_amount, -k)

    return found[max(range(len(found)), key=rank)]


SOURCE_CONFIDENCE = {"teif": 1.0, "tabular": 1.0, "digital_pdf": 0.9, "ocr": 0.8}


def field_confidence(source: str, located: Word | None, has_value: bool, field_issues: list[Issue]) -> float:
    if not has_value:
        return 0.0
    base = SOURCE_CONFIDENCE.get(source, 0.7)
    if source in ("ocr", "digital_pdf"):
        # A value we cannot find on the page may be hallucinated
        base = min(base, located.score) if located else base - 0.3
    for issue in field_issues:
        base -= 0.4 if issue.severity == "error" else 0.15
    return round(max(0.0, min(1.0, base)), 2)


def document_confidence(field_scores: dict[str, float], critical: list[str], issues: list[Issue]) -> float:
    scores = [field_scores.get(f, 0.0) for f in critical] or list(field_scores.values()) or [0.0]
    score = min(scores)
    if any(i.severity == "error" and i.field is None for i in issues):
        score -= 0.3
    return round(max(0.0, score), 2)
