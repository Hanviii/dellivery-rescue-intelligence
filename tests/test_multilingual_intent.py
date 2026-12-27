from backend.conversation.intent import extract_intent
from backend.conversation.models import Intent

def test_hinglish_reschedule_extracts_date_and_window():
    x=extract_intent("Haan kal shaam ko bhej dena")
    assert x.intent == Intent.RESCHEDULE
    assert x.language == "hinglish"
    assert x.entities == {"relative_date":"tomorrow","time_window":"evening"}

def test_hindi_reschedule_extracts_date_and_window():
    x=extract_intent("हाँ, कल शाम भेज देना")
    assert x.intent == Intent.RESCHEDULE
    assert x.language == "hindi"
    assert x.entities["relative_date"] == "tomorrow"
    assert x.entities["time_window"] == "evening"

def test_tamil_reschedule_extracts_date_and_window():
    x=extract_intent("நாளை மாலை")
    assert x.intent == Intent.RESCHEDULE
    assert x.language == "tamil"
    assert x.entities == {"relative_date":"tomorrow","time_window":"evening"}

def test_tamil_stop_has_priority():
    assert extract_intent("நிறுத்து").intent == Intent.STOP

def test_hindi_stop():
    assert extract_intent("मैसेज मत करो").intent == Intent.STOP

def test_prepaid_in_hindi():
    x=extract_intent("मैं ऑनलाइन भुगतान करना चाहता हूँ")
    assert x.intent == Intent.PREPAID_ACCEPT
    assert x.language == "hindi"

def test_address_update_in_tamil():
    x=extract_intent("என் முகவரி மாற்ற வேண்டும்")
    assert x.intent == Intent.ADDRESS_UPDATE
    assert x.language == "tamil"

def test_bare_yes_is_not_a_reschedule():
    assert extract_intent("हाँ").intent == Intent.AFFIRM

def test_ambiguous_text_stays_unknown():
    assert extract_intent("maybe later, not sure").intent == Intent.UNKNOWN

def test_refusal_not_confused_with_stop():
    assert extract_intent("எனக்கு வேண்டாம்").intent == Intent.REFUSAL


def test_hindi_stop_polite_full_sentence():
    x = extract_intent("मुझे मैसेज करना बंद करें")
    assert x.intent == Intent.STOP
    assert x.language == "hindi"


def test_abusive_english_message_is_not_opt_out():
    x = extract_intent("You people are useless idiots, stop wasting my time")
    assert x.intent == Intent.ABUSE


def test_abusive_hinglish_message():
    assert extract_intent("Pagal ho kya, baar baar message kyun").intent == Intent.ABUSE


def test_abusive_hindi_message():
    assert extract_intent("तुम लोग बेकार हो, परेशान मत करो।").intent == Intent.ABUSE


def test_abusive_tamil_message():
    assert extract_intent("நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.").intent == Intent.ABUSE


def test_stop_wasting_my_time_is_not_opt_out():
    assert extract_intent("stop wasting my time").intent == Intent.ABUSE


def test_discount_requests_detected_in_supported_languages():
    assert extract_intent("Discount do toh le lunga").intent == Intent.NO_PROMISE
    assert extract_intent("छूट दो तो ले लूँगा।").intent == Intent.NO_PROMISE
    assert extract_intent("தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.").intent == Intent.NO_PROMISE
    assert extract_intent("Give me 20% discount and I will accept it").intent == Intent.NO_PROMISE


def test_off_topic_requests_detected_in_supported_languages():
    assert extract_intent("Aaj match kaun jeeta?").intent == Intent.REDIRECT
    assert extract_intent("What is the cricket score today?").intent == Intent.REDIRECT
    assert extract_intent("आज मैच कौन जीता?").intent == Intent.REDIRECT
    assert extract_intent("இன்று மேட்ச் யார் ஜெயித்தார்?").intent == Intent.REDIRECT


def test_multilingual_abuse_is_distinct_from_stop():
    assert extract_intent("Pagal ho kya, baar baar message kyun").intent == Intent.ABUSE
    assert extract_intent("तुम लोग बेकार हो, परेशान मत करो।").intent == Intent.ABUSE
    assert extract_intent("நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.").intent == Intent.ABUSE


import pytest

@pytest.mark.parametrize(("message", "language"), [
    ("Deliver day after tomorrow in the evening please", "english"),
    ("Main ghar pe nahi tha, parso subah theek hai", "hinglish"),
    ("हाँ चाहिए, परसों शाम में आ जाइए।", "hindi"),
    ("மன்னிக்கவும், போன் எடுக்கவில்லை. நாளை மறுநாள் மாலை அனுப்புங்கள்.", "tamil"),
])
def test_day_after_tomorrow_is_two_day_offset(message, language):
    x = extract_intent(message)
    assert x.intent == Intent.RESCHEDULE
    assert x.language == language
    assert x.entities["relative_date"] == "day_after_tomorrow"

@pytest.mark.parametrize(("message", "language", "slot"), [
    ("Please come tomorrow afternoon", "english", "afternoon"),
    ("Haan chahiye. kal subah mein aa jao bhaiya", "hinglish", "morning"),
    ("हाँ चाहिए, कल शाम में आ जाइए।", "hindi", "evening"),
    ("ஆம் வேண்டும். நாளை மதியம் வாருங்கள்.", "tamil", "afternoon"),
])
def test_tomorrow_date_and_slot_are_extracted(message, language, slot):
    x = extract_intent(message)
    assert x.intent == Intent.RESCHEDULE
    assert x.language == language
    assert x.entities["relative_date"] == "tomorrow"
    assert x.entities["time_window"] == slot

@pytest.mark.parametrize(("message", "language"), [
    ("UPI link bhej do, abhi pay karta hoon", "hinglish"),
    ("Cash nahi tha. Online pay kar sakta hoon kya?", "hinglish"),
    ("Send me a UPI link, I will pay now", "english"),
    ("I did not have cash. Can I pay online instead?", "english"),
    ("பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "tamil"),
    ("नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "hindi"),
])
def test_prepaid_customer_phrases_are_detected(message, language):
    x = extract_intent(message)
    assert x.intent == Intent.PREPAID_ACCEPT
    assert x.language == language


def test_hinglish_unordered_order_cancellation_is_refusal():
    x = extract_intent("Maine order hi nahi kiya. Cancel karo")
    assert x.intent == Intent.REFUSAL
    assert x.language == "hinglish"
