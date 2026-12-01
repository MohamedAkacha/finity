"""OCR on CPU with PaddleOCR. Loaded once per OCR worker process.

With OCR_REMOTE=true the document worker never loads PaddleOCR: it stores the page images and asks the
"ocr" queue (service worker-ocr) to read them, so the shared CPU only does OCR and never waits for the AI.
The result is the same words and positions as the local OCR (same engine, same settings)."""
from functools import lru_cache
from uuid import uuid4

import cv2
import numpy as np

from app.config import get_settings
from app.engine.quality import Word
from app.pipeline.normalize import Page


@lru_cache
def _engine():
    from paddleocr import PaddleOCR

    s = get_settings()
    options = {"lang": s.ocr_lang, "use_angle_cls": s.ocr_angle_cls, "show_log": False}
    if s.ocr_threads:
        options["cpu_threads"] = s.ocr_threads
    return PaddleOCR(**options)


def _parse(result, page_no: int, scale: float = 1.0) -> list[Word]:
    """PaddleOCR 2.x: [[ [box, (text, score)], ... ]]; boxes brought back to the page image size."""
    words: list[Word] = []
    for block in result or []:
        for item in block or []:
            box, (text, score) = item[0], item[1]
            xs, ys = [p[0] / scale for p in box], [p[1] / scale for p in box]
            words.append(Word(text, page_no, (min(xs), min(ys), max(xs), max(ys)), float(score)))
    return words


def ocr_scale(render_dpi: int, ocr_dpi: int) -> float:
    """Factor applied to the page image before OCR (1.0 = unchanged, the default)."""
    if not ocr_dpi or ocr_dpi >= render_dpi:
        return 1.0
    return ocr_dpi / render_dpi


def read_png(png: bytes, page_no: int) -> list[Word]:
    s = get_settings()
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    scale = ocr_scale(s.render_dpi, s.ocr_dpi)
    if scale != 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return _parse(_engine().ocr(img, cls=s.ocr_angle_cls), page_no, scale)


def ocr_pages(pages: list[Page]) -> list[Word]:
    s = get_settings()
    if s.ocr_engine == "none":
        return []
    if s.ocr_remote:
        return _remote(pages)
    words: list[Word] = []
    for p in pages:
        words += read_png(p.png, p.number)
    return words


def _remote(pages: list[Page]) -> list[Word]:
    """Send the pages to the OCR workers through the storage and wait for their words."""
    from app import storage
    from app.pipeline.tasks import ocr_task

    prefix = f"work/ocr/{uuid4()}"
    keys = []
    try:
        for p in pages:
            key = f"{prefix}/{p.number}.png"
            storage.put(key, p.png, "image/png")
            keys.append((key, p.number))
        rows = ocr_task.apply_async((keys,), queue="ocr").get(timeout=get_settings().ocr_timeout_s,
                                                              disable_sync_subtasks=False)
    finally:
        for key, _ in keys:
            storage.delete(key)
    return [Word(r[0], r[1], tuple(r[2]), r[3]) for r in rows]
