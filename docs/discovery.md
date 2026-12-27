# Dellivery Rescue Intelligence — Discovery Note

## Users and jobs to be done

- **Customer:** Understand why delivery failed, confirm whether they still want the shipment, and provide a valid next step in their preferred language.
- **NDR desk operator:** Monitor every open case, inspect the conversation and TMS actions, and take over ambiguous, sensitive, or unsuccessful cases.
- **Last-mile operations lead:** Reduce avoidable RTOs, understand recovery performance and cost, and audit what the agent changed.
- **TMS integration:** Receive reliable, paginated NDR events and accept validated, idempotent shipment updates.

## Current process and pain

The 40-person NDR desk currently works from a spreadsheet and calls customers manually. The team reaches about 35% of customers, often after a shipment has already been marked for return. About 18% of COD shipments fail on the first attempt. Each RTO costs the brand approximately INR 150–200 in two-way freight. The pilot target is to contact every NDR customer within 30 minutes, resolve eligible failures through chat, and write the outcome into TMS.

## Proposed pilot workflow

1. Poll the TMS NDR feed (webhooks may be used as an accelerator, never as the only source). Fetch all pages within the 30 requests/minute limit.
2. Deduplicate NDR events and create or update a per-shipment case.
3. Apply a deterministic **Recovery Decision Engine** to choose the permitted recovery path from the failure reason, attempt number, and conversation state.
4. Use the language model only to interpret/respond conversationally and extract structured fields. It does not directly call TMS or override policy.
5. Validate required fields (including pincode and allowed reattempt date/slot) before invoking a typed TMS operation.
6. Write the action with a stable `Idempotency-Key`, verify the result, and append an auditable shipment timeline event.
7. Give the NDR desk a live queue, filters, conversation view, and human takeover.

## Recovery policy (pilot scope)

- **Customer unreachable:** Confirm willingness and a delivery window before reattempt, especially after repeated attempts.
- **Address issue:** Collect house/building details, landmark and pincode; validate serviceability before writing.
- **Future delivery:** Collect a date from today through three days ahead and a morning/afternoon/evening slot; Sundays are not allowed.
- **COD not ready:** Offer the TMS-supported prepaid option. Never offer a discount or make a payment/refund promise.
- **Customer refused / never ordered:** Do not argue. Confirm intent once where appropriate, then follow the RTO/desk policy.
- **No reply:** Send one reminder only, then hand the case to operations.
- **STOP:** Call the TMS opt-out endpoint and suppress all future messages.
- **Abuse, uncertainty, unsupported request, or conflicting data:** Close politely or hand over to a human according to policy; never invent an outcome.

## Success metrics

- RTO rate: pilot target below 24%, from a stated baseline of 31% on pilot brands.
- Reattempt success: above 70%.
- Median time to resolve: under 2 hours.
- Operational: contact within 30 minutes; contacted, resolved, rescued, escalation and opt-out rates; human takeover rate; write-back success and duplicate prevention.
- Unit economics: AI + messaging cost per rescued shipment, with a target narrative at or below INR 10.

## Scope and non-scope

**In scope:** five supplied NDR reason categories; English, Hindi, Hinglish and Tamil; chat-based recovery; reattempt, validated address update, prepaid switch, RTO/close, opt-out; TMS integration; operator console; per-shipment timeline; evaluation against the 300 supplied sample conversations.

**Not in scope for the pilot:** autonomous refunds/discounts, free-delivery promises, arbitrary courier routing, unsupported delivery slots, repeated reminders, autonomous handling of ambiguous/high-risk cases, or a voice channel before the chat workflow is reliable.

## Risks and mitigations

- **TMS outage / rate limits:** bounded retries with backoff, `Retry-After`, pagination, request throttling and visible failed state.
- **Duplicate reattempt:** deterministic idempotency keys, persisted action intent, and reconciliation after ambiguous timeouts before retrying.
- **Bad address / pincode:** required-field checks and TMS pincode validation before write-back.
- **Privacy leakage:** do not send customer phone numbers or full addresses to third-party AI; mask PII in logs; keep raw PII in the controlled application/TMS boundary only.
- **Hallucinated promises or actions:** typed allowlisted tools, policy checks outside the LLM, explicit confirmation and TMS response verification.
- **Unwanted contact:** enforce STOP suppression before every outbound message and persist opt-out state.
- **Wrong automation:** confidence thresholds and human takeover for ambiguity, refusal disputes, abuse, repeated failures and unsupported requests.
