"""Connected sources: the /api/sources/:id/connection endpoints, the connection summary on a
source, event recovery, the no-retry rule for connect, and keeping the provider key out of
repr(), logs and errors.

Every response mocked here has the shape api/src/routes/sources.ts (formatConnection) and
api/src/routes/events.ts send.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from hookbase import (
    APIError,
    AsyncHookbase,
    ConflictError,
    Hookbase,
    NetworkError,
    RateLimitError,
    TimeoutError,
    ValidationError,
)
from hookbase.models import (
    ConnectSourceParams,
    ConnectSourceResult,
    DisconnectSourceResult,
    RecoveryItem,
    SourceConnection,
    UpdateSourceConnectionParams,
)

from ..conftest import TEST_API_KEY, make_paginated_response, sent_body

CONNECTION_PATH = "/api/sources/src_1/connection"
KEY = "rk_live_FAKE-qz7Xv-Wq4mJ-9dLr-T2c8"

CONNECTION = {
    "id": "6f1c1a52-1d55-4b0e-9b8e-6c2f1f7f0a11",
    "provider": "stripe",
    "environment": "live",
    "status": "active",
    "credentialHint": "rk_live_…nted",
    "credentialExpiresAt": None,
    "accountLabel": "Stripe (live mode)",
    "remoteId": "we_123",
    "events": ["*"],
    "priorSourceSettings": {
        "provider": None, "hadSigningSecret": False, "rejectInvalidSignatures": False,
        "dedupEnabled": False, "dedupStrategy": None, "dedupWindowHours": 24,
        "dedupCustomHeader": None,
    },
    "githubTarget": None,
    "reconcileEnabled": True,
    "running": False,
    "nextRunAt": "2026-11-27T12:15:00.000Z",
    "lastRunAt": "2026-11-27T12:00:00.000Z",
    "lastRun": {
        "startedAt": "2026-11-27T12:00:00.000Z", "finishedAt": "2026-11-27T12:00:03.000Z",
        "found": 4, "alreadyReceived": 1, "recovered": 3, "requested": 0, "gaveUp": 0,
        "behind": False, "stoppedReason": "caught_up",
    },
    "lastError": None,
    "consecutiveFailures": 0,
    "recoveredTotal": 12,
    "createdAt": "2026-11-25T10:00:00.000Z",
    "updatedAt": "2026-11-27T12:00:03.000Z",
}
GITHUB_CONNECTION = {
    **CONNECTION,
    "provider": "github",
    "credentialHint": "github_pat_…beef",
    "credentialExpiresAt": "2027-01-01T00:00:00.000Z",
    "accountLabel": "acme/api",
    "events": ["push", "pull_request"],
    "githubTarget": {"kind": "repo", "owner": "acme", "repo": "api"},
    "lastRun": None,
}
ITEM = {
    "providerEventId": "evt_1", "method": "self_ingest", "status": "recovered", "attempts": 1,
    "providerRef": None, "eventId": "0c3b2a1f-0000-4000-8000-000000000001",
    "firstSeenAt": "2026-11-27T12:00:01.000Z", "lastAttemptAt": "2026-11-27T12:00:02.000Z",
    "recoveredAt": "2026-11-27T12:00:02.000Z",
}
SOURCE = {"id": "src_1", "name": "Stripe", "slug": "stripe", "provider": "stripe"}
SUMMARY = {"provider": "stripe", "status": "active", "environment": "live",
           "reconcileEnabled": True}


@pytest.fixture
def sleeps(monkeypatch):
    """Record every sleep the transports ask for instead of waiting."""
    recorded: list[float] = []
    monkeypatch.setattr("hookbase._client.time.sleep", recorded.append)

    async def _fast(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", _fast)
    monkeypatch.setattr("hookbase._client.random.random", lambda: 0.0)
    return recorded


# --------------------------------------------------------------------------- endpoints


def test_get_connection(mock_api, client):
    mock_api.get(CONNECTION_PATH).respond(200, json={"connection": CONNECTION})
    conn = client.sources.get_connection("src_1")
    assert isinstance(conn, SourceConnection)
    assert conn.provider == "stripe" and conn.environment == "live" and conn.status == "active"
    assert conn.credential_hint == "rk_live_…nted"
    assert conn.account_label == "Stripe (live mode)"
    assert conn.remote_id == "we_123"
    assert conn.events == ["*"]
    assert conn.prior_source_settings is not None
    assert conn.prior_source_settings.had_signing_secret is False
    assert conn.prior_source_settings.dedup_window_hours == 24
    assert conn.github_target is None
    assert conn.reconcile_enabled is True and conn.running is False
    assert conn.next_run_at == "2026-11-27T12:15:00.000Z"
    assert conn.last_run is not None
    assert conn.last_run.already_received == 1 and conn.last_run.recovered == 3
    assert conn.last_run.stopped_reason == "caught_up"
    assert conn.last_run.dropped_before is None
    assert conn.recovered_total == 12 and conn.consecutive_failures == 0


def test_get_connection_when_not_connected_is_none(mock_api, client):
    mock_api.get(CONNECTION_PATH).respond(200, json={"connection": None})
    assert client.sources.get_connection("src_1") is None


def test_get_connection_by_slug(mock_api, client):
    route = mock_api.get("/api/sources/my-stripe/connection").respond(
        200, json={"connection": GITHUB_CONNECTION},
    )
    conn = client.sources.get_connection("my-stripe")
    assert route.called
    assert conn is not None and conn.github_target is not None
    assert (conn.github_target.kind, conn.github_target.owner, conn.github_target.repo) == (
        "repo", "acme", "api")
    assert conn.credential_expires_at == "2027-01-01T00:00:00.000Z"
    assert conn.last_run is None


def test_connect_sends_the_body_and_returns_the_connection_and_warnings(mock_api, client):
    route = mock_api.put(CONNECTION_PATH).respond(201, json={
        "connection": CONNECTION,
        "warnings": ["Another webhook already delivers to this source."],
    })
    result = client.sources.connect("src_1", ConnectSourceParams(
        provider="stripe", credential=KEY, events=["invoice.paid"],
    ))
    assert isinstance(result, ConnectSourceResult)
    assert result.connection.id == CONNECTION["id"]
    assert result.warnings == ["Another webhook already delivers to this source."]
    # Strict body: no nulls for what was left out.
    assert sent_body(route) == {"provider": "stripe", "credential": KEY,
                                "events": ["invoice.paid"]}


def test_connect_github_from_a_dict_sends_camel_case(mock_api, client):
    route = mock_api.put(CONNECTION_PATH).respond(201, json={
        "connection": GITHUB_CONNECTION, "warnings": [],
    })
    result = client.sources.connect("src_1", {
        "provider": "github", "credential": "github_pat_x", "github_repository": "acme/api",
    })
    assert sent_body(route) == {"provider": "github", "credential": "github_pat_x",
                                "githubRepository": "acme/api"}
    assert result.warnings == []


def test_connect_github_organization_from_the_model(mock_api, client):
    route = mock_api.put(CONNECTION_PATH).respond(201, json={
        "connection": {**GITHUB_CONNECTION, "githubTarget": {"kind": "org", "org": "acme"}},
        "warnings": [],
    })
    result = client.sources.connect("src_1", ConnectSourceParams(
        provider="github", credential="github_pat_x", github_organization="acme",
    ))
    assert sent_body(route) == {"provider": "github", "credential": "github_pat_x",
                                "githubOrganization": "acme"}
    assert result.connection.github_target is not None
    assert result.connection.github_target.org == "acme"


def test_update_connection(mock_api, client):
    route = mock_api.patch(CONNECTION_PATH).respond(200, json={
        "connection": {**CONNECTION, "reconcileEnabled": False, "nextRunAt": None},
    })
    conn = client.sources.update_connection(
        "src_1", UpdateSourceConnectionParams(credential=KEY, reconcile_enabled=False),
    )
    assert conn.reconcile_enabled is False and conn.next_run_at is None
    assert sent_body(route) == {"credential": KEY, "reconcileEnabled": False}


def test_update_connection_from_a_snake_case_dict(mock_api, client):
    route = mock_api.patch(CONNECTION_PATH).respond(200, json={"connection": CONNECTION})
    client.sources.update_connection("src_1", {"reconcile_enabled": True})
    assert sent_body(route) == {"reconcileEnabled": True}


def test_disconnect(mock_api, client):
    mock_api.delete(CONNECTION_PATH).respond(200, json={
        "success": True, "remoteRemoved": False, "retrying": True,
        "message": "Stripe couldn't be reached; Hookbase will keep trying to remove the webhook.",
    })
    result = client.sources.disconnect("src_1")
    assert isinstance(result, DisconnectSourceResult)
    assert result.success is True and result.remote_removed is False and result.retrying is True
    assert result.message is not None and "keep trying" in result.message


def test_run_recovery(mock_api, client):
    route = mock_api.post(f"{CONNECTION_PATH}/reconcile").respond(202, json={"queued": True})
    assert client.sources.run_recovery("src_1") is True
    assert route.calls.last.request.content == b""


def test_run_recovery_refused_carries_the_reason(mock_api, client):
    mock_api.post(f"{CONNECTION_PATH}/reconcile").respond(409, json={
        "error": "A run finished in the last 5 minutes.", "code": "RECONCILE_REFUSED",
        "reason": "too_soon",
    })
    with pytest.raises(ConflictError) as exc:
        client.sources.run_recovery("src_1")
    assert exc.value.code == "RECONCILE_REFUSED"
    assert exc.value.details == {"reason": "too_soon"}


def test_list_recovery_items(mock_api, client):
    route = mock_api.get(f"{CONNECTION_PATH}/items").respond(200, json={"items": [
        ITEM,
        {**ITEM, "providerEventId": "guid-1", "method": "redelivery", "status": "pending",
         "attempts": 2, "providerRef": "123", "eventId": None, "recoveredAt": None},
    ]})
    items = client.sources.list_recovery_items("src_1", status="pending", limit=10)
    assert dict(route.calls.last.request.url.params) == {"status": "pending", "limit": "10"}
    assert all(isinstance(i, RecoveryItem) for i in items)
    assert items[0].method == "self_ingest" and items[0].provider_ref is None
    assert items[1].provider_event_id == "guid-1" and items[1].attempts == 2
    assert items[1].event_id is None and items[1].recovered_at is None


def test_list_recovery_items_without_filters_sends_no_query(mock_api, client):
    route = mock_api.get(f"{CONNECTION_PATH}/items").respond(200, json={"items": []})
    assert client.sources.list_recovery_items("src_1") == []
    assert not route.calls.last.request.url.params


async def test_async_endpoints(mock_api):
    mock_api.get(CONNECTION_PATH).respond(200, json={"connection": None})
    put = mock_api.put(CONNECTION_PATH).respond(201, json={"connection": CONNECTION,
                                                           "warnings": []})
    mock_api.patch(CONNECTION_PATH).respond(200, json={"connection": CONNECTION})
    mock_api.delete(CONNECTION_PATH).respond(200, json={
        "success": True, "remoteRemoved": True, "retrying": False, "message": None,
    })
    mock_api.post(f"{CONNECTION_PATH}/reconcile").respond(202, json={"queued": True})
    mock_api.get(f"{CONNECTION_PATH}/items").respond(200, json={"items": [ITEM]})
    async with AsyncHookbase(api_key=TEST_API_KEY) as c:
        assert await c.sources.get_connection("src_1") is None
        result = await c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
        assert result.connection.status == "active"
        conn = await c.sources.update_connection("src_1", {"reconcileEnabled": True})
        assert conn.reconcile_enabled is True
        assert (await c.sources.disconnect("src_1")).remote_removed is True
        assert await c.sources.run_recovery("src_1") is True
        assert (await c.sources.list_recovery_items("src_1"))[0].status == "recovered"
    assert sent_body(put) == {"provider": "stripe", "credential": KEY}


# --------------------------------------------------------------------------- source, events


def test_source_list_and_get_carry_the_connection_summary(mock_api, client):
    mock_api.get("/api/sources").respond(200, json=make_paginated_response(
        [{**SOURCE, "connection": SUMMARY}, {**SOURCE, "id": "src_2", "connection": None},
         {**SOURCE, "id": "src_3"}],
        data_key="sources",
    ))
    mock_api.get("/api/sources/src_1").respond(200, json={"source": {**SOURCE,
                                                                     "connection": SUMMARY}})
    connected, plain, older = client.sources.list().data
    assert connected.connection is not None
    assert connected.connection.provider == "stripe"
    assert connected.connection.status == "active"
    assert connected.connection.environment == "live"
    assert connected.connection.reconcile_enabled is True
    assert plain.connection is None and older.connection is None
    got = client.sources.get("src_1").connection
    assert got is not None and got.status == "active"


def test_event_detail_and_debug_carry_recovery(mock_api, client):
    recovery = {"method": "replay", "recoveredAt": "2026-11-27T12:00:02.000Z"}
    mock_api.get("/api/events/evt_1").respond(200, json={
        "event": {"id": "evt_1", "sourceId": "src_1", "recovery": recovery},
        "payload": {"a": 1}, "transient": False, "deliveries": [],
    })
    mock_api.get("/api/events/evt_2").respond(200, json={
        "event": {"id": "evt_2", "sourceId": "src_1", "recovery": None},
    })
    mock_api.get("/api/events/evt_1/debug").respond(200, json={
        "event": {"id": "evt_1", "sourceId": "src_1", "recovery": recovery},
        "request": {"headers": {}}, "payload": None, "deliveries": [],
        "debug": {"curlCommand": None},
    })
    detail = client.events.get("evt_1")
    assert detail.recovery is not None
    assert detail.recovery.method == "replay"
    assert detail.recovery.recovered_at == "2026-11-27T12:00:02.000Z"
    assert client.events.get("evt_2").recovery is None
    debug_recovery = client.events.debug("evt_1").event.recovery
    assert debug_recovery is not None and debug_recovery.method == "replay"


def test_values_added_later_still_parse():
    conn = SourceConnection.model_validate({
        **CONNECTION, "provider": "shopify", "environment": "staging", "status": "paused",
        "lastRun": {**CONNECTION["lastRun"], "stoppedReason": "something_new"},
        "githubTarget": {"kind": "enterprise"},
    })
    assert (conn.provider, conn.environment, conn.status) == ("shopify", "staging", "paused")
    assert conn.last_run is not None and conn.last_run.stopped_reason == "something_new"
    assert conn.github_target is not None and conn.github_target.kind == "enterprise"
    item = RecoveryItem.model_validate({**ITEM, "method": "pull", "status": "skipped"})
    assert (item.method, item.status) == ("pull", "skipped")


# --------------------------------------------------------------------------- errors


@pytest.mark.parametrize(("status", "code", "exc_type"), [
    (400, "INVALID_CREDENTIAL", ValidationError),
    (422, "PROVIDER_CREDENTIAL_INVALID", ValidationError),
    (422, "PROVIDER_PERMISSION_DENIED", ValidationError),
    (409, "CONNECTION_CONFLICT", ConflictError),
    (502, "PROVIDER_UNAVAILABLE", APIError),
    (503, "CONNECT_OUTCOME_UNKNOWN", APIError),
])
def test_connect_errors_carry_the_code(mock_api, client, sleeps, status, code, exc_type):
    mock_api.put(CONNECTION_PATH).respond(status, json={"error": "No.", "code": code})
    with pytest.raises(exc_type) as exc:
        client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert exc.value.status_code == status
    assert exc.value.code == code


def test_connect_rate_limit_carries_retry_after(mock_api, sleeps):
    mock_api.put(CONNECTION_PATH).respond(429, json={
        "error": "Too many connect attempts.", "code": "RATE_LIMITED", "retryAfter": 1800,
    }, headers={"Retry-After": "1800"})
    with Hookbase(api_key=TEST_API_KEY) as c, pytest.raises(RateLimitError) as exc:
        c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert exc.value.code == "RATE_LIMITED"
    assert exc.value.retry_after == 1800.0
    assert exc.value.details == {"retryAfter": 1800}


# --------------------------------------------------------------------------- no retry


@pytest.mark.parametrize("status", [500, 502, 503])
def test_connect_is_not_retried_after_a_5xx(mock_api, client, sleeps, status):
    route = mock_api.put(CONNECTION_PATH).respond(status, json={
        "error": "Could not confirm the connect finished.", "code": "CONNECT_OUTCOME_UNKNOWN",
    })
    with pytest.raises(APIError):
        client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 1
    assert sleeps == []


def test_connect_is_not_retried_after_a_read_timeout(mock_api, client, sleeps):
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(TimeoutError):
        client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 1


def test_connect_is_not_retried_after_a_dropped_connection(mock_api, client, sleeps):
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=httpx.RemoteProtocolError("closed"))
    with pytest.raises(NetworkError):
        client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 1


def test_connect_is_retried_after_a_429(mock_api, client, sleeps):
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(429, json={"error": "Slow down", "code": "RATE_LIMITED"},
                       headers={"Retry-After": "2"}),
        httpx.Response(201, json={"connection": CONNECTION, "warnings": []}),
    ])
    client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 2
    assert sleeps == [2.0]


def test_connect_is_retried_when_the_connection_was_never_made(mock_api, client, sleeps):
    # The request never reached the server, so nothing can have happened twice.
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=[
        httpx.ConnectError("refused"),
        httpx.Response(201, json={"connection": CONNECTION, "warnings": []}),
    ])
    client.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 2


def test_update_connection_with_a_credential_is_not_retried_after_a_5xx(mock_api, client, sleeps):
    route = mock_api.patch(CONNECTION_PATH).respond(503, json={"error": "x"})
    with pytest.raises(APIError):
        client.sources.update_connection("src_1", UpdateSourceConnectionParams(credential=KEY))
    assert route.call_count == 1


def test_update_connection_with_a_credential_is_still_retried_after_a_429(
    mock_api, client, sleeps,
):
    route = mock_api.patch(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(429, json={"error": "x"}, headers={"Retry-After": "1"}),
        httpx.Response(200, json={"connection": CONNECTION}),
    ])
    client.sources.update_connection("src_1", {"credential": KEY})
    assert route.call_count == 2


def test_update_connection_without_a_credential_keeps_retrying(mock_api, client, sleeps):
    route = mock_api.patch(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(503, json={"error": "x"}),
        httpx.Response(200, json={"connection": CONNECTION}),
    ])
    client.sources.update_connection("src_1", {"reconcileEnabled": False})
    assert route.call_count == 2


def test_get_connection_still_retries_a_503(mock_api, client, sleeps):
    route = mock_api.get(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(503, json={"error": "x"}),
        httpx.Response(200, json={"connection": CONNECTION}),
    ])
    assert client.sources.get_connection("src_1") is not None
    assert route.call_count == 2


async def test_async_connect_is_not_retried_after_a_503_or_timeout(mock_api, sleeps):
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(503, json={"error": "x", "code": "CONNECT_OUTCOME_UNKNOWN"}),
        httpx.ReadTimeout("slow"),
    ])
    async with AsyncHookbase(api_key=TEST_API_KEY) as c:
        with pytest.raises(APIError) as exc:
            await c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
        assert exc.value.code == "CONNECT_OUTCOME_UNKNOWN"
        assert route.call_count == 1
        with pytest.raises(TimeoutError):
            await c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
        assert route.call_count == 2
    assert sleeps == []


async def test_async_connect_is_retried_after_a_429(mock_api, sleeps):
    route = mock_api.put(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(429, json={"error": "x"}, headers={"Retry-After": "3"}),
        httpx.Response(201, json={"connection": CONNECTION, "warnings": []}),
    ])
    async with AsyncHookbase(api_key=TEST_API_KEY) as c:
        await c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert route.call_count == 2
    assert sleeps == [3.0]


async def test_async_update_connection_and_get_connection_retry_rules(mock_api, sleeps):
    patch = mock_api.patch(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(502, json={"error": "x"}),
        httpx.Response(502, json={"error": "x"}),
        httpx.Response(200, json={"connection": CONNECTION}),
    ])
    get = mock_api.get(CONNECTION_PATH).mock(side_effect=[
        httpx.Response(503, json={"error": "x"}),
        httpx.Response(200, json={"connection": None}),
    ])
    async with AsyncHookbase(api_key=TEST_API_KEY) as c:
        with pytest.raises(APIError):
            await c.sources.update_connection("src_1", {"credential": KEY})
        assert patch.call_count == 1
        await c.sources.update_connection("src_1", {"reconcileEnabled": True})
        assert patch.call_count == 3
        assert await c.sources.get_connection("src_1") is None
    assert get.call_count == 2


# --------------------------------------------------------------------------- the key stays hidden


def _leaks(text: str) -> bool:
    """Whether any 8 characters of KEY appear in text (pydantic quotes the head and tail of a
    long input, so a leak can be part of the key)."""
    return any(KEY[i:i + 8] in text for i in range(len(KEY) - 7))


def test_params_repr_and_str_leave_out_the_key():
    params = [
        ConnectSourceParams(provider="stripe", credential=KEY),
        UpdateSourceConnectionParams(credential=KEY, reconcile_enabled=True),
    ]
    for p in params:
        assert not _leaks(repr(p)) and not _leaks(str(p))
        assert p.credential == KEY


def test_debug_log_leaves_out_the_key(mock_api, caplog, sleeps):
    mock_api.put(CONNECTION_PATH).respond(201, json={"connection": CONNECTION, "warnings": []})
    mock_api.patch(CONNECTION_PATH).respond(503, json={"error": "Unavailable"})
    caplog.set_level(logging.DEBUG)
    with Hookbase(api_key=TEST_API_KEY, debug=True) as c:
        c.sources.connect("src_1", ConnectSourceParams(provider="stripe", credential=KEY))
        with pytest.raises(APIError) as exc:
            c.sources.update_connection("src_1", {"credential": KEY})
    assert "PUT /api/sources/src_1/connection" in caplog.text  # debug logging is on
    assert not _leaks(caplog.text)
    assert not _leaks(str(exc.value)) and not _leaks(repr(exc.value))


async def test_async_debug_log_and_errors_leave_out_the_key(mock_api, caplog, sleeps):
    mock_api.put(CONNECTION_PATH).mock(side_effect=httpx.ReadTimeout("slow"))
    caplog.set_level(logging.DEBUG)
    async with AsyncHookbase(api_key=TEST_API_KEY, debug=True) as c:
        with pytest.raises(TimeoutError) as exc:
            await c.sources.connect("src_1", {"provider": "stripe", "credential": KEY})
    assert "PUT /api/sources/src_1/connection" in caplog.text
    assert not _leaks(caplog.text)
    assert not _leaks(str(exc.value))
