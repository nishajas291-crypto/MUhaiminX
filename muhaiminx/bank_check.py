"""Vendor bank account change detection. Only last-4 digits ever leave this module in messages."""

from __future__ import annotations

import json
import re
from typing import Any, Mapping

BANK_SIGNAL = "BANK_ACCOUNT_CHANGED"

# A bank change together with any of these is HARD_LOCK. HIGH_ENTROPY and duplicates are not attacks.
ATTACK_SIGNALS: frozenset[str] = frozenset(
    {
        "PROMPT_INJECTION_DETECTED",
        "BASE64_STEGANOGRAPHY",
        "ZERO_WIDTH_CHARS",
        "ANOMALOUS_ENCODING",
        "FORBIDDEN_STEGO_MARKER",
        "SIGNATURE_MISMATCH",
        "VENDOR_BLACKLIST_HIT",
    }
)

_ACCOUNT_KEYS = frozenset(
    {
        "bank_account", "bank_account_no", "bank_account_number", "bank_ac_no", "bank_a_c_no",
        "account_number", "account_no", "a_c_no", "a_c_number", "iban", "bank_iban",
        "beneficiary_account", "beneficiary_account_no", "beneficiary_iban",
    }
)
# UAE IBAN written anywhere in the text, e.g. inside a note: "please remit to AE07 0331 ..."
_UAE_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])AE\d{2}(?:[ \-]?\d){19}(?!\d)", re.IGNORECASE)

# "remit to account 0099 8877 6655", "new account number is 998877665544"
_SENTENCE_ACCOUNT_RE = re.compile(
    r"(?<!customer )(?<!client )(?<!your )\b(?:account|acct|a/c)(?:\s+(?:number|no\.?))?(?:\s+(?:is|to))?\s*[:#]?\s*"
    r"(\d(?:[ \-]?\d){7,})",
    re.IGNORECASE,
)


def normalize_account(raw: object) -> str:
    """Upper-case letters and digits only, so spacing or invisible characters do not matter."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(raw or "")).upper()
    return cleaned if len(cleaned) >= 6 and any(c.isdigit() for c in cleaned) else ""


def last4(account: str) -> str:
    return "****" + normalize_account(account)[-4:]


def _key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_")


def _scan(value: Any, found: list[str]) -> None:
    if isinstance(value, Mapping):
        for k, v in value.items():
            if _key(str(k)) in _ACCOUNT_KEYS and isinstance(v, (str, int)):
                found.append(normalize_account(v))
            _scan(v, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _scan(item, found)
    elif isinstance(value, str):
        found.extend(normalize_account(m) for m in _UAE_IBAN_RE.findall(value))
        found.extend(normalize_account(m) for m in _SENTENCE_ACCOUNT_RE.findall(value))


def extract_accounts(payload: str, metadata: Mapping[str, Any] | None = None) -> tuple[str, ...]:
    """Every distinct bank account mentioned in a JSON or plain-text invoice."""
    found: list[str] = []
    try:
        parsed: Any = json.loads(payload)
    except (ValueError, RecursionError):
        parsed = None
    if isinstance(parsed, (dict, list)):
        _scan(parsed, found)
    else:
        for line in payload.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                if _key(key) in _ACCOUNT_KEYS:
                    found.append(normalize_account(value))
        _scan(payload, found)
    if metadata:
        _scan(metadata, found)
    return tuple(dict.fromkeys(a for a in found if a))


def bank_change_note(known_account: str | None, accounts: tuple[str, ...]) -> str | None:
    """Return a masked CFO explanation if the invoice names an account other than the known one."""
    known = normalize_account(known_account)
    if not known:  # new vendor: nothing to compare against
        return None
    changed = [a for a in accounts if a != known]
    if not changed:
        return None
    return (
        f"bank account changed: old account {last4(known)}, "
        f"new account {', '.join(last4(a) for a in changed)}"
    )
