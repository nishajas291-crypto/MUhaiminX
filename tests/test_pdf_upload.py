"""A normal (compressed) PDF is read the same way on both upload routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.server import create_app
from conftest import auth_headers
from muhaiminx.invoice_labels import read_labels


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=False))


def compressed_pdf(lines: list[str]) -> bytes:
    import zlib

    text = "BT /F1 12 Tf 60 780 Td 16 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    stream = zlib.compress(text.encode())
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % start
    return bytes(out)


def test_single_upload_reads_compressed_pdf(client):
    pdf = compressed_pdf(["Supplier Name: Gulf Demo LLC", "Tax Invoice Number: PDF-1", "Total Amount: AED 1,260.00"])
    res = client.post("/invoice/upload", files={"file": ("a.pdf", pdf)}, headers=auth_headers(client, "finance"))
    assert res.status_code == 200, res.text
    invoice = res.json()["invoice"]
    assert (invoice["vendor"], invoice["amount"], invoice["currency"]) == ("Gulf Demo LLC", 1260.0, "AED")


@pytest.mark.parametrize("line", ["Total (incl. VAT): AED 1,260.00", "Net Amount: 1,260.00 AED"])
def test_more_total_labels(line):
    assert read_labels(line)["amount"] == 1260.0
