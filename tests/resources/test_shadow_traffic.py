"""Shadow traffic: a destination's purpose, a route's mode and sample rate, a shadow route's copy
log (GET /api/routes/:id/shadow-deliveries), and the shadow route entries of events.debug.

Every response mocked here has the shape api/src/routes/destinations.ts, routes.ts and events.ts
send (API migration 0153). The rules themselves (a shadow destination is HTTP only, a live route
takes no sample rate, purpose never changes) are the API's: the SDK only surfaces its errors.
"""

from __future__ import annotations

import json

import httpx
import pytest

from hookbase import ConflictError, ForbiddenError, NotFoundError, ValidationError
from hookbase.models import (
    CreateDestinationParams,
    CreateRouteParams,
    Destination,
    EventDebugInfo,
    Route,
    ShadowDelivery,
    UpdateDestinationParams,
    UpdateRouteParams,
)

from ..conftest import make_paginated_response, sent_body

DEST = {
    "id": "dst_shadow", "name": "Preview", "slug": "preview", "type": "http",
    "url": "https://shadow.example.test/hook", "method": "POST", "isActive": True,
    "useStaticIp": False, "hasSigningSecret": True, "purpose": "shadow",
}
LIVE_DEST = {**DEST, "id": "dst_live", "slug": "live", "purpose": "live"}

ROUTE = {"id": "rte_1", "name": "R", "sourceId": "src_1", "destinationId": "dst_shadow"}
SHADOW_ROUTE = {**ROUTE, "mode": "shadow", "sampleRate": 0.25}
LIVE_ROUTE = {**ROUTE, "id": "rte_2", "destinationId": "dst_live", "mode": "live",
              "sampleRate": None}

SHADOW_PATH = "/api/routes/rte_1/shadow-deliveries"

# One copy of each kind fn_shadow_deliveries_list returns.
COPY_DELIVERED = {
    "id": "0e9a9f3e-6c49-8c7b-9a51-0b4c2c1f7a10", "eventId": "evt_1", "routeId": "rte_1",
    "destinationId": "dst_shadow", "status": "delivered", "reason": None, "statusCode": 200,
    "latencyMs": 87, "error": None, "responseExcerpt": "{\"ok\":true}", "scrubbedValues": 4,
    "createdAt": "2026-12-04T10:00:00.123Z", "completedAt": "2026-12-04T10:00:00.210Z",
}
COPY_SKIPPED = {
    **COPY_DELIVERED, "id": "1f0b0a4f-7d5a-8d8c-ab62-1c5d3d2a8b21", "eventId": "evt_2",
    "status": "skipped", "reason": "expired", "statusCode": None, "latencyMs": None,
    "responseExcerpt": None, "scrubbedValues": None,
}
COPY_SENDING = {
    **COPY_DELIVERED, "id": "2a1c1b5a-8e6b-8e9d-bc73-2d6e4e3b9c32", "eventId": "evt_3",
    "status": "sending", "reason": None, "statusCode": None, "latencyMs": None,
    "responseExcerpt": None, "scrubbedValues": None, "completedAt": None,
}


def _error(code: str, message: str = "refused") -> dict[str, object]:
    return {"error": message, "code": code}


# --- destinations: purpose ---


def test_destination_purpose_reads_back_on_get_list_and_create(mock_api, client):
    mock_api.get("/api/destinations/dst_shadow").respond(200, json={"destination": DEST})
    mock_api.get("/api/destinations").respond(200, json=make_paginated_response(
        [DEST, LIVE_DEST], data_key="destinations"))
    mock_api.post("/api/destinations").respond(201, json={"destination": {
        **DEST, "signingSecret": "whsec_c2hhZG93LXRlc3Qtc2VjcmV0"}})

    assert client.destinations.get("dst_shadow").purpose == "shadow"
    assert [d.purpose for d in client.destinations.list().data] == ["shadow", "live"]
    created = client.destinations.create({"name": "Preview", "slug": "preview",
                                          "url": DEST["url"], "purpose": "shadow"})
    assert created.purpose == "shadow"
    # The secret stays out of repr whatever the purpose.
    assert "whsec_" not in repr(created)


def test_destination_without_purpose_reads_as_live():
    """An API from before shadow traffic sends no purpose; that is a live destination."""
    dest = {k: v for k, v in DEST.items() if k != "purpose"}
    assert Destination.model_validate(dest).purpose == "live"


def test_unknown_destination_purpose_round_trips():
    d = Destination.model_validate({**DEST, "purpose": "canary"})
    assert d.purpose == "canary"
    assert d.model_dump(by_alias=True)["purpose"] == "canary"


