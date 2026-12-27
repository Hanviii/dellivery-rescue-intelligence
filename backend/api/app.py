"""FastAPI endpoints for evaluation and authenticated operations workflows."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from backend.actions.tms_actions import TMSActionService
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow
from backend.integrations.tms_client import TMSAPIError, TMSClient


class StartConversationRequest(BaseModel):
    awb: str = Field(min_length=1, max_length=128)
    tms_api_key: str = Field(min_length=1, max_length=512)


class CustomerMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class OpsNoteRequest(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class OpsResolveRequest(BaseModel):
    resolution: str = Field(min_length=3, max_length=500)


OPS_OPERATOR_ID = "demo-operator"


def create_app(*, workflow_factory: Callable[[str], ConversationWorkflow] | None = None) -> FastAPI:
    app = FastAPI(title="Dellivery Rescue Intelligence API", version="0.7.0")
    app.state.workflow_factory = workflow_factory or _default_workflow_factory
    app.state.workflow_registry = {}

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "dellivery-rescue-intelligence"}

    # Evaluation routes deliberately retain their existing public contract.
    @app.post("/api/eval/conversations")
    def start_evaluation_conversation(payload: StartConversationRequest):
        try:
            workflow = app.state.workflow_factory(payload.tms_api_key)
            ndr = _find_open_ndr(workflow.actions.tms, payload.awb)
            if ndr is None:
                raise HTTPException(status_code=404, detail="No open NDR found for this AWB")
            state = workflow.start(ndr)
            app.state.workflow_registry[state.conversation_id] = workflow
            return {
                "conversation_id": state.conversation_id,
                "messages": [{"text": item["text"]} for item in state.messages if item["role"] == "assistant"],
            }
        except HTTPException:
            raise
        except TMSAPIError as exc:
            raise HTTPException(status_code=502, detail="Could not read NDR from TMS") from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Could not start conversation") from exc

    @app.post("/api/eval/conversations/{conversation_id}/messages")
    def send_evaluation_message(conversation_id: str, payload: CustomerMessageRequest):
        workflow = app.state.workflow_registry.get(conversation_id)
        if workflow is None:
            api_key = os.getenv("TMS_API_KEY")
            if not api_key:
                raise HTTPException(
                    status_code=503,
                    detail="Conversation recovery is unavailable: TMS_API_KEY is not configured",
                )
            try:
                recovered_workflow = app.state.workflow_factory(api_key)
                if recovered_workflow.store.load(conversation_id) is None:
                    raise HTTPException(status_code=404, detail="Conversation not found")
                workflow = recovered_workflow
                app.state.workflow_registry[conversation_id] = workflow
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=503, detail="Could not restore conversation") from exc
        try:
            replies = workflow.receive(conversation_id, payload.text)
            return {"messages": [{"text": item} for item in replies]}
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Could not process customer message") from exc

    def require_ops_auth(authorization: str | None) -> None:
        expected = os.getenv("OPS_API_TOKEN", "").strip()
        if not expected:
            raise HTTPException(status_code=503, detail="Operations authentication is not configured")
        supplied = authorization or ""
        prefix = "Bearer "
        if not supplied.startswith(prefix) or not secrets.compare_digest(supplied[len(prefix):], expected):
            raise HTTPException(status_code=401, detail="Invalid or missing operations token",
                                headers={"WWW-Authenticate": "Bearer"})

    def get_ops_workflow(conversation_id: str | None = None) -> ConversationWorkflow:
        for workflow in app.state.workflow_registry.values():
            if conversation_id is None or workflow.store.load(conversation_id) is not None:
                return workflow
        api_key = os.getenv("TMS_API_KEY")
        if not api_key:
            raise HTTPException(status_code=503, detail="Operations storage is unavailable")
        try:
            return app.state.workflow_factory(api_key)
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not open operations storage") from exc

    @app.get("/api/ops/conversations")
    def list_ops_conversations(
        status: str = Query(default="human_takeover", pattern="^(human_takeover|active|resolved|opted_out|closed|superseded|all)$"),
        authorization: str | None = Header(default=None),
    ):
        require_ops_auth(authorization)
        workflow = get_ops_workflow()
        selected_status = None if status == "all" else status
        return {"cases": workflow.store.list_ops_cases(selected_status)}

    @app.get("/api/ops/conversations/{conversation_id}")
    def get_ops_conversation(conversation_id: str, authorization: str | None = Header(default=None)):
        require_ops_auth(authorization)
        workflow = get_ops_workflow(conversation_id)
        state = workflow.store.load(conversation_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {
            "conversation": state.to_dict(),
            "timeline": workflow.store.timeline(state.awb),
            "notes": workflow.store.ops_notes(conversation_id),
        }

    @app.post("/api/ops/conversations/{conversation_id}/claim")
    def claim_ops_conversation(conversation_id: str, authorization: str | None = Header(default=None)):
        require_ops_auth(authorization)
        workflow = get_ops_workflow(conversation_id)
        state = workflow.store.load(conversation_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if state.status != "human_takeover":
            raise HTTPException(status_code=409, detail="Only escalated conversations can be claimed")
        try:
            claim = workflow.store.claim_ops_case(conversation_id, OPS_OPERATOR_ID)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        workflow.store.add_event(state.awb, conversation_id, "ops_case_claimed",
                                 {"operator_id": OPS_OPERATOR_ID})
        return {"conversation_id": conversation_id, **claim}

    @app.post("/api/ops/conversations/{conversation_id}/notes")
    def add_ops_note(conversation_id: str, payload: OpsNoteRequest,
                     authorization: str | None = Header(default=None)):
        require_ops_auth(authorization)
        workflow = get_ops_workflow(conversation_id)
        state = workflow.store.load(conversation_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        cases = workflow.store.list_ops_cases(None)
        case = next((item for item in cases if item["conversation_id"] == conversation_id), None)
        if not case or case["assigned_to"] != OPS_OPERATOR_ID or case["resolved_at"]:
            raise HTTPException(status_code=409, detail="Claim this open case before adding notes")
        note = workflow.store.add_ops_note(conversation_id, OPS_OPERATOR_ID, payload.note.strip())
        workflow.store.add_event(state.awb, conversation_id, "ops_note_added",
                                 {"operator_id": OPS_OPERATOR_ID, "note_id": note["id"]})
        return {"note": note}

    @app.post("/api/ops/conversations/{conversation_id}/resolve")
    def resolve_ops_conversation(conversation_id: str, payload: OpsResolveRequest,
                                 authorization: str | None = Header(default=None)):
        require_ops_auth(authorization)
        workflow = get_ops_workflow(conversation_id)
        state = workflow.store.load(conversation_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if state.status != "human_takeover":
            raise HTTPException(status_code=409, detail="Only escalated conversations can be resolved here")
        if not workflow.store.resolve_ops_case(conversation_id, OPS_OPERATOR_ID, payload.resolution.strip()):
            raise HTTPException(status_code=409, detail="Claim this case before resolving it")
        # Ops resolution closes the conversation only. It does not trigger a TMS write.
        state.status = "resolved"
        state.stage = "closed"
        state.collected.pop("__pending_action", None)
        if hasattr(workflow, "_pending"):
            workflow._pending.pop(conversation_id, None)
        workflow.store.save(state)
        workflow.store.add_event(state.awb, conversation_id, "ops_case_resolved",
                                 {"operator_id": OPS_OPERATOR_ID, "resolution": payload.resolution.strip()})
        return {"conversation_id": conversation_id, "status": "resolved",
                "resolution": payload.resolution.strip(), "tms_write_performed": False}

    return app


def _find_open_ndr(tms: TMSClient, awb: str) -> dict | None:
    wanted = awb.strip()
    for record in tms.iter_ndrs(status="open", per_page=50):
        if str(record.get("awb", "")).strip() == wanted:
            return record
    return None


def _default_workflow_factory(api_key: str) -> ConversationWorkflow:
    tms = TMSClient(api_key=api_key)
    actions = TMSActionService(tms)
    db_path = os.getenv("CONVERSATION_DB_PATH", "data/conversations.sqlite3")
    store = SQLiteConversationStore(Path(db_path))
    return ConversationWorkflow(actions=actions, store=store)


app = create_app()
