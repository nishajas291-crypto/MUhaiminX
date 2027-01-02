"""Read the labels found on real UAE tax invoices (Invoice No, TRN, Grand Total, AED)."""

from __future__ import annotations

import re

# UAE dirham is pegged to the US dollar; policy limits are written in USD
AED_PER_USD = 3.6725
# Currencies the CFO cap can be checked in; anything else goes to the CFO
SUPPORTED_CURRENCIES = ("USD", "AED")

_ID_RE = re.compile(
    r"^[ \t]*(?:tax[ \t]+)?invoice[ \t_\-]*(?:id|no\b\.?|number|#|ref(?:erence)?\b)[ \t]*[:#\-]?[ \t]*(\S*\d\S*)",
    re.IGNORECASE | re.MULTILINE,
)
_TRN_RE = re.compile(
    r"^[ \t]*(?:(?:supplier|seller|vendor)(?:'s)?[ \t]+)?(?:TRN|tax[ \t]+registration[ \t]+(?:no\b\.?|number))"
    r"[ \t]*[:#\-]?[ \t]*(\d{15})\b",
    re.IGNORECASE | re.MULTILINE,
)
_TOTAL_RE = re.compile(
    r"^[ \t]*(?:grand[ \t]+total|total[ \t]+amount(?:[ \t]+(?:due|payable))?|amount[ \t]+(?:due|payable)|"
    r"net[ \t]+payable|total[ \t]+payable|total[ \t]*(?:incl\.?|including)[ \t]*vat|total[ \t]+due|net[ \t]+amount|total|amount|payout)"
    r"(?:[ \t]*\((?:incl|inc\.|including)[^)\n]*\))?"
    r"[ \t]*(?:\((AED|USD)\))?[ \t]*[:\-]?[ \t]*(AED|USD|Dhs?\.?)?[ \t]*([0-9][0-9,]*(?:\.[0-9]+)?)[ \t]*(AED|USD|Dhs?\.?)?"
    # "USD 105,000.00 = AED 385,665.00": the same total, also shown in dirhams
    r"(?:[ \t]*=[ \t]*(?:AED|USD)?[ \t]*[0-9][0-9,]*(?:\.[0-9]+)?)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_NAME_RE = re.compile(
    r"^[ \t]*(?:supplier|seller|vendor)(?:[ \t]+name)?[ \t]*:[ \t]*(\S.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
# Without a "Supplier:" label, a company name printed above the customer block is the sender
_COMPANY_RE = re.compile(
    r"^[ \t]*(\S[^\n:,]{1,60}?[ \t](?:L\.?L\.?C\.?|FZ-?LLC|FZE|FZCO|PJSC))[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_CUSTOMER_RE = re.compile(r"\b(?:invoice to|bill(?:ed)? to|sold to|contract to|ship[- ]to|customer|buyer)\b", re.IGNORECASE)
_CREDIT_NOTE_RE = re.compile(
    r"^[ \t]*(?:tax[ \t]+)?credit[ \t]+(?:note|memo)(?:[ \t]+(?:number|no\.?|date|#).*)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def is_credit_note(text: str) -> bool:
    return bool(_CREDIT_NOTE_RE.search(text))


def to_usd(amount: float, currency: str) -> float:
    return amount / AED_PER_USD if str(currency).upper() == "AED" else amount


def read_labels(text: str) -> dict[str, object]:
    """Return only the fields that were clearly found."""
    fields: dict[str, object] = {}
    if match := _ID_RE.search(text):
        fields["invoice_id"] = match.group(1)
    if match := _TRN_RE.search(text):
        fields["vendor_id"] = f"TRN-{match.group(1)}"
    if match := _NAME_RE.search(text):
        fields["vendor_name"] = match.group(1)
    elif customer := _CUSTOMER_RE.search(text):
        if match := _COMPANY_RE.search(text[: customer.start()]):
            fields["vendor_name"] = match.group(1)
    totals = []
    for match in _TOTAL_RE.finditer(text):
        code = (match.group(1) or match.group(2) or match.group(4) or "").upper().rstrip(".")
        code = "AED" if code.startswith("DH") else code
        totals.append((float(match.group(3).replace(",", "")), code))
    if totals:
        # If several totals disagree, use the largest so a limit is never dodged
        amount, code = max(totals, key=lambda item: item[0])
        fields["amount"] = amount
        currency = code or next((c for _, c in totals if c), "")
        if currency:
            fields["currency"] = currency
    return fields
