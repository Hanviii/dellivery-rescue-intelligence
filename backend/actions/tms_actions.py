"""Validated TMS actions for the shipment-recovery workflow.

This layer is deliberately separate from intent extraction: an intent is not
customer authorization. Every operational write requires an explicit confirmed
flag supplied by the conversation/application layer.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
import re

from backend.integrations.tms_client import TMSClient


class ActionValidationError(ValueError):
    """Raised when a proposed customer action is incomplete or unsafe."""


class TMSActionService:
    ALLOWED_SLOTS = {"morning", "afternoon", "evening"}

    def __init__(self, tms: TMSClient, *, today: date | None = None):
        self.tms = tms
        self._today = today or date.today

    @staticmethod
    def _require_confirmation(confirmed: bool) -> None:
        if confirmed is not True:
            raise ActionValidationError("Explicit customer confirmation is required before a TMS write")

    @staticmethod
    def _require_awb(awb: str) -> None:
        if not isinstance(awb, str) or not awb.strip():
            raise ActionValidationError("A valid AWB is required")

    def schedule_reattempt(
        self, awb: str, *, delivery_date: str, slot: str, confirmed: bool,
    ) -> dict[str, Any]:
        self._require_awb(awb)
        self._require_confirmation(confirmed)
        try:
            requested = date.fromisoformat(delivery_date)
        except (TypeError, ValueError) as exc:
            raise ActionValidationError("Delivery date must use YYYY-MM-DD") from exc
        today = self._today()
        if requested < today or requested > today + timedelta(days=3):
            raise ActionValidationError("Delivery date must be today through the next three days")
        if requested.weekday() == 6:
            raise ActionValidationError("Sunday delivery is not supported")
        normalized_slot = str(slot).strip().lower()
        if normalized_slot not in self.ALLOWED_SLOTS:
            raise ActionValidationError("Choose morning, afternoon, or evening")
        # The TMS response, not this service, is the authority on whether it
        # accepted the reattempt. Callers must only confirm after this returns.
        return self.tms.schedule_reattempt(awb.strip(), requested.isoformat(), normalized_slot)

    def update_address(
        self, awb: str, *, line1: str, landmark: str, city: str,
        pincode: str, confirmed: bool,
    ) -> dict[str, Any]:
        self._require_awb(awb)
        self._require_confirmation(confirmed)
        values = {"line1": line1, "landmark": landmark, "city": city}
        if any(not isinstance(v, str) or not v.strip() for v in values.values()):
            raise ActionValidationError("House/building, landmark, and city are required")
        pin = str(pincode).strip()
        if not re.fullmatch(r"[1-9][0-9]{5}", pin):
            raise ActionValidationError("Enter a valid 6-digit Indian pincode")
        if not self.validate_pincode(pin):
            raise ActionValidationError("Pincode could not be verified as serviceable; address was not updated")
        return self.tms.update_address(
            awb.strip(), line1=line1.strip(), landmark=landmark.strip(),
            city=city.strip(), pincode=pin,
        )

    def validate_pincode(self, pincode: str) -> bool:
        """Return True only when TMS explicitly confirms serviceability."""
        pin = str(pincode).strip()

        if not re.fullmatch(r"[1-9][0-9]{5}", pin):
            raise ActionValidationError("Enter a valid 6-digit Indian pincode")

        validation = self.tms.check_pincode(pin)
        candidates = [validation]

        if isinstance(validation.get("data"), dict):
            candidates.append(validation["data"])

        flags = [
            item[key]
            for item in candidates
            for key in ("serviceable", "is_serviceable")
            if isinstance(item.get(key), bool)
        ]

        return bool(flags) and all(flags)

    def switch_to_prepaid(self, awb: str, *, confirmed: bool) -> dict[str, Any]:
        self._require_awb(awb)
        self._require_confirmation(confirmed)
        # This endpoint changes the payment mode. It does NOT establish that
        # a payment link was generated or payment was collected.
        return self.tms.switch_to_prepaid(awb.strip())

    def opt_out(self, awb: str) -> dict[str, Any]:
        self._require_awb(awb)
        return self.tms.opt_out(awb.strip())

    @staticmethod
    def refusal_requires_human_review() -> dict[str, str]:
        """Never turn a conversational refusal directly into an RTO write."""
        return {
            "status": "human_takeover",
            "reason": "Customer refusal requires operations review before RTO disposition.",
        }
