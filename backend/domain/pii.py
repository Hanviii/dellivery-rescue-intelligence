"""Small defensive PII scrubber for application logs and model-bound text.

Prefer allowlisted structured context over sending raw customer records. This
scrubber is a backstop, not a substitute for data minimization.
"""
from __future__ import annotations
import re

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d(?:[\s-]?\d){8}(?!\w)")


def mask_pii(text: str) -> str:
    text = _EMAIL.sub("[EMAIL REDACTED]", text)
    return _PHONE.sub("[PHONE REDACTED]", text)


def safe_ndr_context(ndr: dict) -> dict:
    """Return only fields approved for model context; omit customer/address."""
    allowed = (
        "ndr_id", "awb", "brand", "reason_code", "courier_remark",
        "attempt_no", "attempted_at", "payment_mode", "cod_amount", "items",
    )
    result = {key: ndr[key] for key in allowed if key in ndr}
    if isinstance(result.get("courier_remark"), str):
        result["courier_remark"] = mask_pii(result["courier_remark"])
    # Item names/SKUs are not customer contact details, but keep this payload
    # small and never include customer or address objects.
    return result
