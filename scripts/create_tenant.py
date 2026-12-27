"""Create a Dellivery sandbox tenant and store its key in .env locally.

Run: python scripts/create_tenant.py
Never paste or commit the generated key.
"""
import json
from pathlib import Path

import requests

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"


def find_key(obj):
    if isinstance(obj, dict):
        for key in ("api_key", "apiKey", "key", "token"):
            value = obj.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        for value in obj.values():
            found = find_key(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_key(value)
            if found:
                return found
    return None


def main():
    response = requests.post(
        f"{BASE_URL}/v1/sandbox/tenants",
        json={"name": "Dellivery AI Agent"},
        headers={"Accept": "application/json"},
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    api_key = find_key(data)
    if not api_key:
        print("Tenant created, but the API key field was not recognised.")
        print("Response keys:", list(data) if isinstance(data, dict) else type(data).__name__)
        print("Inspect the response locally and add the key to .env as TMS_API_KEY=...")
        return

    existing = ENV_PATH.read_text() if ENV_PATH.exists() else ""
    lines = [line for line in existing.splitlines() if not line.startswith(("TMS_API_KEY=", "TMS_BASE_URL="))]
    lines.extend([
        "TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net",
        f"TMS_API_KEY={api_key}",
    ])
    ENV_PATH.write_text("\n".join(lines) + "\n")
    print("Sandbox tenant created and .env updated. API key was not displayed.")


if __name__ == "__main__":
    main()