def test_create_destination_sends_purpose_only_when_set(mock_api, client):
    route = mock_api.post("/api/destinations").respond(201, json={"destination": DEST})

    client.destinations.create(CreateDestinationParams(
        name="Preview", slug="preview", type="http", url=DEST["url"], purpose="shadow"))
    assert sent_body(route)["purpose"] == "shadow"

    client.destinations.create(CreateDestinationParams(name="Live", slug="live", url=DEST["url"]))
    assert "purpose" not in sent_body(route)


def test_update_destination_leaves_purpose_out_unless_set(mock_api, client):
    route = mock_api.patch("/api/destinations/dst_shadow").respond(200, json={"success": True})

    client.destinations.update("dst_shadow", UpdateDestinationParams(name="Renamed"))
    assert sent_body(route) == {"name": "Renamed"}

    client.destinations.update("dst_shadow", {"name": "Renamed"})
    assert sent_body(route) == {"name": "Renamed"}

    # Restating the stored purpose is the caller's choice, and only then is it sent.
    client.destinations.update("dst_shadow", UpdateDestinationParams(purpose="shadow"))
    assert sent_body(route) == {"purpose": "shadow"}


@pytest.mark.parametrize(("status", "code", "error_cls"), [
    (409, "PURPOSE_IMMUTABLE", ConflictError),
    (400, "SHADOW_DESTINATION_HTTP_ONLY", ValidationError),
    (400, "SHADOW_STATIC_IP_UNSUPPORTED", ValidationError),
    (400, "SHADOW_TUNNEL_NOT_FOUND", ValidationError),
    (403, "FEATURE_DISABLED", ForbiddenError),
])
def test_shadow_destination_refusals_keep_the_api_code(mock_api, client, status, code, error_cls):
    mock_api.post("/api/destinations").respond(status, json=_error(code))
    with pytest.raises(error_cls) as exc:
        client.destinations.create({"name": "P", "slug": "p", "url": DEST["url"],
                                    "purpose": "shadow"})
    assert exc.value.code == code
    assert exc.value.status_code == status


# --- routes: mode and sampleRate ---


def test_route_mode_and_sample_rate_read_back(mock_api, client):
    mock_api.get("/api/routes/rte_1").respond(200, json={"route": SHADOW_ROUTE})
    mock_api.get("/api/routes").respond(200, json=make_paginated_response(
        [SHADOW_ROUTE, LIVE_ROUTE], data_key="routes"))

    shadow = client.routes.get("rte_1")
    assert (shadow.mode, shadow.sample_rate) == ("shadow", 0.25)
    routes = client.routes.list().data
    assert [(r.mode, r.sample_rate) for r in routes] == [("shadow", 0.25), ("live", None)]


def test_shadow_route_created_without_a_sample_rate_reads_back_one(mock_api, client):
    route = mock_api.post("/api/routes").respond(201, json={"route": {
        **ROUTE, "mode": "shadow", "sampleRate": 1}})
    created = client.routes.create(CreateRouteParams(
        name="R", source_id="src_1", destination_id="dst_shadow"))
    assert "sampleRate" not in sent_body(route)
    assert (created.mode, created.sample_rate) == ("shadow", 1.0)


def test_live_route_with_null_sample_rate_parses():
    r = Route.model_validate(LIVE_ROUTE)
    assert (r.mode, r.sample_rate) == ("live", None)


def test_route_without_mode_reads_as_live():
    r = Route.model_validate(ROUTE)
    assert (r.mode, r.sample_rate) == ("live", None)


def test_unknown_route_mode_round_trips():
    r = Route.model_validate({**ROUTE, "mode": "mirror", "sampleRate": 0.5})
    assert r.mode == "mirror"
    assert r.model_dump(by_alias=True)["mode"] == "mirror"


def test_create_route_sends_sample_rate_when_set(mock_api, client):
    route = mock_api.post("/api/routes").respond(201, json={"route": SHADOW_ROUTE})
    client.routes.create(CreateRouteParams(
        name="R", source_id="src_1", destination_id="dst_shadow", sample_rate=0.25))
    assert sent_body(route) == {"name": "R", "sourceId": "src_1",
                                "destinationId": "dst_shadow", "sampleRate": 0.25}


def test_update_route_leaves_sample_rate_out_unless_set(mock_api, client):
    route = mock_api.patch("/api/routes/rte_1").respond(200, json={"success": True})

    client.routes.update("rte_1", UpdateRouteParams(name="Renamed"))
    assert sent_body(route) == {"name": "Renamed"}

    # None means "unchanged": never a null on the wire.
    client.routes.update("rte_1", UpdateRouteParams(name="Renamed", sample_rate=None))
    assert sent_body(route) == {"name": "Renamed"}

    client.routes.update("rte_1", UpdateRouteParams(sample_rate=0.05))
    assert sent_body(route) == {"sampleRate": 0.05}


def test_mode_is_not_a_route_request_field():
    """mode is read-only (the destination's purpose), so the params models don't carry it."""
    assert "mode" not in CreateRouteParams.model_fields
    assert "mode" not in UpdateRouteParams.model_fields


