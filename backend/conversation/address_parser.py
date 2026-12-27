"""Conservative multilingual extraction of structured Indian delivery addresses."""
from __future__ import annotations

import re
from typing import Any

_PIN = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")
_PIN_LABEL = r"(?:pincode|pin\s*code|pin|पिनकोड|पिन\s*कोड|பின்கோடு|அஞ்சல்\s*குறியீடு)"
_PREFIXES = [
    r"the\s+address\s+is\s+wrong\.?\s*",
    r"the\s+address\s+is\s*",
    r"address\s+is\s+wrong\.?\s*",
    r"address\s+galat\s+hai\.?\s*",
    r"galat\s+address\s+hai\.?\s*",
    r"ghar\s+ka\s+number\s+missing\s+tha\.?\s*",
    r"house\s+no\.?\s+is\s+missing\.?\s*",
    r"full\s+address\s*:\s*",
    r"पता\s+गलत\s+है[।.]?\s*",
    r"முகவரி\s+தவறு[।.]?\s*",
]


def _clean_intro(value: str) -> str:
    value = value.strip()
    # Remove known problem-description text, but preserve the actual address.
    changed = True
    while changed:
        changed = False
        for pattern in _PREFIXES:
            new_value = re.sub(r"^(?:" + pattern + r")", "", value, flags=re.IGNORECASE)
            if new_value != value:
                value, changed = new_value.strip(), True
    value = re.sub(r"^it\s+is\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^full\s+", "", value, flags=re.IGNORECASE)
    return value.strip(" ,.;:-")


def _extract_landmark(raw: str) -> tuple[str, str]:
    # Explicit landmark labels (English and common Indic labels).
    labelled = re.search(
        r"(?:\blandmark\b|\bnear\b|\bopposite\b|\bbehind\b)\s*[:=-]?\s*(.+?)"
        r"(?=\s*,?\s*(?:" + _PIN_LABEL + r")(?!\w)|\s*,?\s*[1-9]\d{5}\b|\s*,?\s*city\s*[:=-]|$)",
        raw, flags=re.IGNORECASE,
    )
    if labelled:
        phrase = labelled.group(1).strip(" ,.;:-")
        return phrase, raw[:labelled.start()] + " " + raw[labelled.end():]

    # Hinglish/Hindi/Tamil suffix constructions: "SBI ATM ke paas",
    # "SBI ATM के पास", "SBI ATM அருகில்".
    suffix = re.search(
        r"(?:^|,\s*)([^,;]+?)\s+(?:ke\s+paas|ke\s+pass|के\s+पास|के\s+सामने|के\s+नज़दीक|के\s+नजदीक|அருகில்|பக்கத்தில்)\s*(?=,|$)",
        raw, flags=re.IGNORECASE,
    )
    if suffix:
        phrase = suffix.group(1).strip(" ,.;:-")
        return phrase, raw[:suffix.start()] + " " + raw[suffix.end():]
    return "", raw


def extract_address(message: str, ndr: dict[str, Any] | None = None) -> dict[str, str]:
    """Extract line1, landmark, city and a valid six-digit Indian pincode.

    Does not infer missing address components. Existing NDR city is used only
    when the customer has not supplied an explicit city field.
    """
    raw = " ".join(str(message or "").strip().split())
    pin_match = _PIN.search(raw)
    pin = pin_match.group(1) if pin_match else ""

    working = _clean_intro(raw)
    city_match = re.search(r"\bcity\s*[:=-]\s*([^,;]+)", working, re.IGNORECASE)
    city_explicit = city_match.group(1).strip(" ,.;") if city_match else ""
    landmark, working = _extract_landmark(working)

    city_match = re.search(r"\bcity\s*[:=-]\s*([^,;]+)", working, re.IGNORECASE)
    address = (ndr or {}).get("address") or {}
    city = city_explicit or (city_match.group(1).strip(" ,.;") if city_match else str(address.get("city") or "").strip())
    if city_match:
        working = working[:city_match.start()] + " " + working[city_match.end():]

    # Remove pincode label and either a complete or explicitly-labelled
    # incomplete pincode. Never strip unrelated 5-digit house/building numbers.
    working = re.sub(
        r"(?<!\w)" + _PIN_LABEL + r"(?!\w)\s*[:=-]?\s*[1-9]\d{0,5}\b", " ", working,
        flags=re.IGNORECASE,
    )
    working = re.sub(r"(?<!\d)[1-9]\d{5}(?!\d)", " ", working)
    working = re.sub(r"\s*,\s*", ", ", working)
    working = re.sub(r"(?:,\s*){2,}", ", ", working)
    working = re.sub(r"\s{2,}", " ", working)
    line1 = working.strip(" ,.;:-")
    return {"line1": line1, "landmark": landmark, "city": city, "pincode": pin}
