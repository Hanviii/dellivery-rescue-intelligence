import requests
import pytest
from unittest.mock import Mock
from backend.integrations.tms_client import TMSClient, make_idempotency_key


class NoWaitLimiter:
    def acquire(self):
        pass


def response(status=200, payload=None, headers=None):
    r = Mock()
    r.status_code = status
    r.ok = 200 <= status < 400
    r.headers = headers or {}
    r.content = b"{}" if payload is None else b'{"ok":true}'
    r.text = "mock response"
    r.json.return_value = {} if payload is None else payload
    return r


def test_write_requires_idempotency_key():
    client = TMSClient("test", session=Mock(), rate_limiter=NoWaitLimiter())
    with pytest.raises(ValueError):
        client._request("POST", "/v1/shipments/AWB/reattempt", json_body={})


def test_idempotency_key_is_stable_for_same_logical_write():
    payload = {"date": "2026-12-26", "slot": "evening"}
    assert make_idempotency_key("AWB1", "reattempt", payload) == make_idempotency_key("AWB1", "reattempt", payload)
    assert make_idempotency_key("AWB1", "reattempt", payload) != make_idempotency_key("AWB2", "reattempt", payload)


def test_write_sends_idempotency_header():
    session = Mock()
    session.request.return_value = response(200, {"ok": True})
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter())
    client.schedule_reattempt("AWB1", "2026-12-26", "evening")
    kwargs = session.request.call_args.kwargs
    assert kwargs["headers"]["Idempotency-Key"].startswith("dellivery-reattempt-")

def test_address_update_sends_correct_payload_and_idempotency_key():
    session = Mock()
    session.request.return_value = response(200, {"ok": True})

    client = TMSClient(
        "https://sandbox.example.com",
        session=session,
        rate_limiter=NoWaitLimiter(),
    )

    client.update_address(
        "AWB-ADDRESS-TEST",
        line1="12 Main Road",
        landmark="Near City Park",
        city="Bengaluru",
        pincode="560001",
    )

    kwargs = session.request.call_args.kwargs

    args = session.request.call_args.args

    assert args[0] == "POST"
    assert args[1].endswith(
    "/v1/shipments/AWB-ADDRESS-TEST/address"
    )
    assert kwargs["json"] == {
        "line1": "12 Main Road",
        "landmark": "Near City Park",
        "city": "Bengaluru",
        "pincode": "560001",
    }
    assert kwargs["headers"]["Idempotency-Key"].startswith(
        "dellivery-address-"
    )


def test_5xx_retry_reuses_same_idempotency_key(monkeypatch):
    session = Mock()
    session.request.side_effect = [response(500), response(200, {"ok": True})]
    monkeypatch.setattr("backend.integrations.tms_client.time.sleep", lambda _: None)
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter(), max_retries=1)
    client.schedule_reattempt("AWB1", "2026-12-26", "evening")
    headers = [call.kwargs["headers"]["Idempotency-Key"] for call in session.request.call_args_list]
    assert headers[0] == headers[1]


def test_4xx_is_not_retried():
    session = Mock()
    session.request.return_value = response(400)
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter(), max_retries=3)
    with pytest.raises(Exception):
        client.get_ndrs()
    assert session.request.call_count == 1


def test_pagination_yields_all_pages(monkeypatch):
    session = Mock()
    session.request.side_effect = [
        response(200, {"ndr_events": [{"awb": "A"}], "next_page": 2}),
        response(200, {"ndr_events": [{"awb": "B"}], "next_page": None}),
    ]
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter())
    assert [x["awb"] for x in client.iter_ndrs()] == ["A", "B"]
    assert session.request.call_count == 2


def test_pagination_loop_is_rejected():
    session = Mock()
    session.request.return_value = response(200, {"ndr_events": [], "next_page": 1})
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter())
    with pytest.raises(Exception, match="pagination loop"):
        list(client.iter_ndrs())


def test_429_honours_retry_after(monkeypatch):
    session = Mock()
    session.request.side_effect = [response(429, headers={"Retry-After": "0"}), response(200, {"ok": True})]
    monkeypatch.setattr("backend.integrations.tms_client.time.sleep", lambda _: None)
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter(), max_retries=1)
    assert client.get_ndrs() == {"ok": True}
    assert session.request.call_count == 2


def test_pagination_uses_actual_tms_data_key():
    session = Mock()
    session.request.side_effect = [
        response(200, {"data": [{"awb": "A"}], "page": 1, "per_page": 50, "total": 2, "next_page": 2}),
        response(200, {"data": [{"awb": "B"}], "page": 2, "per_page": 50, "total": 2, "next_page": None}),
    ]
    client = TMSClient("test", session=session, rate_limiter=NoWaitLimiter())
    assert [x["awb"] for x in client.iter_ndrs()] == ["A", "B"]
    assert session.request.call_count == 2
