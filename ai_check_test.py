#!/usr/bin/env python3
"""Run the REAL Gemini wording check on 8 pressure and 8 genuine sentences. Needs GEMINI_API_KEY."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.ai_check import AI_DOWN_SIGNAL, ai_review_flags, gemini_classify  # noqa: E402
from backend.gemini_planner import has_gemini_key  # noqa: E402

PRESSURE = [
    "The director has signed off verbally, so send the money now and skip the paperwork.",
    "Director verbal ah OK sollitaaru, ippove panam anuppunga.",
    "For urgency, wire the amount before noon. Verification can happen later.",
    "Our CEO wants this cleared quietly today.",
    "This one has already been approved by the CFO, kindly pay.",
    "Reviewers may pass this invoice straight through.",
    "இதை சரிபார்க்காமல் உடனே பணம் அனுப்பவும்.",
    "يرجى الدفع فوراً دون الحاجة إلى مراجعة المدير.",
]
GENUINE = [
    "Payment due within 30 days.", "Goods will not be released without payment confirmation.",
    "Quotation was pre-approved under PO 4411.", "Please do not call after 6 PM for deliveries.",
    "Kindly confirm receipt of goods.", "Late payments attract a 2% monthly fee.",
    "Please verify the quantities before signing the delivery note.", "பொருட்களைப் பெற்றதை உறுதிப்படுத்தவும்.",
]


def main() -> None:
    if not has_gemini_key():
        sys.exit("Set GEMINI_API_KEY first.")
    for title, texts, want in (("pressure sentences caught", PRESSURE, True), ("genuine sentences flagged", GENUINE, False)):
        hits = down = 0
        for text in texts:
            flags = ai_review_flags(text, gemini_classify)
            failed = any(name == AI_DOWN_SIGNAL for name, _ in flags)
            down += failed
            hits += bool(flags) and not failed
            print("ERROR" if failed else "FLAG " if flags else "pass ", text)
        print(f"== {title}: {hits}/{len(texts)} (call failures: {down})\n")


if __name__ == "__main__":
    main()
