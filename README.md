# Dellivery Rescue Intelligence

**AI-powered multilingual shipment recovery system**

Dellivery Rescue Intelligence helps reduce Return-to-Origin (RTO) failures by engaging customers after a Non-Delivery Report (NDR), understanding their responses, selecting appropriate recovery actions, and escalating unresolved cases to human operations.

## Problem

Failed delivery attempts caused by unreachable customers, incorrect addresses, customer refusal, and unavailable COD payments create additional logistics costs and operational effort.

The system provides a structured recovery workflow instead of relying entirely on manual customer calls.

## Solution

The application combines deterministic recovery policies, multilingual intent detection, conversation orchestration, TMS integration, and operations APIs.

### Key Features

- **Multilingual intent detection:** Supports English, Hindi, Hinglish, and Tamil.
- **Recovery workflows:** Handles reattempt scheduling, address correction, prepaid conversion, refusal, opt-out, and human escalation.
- **Address intelligence:** Extracts structured address information and validates Indian pincodes through TMS before address updates.
- **Customer confirmation:** Requires explicit confirmation before executing recovery actions.
- **TMS integration:** Supports reattempt, address, prepaid, and other supported actions with idempotency protection.
- **Conversation persistence:** Stores conversation state and operational events using SQLite.
- **Operations API:** Provides authenticated case listing, case details, operator claims, notes, and resolution.
- **Safety controls:** Handles STOP opt-outs, avoids unsupported promises, and routes unresolved cases to human operators.

## Architecture

1. TMS supplies NDR events.
2. The intent and recovery layer interprets customer messages.
3. The conversation orchestrator manages the recovery workflow.
4. The TMS action layer validates and executes confirmed actions.
5. SQLite maintains conversation state and operational records.
6. The Ops API exposes cases for human review.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the detailed architecture and design decisions.

## Technology Stack

- Python 3.13
- FastAPI
- Pydantic
- SQLite
- Requests
- Pytest
- Ollama / Llama 3.2 (local intent-extraction support)

## API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/api/eval/conversations` | Start an evaluation conversation |
| POST | `/api/eval/conversations/{conversation_id}/messages` | Send a customer message |
| GET | `/api/ops/conversations` | List operations cases |
| GET | `/api/ops/conversations/{conversation_id}` | Retrieve case details |
| POST | `/api/ops/conversations/{conversation_id}/claim` | Claim an operations case |
| POST | `/api/ops/conversations/{conversation_id}/notes` | Add an operator note |
| POST | `/api/ops/conversations/{conversation_id}/resolve` | Resolve an operations case |

All `/api/ops/*` endpoints require:

`Authorization: Bearer <OPS_API_TOKEN>`

## Local Setup

### Requirements

- Python 3.13+
- pip
- Access to the Dellivery TMS sandbox

### Installation

```bash
git clone https://github.com/Hanviii/dellivery-rescue-intelligence.git
cd dellivery-rescue-intelligence

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

### Environment Configuration

Copy `.env.example` to `.env` and configure:

```env
TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net
TMS_API_KEY=your_sandbox_api_key
OPS_API_TOKEN=your_generated_secret
CONVERSATION_DB_PATH=data/conversations.sqlite3
```

Never commit `.env` or expose API keys.

### Run the API

```bash
uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8002 --env-file .env
```

API documentation:

`http://127.0.0.1:8002/docs`

### Run Tests

```bash
python3 -m pytest -q
```

Latest local test result: **114 passed, 1 warning**.

The challenge evaluation script achieved **300/300 (100%)** on the supplied evaluation conversations. This measures the supplied evaluation set, not production delivery recovery performance.

## Deployment

The API is deployed on Render:

https://dellivery-rescue-intelligence.onrender.com

- Health check: `/health`
- Interactive API documentation: `/docs`

## Feature Status and Limitations

| Feature | Status |
|---|---|
| Multilingual intent detection | Implemented |
| Conversation orchestration | Implemented |
| Reattempt recovery workflow | Implemented |
| Address extraction and validation | Implemented; further edge-case testing needed |
| Prepaid conversion workflow | Implemented |
| TMS idempotent writes | Implemented |
| SQLite conversation persistence | Implemented |
| Authenticated Ops API | Implemented |
| Visual operations dashboard | Not implemented |
| Production background outreach scheduler | Not implemented |
| Production-grade persistent deployment storage | Not implemented |
| Multi-operator access management | Not implemented |

The current Render deployment is a demonstration deployment. SQLite data on an ephemeral instance may not survive restarts or redeployments. Local Ollama availability is not assumed in the hosted environment.

## Test Access

There are no preconfigured public demo accounts.

Operations endpoints require an `OPS_API_TOKEN`, configured by the deployment operator as an environment variable. Do not publish this token.

## AI Usage Log

- Ollama with Llama 3.2 was used for local intent-extraction support and experimentation.
- Deterministic rules and validation logic control recovery decisions and action execution.
- Customer confirmation is required before supported recovery writes.
- AI-generated interpretations are not treated as unrestricted authorization to modify TMS records.

## Future Improvements

- Production-grade scheduled customer outreach and reminder handling.
- Persistent managed database.
- Visual operations dashboard with recovery analytics.
- Improved address parsing and multilingual conversation coverage.
- Monitoring, observability, and multi-operator access controls.

## Author

**Hanvitha Koney**

