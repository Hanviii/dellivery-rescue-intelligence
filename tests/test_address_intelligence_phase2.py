from datetime import date

from backend.actions.tms_actions import TMSActionService
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow
from backend.conversation.address_parser import extract_address


class FakeTMS:
    def __init__(self):
        self.calls = []
    def check_pincode(self, pin):
        self.calls.append(("check_pincode", pin))
        return {"valid": True, "serviceable": True}
    def update_address(self, awb, **kwargs):
        self.calls.append(("address", awb, kwargs))
        return {"status": "accepted"}
    def schedule_reattempt(self, *args): return {"status": "accepted"}
    def switch_to_prepaid(self, *args): return {"status": "accepted"}
    def opt_out(self, *args): return {"status": "accepted"}


def test_multilingual_structured_address_examples():
    examples = [
        ("Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021", "House 14, 2nd Cross, Kamaraj Nagar", "Hanuman temple", "Pune", "411021"),
        ("Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 226010", "Flat 302, Shanti Apartments, Sector 21", "Reliance Fresh", "Lucknow", "226010"),
        ("पता गलत है। House 14, 2nd Cross, Kamaraj Nagar, SBI ATM के पास, पिनकोड 400021", "House 14, 2nd Cross, Kamaraj Nagar", "SBI ATM", "Mumbai", "400021"),
        ("முகவரி தவறு. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh அருகில், பின்கோடு 600020", "Flat 302, Shanti Apartments, Sector 21", "Reliance Fresh", "Chennai", "600020"),
    ]
    for message, line1, landmark, city, pin in examples:
        result = extract_address(message, {"address": {"city": city}})
        assert (result["line1"], result["landmark"], result["city"], result["pincode"]) == (line1, landmark, city, pin)


def test_pincode_correction_preserves_original_address(tmp_path):
    tms = FakeTMS()
    store = SQLiteConversationStore(tmp_path / "address-phase2.sqlite3")
    workflow = ConversationWorkflow(TMSActionService(tms, today=lambda: date(2026, 12, 25)), store)
    state = workflow.start({"awb": "ADDRESS-PHASE2", "reason_code": "ADDRESS_ISSUE", "address": {"city": "Pune"}})
    workflow.receive(state.conversation_id,
        "Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 41102")
    reply = workflow.receive(state.conversation_id, "Sorry, 411021 hai")
    assert "Reply YES" in reply[0]
    assert state.collected["address_line1"] == "House 14, 2nd Cross, Kamaraj Nagar"
    assert state.collected["address_landmark"] == "Hanuman temple"
    assert state.collected["address_pincode"] == "411021"
    assert [call[0] for call in tms.calls] == ["check_pincode"]
    workflow.receive(state.conversation_id, "YES")
    assert [call[0] for call in tms.calls] == ["check_pincode", "check_pincode", "address"]
