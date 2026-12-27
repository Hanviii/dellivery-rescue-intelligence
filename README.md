# Dellivery Ops API — Phase 1

This patch adds a token-protected operations API and SQLite persistence for case claims, operator notes, and case resolution.

## Files

- `backend/api/app.py` — adds `/api/ops/*` routes; preserves `/api/eval/*` behavior.
- `backend/conversation/persistence.py` — creates `ops_cases` and `ops_notes` tables and adds persistence methods.
- `tests/test_ops_api.py` — authentication, claim, notes, resolution, and audit tests.

## Apply on macOS

From the project root (`dellivery-ai-agent`):

```bash
unzip -o ~/Downloads/dellivery-ops-api-phase1.zip -d .
```

Your local `.env` must contain `OPS_API_TOKEN=<your-generated-token>`. Do not commit `.env` or share the token. Keep the existing `TMS_API_KEY` configured as before.

Restart the API after applying the patch:

```bash
source .venv/bin/activate
python3 -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8002 --env-file .env
```

## Ops API

Send `Authorization: Bearer <OPS_API_TOKEN>` with every `/api/ops/*` request.

- `GET /api/ops/conversations` — defaults to escalated (`human_takeover`) cases. Supports `?status=all` or a specific status.
- `GET /api/ops/conversations/{conversation_id}` — conversation, shipment timeline, and operator notes.
- `POST /api/ops/conversations/{conversation_id}/claim` — claim an escalated case.
- `POST /api/ops/conversations/{conversation_id}/notes` — JSON body: `{"note":"..."}`.
- `POST /api/ops/conversations/{conversation_id}/resolve` — JSON body: `{"resolution":"..."}`.

This is a single-operator demo workflow (`demo-operator`). Resolving a case closes the conversation and records an audit event; it deliberately does **not** issue an RTO, address, payment, or reattempt write to TMS.

## Verify

```bash
python3 -m pytest -q
```

The patch was tested against the supplied source archive: 77 tests passed, including the new Ops API tests. Your current working tree has additional later changes, so run the full suite locally after applying it.
