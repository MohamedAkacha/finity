import cv2
import numpy as np

from app.pipeline.ocr import _parse, ocr_scale
from app.pipeline.preview import preview_webp


def test_default_settings_do_not_change_the_ocr_input():
    assert ocr_scale(200, 0) == 1.0  # accuracy first: full resolution unless decided otherwise
    assert ocr_scale(200, 300) == 1.0
    assert ocr_scale(200, 150) == 0.75


def test_boxes_are_brought_back_to_the_page_size():
    result = [[[[[75, 15], [150, 15], [150, 30], [75, 30]], ("1,000", 0.98)]]]
    w = _parse(result, 2, scale=0.75)[0]
    assert w.page == 2 and w.text == "1,000"
    assert w.bbox == (100.0, 20.0, 200.0, 40.0)  # same place on the page image shown in review


def test_preview_is_lighter_and_keeps_the_page_size():
    img = np.full((1100, 800, 3), 250, np.uint8)
    for i in range(40):
        cv2.putText(img, f"Ligne {i} Total HT 1 234,567", (40, 30 + i * 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 1)
    png = cv2.imencode(".png", img)[1].tobytes()
    webp = preview_webp(png)
    back = cv2.imdecode(np.frombuffer(webp, np.uint8), cv2.IMREAD_COLOR)
    assert back.shape[:2] == img.shape[:2]  # highlights stay in place
    assert len(webp) < len(png)
