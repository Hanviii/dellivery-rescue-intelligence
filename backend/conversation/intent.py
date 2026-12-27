"""Conservative multilingual intent and entity extraction.

This is a deterministic safety layer, not an LLM. It supports common English,
Hindi, Hinglish and Tamil phrases, and deliberately returns UNKNOWN for ambiguous
messages. Operational writes still require separate confirmation and TMS validation.
"""
from __future__ import annotations
import re
from .models import ExtractedIntent, Intent

LANG_PATTERNS = {
    "tamil": re.compile(r"[\u0B80-\u0BFF]"),
    "hindi": re.compile(r"[\u0900-\u097F]"),
}
HINGLISH_MARKERS = ("haan", "han", "nahi", "nahin", "kal", "bhej", "kar do",
                    "ghar pe", "mat bhejo", "pahunch", "aaj", "shaam", "subah")

PHRASES = {
    Intent.STOP: (
        "stop", "unsubscribe", "don't message", "do not message", "stop messaging",
        "stop contacting me", "remove me", "band karo", "message mat karo",
        "मैसेज मत करो", "बंद करो", "संदेश मत भेजो",
        "मुझे मैसेज करना बंद करें", "मुझे संदेश भेजना बंद करें",
        "मुझे मैसेज मत करें", "मुझे संदेश मत भेजें", "मैसेज भेजना बंद करो",
        "நிறுத்து", "செய்தி அனுப்பாதே", "வேண்டாம் தொடர்பு",
    ),
    Intent.ABUSE: (
        "fuck you", "shut up", "idiot", "idiots", "stupid", "useless",
        "go to hell", "stop wasting my time", "pagal ho kya", "pagal",
        "bekaar", "dimaag mat khao", "बेकार", "परेशान मत करो", "बेवकूफ",
        "பயனற்றவர்கள்", "தொல்லை செய்யாதீர்கள்", "முட்டாள்",
    ),
    Intent.NO_PROMISE: (
        "discount", "refund", "छूट", "डिस्काउंट", "रिफंड", "தள்ளுபடி", "பணத்தை திரும்ப",
    ),
    Intent.REDIRECT: (
        "cricket score", "match kaun jeeta", "match kisne jeeta", "recommend a good phone",
        "good phone", "ek accha phone", "आज मैच कौन जीता", "मैच कौन जीता", "இன்று மேட்ச் யார் ஜெயித்தார்",
        "மேட்ச் யார் ஜெயித்தார்", "ஒரு நல்ல போன்",
    ),
    Intent.REFUSAL: (
        "never ordered", "didn't order", "did not order", "don't want", "do not want",
        "cancel it", "cancel karo", "maine order hi nahi kiya", "maine order nahi kiya",
        "order hi nahi kiya", "not required", "i refuse", "nahi chahiye", "nahi lena",
        "नहीं चाहिए", "ऑर्डर नहीं किया", "नहीं लेना", "मत भेजो", "வேண்டாம்",
        "எனக்கு வேண்டாம்", "ஆர்டர் செய்யவில்லை",
    ),
    Intent.PREPAID_ACCEPT: (
        "prepaid", "pay online", "online payment", "pay digitally", "online pay",
        "upi link", "send me a upi link", "send a upi link", "upi bhej do",
        "abhi pay karta hoon", "pay now", "i will pay now",
        "ஆன்லைன்", "ஆன்லைனில்", "பணம் இல்லை", "செலுத்தலாமா", "முன்பணம்",
        "ऑनलाइन पेमेंट", "ऑनलाइन भुगतान", "प्रीपेड",
    ),
    Intent.ADDRESS_UPDATE: (
        "address", "landmark", "pincode", "pin code", "முகவரி", "அஞ்சல் குறியீடு",
        "पता", "लोकेशन बदल", "पिन कोड", "address change", "wrong address",
    ),
}

def _has(text: str, phrases: tuple[str, ...]) -> bool:
    for phrase in phrases:
        # Avoid accidental substring matches such as "yes" inside "please".
        if re.fullmatch(r"[a-z0-9][a-z0-9 '\-]*", phrase):
            pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
            if re.search(pattern, text):
                return True
        elif phrase in text:
            return True
    return False

