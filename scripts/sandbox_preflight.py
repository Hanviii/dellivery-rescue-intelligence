"""Read-only Dellivery TMS sandbox preflight. Never prints customer PII or API key."""
from __future__ import annotations
import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.integrations.tms_client import TMSClient, TMSAPIError

def main():
    if load_dotenv:
        load_dotenv()
    key = os.getenv("TMS_API_KEY")
    if not key:
        print("ERROR: TMS_API_KEY is missing. Add it to .env; do not paste it into chat.")
        return 2
    client = TMSClient(api_key=key)
    try:
        records = list(client.iter_ndrs(status="open", per_page=50))
    except TMSAPIError as exc:
        print(f"ERROR: TMS request failed (HTTP {exc.status_code or 'network'}). Check the key and sandbox availability.")
        return 2
    counts = {}
    for item in records:
        reason = str(item.get("reason_code") or "UNKNOWN")
        counts[reason] = counts.get(reason, 0) + 1
    print(f"Connection: OK")
    print(f"Open NDR records fetched: {len(records)}")
    print("Reason-code distribution:")
    for reason, count in sorted(counts.items()):
        print(f"  {reason}: {count}")
    candidates = [x for x in records if x.get("awb")]
    if candidates:
        print(f"Sample AWB for API evaluation: {candidates[0]['awb']}")
        print("(Only AWB is shown; customer name, phone and address are never printed.)")
    else:
        print("No open NDR with an AWB was returned.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
