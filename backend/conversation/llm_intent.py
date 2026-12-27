"""Optional local Ollama intent extraction with deterministic safety fallback.

Only a localhost Ollama endpoint is supported. The model returns structured
intent data; it never receives TMS credentials and never executes operations.
"""
from __future__ import annotations

import json
from typing import Any

import requests

from backend.domain.pii import mask_pii
from .intent import extract_intent
from .models import ExtractedIntent, Intent

ALLOWED_LANGUAGES = {"english", "hindi", "hinglish", "tamil", "unknown"}
ALLOWED_ENTITIES = {"relative_date", "time_window", "time_text"}
PROTECTED = {Intent.STOP, Intent.ABUSE, Intent.REFUSAL}
VALID_INTENTS = {item.value: item for item in Intent}


class OllamaIntentExtractor:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "llama3.2:3b",
                 timeout: float = 8.0, session: Any = requests):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.session = session

    def __call__(self, message: str, *, stage: str = "initial") -> ExtractedIntent:
        deterministic = extract_intent(message, stage=stage)
        # Deterministic safety decisions always win. Address collection is not
        # sent to the model: it may contain names, street addresses or pincodes.
        if deterministic.intent in PROTECTED:
            return deterministic
        if deterministic.intent != Intent.UNKNOWN:
            return deterministic
        if stage in {"collect_address", "awaiting_pincode_validation"}:
            return deterministic
        # Do not send likely address-bearing messages to the model, even when
        # the current conversation stage has not yet switched to address mode.
        lowered = message.casefold()
        address_markers = ("address", "road", "street", "lane", "flat", "apartment",
                           "building", "house no", "pincode", "pin code", "nagar")
        if any(marker in lowered for marker in address_markers) or any(ch.isdigit() for ch in message):
            return deterministic
        try:
            candidate = self._ask_model(message, stage)
            if candidate.confidence < 0.65:
                return deterministic
            return candidate
        except Exception:
            return deterministic

    def _ask_model(self, message: str, stage: str) -> ExtractedIntent:
        # Local model only. Mask common contact identifiers as an additional
        # safeguard; avoid sending shipment records or conversation history.
        safe_message = mask_pii(message)[:1000]
        prompt = (
            "Classify the customer's delivery-recovery message. Return ONLY JSON "
            "with keys intent, confidence, language, entities. Allowed intents: "
            "affirm, deny, reschedule, address_update, prepaid_accept, refusal, "
            "stop, abuse, provide_details, unknown. language: english, hindi, "
            "hinglish, tamil, unknown. entities may contain only relative_date "
            "(today/tomorrow/day_after_tomorrow), time_window (morning/afternoon/evening), or "
            "time_text. Do not infer missing details. A request to stop messages "
            "is stop. Do not treat a question as confirmation.\n"
            f"Conversation stage: {stage}\nCustomer message: {safe_message}"
        )
        response = self.session.post(
            f"{self.base_url}/api/generate",
            json={"model": self.model, "prompt": prompt, "stream": False,
                  "format": "json", "options": {"temperature": 0}},
            timeout=self.timeout,
        )
        response.raise_for_status()
        outer = response.json()
        raw = outer.get("response") if isinstance(outer, dict) else None
        data = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(data, dict):
            raise ValueError("Model response is not a JSON object")
        intent = VALID_INTENTS.get(str(data.get("intent", "")).casefold())
        confidence = data.get("confidence")
        language = str(data.get("language", "unknown")).casefold()
        entities = data.get("entities", {})
        if intent is None or isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise ValueError("Invalid intent or confidence")
        if not 0 <= float(confidence) <= 1 or language not in ALLOWED_LANGUAGES:
            raise ValueError("Invalid confidence or language")
        if not isinstance(entities, dict):
            raise ValueError("Invalid entities")
        clean: dict[str, str] = {}
        for key, value in entities.items():
            if key not in ALLOWED_ENTITIES or not isinstance(value, str):
                continue
            value = value.strip().casefold()[:80]
            if key == "relative_date" and value in {"today", "tomorrow", "day_after_tomorrow"}:
                clean[key] = value
            elif key == "time_window" and value in {"morning", "afternoon", "evening"}:
                clean[key] = value
            elif key == "time_text" and value:
                clean[key] = value
        return ExtractedIntent(intent, float(confidence), language, clean)
