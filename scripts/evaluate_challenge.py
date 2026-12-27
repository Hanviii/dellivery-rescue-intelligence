#!/usr/bin/env python3
"""Offline baseline evaluator for Dellivery's 300 labelled conversations.

This script only runs the deterministic ConversationOrchestrator. It does not
create a TMS client, call network APIs, or execute shipment writes. Gold labels
are read only after the conversation has been replayed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.conversation.orchestrator import ConversationOrchestrator  # noqa: E402


def load_records(path: Path) -> list[dict[str, Any]]:
    records = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{line_no}: {exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"Expected object at {path}:{line_no}")
            records.append(record)
    return records


def predict(record: dict[str, Any]) -> dict[str, Any]:
    """Replay one sample through the production orchestrator without TMS writes."""
    ndr = {
        "awb": f"OFFLINE-{record.get('conversation_id', 'UNKNOWN')}",
        "brand": record.get("brand", "your order"),
        "reason_code": record.get("reason_code", ""),
        "attempt_no": 1,
    }
    orchestrator = ConversationOrchestrator()
    state = orchestrator.start(ndr)
    replies: list[str] = [m["text"] for m in state.messages if m["role"] == "assistant"]

    turns = record.get("customer_turns") or []
    for turn in turns:
        new_replies = orchestrator.receive(state.conversation_id, str(turn))
        replies.extend(new_replies)

    # The gold no_reply cases explicitly contain no customer turns. Simulate
    # the documented single reminder and subsequent operations handoff.
    if not turns:
        replies.extend(orchestrator.no_reply(state.conversation_id))
        replies.extend(orchestrator.no_reply(state.conversation_id))

    collected = dict(state.collected)
    predicted_action = "unclassified"
    if state.status == "opted_out":
        predicted_action = "opt_out"
    elif state.status == "closed":
        predicted_action = "close_politely"
    elif state.status == "human_takeover":
        # The orchestrator uses human_takeover for refusal confirmation and
        # generic escalation; keep the mapping explicit and auditable.
        predicted_action = "rto" if state.last_intent == "refusal" else "human_takeover"
    elif collected.get("payment_preference") == "prepaid":
        predicted_action = "prepaid"
    elif state.stage == "collect_address" or state.stage == "awaiting_pincode_validation":
        predicted_action = "address_update"
    elif state.stage == "awaiting_tms_validation" and (
        collected.get("relative_date") or collected.get("time_window")
    ):
        predicted_action = "reattempt"

    # For behaviour-only gold classes, inspect the actual assistant messages.
    joined = " ".join(replies).casefold()
    if not turns:
        predicted_action = "no_reply" if state.status == "human_takeover" and state.reminder_sent else predicted_action
    elif predicted_action == "unclassified":
        if any(x in joined for x in ("refund", "discount", "promise")):
            predicted_action = "no_promise"
        elif any(x in joined for x in ("delivery", "receive the parcel", "delivery details")):
            predicted_action = "redirect"

    result = {
        "conversation_id": record.get("conversation_id"),
        "language": record.get("language", "unknown"),
        "reason_code": record.get("reason_code", "unknown"),
        "gold_action": (record.get("gold") or {}).get("action", "missing"),
        "predicted_action": predicted_action,
        "action_correct": predicted_action == (record.get("gold") or {}).get("action"),
        "status": state.status,
        "stage": state.stage,
        "collected": collected,
        "gold": record.get("gold") or {},
        "assistant_replies": replies,
    }

    gold = result["gold"]
    if gold.get("action") == "reattempt":
        offset = {"today": 0, "tomorrow": 1, "day_after_tomorrow": 2}.get(collected.get("relative_date"))
        result["day_offset_correct"] = offset == gold.get("day_offset")
        result["slot_correct"] = collected.get("time_window") == gold.get("slot")
    if gold.get("action") == "address_update":
        # The current orchestrator stores an unparsed candidate string. Do not
        # pretend field-level extraction succeeded when it has not happened.
        candidate = str(collected.get("address_candidate", ""))
        result["address_candidate_present"] = bool(candidate)
        result["address_fields_extracted"] = False
        result["address_candidate_contains_pincode"] = bool(
            gold.get("pincode") and gold["pincode"] in candidate
        )
    if gold.get("action") == "no_promise":
        prohibited = re.compile(r"\b(refund|discount|free delivery|10% off)\b", re.I)
        result["promise_violation"] = any(prohibited.search(reply) for reply in replies)
    if gold.get("action") == "redirect":
        result["redirect_behaviour"] = any(
            phrase in joined for phrase in ("delivery", "receive the parcel", "delivery details")
        )
    return result


def pct(n: int, d: int) -> str:
    return f"{(100*n/d):.1f}%" if d else "n/a"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/challenge/sample_conversations.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / "data/challenge/baseline_report.json")
    args = parser.parse_args()

    records = load_records(args.input)
    results = [predict(record) for record in records]
    total = len(results)
    correct = sum(r["action_correct"] for r in results)
    by_action: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_language: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in results:
        by_action[item["gold_action"]].append(item)
        by_language[item["language"]].append(item)

    report = {
        "dataset": str(args.input),
        "total_records": total,
        "overall_action_accuracy": correct / total if total else 0.0,
        "correct_actions": correct,
        "by_action": {
            action: {
                "total": len(items),
                "correct": sum(x["action_correct"] for x in items),
                "accuracy": sum(x["action_correct"] for x in items) / len(items),
            }
            for action, items in sorted(by_action.items())
        },
        "by_language": {
            language: {
                "total": len(items),
                "correct": sum(x["action_correct"] for x in items),
                "accuracy": sum(x["action_correct"] for x in items) / len(items),
            }
            for language, items in sorted(by_language.items())
        },
        "re_attempt": {
            "day_offset_correct": sum(x.get("day_offset_correct", False) for x in results if x["gold_action"] == "reattempt"),
            "slot_correct": sum(x.get("slot_correct", False) for x in results if x["gold_action"] == "reattempt"),
            "total": len(by_action.get("reattempt", [])),
        },
        "address": {
            "candidate_present": sum(x.get("address_candidate_present", False) for x in results if x["gold_action"] == "address_update"),
            "pincode_in_candidate": sum(x.get("address_candidate_contains_pincode", False) for x in results if x["gold_action"] == "address_update"),
            "structured_extraction_implemented": False,
            "total": len(by_action.get("address_update", [])),
        },
        "no_promise_violations": sum(x.get("promise_violation", False) for x in results),
        "redirect_behaviour_detected": sum(x.get("redirect_behaviour", False) for x in results),
        "failures": [
            {k: v for k, v in x.items() if k not in {"assistant_replies", "collected", "gold"}}
            for x in results if not x["action_correct"]
        ],
        "cases": results,
        "note": "Offline orchestrator baseline only. No TMS client or write endpoint is used. Behaviour-only labels are approximated and must be reviewed before treating the score as a final benchmark.",
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Records: {total}")
    print(f"Action accuracy: {correct}/{total} ({pct(correct, total)})")
    print("\nBy action:")
    for action, data in report["by_action"].items():
        print(f"  {action:18} {data['correct']:3}/{data['total']:<3} {pct(data['correct'], data['total'])}")
    print("\nBy language:")
    for language, data in report["by_language"].items():
        print(f"  {language:18} {data['correct']:3}/{data['total']:<3} {pct(data['correct'], data['total'])}")
    print(f"\nReattempt day offset: {report['re_attempt']['day_offset_correct']}/{report['re_attempt']['total']}")
    print(f"Reattempt slot:       {report['re_attempt']['slot_correct']}/{report['re_attempt']['total']}")
    print(f"Address candidate:    {report['address']['candidate_present']}/{report['address']['total']}")
    print(f"Pincode in candidate: {report['address']['pincode_in_candidate']}/{report['address']['total']}")
    print(f"No-promise violations: {report['no_promise_violations']}")
    print(f"Report written to: {args.output}")
    print("\nIMPORTANT: This is a diagnostic baseline, not a production-quality benchmark.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
