from __future__ import annotations

from typing import Any, Literal, Union

from ._base import HookbaseModel
from .filters import FilterCondition

CircuitStatus = Literal["closed", "open", "half_open"]

#: A route's mode: its destination's purpose. "live" routes deliver; "shadow" routes send sampled,
#: scrubbed copies (see ShadowDelivery). Any string, so a value added later still parses.
RouteMode = Union[Literal["live", "shadow"], str]

#: A shadow copy's status. sending: being prepared or sent. delivered: the receiver answered 2xx.
#: failed and skipped: see `reason`. unknown: still sending an hour after it was claimed, with no
#: outcome recorded; it may or may not have been sent, and is never resent. Any string, so a status
#: added later still parses.
ShadowDeliveryStatus = Union[
    Literal["sending", "delivered", "failed", "skipped", "unknown"], str,
]

#: Why a shadow copy was skipped or failed (None when it was delivered or is still sending). Any
#: string, so a reason added later still parses.
ShadowDeliveryReason = Union[
    Literal[
        # skipped
        "expired", "paused", "route_unavailable", "inactive", "source_mismatch", "url_refused",
        "tunnel_unavailable", "scrubber_unavailable", "payload_unavailable", "undecryptable",
        "too_large", "redaction_failed", "non_json", "transform_unavailable",
        # failed
        "transform_failed", "destination_config", "timeout", "network_error", "http_status",
    ],
    str,
]


class Route(HookbaseModel):
    id: str
    organization_id: str | None = None
    name: str
    source_id: str
    destination_id: str
    filter_id: str | None = None
    filter_conditions: list[FilterCondition] | None = None
    filter_logic: str | None = None
    transform_id: str | None = None
    schema_id: str | None = None
    priority: int = 0
    is_active: bool = True
    circuit_state: CircuitStatus | None = None
    circuit_opened_at: str | None = None
    circuit_cooldown_seconds: int | None = None
    circuit_failure_threshold: int | None = None
    circuit_probe_success_threshold: int | None = None
    notify_on_failure: bool = False
    notify_on_success: bool = False
    notify_on_recovery: bool = False
    notify_emails: str | None = None
    failure_threshold: int | None = None
    failover_destination_ids: list[str] | None = None
    failover_after_attempts: int | None = None
    expected_response: Any = None
    hold_on_circuit_open: bool | None = None
    """Whether deliveries wait as `held` while the circuit is open, and go out when it closes,
    instead of being dead-lettered as soon as it opens. The API defaults it to true; None when
    the response doesn't say."""
    held_count: int | None = None
    """`get` only: deliveries on this route held now, counted up to 10,000."""
    held_count_capped: bool | None = None
    """`get` only: true when there are more held deliveries than `held_count` says."""
    mode: RouteMode = "live"
    """Read-only: the purpose of the route's destination. "shadow" routes send sampled, scrubbed
    copies instead of deliveries (`routes.list_shadow_deliveries`). "live" when the response
    doesn't say."""
    sample_rate: float | None = None
    """A shadow route's share of matching events copied, 0.0001 to 1 (1 when it was created
    without one); None on a live route."""
    created_at: str = ""
    updated_at: str = ""


class CreateRouteParams(HookbaseModel):
    name: str
    source_id: str
    destination_id: str
    filter_id: str | None = None
    filter_conditions: list[FilterCondition] | None = None
    filter_logic: str | None = None
    transform_id: str | None = None
    schema_id: str | None = None
    priority: int | None = None
    is_active: bool | None = None
    notify_on_failure: bool | None = None
    notify_on_success: bool | None = None
    notify_on_recovery: bool | None = None
    notify_emails: str | None = None
    failure_threshold: int | None = None
    failover_destination_ids: list[str] | None = None
    failover_after_attempts: int | None = None
    expected_response: Any = None
    hold_on_circuit_open: bool | None = None
    """Hold deliveries while the circuit is open (the API's default, true), or dead-letter them as
    soon as the circuit opens (false). Turning it off does not touch deliveries already held: the
    recovery sweep releases them, and they are dead-lettered on their next attempt if the circuit
    is still open."""
    sample_rate: float | None = None
    """Shadow routes only (the destination's purpose is "shadow"): the share of matching events
    copied, 0.0001 to 1, rounded to the nearest 0.0001. Left out, a shadow route copies every
    matching event. A live route answers any value with 400 `SAMPLE_RATE_NOT_ALLOWED`; out of range
    is 400 `SAMPLE_RATE_INVALID`. None is not sent."""


class UpdateRouteParams(HookbaseModel):
    name: str | None = None
    source_id: str | None = None
    destination_id: str | None = None
    filter_id: str | None = None
    filter_conditions: list[FilterCondition] | None = None
    filter_logic: str | None = None
    transform_id: str | None = None
    schema_id: str | None = None
    priority: int | None = None
    is_active: bool | None = None
    notify_on_failure: bool | None = None
    notify_on_success: bool | None = None
    notify_on_recovery: bool | None = None
    notify_emails: str | None = None
    failure_threshold: int | None = None
    failover_destination_ids: list[str] | None = None
    failover_after_attempts: int | None = None
    expected_response: Any = None
    hold_on_circuit_open: bool | None = None
    """Hold deliveries while the circuit is open (the API's default, true), or dead-letter them as
    soon as the circuit opens (false). Turning it off does not touch deliveries already held: the
    recovery sweep releases them, and they are dead-lettered on their next attempt if the circuit
    is still open."""
    sample_rate: float | None = None
    """Shadow routes only: a new share of matching events copied, 0.0001 to 1. None (the default)
    leaves it unchanged and is not sent. A route can't move between a live and a shadow destination
    (409 `ROUTE_PURPOSE_CONFLICT`), and a shadow route can't have failover destinations."""


class ShadowDelivery(HookbaseModel):
    """One sampled copy a shadow route sent, or skipped (`routes.list_shadow_deliveries`).

    Copies never create deliveries, so this log is their only record: one entry per event that was
    in the route's sample and passed its filter and schema. `error` and `response_excerpt` are text
    from the receiver or the route's transform; treat them as data, and keep them out of logs.
    """

    id: str
    """The copy's id; its `webhook-id` and `X-Delivery-ID` headers are `shd_` followed by it."""
    event_id: str
    route_id: str
    destination_id: str
    """The route's destination when the copy was made."""
    status: ShadowDeliveryStatus
    reason: ShadowDeliveryReason | None = None
    status_code: int | None = None
    """The HTTP status the receiver answered with."""
    latency_ms: int | None = None
    error: str | None = None
    response_excerpt: str | None = None
    """Up to 2 KB of the receiver's response body."""
    scrubbed_values: int | None = None
    """How many values were replaced with fakes."""
    created_at: str = ""
    completed_at: str | None = None


class CircuitStatusInfo(HookbaseModel):
    circuit_state: CircuitStatus
    circuit_opened_at: str | None = None
    cooldown_seconds: int = 0
    probe_attempts: int = 0
    probe_success_threshold: int = 0
    failure_threshold: int = 0
    consecutive_failures: int = 0
    time_until_probe_seconds: int | None = None


class CircuitBreakerConfig(HookbaseModel):
    circuit_cooldown_seconds: int | None = None
    circuit_failure_threshold: int | None = None
    circuit_probe_success_threshold: int | None = None
