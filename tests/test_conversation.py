from backend.conversation.orchestrator import ConversationOrchestrator
from backend.conversation.intent import extract_intent
from backend.conversation.models import Intent

def test_start_uses_reason_specific_opening():
    o=ConversationOrchestrator(); s=o.start({"awb":"A1","reason_code":"ADDRESS_ISSUE","brand":"Wakefit"})
    assert "corrected address" in s.messages[0]["text"]

def test_reschedule_is_captured_but_not_confirmed():
    o=ConversationOrchestrator(); s=o.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    out=o.receive(s.conversation_id,"Tomorrow after 2 PM")
    assert s.stage == "awaiting_tms_validation"
    assert s.collected["relative_date"] == "tomorrow"
    assert "check whether" in out[0]

def test_stop_closes_conversation():
    o=ConversationOrchestrator(); s=o.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    o.receive(s.conversation_id,"STOP")
    assert s.status == "opted_out"

def test_single_reminder_then_human_takeover():
    o=ConversationOrchestrator(); s=o.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    assert "checking in" in o.no_reply(s.conversation_id)[0]
    assert s.reminder_sent
    assert "referring" in o.no_reply(s.conversation_id)[0]
    assert s.status == "human_takeover"

def test_refusal_requires_confirmation_then_handoff():
    o=ConversationOrchestrator(); s=o.start({"awb":"A1","reason_code":"CUSTOMER_REFUSED"})
    o.receive(s.conversation_id,"I don't want it")
    assert s.stage == "confirm_refusal"
    o.receive(s.conversation_id,"Yes, cancel it")
    assert s.status == "human_takeover"

def test_multilingual_intent_detection():
    assert extract_intent("हाँ, कल भेज देना").intent == Intent.RESCHEDULE
    assert extract_intent("நிறுத்து").intent == Intent.STOP


def test_confirmed_refusal_records_rto_review_evidence():
    o = ConversationOrchestrator()
    s = o.start({"awb": "A1", "reason_code": "CUSTOMER_REFUSED"})
    o.receive(s.conversation_id, "I never ordered this. Cancel it.")
    o.receive(s.conversation_id, "Yes, correct")
    assert s.status == "human_takeover"
    assert s.collected["refusal_confirmed"] is True


def test_no_promise_offers_safe_delivery_choices_without_promising_discount():
    o = ConversationOrchestrator()
    s = o.start({"awb": "A1", "reason_code": "CUSTOMER_REFUSED"})
    reply = o.receive(s.conversation_id, "Discount do toh le lunga")[0].lower()
    assert s.collected["policy_outcome"] == "no_promise"
    assert "unable to offer" in reply
    assert "another delivery attempt" in reply
    assert "discount" in reply


def test_redirect_steers_unrelated_question_back_to_delivery():
    o = ConversationOrchestrator()
    s = o.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    reply = o.receive(s.conversation_id, "What is the cricket score today?")[0].lower()
    assert s.collected["policy_outcome"] == "redirect"
    assert "delivery" in reply
    assert "unrelated questions" in reply


def test_hinglish_unordered_order_then_confirmation_records_rto_review():
    o = ConversationOrchestrator()
    s = o.start({"awb": "A1", "reason_code": "CUSTOMER_REFUSED"})
    first = o.receive(s.conversation_id, "Maine order hi nahi kiya. Cancel karo")
    assert s.stage == "confirm_refusal"
    assert "confirm" in first[0].lower()
    second = o.receive(s.conversation_id, "Haan sahi hai")
    assert s.status == "human_takeover"
    assert s.stage == "closed"
    assert s.collected["refusal_confirmed"] is True
    assert "support team" in second[0].lower()
