"""Fetch NDR pages and print only non-PII diagnostics."""
import os
import sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from backend.integrations.tms_client import TMSClient

load_dotenv()
client = TMSClient(os.environ["TMS_API_KEY"], os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"))
counts = Counter()
total = 0
for ndr in client.iter_ndrs(status="open", per_page=50):
    total += 1
    counts[ndr.get("reason_code", "UNKNOWN")] += 1
print(f"Fetched {total} open NDR records")
for reason, count in sorted(counts.items()):
    print(f"{reason}: {count}")
