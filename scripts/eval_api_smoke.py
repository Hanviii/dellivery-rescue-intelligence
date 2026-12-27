"""Smoke-test the mandatory evaluation API using local .env credentials."""
from __future__ import annotations
import os
import sys
import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE = os.getenv("DELLIVERY_API_URL", "http://127.0.0.1:8000").rstrip("/")
KEY = os.getenv("TMS_API_KEY")
AWB = os.getenv("EVAL_AWB")

def main():
    if not KEY or not AWB:
        print("Set TMS_API_KEY and EVAL_AWB in .env. EVAL_AWB must be an open NDR AWB.")
        return 2
    try:
        health = requests.get(f"{BASE}/health", timeout=10)
        health.raise_for_status()
        print("API health: OK")
        started = requests.post(
            f"{BASE}/api/eval/conversations",
            json={"awb": AWB, "tms_api_key": KEY}, timeout=30,
        )
        if started.status_code != 200:
            print(f"Start conversation failed: HTTP {started.status_code}")
            print(started.text[:500])
            return 1
        data = started.json()
        cid = data.get("conversation_id")
        messages = data.get("messages", [])
        if not cid or not isinstance(messages, list):
            print("API response did not match the evaluation contract.")
            return 1
        print("Start conversation: OK")
        print(f"Conversation ID: {cid}")
        print(f"Initial assistant messages: {len(messages)}")
        for item in messages:
            if isinstance(item, dict):
                print("Agent:", item.get("text", ""))
        # This is a harmless, non-committal message; it must not trigger a TMS write.
        response = requests.post(
            f"{BASE}/api/eval/conversations/{cid}/messages",
            json={"text": "Hello"}, timeout=30,
        )
        if response.status_code != 200:
            print(f"Message endpoint failed: HTTP {response.status_code}")
            print(response.text[:500])
            return 1
        replies = response.json().get("messages", [])
        print("Message endpoint: OK")
        for item in replies:
            if isinstance(item, dict):
                print("Agent:", item.get("text", ""))
        print("Smoke test complete. No delivery reschedule/address/payment write was requested.")
        return 0
    except requests.RequestException as exc:
        print(f"Could not reach API/TMS: {type(exc).__name__}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
