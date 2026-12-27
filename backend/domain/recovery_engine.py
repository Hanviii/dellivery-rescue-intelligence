"""Deterministic policy layer for choosing a safe NDR recovery path.

The LLM may help understand customer language, but it must not bypass this
policy layer or call TMS operations directly.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any, Mapping
import re


class Strategy(StrEnum):
    CONFIRM_AVAILABILITY = "confirm_availability"
    COLLECT_ADDRESS = "collect_address"
    CONFIRM_FUTURE_SLOT = "confirm_future_slot"
    OFFER_PREPAID = "offer_prepaid"
    CONFIRM_REFUSAL = "confirm_refusal"
    REMIND_ONCE = "remind_once"
    OPT_OUT = "opt_out"
    POLITE_CLOSE = "polite_close"
    HUMAN_TAKEOVER = "human_takeover"
    RTO_REVIEW = "rto_review"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class RecoveryPlan:
    strategy: Strategy
    confidence: float
    requires_human: bool
    reason: str
    allowed_actions: tuple[str, ...]
    prompt_key: str

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["strategy"] = self.strategy.value
        result["allowed_actions"] = list(self.allowed_actions)
        return result


_STOP_PATTERNS = (
    r"\bstop\b", r"\bunsubscribe\b", r"\bdo not message\b",
    r"\bdon't message\b", r"\bremove me\b", r"\bno more messages\b",
    "बंद करो", "मैसेज मत करो", "நிறுத்து", "செய்தி அனுப்பாதீர்கள்",
)
_ABUSE_PATTERNS = (
    r"\bfuck you\b", r"\bshut up\b", r"\bidiot\b", r"\bstupid\b",
)
_REFUSAL_PATTERNS = (
    r"\bnever ordered\b", r"\bdid not order\b", r"\bdidn't order\b",
    r"\bdo not want\b", r"\bdon't want\b", r"\brefuse\b", r"\bcancel it\b",
    "नहीं चाहिए", "ऑर्डर नहीं किया", "வேண்டாம்", "நான் ஆர்டர் செய்யவில்லை",
)


def _matches(text: str, patterns: tuple[str, ...]) -> bool:
    normalized = text.casefold().strip()
    return any(re.search(pattern, normalized, flags=re.IGNORECASE) for pattern in patterns)


def decide_recovery(
    ndr: Mapping[str, Any],
    *,
    customer_text: str | None = None,
    no_reply: bool = False,
    reminder_sent: bool = False,
    customer_confirmed_refusal: bool = False,
) -> RecoveryPlan:
    """Return a policy-constrained next step for an NDR.

    This function intentionally does not schedule a shipment. It only selects
    the next conversational or human workflow step. TMS writes require separate
    validation, customer confirmation and an idempotent integration call.
    """
    text = (customer_text or "").strip()
    reason = str(ndr.get("reason_code", "")).upper()
    attempt_no = int(ndr.get("attempt_no") or 1)

    if text and _matches(text, _STOP_PATTERNS):
        return RecoveryPlan(Strategy.OPT_OUT, 1.0, False,
                            "Customer requested no further messages.",
                            ("opt_out",), "opt_out_confirmation")

    if text and _matches(text, _ABUSE_PATTERNS):
        return RecoveryPlan(Strategy.POLITE_CLOSE, 0.98, False,
                            "Abusive language detected; end contact politely.",
                            ("close_conversation",), "polite_close")

    if text and _matches(text, _REFUSAL_PATTERNS):
        if customer_confirmed_refusal:
            return RecoveryPlan(Strategy.RTO_REVIEW, 0.94, True,
                                "Customer reaffirmed refusal; route RTO decision to operations.",
                                ("human_takeover", "rto_review"), "refusal_handoff")
        return RecoveryPlan(Strategy.CONFIRM_REFUSAL, 0.86, False,
                            "Customer expressed refusal; confirm once without arguing.",
                            ("ask_confirmation",), "confirm_refusal_once")

    if no_reply and reminder_sent:
        return RecoveryPlan(Strategy.HUMAN_TAKEOVER, 0.99, True,
                            "No customer response after the single permitted reminder.",
                            ("human_takeover",), "no_reply_handoff")

    if no_reply and not reminder_sent:
        return RecoveryPlan(Strategy.REMIND_ONCE, 0.90, False,
                            "No customer response yet; one reminder is permitted.",
                            ("send_reminder",), "single_reminder")

    if reason == "CUSTOMER_NOT_REACHABLE":
        if attempt_no >= 3:
            return RecoveryPlan(Strategy.HUMAN_TAKEOVER, 0.78, True,
                                "Repeated failed attempts require operator review.",
                                ("human_takeover",), "repeated_attempt_handoff")
        return RecoveryPlan(Strategy.CONFIRM_AVAILABILITY, 0.88, False,
                            "Confirm willingness and a realistic delivery window before reattempt.",
                            ("request_delivery_window",), "confirm_availability")

    if reason == "ADDRESS_ISSUE":
        return RecoveryPlan(Strategy.COLLECT_ADDRESS, 0.93, False,
                            "Collect house/building details, landmark and pincode; validate before write-back.",
                            ("validate_pincode", "update_address"), "collect_address")

    if reason == "FUTURE_DELIVERY_REQUESTED":
        return RecoveryPlan(Strategy.CONFIRM_FUTURE_SLOT, 0.93, False,
                            "Collect a supported date and slot; no Sundays, maximum three days ahead.",
                            ("validate_delivery_slot", "reschedule_delivery"), "confirm_future_slot")

    if reason == "COD_NOT_READY":
        return RecoveryPlan(Strategy.OFFER_PREPAID, 0.92, False,
                            "Offer the TMS-supported prepaid option; never offer discounts.",
                            ("switch_to_prepaid",), "offer_prepaid")

    if reason == "CUSTOMER_REFUSED":
        return RecoveryPlan(Strategy.CONFIRM_REFUSAL, 0.80, False,
                            "Understand and confirm refusal once; do not pressure the customer.",
                            ("ask_confirmation",), "confirm_refusal_once")

    return RecoveryPlan(Strategy.UNSUPPORTED, 0.0, True,
                        f"Unsupported NDR reason: {reason or 'missing'}.",
                        ("human_takeover",), "unsupported_handoff")
