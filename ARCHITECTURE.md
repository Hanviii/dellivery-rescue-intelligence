# Dellivery Rescue Intelligence — Architecture

## 1. System Overview

Dellivery Rescue Intelligence is a modular shipment recovery system that processes Non-Delivery Reports (NDRs), communicates with customers, manages recovery decisions, and exposes unresolved cases to operations teams.

## 2. Architecture Diagram

```mermaid
flowchart TD
    A[TMS / NDR Events] --> B[Conversation API]
    B --> C[Intent Detection]
    C --> D[Recovery Decision Engine]
    D --> E[Conversation Orchestrator]
    E --> F{Recovery Outcome}
    F -->|Confirmed action| G[TMS Action Layer]
    F -->|Needs human support| H[Ops API]
    F -->|Opt-out| I[Opt-out State]
    G --> J[TMS Sandbox]
    H --> K[SQLite Persistence]
    E --> K
    G --> K
```

## 3. Main Components

### Conversation API
Built with FastAPI. Exposes endpoints for starting evaluation conversations and receiving customer messages.

### Intent Detection
Identifies customer intent from English, Hindi, Hinglish, and Tamil messages. Deterministic patterns handle supported intents, with optional local LLM-based extraction.

### Recovery Decision Engine
Applies recovery policies and determines whether a customer response should lead to a supported recovery action, clarification, or human escalation.

### Conversation Orchestrator
Maintains conversation stages and controls the interaction flow, including confirmation, reminders, refusal handling, and escalation.

### TMS Action Layer
Communicates with the TMS sandbox. Validates recovery inputs and requires confirmation before executing supported actions.

### TMS Integration
Uses HTTP requests to interact with TMS endpoints. Write operations use idempotency keys to reduce duplicate actions during retries.

### Persistence Layer
Uses SQLite to store conversation state, operational cases, notes, and event history.

### Operations API
Provides bearer-token-protected endpoints for listing cases, viewing case details, claiming cases, adding notes, and resolving cases.

## 4. Data Model

The persistence layer maintains:

| Data | Purpose |
|---|---|
| Conversations | Conversation identifier, state, and status |
| Conversation events | Record of conversation and workflow events |
| Operations cases | Human takeover and case management |
| Operations notes | Notes added by operators |
| Audit events | Operational action history |

The challenge dataset contains NDR events and sample conversations. Customer phone numbers and addresses should not be sent to third-party AI services or included in external logs.

## 5. Recovery Workflow

1. An NDR case enters the application.
2. The conversation workflow processes customer responses.
3. Intent detection identifies the customer's request.
4. The recovery policy determines the next appropriate step.
5. The system gathers missing information and requests confirmation.
6. Confirmed supported actions are validated and sent to TMS.
7. Unresolved cases are exposed through the Ops API for human review.

## 6. Safety and Reliability

- Explicit customer confirmation before supported recovery writes.
- Idempotency keys for TMS write operations.
- Pincode serviceability validation before address updates.
- STOP opt-out handling.
- Persistent refusal is not handled through repeated persuasion.
- Human escalation for unresolved cases.
- Retry handling for transient TMS failures.
- No unsupported promises of refunds, discounts, or free delivery.

## 7. Design Trade-offs

**Deterministic policies with optional LLM support**

Recovery actions affect real shipments. Deterministic rules provide predictable validation and execution, while language models can assist with interpreting customer messages.

**SQLite for the prototype**

SQLite provides simple local persistence and low setup overhead. A managed database is more appropriate for production and multi-instance deployment.

**Human escalation**

Not every customer response should trigger automation. Human review is retained for ambiguous or unresolved cases.

**Single-operator operations workflow**

The current Ops API uses token-based authentication and is intended as a prototype. Production deployment requires proper user identities, role-based access, and audit controls.

## 8. Current Limitations

- Production background scheduling is not implemented.
- A visual operations dashboard is not implemented.
- Render's ephemeral filesystem is not suitable for durable SQLite persistence.
- Local Ollama availability is not guaranteed in the hosted environment.
- The current operations workflow is not a multi-user production system.

## 9. Future Architecture Improvements

- Managed persistent database.
- Background job queue and scheduled outreach.
- Web-based operations dashboard.
- Multi-operator authentication and role-based authorization.
- Production monitoring, tracing, and alerting.
- Expanded multilingual evaluation and address validation.
