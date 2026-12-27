from datetime import date

from backend.actions.tms_actions import TMSActionService
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow


class FakeTMS:
    def __init__(self):
        self.calls = []

    def schedule_reattempt(self, awb, requested_date, slot):
        self.calls.append(("reattempt", awb, requested_date, slot))
        return {"status": "REATTEMPT_SCHEDULED"}

    def opt_out(self, awb):
        self.calls.append(("opt_out", awb))
        return {"status": "accepted"}



def test_workflow_uses_action_service_clock(tmp_path):
    tms = FakeTMS()
    actions = TMSActionService(tms, today=lambda: date(2026, 12, 25))
    store = SQLiteConversationStore(tmp_path / "clock.sqlite3")
    workflow = ConversationWorkflow(actions, store)
    state = workflow.start({"awb": "CLOCK-1", "reason_code": "CUSTOMER_NOT_REACHABLE"})

    prompt = workflow.receive(state.conversation_id, "Tomorrow morning")
    assert "2026-12-26" in prompt[0]
    workflow.receive(state.conversation_id, "YES")

    assert tms.calls == [("reattempt", "CLOCK-1", "2026-12-26", "morning")]
    assert store.load(state.conversation_id).status == "resolved"


def test_sunday_request_is_rejected_before_confirmation(tmp_path):
    tms = FakeTMS()
    actions = TMSActionService(tms, today=lambda: date(2026, 12, 26))
    store = SQLiteConversationStore(tmp_path / "sunday.sqlite3")
    workflow = ConversationWorkflow(actions, store)
    state = workflow.start({"awb": "SUNDAY-1", "reason_code": "CUSTOMER_NOT_REACHABLE"})

    reply = workflow.receive(state.conversation_id, "Tomorrow morning")

    assert "Sunday delivery is not available" in reply[0]
    assert not tms.calls
    assert store.load(state.conversation_id).status == "active"
    assert store.timeline("SUNDAY-1")[-1]["event_type"] == "reschedule_slot_unavailable"