def test_route_import_passes_sample_rate_through(mock_api, client):
    route = mock_api.post("/api/routes/import").respond(200, json={
        "success": True, "imported": ["R"], "skipped": [], "errors": []})
    entry = {"name": "R", "sourceSlug": "s", "destinationSlug": "preview", "sampleRate": 0.1}
    client.routes.import_routes([entry])
    assert sent_body(route)["routes"] == [entry]


@pytest.mark.parametrize(("status", "code", "error_cls"), [
    (400, "SAMPLE_RATE_NOT_ALLOWED", ValidationError),
    (400, "SAMPLE_RATE_INVALID", ValidationError),
    (400, "SHADOW_ROUTE_FAILOVER", ValidationError),
    (400, "SHADOW_FAILOVER_NOT_ALLOWED", ValidationError),
    (409, "ROUTE_PURPOSE_CONFLICT", ConflictError),
])
def test_shadow_route_refusals_keep_the_api_code(mock_api, client, status, code, error_cls):
    mock_api.patch("/api/routes/rte_1").respond(status, json=_error(code))
    with pytest.raises(error_cls) as exc:
        client.routes.update("rte_1", UpdateRouteParams(sample_rate=0.5))
    assert exc.value.code == code


def test_replay_to_a_shadow_destination_keeps_the_api_code(mock_api, client):
    mock_api.post("/api/deliveries/dlv_1/replay").respond(
        400, json=_error("SHADOW_DESTINATION_NOT_ALLOWED"))
    with pytest.raises(ValidationError) as exc:
        client.deliveries.replay("dlv_1", destination_override="dst_shadow")
    assert exc.value.code == "SHADOW_DESTINATION_NOT_ALLOWED"


# --- routes.list_shadow_deliveries ---


def test_list_shadow_deliveries_parses_every_field(mock_api, client):
    route = mock_api.get(SHADOW_PATH).respond(200, json={
        "shadowDeliveries": [COPY_DELIVERED, COPY_SKIPPED, COPY_SENDING], "nextCursor": None})
    page = client.routes.list_shadow_deliveries("rte_1")

    assert dict(route.calls.last.request.url.params) == {}
    assert len(page) == 3 and page.has_more is False and page.next_cursor is None
    delivered, skipped, sending = page.data
    assert isinstance(delivered, ShadowDelivery)
    assert (delivered.id, delivered.event_id, delivered.route_id, delivered.destination_id) == (
        COPY_DELIVERED["id"], "evt_1", "rte_1", "dst_shadow")
    assert (delivered.status, delivered.reason, delivered.status_code, delivered.latency_ms) == (
        "delivered", None, 200, 87)
    assert delivered.response_excerpt == "{\"ok\":true}" and delivered.error is None
    assert delivered.scrubbed_values == 4
    assert delivered.created_at == "2026-12-04T10:00:00.123Z"
    assert delivered.completed_at == "2026-12-04T10:00:00.210Z"
    assert (skipped.status, skipped.reason, skipped.status_code) == ("skipped", "expired", None)
    assert (sending.status, sending.completed_at, sending.scrubbed_values) == (
        "sending", None, None)


def test_list_shadow_deliveries_sends_limit_and_cursor(mock_api, client):
    route = mock_api.get(SHADOW_PATH).respond(200, json={"shadowDeliveries": [],
                                                         "nextCursor": None})
    client.routes.list_shadow_deliveries("rte_1", limit=25, cursor="opaque-cursor")
    assert dict(route.calls.last.request.url.params) == {"limit": "25",
                                                        "cursor": "opaque-cursor"}


def test_list_shadow_deliveries_empty_page(mock_api, client):
    mock_api.get(SHADOW_PATH).respond(200, json={"shadowDeliveries": [], "nextCursor": None})
    page = client.routes.list_shadow_deliveries("rte_1")
    assert page.data == [] and page.has_more is False and page.next_cursor is None
    assert list(page.auto_paging_iter()) == []


@pytest.mark.parametrize("status", ["unknown", "queued_for_later"])
@pytest.mark.parametrize("reason", ["paused", "http_status", "some_future_reason"])
def test_shadow_delivery_status_and_reason_are_open(status, reason):
    copy = ShadowDelivery.model_validate({**COPY_SKIPPED, "status": status, "reason": reason})
    assert (copy.status, copy.reason) == (status, reason)
    dumped = json.loads(copy.model_dump_json(by_alias=True))
    assert (dumped["status"], dumped["reason"]) == (status, reason)


