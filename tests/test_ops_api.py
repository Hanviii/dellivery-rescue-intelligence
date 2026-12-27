from fastapi.testclient import TestClient

from backend.actions.tms_actions import TMSActionService
from backend.api.app import create_app
from backend.conversation.models import ConversationState
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow


class FakeTMS:
    def __init__(self):
        self.calls = []

    def schedule_reattempt(self, *args, **kwargs):
        self.calls.append(("reattempt", args, kwargs))
        return {"status": "accepted"}


def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPS_API_TOKEN", "ops-test-secret")
    store_path = tmp_path / "ops.sqlite3"
    tms = FakeTMS()

    def factory(_key):
        return ConversationWorkflow(
            TMSActionService(tms), SQLiteConversationStore(store_path)
        )

    workflow = factory("test")
    state = ConversationState(
        conversation_id="conv-escalated-1",
        awb="AWB-OPS-1",
        ndr={"awb": "AWB-OPS-1", "brand": "Wakefit", "reason_code": "CUSTOMER_REFUSED"},
        status="human_takeover",
        stage="closed",
        messages=[{"role": "assistant", "text": "Referred to support."}],
    )
    workflow.store.save(state)
    workflow.store.add_event(state.awb, state.conversation_id, "human_takeover_requested", {})
    app = create_app(workflow_factory=factory)
    app.state.workflow_registry[state.conversation_id] = workflow
    return TestClient(app), workflow, tms


def auth():
    return {"Authorization": "Bearer ops-test-secret"}


def test_ops_routes_reject_missing_and_wrong_tokens(tmp_path, monkeypatch):
    client, _, _ = make_client(tmp_path, monkeypatch)
    assert client.get("/api/ops/conversations").status_code == 401
    assert client.get("/api/ops/conversations", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_ops_case_claim_notes_and_resolution_are_audited(tmp_path, monkeypatch):
    client, workflow, tms = make_client(tmp_path, monkeypatch)

    listing = client.get("/api/ops/conversations", headers=auth())
    assert listing.status_code == 200
    assert listing.json()["cases"][0]["conversation_id"] == "conv-escalated-1"

    claimed = client.post("/api/ops/conversations/conv-escalated-1/claim", headers=auth())
    assert claimed.status_code == 200
    assert claimed.json()["assigned_to"] == "demo-operator"

    note = client.post(
        "/api/ops/conversations/conv-escalated-1/notes",
        headers=auth(), json={"note": "Customer confirmed refusal; review return eligibility."},
    )
    assert note.status_code == 200

    detail = client.get("/api/ops/conversations/conv-escalated-1", headers=auth())
    assert detail.status_code == 200
    assert len(detail.json()["notes"]) == 1

    resolved = client.post(
        "/api/ops/conversations/conv-escalated-1/resolve",
        headers=auth(), json={"resolution": "Reviewed; return process handed to standard operations."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["tms_write_performed"] is False
    assert workflow.store.load("conv-escalated-1").status == "resolved"
    event_types = [item["event_type"] for item in workflow.store.timeline("AWB-OPS-1")]
    assert "ops_case_claimed" in event_types
    assert "ops_note_added" in event_types
    assert "ops_case_resolved" in event_types
    assert tms.calls == []


def test_only_escalated_cases_can_be_claimed(tmp_path, monkeypatch):
    client, workflow, _ = make_client(tmp_path, monkeypatch)
    state = workflow.store.load("conv-escalated-1")
    state.status = "active"
    workflow.store.save(state)
    response = client.post("/api/ops/conversations/conv-escalated-1/claim", headers=auth())
    assert response.status_code == 409
