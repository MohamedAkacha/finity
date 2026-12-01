"""Page images shown in the review screen. OCR and the AI always read the lossless PNG, never these."""
import cv2
import numpy as np

PREVIEW_QUALITY = 82


def preview_webp(png: bytes) -> bytes:
    """Same size as the PNG (highlights stay in place), several times lighter to store."""
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    ok, buf = cv2.imencode(".webp", img, [cv2.IMWRITE_WEBP_QUALITY, PREVIEW_QUALITY])
    return buf.tobytes() if ok else png