def test_list_shadow_deliveries_pages_by_next_cursor(mock_api, client):
    """The response has no hasMore: a non-null nextCursor is what says there is another page."""
    route = mock_api.get(SHADOW_PATH)
    route.side_effect = [
        _json_response({"shadowDeliveries": [COPY_DELIVERED, COPY_SKIPPED],
                        "nextCursor": "page-2"}),
        _json_response({"shadowDeliveries": [COPY_SENDING], "nextCursor": None}),
    ]
    first = client.routes.list_shadow_deliveries("rte_1", limit=2)
    assert first.has_more is True and first.next_cursor == "page-2"

    ids = [c.event_id for c in first.auto_paging_iter()]
    assert ids == ["evt_1", "evt_2", "evt_3"]
    assert [dict(call.request.url.params) for call in route.calls] == [
        {"limit": "2"}, {"limit": "2", "cursor": "page-2"}]


def test_list_shadow_deliveries_next_page(mock_api, client):
    route = mock_api.get(SHADOW_PATH)
    route.side_effect = [
        _json_response({"shadowDeliveries": [COPY_DELIVERED], "nextCursor": "c2"}),
        _json_response({"shadowDeliveries": [], "nextCursor": None}),
    ]
    page = client.routes.list_shadow_deliveries("rte_1", limit=1)
    nxt = page.next_page()
    assert nxt.data == [] and nxt.has_more is False
    assert dict(route.calls.last.request.url.params) == {"limit": "1", "cursor": "c2"}


async def test_async_list_shadow_deliveries_auto_pages(mock_api, async_client):
    route = mock_api.get(SHADOW_PATH)
    route.side_effect = [
        _json_response({"shadowDeliveries": [COPY_DELIVERED], "nextCursor": "c2"}),
        _json_response({"shadowDeliveries": [COPY_SKIPPED], "nextCursor": None}),
    ]
    page = await async_client.routes.list_shadow_deliveries("rte_1", limit=1, cursor=None)
    assert page.has_more is True
    ids = [c.event_id async for c in page.auto_paging_iter()]
    assert ids == ["evt_1", "evt_2"]
    assert dict(route.calls.last.request.url.params) == {"limit": "1", "cursor": "c2"}


def test_list_shadow_deliveries_unknown_route(mock_api, client):
    mock_api.get("/api/routes/nope/shadow-deliveries").respond(404, json={
        "error": "Route not found"})
    with pytest.raises(NotFoundError):
        client.routes.list_shadow_deliveries("nope")


def test_list_shadow_deliveries_invalid_cursor(mock_api, client):
    mock_api.get(SHADOW_PATH).respond(400, json={"error": "Invalid cursor",
                                                 "code": "INVALID_CURSOR"})
    with pytest.raises(ValidationError) as exc:
        client.routes.list_shadow_deliveries("rte_1", cursor="forged")
    assert exc.value.code == "INVALID_CURSOR"


# --- events.debug: route entries ---

DEBUG = {
    "event": {"id": "evt_1", "sourceId": "src_1", "receivedAt": "2026-12-04T10:00:00.000Z"},
    "request": {"headers": {}},
    "payload": {"a": 1},
    "deliveries": [],
    "filterEvaluations": [
        {"routeId": "rte_2", "routeName": "Live", "hasFilter": False, "evaluation": None,
         "mode": "live", "sampleRate": None},
        {"routeId": "rte_1", "routeName": "Preview", "hasFilter": True,
         "evaluation": {"passed": True, "conditions": []}, "mode": "shadow", "sampleRate": 0.25,
         "shadow": {"inSample": True, "note": "Shadow route, 25% sampled. ..."}},
        {"routeId": "rte_3", "routeName": "Odd", "hasFilter": True, "evaluation": None,
         "parseError": "Failed to parse filter conditions", "mode": "future_mode",
         "sampleRate": None},
    ],
    "debug": {"curlCommand": "curl ..."},
}


def test_events_debug_route_entries_carry_mode_and_sample_rate(mock_api, client):
    mock_api.get("/api/events/evt_1/debug").respond(200, json=DEBUG)
    info = client.events.debug("evt_1")
    live, shadow, odd = info.filter_evaluations
    assert (live.route_id, live.mode, live.sample_rate, live.shadow) == (
        "rte_2", "live", None, None)
    assert (shadow.mode, shadow.sample_rate, shadow.has_filter) == ("shadow", 0.25, True)
    assert shadow.shadow is not None and shadow.shadow.in_sample is True
    assert shadow.evaluation == {"passed": True, "conditions": []}
    assert (odd.mode, odd.parse_error) == ("future_mode", "Failed to parse filter conditions")


def test_events_debug_without_route_entries():
    base = {k: v for k, v in DEBUG.items() if k != "filterEvaluations"}
    assert EventDebugInfo.model_validate(base).filter_evaluations == []
    assert EventDebugInfo.model_validate(
        {**base, "filterEvaluations": None}).filter_evaluations == []


def _json_response(body: object) -> httpx.Response:
    return httpx.Response(200, json=body)
