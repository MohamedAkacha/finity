"""Turn an uploaded PDF or image into page images + (for digital PDFs) positioned words."""
import io
from dataclasses import dataclass, field

import cv2
import numpy as np

from app.engine.quality import Word

MAX_SIDE = 3000
MIN_DIGITAL_CHARS = 40  # per page, below this we treat the PDF as scanned


@dataclass
class Page:
    number: int
    png: bytes
    width: int
    height: int


@dataclass
class Normalized:
    pages: list[Page]
    digital_words: list[Word] = field(default_factory=list)
    is_digital: bool = False


def _limit(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def _skew_angle(gray: np.ndarray) -> float:
    """Angle (degrees) that makes text lines horizontal: maximise the variance of the
    row projection profile over -10..10 degrees, on a downscaled binary image."""
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA) if max(gray.shape) > 1200 else gray
    binary = cv2.threshold(cv2.bitwise_not(small), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    h, w = binary.shape
    best, best_score = 0.0, -1.0
    for angle in np.arange(-10, 10.25, 0.25):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        rotated = cv2.warpAffine(binary, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        score = float(np.var(rotated.sum(axis=1)))
        if score > best_score:
            best, best_score = float(angle), score
    return best


def _deskew(gray: np.ndarray) -> np.ndarray:
    """Straighten slightly rotated scans (phone photos)."""
    angle = _skew_angle(gray)
    if abs(angle) < 0.3:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _encode(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("Impossible d'encoder l'image")
    return buf.tobytes()


def normalize_image(content: bytes) -> Normalized:
    arr = np.frombuffer(content, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Image illisible")
    gray = _deskew(cv2.cvtColor(_limit(img), cv2.COLOR_BGR2GRAY))
    h, w = gray.shape
    return Normalized(pages=[Page(1, _encode(gray), w, h)])


def normalize_pdf(content: bytes, dpi: int) -> Normalized:
    import fitz  # PyMuPDF

    doc = fitz.open(stream=content, filetype="pdf")
    pages, words, chars = [], [], 0
    scale = dpi / 72
    for i, page in enumerate(doc, start=1):
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        pages.append(Page(i, pix.tobytes("png"), pix.width, pix.height))
        for x0, y0, x1, y1, text, *_ in page.get_text("words"):
            chars += len(text)
            words.append(Word(text, i, (x0 * scale, y0 * scale, x1 * scale, y1 * scale), 1.0))
    is_digital = chars >= MIN_DIGITAL_CHARS * max(1, len(pages))
    if not is_digital:
        words = []
        # Re-render scanned pages with deskew for better OCR
        fixed = []
        for p in pages:
            gray = cv2.imdecode(np.frombuffer(p.png, np.uint8), cv2.IMREAD_GRAYSCALE)
            gray = _deskew(_limit(gray))
            h, w = gray.shape
            fixed.append(Page(p.number, _encode(gray), w, h))
        pages = fixed
    return Normalized(pages=pages, digital_words=words, is_digital=is_digital)


def count_pdf_pages(content: bytes) -> int:
    try:
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(content)).pages)
    except Exception:
        return 1


def words_to_text(words: list[Word]) -> str:
    """Rebuild reading order: group words into lines by vertical position."""
    out, current_page = [], None
    lines: list[list[Word]] = []
    for w in sorted(words, key=lambda w: (w.page, (w.bbox[1] + w.bbox[3]) / 2, w.bbox[0])):
        if w.page != current_page:
            if lines:
                out.append("\n".join(" ".join(x.text for x in sorted(ln, key=lambda x: x.bbox[0])) for ln in lines))
            out.append(f"--- Page {w.page} ---")
            lines, current_page = [], w.page
        mid = (w.bbox[1] + w.bbox[3]) / 2
        height = max(1.0, w.bbox[3] - w.bbox[1])
        if lines:
            last = lines[-1]
            last_mid = sum((x.bbox[1] + x.bbox[3]) / 2 for x in last) / len(last)
            if abs(mid - last_mid) < height * 0.6:
                last.append(w)
                continue
        lines.append([w])
    if lines:
        out.append("\n".join(" ".join(x.text for x in sorted(ln, key=lambda x: x.bbox[0])) for ln in lines))
    return "\n".join(out)
