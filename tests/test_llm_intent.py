import json

from backend.conversation.intent import extract_intent
from backend.conversation.llm_intent import OllamaIntentExtractor
from backend.conversation.models import Intent


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return {"response": json.dumps(self.payload)}


class FakeSession:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.payload)


def test_llm_extracts_hinglish_reschedule_when_deterministic_is_unknown():
    session = FakeSession({"intent": "reschedule", "confidence": 0.91,
                           "language": "hinglish",
                           "entities": {"relative_date": "tomorrow", "time_window": "evening"}})
    result = OllamaIntentExtractor(session=session)("can we move the delivery to a later time?")
    assert result.intent == Intent.RESCHEDULE
    assert result.entities == {"relative_date": "tomorrow", "time_window": "evening"}


def test_stop_is_deterministic_and_never_calls_llm():
    session = FakeSession({})
    result = OllamaIntentExtractor(session=session)("STOP")
    assert result.intent == Intent.STOP
    assert session.calls == []


def test_address_collection_is_not_sent_to_llm():
    session = FakeSession({})
    result = OllamaIntentExtractor(session=session)("12 MG Road, Bengaluru 560001",
                                                   stage="collect_address")
    assert result.intent == Intent.PROVIDE_DETAILS
    assert session.calls == []


def test_llm_failure_falls_back_to_deterministic():
    session = FakeSession(error=ConnectionError("offline"))
    result = OllamaIntentExtractor(session=session)("yes please")
    assert result == extract_intent("yes please")


def test_low_confidence_model_result_falls_back():
    session = FakeSession({"intent": "reschedule", "confidence": 0.4,
                           "language": "english", "entities": {}})
    result = OllamaIntentExtractor(session=session)("could you try another day?")
    assert result.intent == Intent.UNKNOWN


def test_invalid_model_output_falls_back():
    session = FakeSession({"intent": "delete_order", "confidence": 0.99,
                           "language": "english", "entities": {}})
    result = OllamaIntentExtractor(session=session)("please change it")
    assert result.intent == Intent.UNKNOWN


def test_model_prompt_masks_phone_and_email():
    session = FakeSession({"intent": "unknown", "confidence": 0.9,
                           "language": "english", "entities": {}})
    OllamaIntentExtractor(session=session)("My email is customer@example.com")
    prompt = session.calls[0][1]["json"]["prompt"]
    assert "customer@example.com" not in prompt
    assert "[EMAIL REDACTED]" in prompt


def test_phone_number_message_is_not_sent_to_llm():
    session = FakeSession({"intent": "unknown", "confidence": 0.9,
                           "language": "english", "entities": {}})
    OllamaIntentExtractor(session=session)("Call me at 9876543210")
    assert session.calls == []


def test_deterministic_known_intent_does_not_call_llm():
    session = FakeSession({})
    result = OllamaIntentExtractor(session=session)("yes please")
    assert result.intent == Intent.AFFIRM
    assert session.calls == []


def test_likely_address_message_is_not_sent_to_llm():
    session = FakeSession({})
    result = OllamaIntentExtractor(session=session)("My new location is MG Road Bengaluru")
    assert result.intent == Intent.UNKNOWN
    assert session.calls == []
