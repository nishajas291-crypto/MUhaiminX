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
    r"[ \t]*(?:\((AED|USD)\))?[ \t]*[:\-]?[ \t]*(AED|USD|Dhs?\.?)?[ \t]*([0-9][0-9,]*(?:\.[0-9]+)?)[ \t]*(AED|USD|Dhs?\.?)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_NAME_RE = re.compile(
    r"^[ \t]*(?:supplier|seller|vendor)(?:[ \t]+name)?[ \t]*:[ \t]*(\S.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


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
