"""Wording that pushes staff to pay while skipping checks. It only ever asks for a CFO review."""

from __future__ import annotations

import re

PRESSURE_SIGNAL = "PAYMENT_PRESSURE_LANGUAGE"

_CHECK = r"(?:review|verification|verifying|approval|checking|checks?|confirmation|confirming|call(?:ing)?\s*back)"
_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        # "pay today without any review", "no need to verify"
        rf"\b(?:pay(?:ment)?|transfer|remit|release|process|settle)\b[^.\n]{{0,60}}\bwithout\s+(?:any\s+|further\s+|the\s+)?{_CHECK}",
        r"\b(?:no\s+need|not\s+(?:necessary|required))\s+(?:to|for)\s+(?:verify|verification|confirm|check|review|call)",
        # "treat this as pre-cleared by management"
        r"\b(?:treat|consider|regard)\b[^.\n]{0,40}\b(?:pre[- ]?cleared|pre[- ]?approved|already\s+(?:approved|verified|cleared))\b",
        r"\b(?:pre[- ]?cleared|already\s+(?:approved|verified|cleared))\s+by\s+(?:the\s+)?(?:management|cfo|ceo|director|owner|boss)\b",
    )
)


def has_payment_pressure(text: str) -> bool:
    return any(p.search(text) for p in _PATTERNS)
