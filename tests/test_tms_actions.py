from datetime import date
import pytest

from backend.actions.tms_actions import TMSActionService, ActionValidationError


class FakeTMS:
    def __init__(self, pincode_result=None):
        self.pincode_result = pincode_result or {"valid": True, "serviceable": True}
        self.calls = []
    def schedule_reattempt(self, *args):
        self.calls.append(("reattempt", args)); return {"status": "scheduled"}
    def check_pincode(self, pin):
        self.calls.append(("pincode", pin)); return self.pincode_result
    def update_address(self, awb, **kwargs):
        self.calls.append(("address", awb, kwargs)); return {"status": "updated"}
    def switch_to_prepaid(self, awb):
        self.calls.append(("prepaid", awb)); return {"status": "updated"}
    def opt_out(self, awb):
        self.calls.append(("opt_out", awb)); return {"status": "opted_out"}


def test_reattempt_requires_explicit_confirmation():
    t = FakeTMS(); svc = TMSActionService(t, today=lambda: date(2026, 12, 25))
    with pytest.raises(ActionValidationError):
        svc.schedule_reattempt("A1", delivery_date="2026-12-26", slot="morning", confirmed=False)
    assert not t.calls


def test_reattempt_rejects_sunday_and_more_than_three_days():
    svc = TMSActionService(FakeTMS(), today=lambda: date(2026, 12, 25))
    for d in ("2026-12-27", "2026-12-29"):
        with pytest.raises(ActionValidationError):
            svc.schedule_reattempt("A1", delivery_date=d, slot="morning", confirmed=True)


def test_reattempt_calls_tms_after_validation():
    t = FakeTMS(); svc = TMSActionService(t, today=lambda: date(2026, 12, 25))
    assert svc.schedule_reattempt("A1", delivery_date="2026-12-26", slot="evening", confirmed=True) == {"status": "scheduled"}
    assert t.calls[0][0] == "reattempt"


def test_address_checks_pincode_before_write():
    t = FakeTMS(); svc = TMSActionService(t)
    result = svc.update_address("A1", line1="12 Main Road", landmark="Near park", city="Bengaluru", pincode="560001", confirmed=True)
    assert result["status"] == "updated"
    assert [c[0] for c in t.calls] == ["pincode", "address"]


def test_unverified_pincode_blocks_address_write():
    t = FakeTMS({"valid": False}); svc = TMSActionService(t)
    with pytest.raises(ActionValidationError):
        svc.update_address("A1", line1="12 Main Road", landmark="Near park", city="Bengaluru", pincode="560001", confirmed=True)
    assert [c[0] for c in t.calls] == ["pincode"]


def test_invalid_pincode_blocks_tms_lookup():
    t = FakeTMS(); svc = TMSActionService(t)
    with pytest.raises(ActionValidationError):
        svc.update_address("A1", line1="12 Main Road", landmark="Near park", city="Bengaluru", pincode="123", confirmed=True)
    assert not t.calls


def test_prepaid_requires_confirmation_and_does_not_claim_payment_link():
    t = FakeTMS(); svc = TMSActionService(t)
    with pytest.raises(ActionValidationError):
        svc.switch_to_prepaid("A1", confirmed=False)
    assert svc.switch_to_prepaid("A1", confirmed=True) == {"status": "updated"}
    assert t.calls == [("prepaid", "A1")]


def test_stop_opt_out_and_refusal_handoff():
    t = FakeTMS(); svc = TMSActionService(t)
    assert svc.opt_out("A1")["status"] == "opted_out"
    assert svc.refusal_requires_human_review()["status"] == "human_takeover"


def test_nested_pincode_serviceability_response_is_supported():
    t = FakeTMS({"data": {"serviceable": True}})
    svc = TMSActionService(t)
    assert svc.validate_pincode("560001") is True
    assert t.calls == [("pincode", "560001")]
