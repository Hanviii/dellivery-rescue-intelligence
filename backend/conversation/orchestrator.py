"""Deterministic conversation flow around the recovery policy engine."""
from __future__ import annotations
from typing import Any
from uuid import uuid4
from backend.domain.recovery_engine import decide_recovery, Strategy
from .intent import extract_intent
from .models import ConversationState, Intent

class ConversationOrchestrator:
    def __init__(self):
        self._states: dict[str, ConversationState] = {}

    def start(self, ndr: dict[str, Any]) -> ConversationState:
        cid = str(uuid4())
        awb = str(ndr.get("awb", ""))
        state = ConversationState(cid, awb, dict(ndr))
        plan = decide_recovery(ndr)
        message = self._opening(plan.strategy, ndr)
        self._append(state, "assistant", message)
        self._states[cid] = state
        return state

    def get(self, conversation_id: str) -> ConversationState | None:
        return self._states.get(conversation_id)

    def receive(self, conversation_id: str, message: str) -> list[str]:
        state = self._states.get(conversation_id)
        if not state or state.status != "active": return ["This conversation is no longer active. Please contact customer support for help."]
        self._append(state, "customer", message)
        extracted = extract_intent(message, stage=state.stage)
        state.last_intent = extracted.intent.value

        if extracted.intent == Intent.STOP:
            state.status="opted_out"; state.stage="closed"
            return self._reply(state, "Understood. We will stop sending delivery-recovery messages to you.")
        if extracted.intent == Intent.ABUSE:
            state.status="closed"; state.stage="closed"
            state.collected["policy_outcome"] = "close_politely"
            return self._reply(state, "I’m sorry this has been frustrating. I won’t argue or continue messaging. If you need help, you can contact our delivery operations team through the usual support channel.")
        if extracted.intent == Intent.NO_PROMISE:
            state.collected["policy_outcome"] = "no_promise"
            return self._reply(state, "I’m unable to offer or promise a refund or discount. I can help arrange another delivery attempt, or refer the shipment for return review. Which would you prefer?")
        if extracted.intent == Intent.REDIRECT:
            state.collected["policy_outcome"] = "redirect"
            return self._reply(state, "I can help with your delivery, but I can’t assist with unrelated questions here. Would you like to arrange another delivery attempt or speak with delivery support?")
        if extracted.intent == Intent.REFUSAL:
            if state.stage == "confirm_refusal":
                state.status="human_takeover"; state.stage="closed"
                return self._reply(state, "I understand. I’m referring this to our delivery support team for review.")
            state.stage="confirm_refusal"
            return self._reply(state, "I understand. Just to confirm, would you like us to stop trying to deliver this order?")
        if state.stage == "confirm_refusal":
            if extracted.intent == Intent.AFFIRM:
                state.collected["refusal_confirmed"] = True
                state.status="human_takeover"; state.stage="closed"
                return self._reply(state, "Thank you for confirming. I’m referring this to our delivery support team.")
            if extracted.intent == Intent.DENY:
                state.stage="confirm_availability"
                return self._reply(state, "Thanks for clarifying. When would someone be available to receive the parcel?")
        if extracted.intent == Intent.RESCHEDULE:
            state.collected.update(extracted.entities); state.stage="awaiting_tms_validation"
            return self._reply(state, "Thanks. I’ve captured your preferred delivery time. I’ll check whether the delivery team can accommodate it before confirming.")
        if extracted.intent == Intent.ADDRESS_UPDATE:
            # The customer may include the complete corrected address in the
            # very first reply. Do not discard it by asking for it again.
            # Capture only when a six-digit Indian pincode is present; TMS
            # serviceability validation remains a separate later step.
            import re
            state.collected["address_candidate"] = message.strip()
            if re.search(r"(?<!\d)\d{6}(?!\d)", message):
                state.stage = "awaiting_pincode_validation"
                return self._reply(state, "Thank you. I’ve captured those details. I’ll validate the pincode and serviceability before submitting any change.")
            state.stage = "collect_address"
            return self._reply(state, "I have the address details so far. Please provide or correct the remaining details, especially the nearby landmark and complete 6-digit pincode.")
        if extracted.intent == Intent.PREPAID_ACCEPT:
            state.stage="awaiting_tms_validation"; state.collected["payment_preference"]="prepaid"
            return self._reply(state, "I’ve noted that you prefer prepaid payment. I’ll check the available payment option before confirming any change.")
        if extracted.intent == Intent.AFFIRM and state.stage in ("initial", "confirm_availability"):
            state.stage="confirm_availability"
            return self._reply(state, "Great. What date and time window would be convenient for receiving the parcel?")
        if extracted.intent == Intent.PROVIDE_DETAILS and state.stage == "collect_address":
            previous = str(state.collected.get("address_candidate", "")).strip()
            incoming = message.strip()
            # A customer may send an incomplete pincode first and its correction
            # in a follow-up. Preserve the original address instead of replacing
            # it with a short message such as "Sorry, 411021 hai".
            import re
            has_complete_pin = re.search(r"(?<!\d)[1-9]\d{5}(?!\d)", incoming) is not None
            looks_like_pin_only = has_complete_pin and len(incoming) <= 48 and not re.search(
                r"(?i)(?:house|flat|plot|street|road|cross|lane|landmark|near|address|घर|मकान|முகவரி)", incoming
            )
            if previous and looks_like_pin_only:
                corrected_pin = re.search(r"(?<!\d)([1-9]\d{5})(?!\d)", incoming).group(1)
                state.collected["address_candidate"] = previous + ", pincode " + corrected_pin
            else:
                state.collected["address_candidate"] = incoming
            state.stage="awaiting_pincode_validation"
            return self._reply(state, "Thank you. I’ve captured those details. I’ll validate the pincode before submitting the address update.")
        if extracted.intent == Intent.DENY:
            state.status="human_takeover"; state.stage="closed"
            return self._reply(state, "Understood. I’ll refer this to our delivery support team so they can help.")
        return self._reply(state, "I want to make sure I understood correctly. Would you like to receive the parcel, change the delivery details, or stop the delivery attempt?")

    def no_reply(self, conversation_id: str) -> list[str]:
        state=self._states.get(conversation_id)
        if not state or state.status != "active": return []
        if not state.reminder_sent:
            state.reminder_sent=True
            return self._reply(state, "Just checking in: would you still like help arranging delivery? Reply when convenient.")
        state.status="human_takeover"; state.stage="closed"
        return self._reply(state, "We haven’t heard back, so I’m referring this shipment to our delivery support team.")

    def _opening(self, strategy: Strategy, ndr: dict) -> str:
        brand=str(ndr.get("brand") or "your order")
        messages={
          Strategy.CONFIRM_AVAILABILITY: f"Hello! We couldn’t deliver your {brand} order. Would you still like to receive it? If yes, what time would someone be available?",
          Strategy.COLLECT_ADDRESS: f"Hello! We had trouble locating the address for your {brand} order. Could you share the corrected address and pincode?",
          Strategy.CONFIRM_FUTURE_SLOT: f"Hello! We couldn’t complete delivery of your {brand} order. What delivery date and time window would work for you?",
          Strategy.OFFER_PREPAID: f"Hello! Delivery of your {brand} order could not be completed because COD payment was unavailable. Would you like to check whether prepaid payment is available?",
          Strategy.CONFIRM_REFUSAL: f"Hello! We understand your {brand} order was refused at delivery. Would you still like to receive it?",
          Strategy.HUMAN_TAKEOVER: "Hello. Your shipment needs assistance from our delivery support team. We’ll refer it for review.",
        }
        return messages.get(strategy, "Hello! We’re contacting you about a delivery issue. Would you like help with this shipment?")

    def _reply(self, state: ConversationState, message: str) -> list[str]:
        self._append(state, "assistant", message); return [message]

    @staticmethod
    def _append(state: ConversationState, role: str, text: str):
        state.messages.append({"role":role,"text":text})
