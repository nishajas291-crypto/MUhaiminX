"""Scans and photos are read by OCR and always go to the CFO."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from backend.ocr import ocr_available
from backend.server import create_app
from conftest import auth_headers

needs_tesseract = pytest.mark.skipif(not ocr_available(), reason="tesseract is not installed")

LINES = ["TAX INVOICE", "Supplier Name: Gulf Office Demo LLC", "TRN: 100000000000003",
         "Tax Invoice Number: INV-SCAN-1", "Description: office supplies", "Total Amount: AED 1,260.00"]


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=False))


def picture(kind: str) -> bytes:
    image = Image.new("RGB", (1240, 900), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=34)
    for i, line in enumerate(LINES):
        draw.text((80, 80 + i * 80), line, fill="black", font=font)
    out = io.BytesIO()
    image.save(out, format=kind)
    return out.getvalue()


@needs_tesseract
@pytest.mark.parametrize("name,kind", [("scan.pdf", "PDF"), ("photo.png", "PNG"), ("photo.jpg", "JPEG"), ("photo.webp", "WEBP")])
def test_scan_is_read_and_sent_to_cfo(client, name, kind):
    res = client.post("/invoice/bulk", files={"file": (name, picture(kind))}, data={"auto_sign": "true"},
                      headers=auth_headers(client, "finance"))
    assert res.status_code == 200, res.text
    result = res.json()["results"][0]
    assert result["status"] == "STEP_UP_REVIEW"
    assert "SCANNED_DOCUMENT" in result["signals_detected"]
    assert (result["amount"], result["currency"]) == (1260.0, "AED")


def test_broken_image_is_refused(client):
    res = client.post("/invoice/bulk", files={"file": ("x.png", b"not an image")},
                      headers=auth_headers(client, "finance"))
    assert res.status_code == 400
