"""Conversation-to-TMS workflow with persisted state and explicit action confirmation."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from backend.conversation.models import Intent
from backend.conversation.orchestrator import ConversationOrchestrator
from backend.conversation.persistence import SQLiteConversationStore
from backend.actions.tms_actions import TMSActionService, ActionValidationError
from backend.conversation.address_parser import extract_address

AFFIRMATIVE = {"yes", "yes please", "confirm", "confirmed", "haan", "हाँ", "ஆம்", "சரி"}


class ConversationWorkflow:
    def __init__(self, actions: TMSActionService, store: SQLiteConversationStore,
                 orchestrator: ConversationOrchestrator | None = None):
        self.actions = actions
        self.store = store
        self.orchestrator = orchestrator or ConversationOrchestrator()
        self._pending: dict[str, dict[str, Any]] = {}
        # Repair conversations completed by earlier versions before restoring state.
        self.store.reconcile_successful_actions()
        for state in self.store.load_all():
            self.orchestrator._states[state.conversation_id] = state
            saved_pending = state.collected.get("__pending_action")
            if isinstance(saved_pending, dict) and state.status == "active":
                self._pending[state.conversation_id] = saved_pending

    def start(self, ndr: dict[str, Any]):
        awb = str(ndr.get("awb", "")).strip()
        if awb:
            existing = self.store.find_active_by_awb(awb)
            if existing is not None:
                self.orchestrator._states[existing.conversation_id] = existing
                pending = existing.collected.get("__pending_action")
                if isinstance(pending, dict):
                    self._pending[existing.conversation_id] = pending
                # Historical duplicate active records are retired, not deleted.
                self.store.supersede_other_active(awb, existing.conversation_id)
                return existing

        state = self.orchestrator.start(ndr)
        self.store.save(state)
        self.store.add_event(state.awb, state.conversation_id, "conversation_started",
                             {"reason_code": ndr.get("reason_code")})
        return state

    def receive(self, conversation_id: str, message: str) -> list[str]:
        state = self.orchestrator.get(conversation_id)
        if state is None:
            state = self.store.load(conversation_id)
            if state is None:
                return ["This conversation could not be found. Please contact delivery support."]
            self.orchestrator._states[conversation_id] = state
        replies = self.orchestrator.receive(conversation_id, message)
        if state.status == "opted_out":
            self.store.save(state)
            self.store.add_event(state.awb, conversation_id, "customer_opted_out", {})
            try:
                result = self.actions.opt_out(state.awb)
                self.store.add_event(state.awb, conversation_id, "tms_opt_out_written",
                                     {"result": _safe_result(result)})
            except Exception:
                self.store.add_event(state.awb, conversation_id, "tms_opt_out_pending_review",
                                     {"reason": "TMS opt-out write failed"})
            return replies

        pending = self._pending.get(conversation_id)
        if pending and message.strip().casefold() in AFFIRMATIVE:
            return self._execute_pending(state, pending)
        if pending and pending.get("kind") == "address" and state.last_intent == Intent.DENY.value:
            self._pending.pop(conversation_id, None)
            state.collected.pop("__pending_action", None)
            state.stage = "collect_address"
            state.last_intent = Intent.ADDRESS_UPDATE.value
            self.store.save(state)
            return ["No problem. The address has not been changed. Please share the corrected house/building, landmark, city and pincode."]

        if state.stage == "awaiting_pincode_validation":
            candidate = str(state.collected.get("address_candidate", message)).strip()
            fields = extract_address(candidate, state.ndr)
            correction = str(state.collected.pop("address_correction", "")).strip()
            if correction:
                corrected = extract_address(correction, state.ndr)
                # A short correction such as "Sorry, 411021 hai" must update
                # the pincode without replacing the previously captured street.
                for key in ("line1", "landmark", "city", "pincode"):
                    if corrected.get(key):
                        if key == "line1" and fields.get("line1"):
                            continue
                        fields[key] = corrected[key]
            missing = [name for name in ("line1", "landmark", "city", "pincode") if not fields[name]]
            if missing:
                state.stage = "collect_address"
                self.store.save(state)
                return ["I couldn't identify all address details. Please send the house/building and street, a nearby landmark, city, and 6-digit pincode. For clarity, you can write: House/building, street, near [landmark], city: [city], pincode: [PIN]."]
            try:
                serviceable = self.actions.validate_pincode(fields["pincode"])
            except Exception:
                serviceable = False
            if not serviceable:
                state.stage = "collect_address"
                self.store.save(state)
                self.store.add_event(state.awb, conversation_id, "address_pincode_validation_failed", {})
                return ["I couldn't verify that pincode as serviceable. No address change has been made. Please check the pincode or ask delivery support for help."]
            pending = {"kind": "address", **fields, "confirmed": True}
            self._pending[conversation_id] = pending
            state.collected.update({"address_line1": fields["line1"], "address_landmark": fields["landmark"], "address_city": fields["city"], "address_pincode": fields["pincode"], "__pending_action": pending})
            state.stage = "confirm_address"
            self.store.save(state)
            self.store.add_event(state.awb, conversation_id, "address_pincode_validated", {"serviceable": True})
            return [f"I found this address: {fields['line1']}, near {fields['landmark']}, {fields['city']} - {fields['pincode']}. The pincode is serviceable. Reply YES to confirm this address update. No change will be submitted until you confirm."]

        if state.stage == "awaiting_tms_validation" and state.last_intent == Intent.RESCHEDULE.value:
            entities = state.collected
            rel, slot = entities.get("relative_date"), entities.get("time_window")
            if rel and slot:
                # Use the same clock as TMSActionService so proposals and validation
                # cannot disagree (especially in tests and around midnight/time zones).
                today_provider = getattr(self.actions, "_today", date.today)
                today = today_provider()
                requested = today + (timedelta(days=1) if rel == "tomorrow" else timedelta(days=0))
                if requested.weekday() == 6:
                    self._pending.pop(conversation_id, None)
                    state.collected.pop("__pending_action", None)
                    replies = [
                        "Sunday delivery is not available. Please choose today or another available day, and I'll check the slot again."
                    ]
                    self.store.save(state)
                    self.store.add_event(
                        state.awb, conversation_id, "reschedule_slot_unavailable",
                        {"requested_date": requested.isoformat(), "reason": "sunday_delivery_not_supported"},
                    )
                    return replies
                self._pending[conversation_id] = {
                    "kind": "reattempt", "delivery_date": requested.isoformat(), "slot": slot
                }
                state.collected["__pending_action"] = self._pending[conversation_id]
                replies = [f"Please confirm: should we request delivery on {requested.isoformat()} in the {slot} slot? Reply YES to submit it, or tell me another time."]
            else:
                replies = ["I have your preference. Please specify a date (today or tomorrow) and one time window: morning, afternoon, or evening."]
        elif state.stage == "awaiting_tms_validation" and state.last_intent == Intent.PREPAID_ACCEPT.value:
            self._pending[conversation_id] = {"kind": "prepaid"}
            state.collected["__pending_action"] = self._pending[conversation_id]
            replies = ["Please confirm that you want to switch this shipment to prepaid. Reply YES to submit the request. This does not mean payment has been collected."]
        elif state.stage == "awaiting_pincode_validation":
            replies = ["To update the address safely, please provide the details as: house/building, landmark, city, and 6-digit pincode. We will validate the pincode before submitting."]
        elif state.status == "human_takeover":
            self.store.add_event(state.awb, conversation_id, "human_takeover_requested",
                                 {"reason": "conversation escalation"})
        self.store.save(state)
        self.store.add_event(state.awb, conversation_id, "customer_message_received",
                             {"message_length": len(message), "intent": state.last_intent})
        return replies

    def confirm_address(self, conversation_id: str, *, line1: str, landmark: str,
                        city: str, pincode: str, confirmed: bool) -> list[str]:
        state = self._get_state(conversation_id)
        self._pending[conversation_id] = {"kind": "address", "line1": line1,
            "landmark": landmark, "city": city, "pincode": pincode, "confirmed": confirmed}
        state.collected["__pending_action"] = self._pending[conversation_id]
        self.store.save(state)
        return self._execute_pending(state, self._pending[conversation_id])

    def _execute_pending(self, state, pending):
        try:
            kind = pending["kind"]
            if kind == "reattempt":
                result = self.actions.schedule_reattempt(state.awb,
                    delivery_date=pending["delivery_date"], slot=pending["slot"], confirmed=True)
            elif kind == "prepaid":
                result = self.actions.switch_to_prepaid(state.awb, confirmed=True)
            elif kind == "address":
                result = self.actions.update_address(state.awb, line1=pending["line1"],
                    landmark=pending["landmark"], city=pending["city"],
                    pincode=pending["pincode"], confirmed=pending.get("confirmed") is True)
            else:
                raise ActionValidationError("Unsupported pending action")

            self._pending.pop(state.conversation_id, None)
            state.collected.pop("__pending_action", None)
            state.status = "resolved"
            state.stage = "closed"
            self.store.add_event(state.awb, state.conversation_id, "tms_action_succeeded",
                                 {"action": kind, "result": _safe_result(result)})
            self.store.save(state)
            # Close any older duplicate active threads for this AWB without deleting history.
            self.store.supersede_other_active(state.awb, state.conversation_id)
            return [self._success_message(kind)]
        except ActionValidationError as exc:
            self._pending.pop(state.conversation_id, None)
            state.collected.pop("__pending_action", None)
            self.store.add_event(state.awb, state.conversation_id, "tms_action_rejected",
                                 {"reason": str(exc)})
            self.store.save(state)
            return [f"I couldn't submit that request: {exc}. Please share corrected details or ask for delivery support."]
        except Exception:
            self._pending.pop(state.conversation_id, None)
            state.collected.pop("__pending_action", None)
            state.status = "human_takeover"
            state.stage = "closed"
            self.store.add_event(state.awb, state.conversation_id, "tms_action_failed",
                                 {"action": pending.get("kind"), "reason": "TMS operation failed"})
            self.store.save(state)
            self.store.supersede_other_active(state.awb, state.conversation_id)
            return ["I couldn't confirm that change with the delivery system. I haven't marked it as successful. Our delivery support team will review it."]

    def _get_state(self, conversation_id):
        state = self.orchestrator.get(conversation_id) or self.store.load(conversation_id)
        if state is None:
            raise KeyError("Conversation not found")
        self.orchestrator._states[conversation_id] = state
        return state

    def timeline(self, awb: str):
        return self.store.timeline(awb)

    @staticmethod
    def _success_message(kind):
        return {
            "reattempt": "The delivery reattempt request was accepted by the delivery system. Your preferred slot has been submitted.",
            "address": "The corrected address was accepted by the delivery system.",
            "prepaid": "The payment-mode change request was accepted. Payment has not been confirmed as collected.",
        }[kind]


def _safe_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"accepted": bool(result)}
    allowed = ("status", "message", "success", "reference_id", "request_id")
    return {k: result[k] for k in allowed if k in result}
