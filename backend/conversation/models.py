"""Typed conversation state and intent models."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from enum import StrEnum
from typing import Any

class Intent(StrEnum):
    AFFIRM = "affirm"
    DENY = "deny"
    RESCHEDULE = "reschedule"
    ADDRESS_UPDATE = "address_update"
    PREPAID_ACCEPT = "prepaid_accept"
    REFUSAL = "refusal"
    STOP = "stop"
    ABUSE = "abuse"
    PROVIDE_DETAILS = "provide_details"
    NO_PROMISE = "no_promise"
    REDIRECT = "redirect"
    UNKNOWN = "unknown"

@dataclass(frozen=True)
class ExtractedIntent:
    intent: Intent
    confidence: float
    language: str
    entities: dict[str, Any] = field(default_factory=dict)

@dataclass
class ConversationState:
    conversation_id: str
    awb: str
    ndr: dict[str, Any]
    status: str = "active"
    stage: str = "initial"
    reminder_sent: bool = False
    messages: list[dict[str, str]] = field(default_factory=list)
    collected: dict[str, Any] = field(default_factory=dict)
    last_intent: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
