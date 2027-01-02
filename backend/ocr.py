"""Read scanned or photographed invoices with Tesseract, on this server.

OCR can misread a digit, so every invoice read this way is sent to the CFO and is never auto-paid.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import threading

SCAN_SIGNAL = "SCANNED_DOCUMENT"
SCAN_NOTE = "read from a scan or photo by OCR; compare the amount and account with the original"
MAX_SCAN_PAGES = 10
_MAX_SIDE = 2500
_ONE_AT_A_TIME = threading.Lock()  # OCR is memory hungry and the free server is small


class OcrError(ValueError):
    """The scan or photo could not be read."""


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _read(image) -> str:
    image = image.convert("L")
    image.thumbnail((_MAX_SIDE, _MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    try:
        done = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
            input=buffer.getvalue(), capture_output=True, timeout=40, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise OcrError("Could not read this scan or photo") from exc
    return done.stdout.decode("utf-8", errors="replace").strip()


def ocr_image(content: bytes) -> str:
    from PIL import Image, ImageOps

    with _ONE_AT_A_TIME:
        try:
            image = Image.open(io.BytesIO(content))
            if image.width * image.height > 40_000_000:
                raise OcrError("Image is too large")
            image = ImageOps.exif_transpose(image)  # phone photos are often stored sideways
        except OcrError:
            raise
        except Exception as exc:
            raise OcrError("Could not open this image") from exc
        return _read(image)


def ocr_pdf_pages(content: bytes, pages: list[int]) -> dict[int, str]:
    """OCR only the given page numbers (0-based)."""
    import pypdfium2 as pdfium

    if len(pages) > MAX_SCAN_PAGES:
        raise OcrError(f"More than {MAX_SCAN_PAGES} scanned pages in one file")
    with _ONE_AT_A_TIME:
        try:
            document = pdfium.PdfDocument(content)
            result = {}
            for number in pages:
                page = document[number]
                width, height = page.get_size()
                scale = min(200 / 72, _MAX_SIDE / max(width, height, 1))
                result[number] = _read(page.render(scale=scale).to_pil())
            return result
        except OcrError:
            raise
        except Exception as exc:
            raise OcrError("Could not read this scanned PDF") from exc
