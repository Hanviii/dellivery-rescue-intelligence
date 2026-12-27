from datetime import date

from backend.actions.tms_actions import TMSActionService
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow


class FakeTMS:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def schedule_reattempt(self, awb, d, slot):
        self.calls.append(("reattempt", awb, d, slot))
        if self.fail:
            raise RuntimeError("sandbox unavailable")
        return {"status": "REATTEMPT_SCHEDULED", "reference_id": "R1"}

    def switch_to_prepaid(self, awb):
        self.calls.append(("prepaid", awb))
        return {"status": "accepted"}

    def opt_out(self, awb):
        self.calls.append(("opt_out", awb))
        return {"status": "accepted"}

    def check_pincode(self, pin):
        return {"valid": True, "serviceable": True}

    def update_address(self, awb, **kwargs):
        self.calls.append(("address", awb, kwargs))
        return {"status": "accepted"}


def build(tmp_path, fail=False):
    tms = FakeTMS(fail=fail)
    store = SQLiteConversationStore(tmp_path / "state.sqlite3")
    workflow = ConversationWorkflow(
        TMSActionService(tms, today=lambda: date(2026, 12, 25)), store
    )
    return workflow, tms, store


def test_successful_tms_action_resolves_conversation(tmp_path):
    workflow, tms, store = build(tmp_path)
    state = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    workflow.receive(state.conversation_id, "Tomorrow morning")
    reply = workflow.receive(state.conversation_id, "YES")

    saved = store.load(state.conversation_id)
    assert tms.calls and tms.calls[0][0] == "reattempt"
    assert saved.status == "resolved"
    assert saved.stage == "closed"
    assert "accepted" in reply[0].lower()
    assert store.timeline("A1")[-1]["event_type"] == "tms_action_succeeded"
    assert workflow.receive(state.conversation_id, "Hello") == [
        "This conversation is no longer active. Please contact customer support for help."
    ]


def test_duplicate_start_reuses_existing_active_conversation(tmp_path):
    workflow, _, store = build(tmp_path)
    first = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    second = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})

    assert first.conversation_id == second.conversation_id
    assert len([e for e in store.timeline("A1") if e["event_type"] == "conversation_started"]) == 1


def test_success_supersedes_older_duplicate_active_threads(tmp_path):
    workflow, _, store = build(tmp_path)
    old = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    # Simulate a duplicate created by an earlier version of the API.
    workflow.orchestrator._states.pop(old.conversation_id, None)
    new_state = workflow.orchestrator.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    store.save(new_state)
    store.add_event("A1", new_state.conversation_id, "conversation_started", {})
    workflow.orchestrator._states[new_state.conversation_id] = new_state

    workflow.receive(new_state.conversation_id, "Tomorrow morning")
    workflow.receive(new_state.conversation_id, "YES")

    assert store.load(new_state.conversation_id).status == "resolved"
    assert store.load(old.conversation_id).status == "superseded"


def test_failed_tms_write_escalates_but_never_resolves(tmp_path):
    workflow, _, store = build(tmp_path, fail=True)
    state = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    workflow.receive(state.conversation_id, "Tomorrow morning")
    reply = workflow.receive(state.conversation_id, "YES")

    saved = store.load(state.conversation_id)
    assert saved.status == "human_takeover"
    assert saved.status != "resolved"
    assert "haven't marked it as successful" in reply[0]
    assert store.timeline("A1")[-1]["event_type"] == "tms_action_failed"


def test_duplicate_active_records_are_reduced_to_one_on_start(tmp_path):
    workflow, _, store = build(tmp_path)
    first = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    # Simulate a duplicate row from a previous run/version.
    duplicate = workflow.orchestrator.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    store.save(duplicate)

    returned = workflow.start({"awb": "A1", "reason_code": "CUSTOMER_NOT_REACHABLE"})
    assert returned.conversation_id in {first.conversation_id, duplicate.conversation_id}
    active = [s for s in store.load_all() if s.awb == "A1" and s.status == "active"]
    assert len(active) == 1
    assert any(s.status == "superseded" for s in store.load_all() if s.awb == "A1")
