"""Split one uploaded file into separate invoice payloads."""

from __future__ import annotations

import csv
import io
import json
import re

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_INVOICES = 500
# "Invoice ID:" at the start of a line begins the next invoice
_INVOICE_START_RE = re.compile(r"^[ \t]*(?:tax[ \t]+)?invoice[ \t_\-]*(?:id|no\b\.?|number|#)[ \t]*[:#\-]?[ \t]*\S*\d", re.IGNORECASE | re.MULTILINE)


class BulkFileError(ValueError):
    """The whole file cannot be read (wrong type, broken, empty or too large)."""


def split_invoices(filename: str, content: bytes) -> list[str]:
    if len(content) > MAX_FILE_BYTES:
        raise BulkFileError("File is larger than 5 MB")
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        items = _split_text(_pdf_text(content))
    elif ext in ("json", "csv", "txt"):
        text = content.decode("utf-8-sig", errors="replace")
        items = {"json": _split_json, "csv": _split_csv, "txt": _split_text}[ext](text)
    else:
        raise BulkFileError("Upload a .pdf, .json, .txt or .csv file")
    if not items:
        raise BulkFileError("No invoices found in the file")
    if len(items) > MAX_INVOICES:
        raise BulkFileError(f"More than {MAX_INVOICES} invoices in one file")
    return items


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


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader  # handles compressed PDFs, which most real ones are

    try:
        reader = PdfReader(io.BytesIO(content))
        parts = []
        for page in reader.pages:
            parts.append(page.extract_text() or "")
            for ref in page.get("/Annots") or []:  # comments can carry hidden instructions
                note = ref.get_object().get("/Contents")
                if note:
                    parts.append(str(note))
    except Exception as exc:
        raise BulkFileError("Could not read this PDF (damaged or password protected)") from exc
    text = "\n".join(parts)
    if not text.strip():
        raise BulkFileError("This PDF has no readable text (a scan or photo). OCR is not supported.")
    return text
