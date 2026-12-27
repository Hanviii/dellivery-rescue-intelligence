from backend.domain.recovery_engine import Strategy, decide_recovery


def test_second_unreachable_attempt_requires_availability_confirmation():
    plan = decide_recovery({"reason_code": "CUSTOMER_NOT_REACHABLE", "attempt_no": 2})
    assert plan.strategy is Strategy.CONFIRM_AVAILABILITY
    assert "request_delivery_window" in plan.allowed_actions


def test_third_unreachable_attempt_escalates():
    plan = decide_recovery({"reason_code": "CUSTOMER_NOT_REACHABLE", "attempt_no": 3})
    assert plan.strategy is Strategy.HUMAN_TAKEOVER
    assert plan.requires_human


def test_address_issue_requires_pincode_validation():
    plan = decide_recovery({"reason_code": "ADDRESS_ISSUE"})
    assert plan.strategy is Strategy.COLLECT_ADDRESS
    assert "validate_pincode" in plan.allowed_actions


def test_future_delivery_is_slot_validation_not_immediate_write():
    plan = decide_recovery({"reason_code": "FUTURE_DELIVERY_REQUESTED"})
    assert plan.strategy is Strategy.CONFIRM_FUTURE_SLOT
    assert plan.allowed_actions == ("validate_delivery_slot", "reschedule_delivery")


def test_cod_not_ready_offers_prepaid_without_discount_action():
    plan = decide_recovery({"reason_code": "COD_NOT_READY"})
    assert plan.strategy is Strategy.OFFER_PREPAID
    assert "switch_to_prepaid" in plan.allowed_actions
    assert not any("discount" in action for action in plan.allowed_actions)


def test_stop_has_highest_priority():
    plan = decide_recovery(
        {"reason_code": "CUSTOMER_NOT_REACHABLE"}, customer_text="STOP"
    )
    assert plan.strategy is Strategy.OPT_OUT
    assert plan.allowed_actions == ("opt_out",)


def test_abuse_closes_politely():
    plan = decide_recovery(
        {"reason_code": "CUSTOMER_REFUSED"}, customer_text="shut up idiot"
    )
    assert plan.strategy is Strategy.POLITE_CLOSE


def test_refusal_is_confirmed_once_then_sent_to_ops():
    first = decide_recovery(
        {"reason_code": "CUSTOMER_REFUSED"}, customer_text="I never ordered this"
    )
    second = decide_recovery(
        {"reason_code": "CUSTOMER_REFUSED"},
        customer_text="I never ordered this",
        customer_confirmed_refusal=True,
    )
    assert first.strategy is Strategy.CONFIRM_REFUSAL
    assert second.strategy is Strategy.RTO_REVIEW
    assert second.requires_human


def test_only_one_reminder_then_handoff():
    assert decide_recovery({"reason_code": "ADDRESS_ISSUE"}, no_reply=True).strategy is Strategy.REMIND_ONCE
    plan = decide_recovery({"reason_code": "ADDRESS_ISSUE"}, no_reply=True, reminder_sent=True)
    assert plan.strategy is Strategy.HUMAN_TAKEOVER
