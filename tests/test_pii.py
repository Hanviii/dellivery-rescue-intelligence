from backend.domain.pii import mask_pii, safe_ndr_context


def test_masks_indian_phone_and_email():
    value = mask_pii("Call +91 98765 43210 or test.person@example.com")
    assert "98765" not in value
    assert "example.com" not in value
    assert "[PHONE REDACTED]" in value
    assert "[EMAIL REDACTED]" in value


def test_model_context_omits_customer_and_address_objects():
    ndr = {
        "ndr_id": "NDR1", "reason_code": "ADDRESS_ISSUE",
        "customer": {"phone": "9876543210"},
        "address": {"line1": "private address"},
        "courier_remark": "No answer",
    }
    safe = safe_ndr_context(ndr)
    assert "customer" not in safe
    assert "address" not in safe
