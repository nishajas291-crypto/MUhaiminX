"""Split one uploaded file into separate invoice payloads."""

from __future__ import annotations

import csv
import io
import json
import re

from .ocr import OcrError, ocr_available, ocr_image, ocr_pdf_pages

IMAGE_TYPES = ("png", "jpg", "jpeg", "webp")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_INVOICES = 500
# "Invoice ID:" at the start of a line begins the next invoice
_INVOICE_START_RE = re.compile(r"^[ \t]*(?:tax[ \t]+)?invoice[ \t_\-]*(?:id|no\b\.?|number|#)[ \t]*[:#\-]?[ \t]*\S*\d", re.IGNORECASE | re.MULTILINE)


class BulkFileError(ValueError):
    """The whole file cannot be read (wrong type, broken, empty or too large)."""


class Invoices(list):
    """The invoice payloads of one file. `scanned` is True when OCR was used."""

    scanned = False


def split_invoices(filename: str, content: bytes) -> Invoices:
    if len(content) > MAX_FILE_BYTES:
        raise BulkFileError("File is larger than 5 MB")
    ext = filename.lower().rsplit(".", 1)[-1]
    scanned = False
    if ext == "pdf":
        text, scanned = _pdf_text(content)
        items = _split_text(text)
    elif ext in IMAGE_TYPES:
        if not ocr_available():
            raise BulkFileError("Photos cannot be read on this server (OCR is not installed)")
        try:
            items, scanned = _split_text(ocr_image(content)), True
        except OcrError as exc:
            raise BulkFileError(str(exc)) from exc
    elif ext in ("json", "csv", "txt"):
        text = content.decode("utf-8-sig", errors="replace")
        items = {"json": _split_json, "csv": _split_csv, "txt": _split_text}[ext](text)
    else:
        raise BulkFileError("Upload a .pdf, .png, .jpg, .webp, .json, .txt or .csv file")
    if not items:
        raise BulkFileError("No invoices found in the file")
    if len(items) > MAX_INVOICES:
        raise BulkFileError(f"More than {MAX_INVOICES} invoices in one file")
    result = Invoices(items)
    result.scanned = scanned
    return result


def _split_json(text: str) -> list[str]:
    """One object = one invoice, array = many. Each keeps its original characters."""
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
    except (ValueError, RecursionError) as exc:
        raise BulkFileError(f"Invalid JSON file: {exc}") from exc
    if not isinstance(parsed, list):
        return [stripped]
    decoder, pos, items = json.JSONDecoder(), 1, []
    for _ in parsed:
        while stripped[pos] in " \t\r\n,":
            pos += 1
        _, end = decoder.raw_decode(stripped, pos)
        items.append(stripped[pos:end])
        pos = end
    return items


def _split_csv(text: str) -> list[str]:
    """Each row = one invoice, converted to a JSON object using the header names."""
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except csv.Error as exc:
        raise BulkFileError(f"Invalid CSV file: {exc}") from exc
    items = []
    for row in rows:
        invoice: dict[str, object] = {}
        for key, value in row.items():
            if key is None:  # extra cells beyond the header are still inspected
                invoice["extra_cells"] = value
                continue
            name = key.strip().lower().replace(" ", "_")
            if value in (None, ""):
                continue
            if name == "amount" and re.fullmatch(r"\s*\d[\d,]*(\.\d+)?\s*", value):
                invoice[name] = float(value.replace(",", ""))
            else:
                invoice[name] = value
        if invoice:
            items.append(json.dumps(invoice, ensure_ascii=False))
    return items


def _split_text(text: str) -> list[str]:
    starts = [m.start() for m in _INVOICE_START_RE.finditer(text)]
    if len(starts) <= 1:
        return [text.strip()] if text.strip() else []
    starts[0] = 0  # text above the first "Invoice ID:" stays with invoice 1, so nothing goes unchecked
    return [text[a:b].strip() for a, b in zip(starts, starts[1:] + [len(text)])]


def _pdf_text(content: bytes) -> tuple[str, bool]:
    """Return the PDF's text, and whether any page had to be read with OCR."""
    from pypdf import PdfReader  # handles compressed PDFs, which most real ones are

    try:
        reader = PdfReader(io.BytesIO(content))
        pages, notes, scans = [], [], []
        for number, page in enumerate(reader.pages):
            pages.append(page.extract_text() or "")
            if not pages[-1].strip() and page.images:  # a picture of a page, not text
                scans.append(number)
            for ref in page.get("/Annots") or []:  # comments can carry hidden instructions
                note = ref.get_object().get("/Contents")
                if note:
                    notes.append(str(note))
    except Exception as exc:
        raise BulkFileError("Could not read this PDF (damaged or password protected)") from exc
    used_ocr = False
    if scans and ocr_available():
        try:
            for number, text in ocr_pdf_pages(content, scans).items():
                pages[number] = text
                used_ocr = True
        except OcrError as exc:
            raise BulkFileError(str(exc)) from exc
    text = "\n".join(pages + notes)
    if not text.strip():
        raise BulkFileError("This PDF has no readable text. Try a clearer scan.")
    return text, used_ocr
