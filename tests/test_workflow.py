from datetime import date
from backend.conversation.workflow import ConversationWorkflow
from backend.conversation.persistence import SQLiteConversationStore
from backend.actions.tms_actions import TMSActionService

class FakeTMS:
    def __init__(self): self.calls=[]
    def schedule_reattempt(self, awb, d, slot): self.calls.append(("reattempt",awb,d,slot)); return {"status":"accepted","reference_id":"R1"}
    def switch_to_prepaid(self, awb): self.calls.append(("prepaid",awb)); return {"status":"accepted"}
    def opt_out(self, awb): self.calls.append(("opt_out",awb)); return {"status":"accepted"}
    def check_pincode(self, pin):
        return {"valid": True, "serviceable": True}
    def update_address(self, awb, **kwargs): self.calls.append(("address",awb,kwargs)); return {"status":"accepted"}

def make(tmp_path):
    tms=FakeTMS()
    store=SQLiteConversationStore(tmp_path/"state.sqlite3")
    return ConversationWorkflow(TMSActionService(tms, today=lambda: date(2026,12,25)),store),tms,store

def test_start_and_state_survive_restart(tmp_path):
    w,t,s=make(tmp_path); state=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    cid=state.conversation_id
    w2=ConversationWorkflow(TMSActionService(t, today=lambda: date(2026,12,25)),s)
    assert w2.orchestrator.get(cid).awb=="A1"
    assert w2.timeline("A1")[0]["event_type"]=="conversation_started"

def test_reschedule_requires_explicit_confirmation_and_tms_success(tmp_path):
    w,t,_=make(tmp_path); s=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    reply=w.receive(s.conversation_id,"Tomorrow evening")
    assert "confirm" in reply[0].lower()
    assert not t.calls
    reply=w.receive(s.conversation_id,"YES")
    assert t.calls[0][0]=="reattempt"
    assert "accepted" in reply[0].lower()
    assert w.timeline("A1")[-1]["event_type"]=="tms_action_succeeded"

def test_incomplete_reschedule_does_not_write(tmp_path):
    w,t,_=make(tmp_path); s=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    w.receive(s.conversation_id,"Tomorrow after 2 PM")
    assert not t.calls

def test_prepaid_requires_confirmation(tmp_path):
    w,t,_=make(tmp_path); s=w.start({"awb":"A1","reason_code":"COD_NOT_READY"})
    w.receive(s.conversation_id,"I want prepaid")
    assert not t.calls
    w.receive(s.conversation_id,"YES")
    assert t.calls[0][0]=="prepaid"

def test_stop_persists_optout_and_calls_tms(tmp_path):
    w,t,s=make(tmp_path); state=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    w.receive(state.conversation_id,"STOP")
    assert t.calls[0][0]=="opt_out"
    assert s.load(state.conversation_id).status=="opted_out"

def test_address_requires_explicit_confirm_and_valid_pincode(tmp_path):
    w,t,_=make(tmp_path); state=w.start({"awb":"A1","reason_code":"ADDRESS_ISSUE"})
    w.confirm_address(state.conversation_id,line1="12 Main Road",landmark="Near Park",
                      city="Bengaluru",pincode="560001",confirmed=True)
    assert t.calls[0][0]=="address"

def test_timeline_does_not_store_raw_customer_message(tmp_path):
    w,t,_=make(tmp_path); state=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    w.receive(state.conversation_id,"Tomorrow evening")
    assert "Tomorrow evening" not in str(w.timeline("A1"))


def test_pending_action_survives_restart(tmp_path):
    w,t,s=make(tmp_path)
    state=w.start({"awb":"A1","reason_code":"CUSTOMER_NOT_REACHABLE"})
    w.receive(state.conversation_id,"Tomorrow evening")
    w2=ConversationWorkflow(TMSActionService(t, today=lambda: date(2026,12,25)),s)
    w2.receive(state.conversation_id,"YES")
    assert t.calls[0][0]=="reattempt"

def test_address_confirmation_survives_restart_without_early_write(tmp_path):
    w, t, store = make(tmp_path)

    state = w.start({
        "awb": "ADDRESS-RESTART",
        "reason_code": "ADDRESS_ISSUE",
        "address": {"city": "Bengaluru"},
    })

    reply = w.receive(
        state.conversation_id,
        "Flat 302, Shanti Apartments, near SBI ATM, pincode 560038"
    )

    assert "Reply YES" in reply[0]
    assert not t.calls

    # Simulate application restart using the same persistent store.
    w2 = ConversationWorkflow(
        TMSActionService(t, today=lambda: date(2026, 12, 25)),
        store,
    )

    # Restart must not submit the pending address.
    assert not t.calls

    # Only explicit customer confirmation can trigger the write.
    reply = w2.receive(state.conversation_id, "YES")

    assert "accepted" in reply[0].lower()
    assert [call[0] for call in t.calls] == ["address"]

def test_address_message_is_structured_validated_then_confirmed(tmp_path):
    w, t, _ = make(tmp_path)
    state = w.start({"awb": "A2", "reason_code": "ADDRESS_ISSUE",
                     "address": {"city": "Bengaluru"}})
    reply = w.receive(state.conversation_id,
                      "The address is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038")
    assert "Reply YES" in reply[0]
    assert state.collected["address_line1"] == "Flat 302, Shanti Apartments, Sector 21"
    assert state.collected["address_landmark"] == "SBI ATM"
    assert state.collected["address_city"] == "Bengaluru"
    assert state.collected["address_pincode"] == "560038"
    assert [call[0] for call in t.calls] == []

    reply = w.receive(state.conversation_id, "YES")
    assert "accepted" in reply[0].lower()
    assert [call[0] for call in t.calls] == ["address"]
    assert t.calls[0][2]["line1"] == "Flat 302, Shanti Apartments, Sector 21"
    assert t.calls[0][2]["landmark"] == "SBI ATM"


def test_address_unserviceable_pincode_never_writes(tmp_path):
    w, t, _ = make(tmp_path)
    t.check_pincode = lambda pin: {"valid": False, "serviceable": False}
    state = w.start({"awb": "A3", "reason_code": "ADDRESS_ISSUE",
                     "address": {"city": "Bengaluru"}})
    reply = w.receive(state.conversation_id,
                      "Flat 302, Shanti Apartments, near SBI ATM, pincode 560038")
    assert "couldn't verify" in reply[0]
    assert not t.calls


def test_address_incomplete_details_are_not_confirmed_or_written(tmp_path):
    w, t, _ = make(tmp_path)
    state = w.start({"awb": "A4", "reason_code": "ADDRESS_ISSUE",
                     "address": {"city": "Bengaluru"}})
    reply = w.receive(state.conversation_id, "Flat 302, Shanti Apartments, pincode 560038")
    assert "couldn't identify all address details" in reply[0]
    assert not t.calls
