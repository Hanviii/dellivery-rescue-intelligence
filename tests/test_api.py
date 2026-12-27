from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.conversation.persistence import SQLiteConversationStore
from backend.conversation.workflow import ConversationWorkflow
from backend.actions.tms_actions import TMSActionService

class FakeTMS:
    def __init__(self):
        self.calls=[]
    def iter_ndrs(self, status="open", per_page=50):
        yield {"awb":"AWB-123","brand":"Wakefit","reason_code":"CUSTOMER_NOT_REACHABLE",
               "courier_remark":"No answer","attempt_no":1,"payment_mode":"COD"}
    def opt_out(self, awb): self.calls.append(("opt_out",awb)); return {"status":"accepted"}
    def schedule_reattempt(self, awb, d, slot): self.calls.append(("reattempt",awb,d,slot)); return {"status":"accepted"}
    def switch_to_prepaid(self, awb): self.calls.append(("prepaid",awb)); return {"status":"accepted"}
    def check_pincode(self, pin): return {"valid":True, "serviceable":True}
    def update_address(self, awb, **kwargs): self.calls.append(("address",awb,kwargs)); return {"status":"accepted"}

def test_eval_contract_start_and_message(tmp_path):
    tms=FakeTMS()
    def factory(_key):
        return ConversationWorkflow(TMSActionService(tms),SQLiteConversationStore(tmp_path/"api.sqlite3"))
    client=TestClient(create_app(workflow_factory=factory))
    start=client.post("/api/eval/conversations",json={"awb":"AWB-123","tms_api_key":"test-key"})
    assert start.status_code==200
    data=start.json()
    assert data["conversation_id"]
    assert data["messages"] and "text" in data["messages"][0]
    message=client.post(f"/api/eval/conversations/{data['conversation_id']}/messages",json={"text":"yes"})
    assert message.status_code==200
    assert message.json()["messages"]

def test_unknown_awb_returns_404(tmp_path):
    tms=FakeTMS()
    tms.iter_ndrs=lambda **kwargs: iter([])
    def factory(_key):
        return ConversationWorkflow(TMSActionService(tms),SQLiteConversationStore(tmp_path/"api.sqlite3"))
    client=TestClient(create_app(workflow_factory=factory))
    response=client.post("/api/eval/conversations",json={"awb":"MISSING","tms_api_key":"test-key"})
    assert response.status_code==404

def test_message_unknown_conversation_returns_404(tmp_path, monkeypatch):
    monkeypatch.setenv("TMS_API_KEY", "test-key")
    tms=FakeTMS()
    def factory(_key):
        return ConversationWorkflow(TMSActionService(tms),SQLiteConversationStore(tmp_path/"api.sqlite3"))
    client=TestClient(create_app(workflow_factory=factory))
    response=client.post("/api/eval/conversations/no-such-id/messages",json={"text":"hello"})
    assert response.status_code==404

def test_invalid_payload_rejected(tmp_path):
    client=TestClient(create_app(workflow_factory=lambda key: None))
    response=client.post("/api/eval/conversations",json={"awb":"","tms_api_key":""})
    assert response.status_code==422