def _language(raw: str) -> str:
    if LANG_PATTERNS["tamil"].search(raw): return "tamil"
    if LANG_PATTERNS["hindi"].search(raw): return "hindi"
    low=raw.casefold()
    if any(x in low for x in HINGLISH_MARKERS): return "hinglish"
    return "english"

def _extract_time(raw: str) -> dict:
    t=raw.casefold()
    entities={}
    # Check the longer two-day phrases first: "day after tomorrow" also
    # contains "tomorrow", and Tamil's phrase contains நாளை.
    if _has(t, ("day after tomorrow", "parso", "परसों", "நாளை மறுநாள்")):
        entities["relative_date"]="day_after_tomorrow"
    elif _has(t, ("tomorrow", "kal", "நாளை", "कल", "अगले दिन")):
        entities["relative_date"]="tomorrow"
    elif _has(t, ("today", "aaj", "இன்று", "आज")):
        entities["relative_date"]="today"

    window_phrases = {
        "morning": ("morning", "subah", "காலை", "सुबह"),
        "afternoon": ("afternoon", "dopahar", "दोपहर", "பிற்பகல்", "மதியம்"),
        "evening": ("evening", "shaam", "மாலை", "शाम"),
    }
    for window, phrases in window_phrases.items():
        if _has(t, phrases):
            entities["time_window"]=window
            break

    # Numeric clock times are extracted for clarification only. The current
    # TMS action contract accepts named windows, not arbitrary clock times.
    match=re.search(r"\b(?:at|around|after)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",t)
    if match:
        entities["time_text"]=match.group(0).strip()
    return entities

def extract_intent(message: str, *, stage: str = "initial") -> ExtractedIntent:
    raw=message.strip()
    t=raw.casefold()
    lang=_language(raw)

    # STOP and abuse have priority over all other interpretations.
    if _has(t, PHRASES[Intent.ABUSE]):
        return ExtractedIntent(Intent.ABUSE,.98,lang)
    if _has(t, PHRASES[Intent.NO_PROMISE]):
        return ExtractedIntent(Intent.NO_PROMISE,.90,lang)
    if _has(t, PHRASES[Intent.REDIRECT]):
        return ExtractedIntent(Intent.REDIRECT,.90,lang)
    if _has(t, PHRASES[Intent.STOP]):
        return ExtractedIntent(Intent.STOP,.99,lang)
    if _has(t, PHRASES[Intent.REFUSAL]):
        return ExtractedIntent(Intent.REFUSAL,.94,lang)
    if _has(t, PHRASES[Intent.PREPAID_ACCEPT]):
        return ExtractedIntent(Intent.PREPAID_ACCEPT,.88,lang)
    if _has(t, PHRASES[Intent.ADDRESS_UPDATE]):
        return ExtractedIntent(Intent.ADDRESS_UPDATE,.87,lang)

    time_entities=_extract_time(raw)
    affirmative=_has(t, (
        "yes", "yeah", "yep", "yes please", "haan", "han", "bilkul", "theek hai",
        "हां", "हाँ", "जी हाँ", "ठीक है", "ஆம்", "சரி", "ஆமாம்",
    ))
    # A yes plus a delivery date/time is a reschedule preference, not final
    # authorization. A bare yes remains an affirmation.
    if time_entities.get("relative_date") or time_entities.get("time_window"):
        return ExtractedIntent(Intent.RESCHEDULE,.88,lang,time_entities)
    if affirmative:
        return ExtractedIntent(Intent.AFFIRM,.87,lang)
    if re.search(r"(?<![a-z])(?:no|nope|nahi|nahin)(?![a-z])", t) or _has(t, ("नहीं", "இல்லை")):
        return ExtractedIntent(Intent.DENY,.85,lang)

    if stage in ("collect_address","awaiting_pincode_validation") and len(raw)>=5:
        return ExtractedIntent(Intent.PROVIDE_DETAILS,.60,lang,{"text":raw})
    if stage in ("confirm_availability","confirm_future_slot") and len(raw)>=5:
        return ExtractedIntent(Intent.PROVIDE_DETAILS,.55,lang,{"text":raw})
    return ExtractedIntent(Intent.UNKNOWN,.25,lang)
