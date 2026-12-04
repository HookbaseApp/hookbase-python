from __future__ import annotations

import json
from typing import Any, Literal, Union

from pydantic import Field, field_validator

from . import _wire
from ._base import SECRET_MODEL_CONFIG, HookbaseModel

# Providers the API accepts for a source today.
#
# Mirrors SUPPORTED_SIGNATURE_PROVIDERS in the API (api/src/utils/signature-schemes.ts): 71
# signature schemes plus the aliases svix, clerk, resend, render, etsy and stytch (all of
# standard-webhooks) and generic (of custom). Regenerate with
# `npx tsx scripts/print-source-enums.ts` in the api package.
#
# This is a list of suggestions, not a constraint. `provider` is typed as a plain string on every
# model, request and response alike, because the API adds providers faster than this package
# ships: when it was a Literal, a single source created with a newer provider (wise, whatsapp...)
# made list(), get() and create() raise a ValidationError for the whole call. The API validates
# the value on create and update and answers an unknown one with a 400 naming it.
KNOWN_SOURCE_PROVIDERS: tuple[str, ...] = (
    "adyen", "airtable", "asana", "auth0", "aws-sns", "bigcommerce", "bitbucket", "braintree",
    "calendly", "chargebee", "circleci", "clerk", "clickup", "cloudflare", "coinbase-commerce",
    "custom", "datadog", "discord", "docusign", "etsy", "freshdesk", "generic", "github",
    "gitlab", "gitlab-signing-token", "gocardless", "grafana", "grafana-hmac",
    "grafana-hmac-timestamped", "heroku", "hubspot", "intercom", "jira", "klaviyo",
    "launchdarkly", "lemonsqueezy", "linear", "mailchimp", "mailgun", "mollie", "netlify",
    "newrelic", "notion", "okta", "paddle", "pagerduty", "paypal", "pipedrive", "postmark",
    "railway", "razorpay", "render", "resend", "segment", "sendgrid", "sentry", "shopify",
    "slack", "square", "standard-webhooks", "stripe", "stytch", "supabase",
    "supabase-auth-hooks", "svix", "telegram", "terraform-cloud", "trello", "twilio",
    "typeform", "vercel", "whatsapp", "wise", "wise-sandbox", "woocommerce", "workos",
    "zendesk", "zoom",
)
#: A source provider id. Any string: see KNOWN_SOURCE_PROVIDERS for the values accepted today.
SourceProvider = str

# Corrected in 2026-09: "header" and "event_id" were never accepted, and the three values the
# API actually defaults to and documents were missing. "auto" is the default.
DedupStrategy = Literal["auto", "provider_id", "payload_hash", "idempotency_key", "none"]
IpFilterMode = Literal["none", "allowlist", "denylist", "both"]
# HTTP verbs an ingest endpoint can be restricted to. OPTIONS is excluded: CORS preflight is
# answered before ingest runs, so it is never gateable.
IngestMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]
#: How a source checks its requests. "signature" (the default) is the provider's own scheme. The
#: others check a static credential, the source's signing secret: "bearer" (Authorization: Bearer
#: <secret>), "basic" (Authorization: Basic <base64 username:password>) or "header" (the secret
#: in the header named by verification_header). Any string, so a method added later still parses.
VerificationMethod = Union[Literal["signature", "bearer", "basic", "header"], str]

# The settings PATCH /api/sources/:id accepts an explicit null for (`.nullable()` in
# updateSourceSchema). Naming one in `UpdateSourceParams.clear` sends that null. Null signingSecret
# removes the secret; null verifyToken generates a fresh one. `clear` also takes snake_case.
CLEARABLE_SOURCE_FIELDS: tuple[str, ...] = (
    "description",
    "provider",
    "signingSecret",
    "verifyToken",
    "rateLimitPerMinute",
    "ipAllowlist",
    "ipDenylist",
    "encryptFields",
    "maskFields",
    "dedupStrategy",
    "dedupWindowHours",
    "dedupCustomHeader",
    "allowedMethods",
    "verificationHeader",
)
ClearableSourceField = Literal[
    "description", "provider", "signingSecret", "verifyToken", "rateLimitPerMinute",
    "ipAllowlist", "ipDenylist", "encryptFields", "maskFields", "dedupStrategy",
    "dedupWindowHours", "dedupCustomHeader", "allowedMethods", "verificationHeader",
    "signing_secret", "verify_token", "rate_limit_per_minute", "ip_allowlist", "ip_denylist",
    "encrypt_fields", "mask_fields", "dedup_strategy", "dedup_window_hours",
    "dedup_custom_header", "allowed_methods", "verification_header",
]


# Connected sources. Each of these is a plain string with the values the API sends today listed
# for type checkers, so a value added later still parses.

#: The provider a source is connected to: stripe, github or paddle.
ConnectionProvider = Union[Literal["stripe", "github", "paddle"], str]
#: Set by the key: live or test (Stripe), live (GitHub), live or sandbox (Paddle).
ConnectionEnvironment = Union[Literal["live", "test", "sandbox"], str]
#: pending: a connect is in progress. active: registered and in use. error: the last recovery run
#: failed (see last_error). credential_invalid: the provider refused the stored key; replace it
#: with Sources.update_connection.
ConnectionStatus = Union[Literal["pending", "active", "error", "credential_invalid"], str]
#: How recovery got an event to its source: self_ingest (Hookbase fetched the Stripe event and
#: ingested it), redelivery (GitHub was asked to redeliver) or replay (Paddle was asked to replay).
RecoveryMethod = Union[Literal["self_ingest", "redelivery", "replay"], str]
#: pending: requested or to be retried, not arrived yet. recovered: it reached the source.
#: gave_up: 3 attempts failed, or the provider no longer has it.
RecoveryItemStatus = Union[Literal["pending", "recovered", "gave_up"], str]
#: Why a recovery run ended. needs_action: something on the provider or source has to change (a
#: permission, a missing webhook, the source's IP allowlist); last_error says what.
#: source_unavailable: the source is disabled.
RecoveryStoppedReason = Union[
    Literal[
        "caught_up", "behind", "rate_limited", "credential_invalid", "provider_error",
        "needs_action", "source_unavailable", "ingest_error", "internal_error",
    ],
    str,
]
#: Where a GitHub connection's webhook is: on one repository, or on an organization.
GithubTargetKind = Union[Literal["repo", "org"], str]


class SourceConnectionSummary(HookbaseModel):
    """What a source (list and get) shows about its provider connection."""

    provider: ConnectionProvider
    status: ConnectionStatus
    environment: ConnectionEnvironment
    #: Recovery is on.
    reconcile_enabled: bool = False


class RecoveryRun(HookbaseModel):
    """The result of one recovery run (``SourceConnection.last_run``)."""

    started_at: str = ""
    finished_at: str = ""
    #: Events the provider listed as not delivered.
    found: int = 0
    #: Events the source turned out to have received after all.
    already_received: int = 0
    #: Events that reached the source: Stripe events Hookbase ingested, and earlier redeliveries
    #: or replays that have since arrived.
    recovered: int = 0
    #: Redeliveries (GitHub) and replays (Paddle) requested.
    requested: int = 0
    #: Events given up on: 3 attempts failed, or the provider no longer has them.
    gave_up: int = 0
    #: There is more to scan; the next run is due within 2 minutes instead of 15.
    behind: bool = False
    stopped_reason: RecoveryStoppedReason | None = None
    #: Stripe only, when set: the scan skipped events from before this time, which were past the
    #: lookback window.
    dropped_before: str | None = None


class PriorSourceSettings(HookbaseModel):
    """The source's settings before connect changed them. Disconnecting doesn't restore them."""

    provider: str | None = None
    had_signing_secret: bool = False
    reject_invalid_signatures: bool | None = None
    dedup_enabled: bool | None = None
    dedup_strategy: str | None = None
    dedup_window_hours: int | None = None
    dedup_custom_header: str | None = None


class GithubTarget(HookbaseModel):
    """Where a GitHub connection's webhook is: ``owner``/``repo`` for kind repo, ``org`` for org."""

    kind: GithubTargetKind
    owner: str | None = None
    repo: str | None = None
    org: str | None = None


class SourceConnection(HookbaseModel):
    """A source's connection to its provider (Stripe, GitHub or Paddle).

    Hookbase registered a webhook at the source's ingest URL with the provider API key given to
    :meth:`Sources.connect`, and recovers events the provider failed to deliver. The key is never
    returned; ``credential_hint`` is its prefix and last 4 characters.
    """

    id: str
    provider: ConnectionProvider
    environment: ConnectionEnvironment
    status: ConnectionStatus
    #: The key's prefix and its last 4 characters, e.g. "rk_live_…a1b2".
    credential_hint: str = ""
    #: When the key expires, where the provider says (GitHub fine-grained tokens).
    credential_expires_at: str | None = None
    #: "Stripe (live mode)", the GitHub "owner/repo" or organization, "Paddle (sandbox)". None
    #: while a connect is pending.
    account_label: str | None = None
    #: The provider's id for the webhook Hookbase created. None until it is registered.
    remote_id: str | None = None
    #: The event types the webhook was registered with; ["*"] for every event.
    events: list[str] = []
    #: The source's settings before connect changed them. None while a connect is pending.
    prior_source_settings: PriorSourceSettings | None = None
    #: GitHub only: where the webhook is. None for other providers.
    github_target: GithubTarget | None = None
    #: Recovery is on. On from connect; recovery runs only on Pro and Business plans.
    reconcile_enabled: bool = False
    #: A recovery run (or a cleanup attempt) is in progress.
    running: bool = False
    #: When recovery is next due. None when recovery is off or the status is pending or
    #: credential_invalid.
    next_run_at: str | None = None
    last_run_at: str | None = None
    #: The last recovery run's result. None before the first run.
    last_run: RecoveryRun | None = None
    #: Why the last run failed, while status is error or credential_invalid.
    last_error: str | None = None
    consecutive_failures: int = 0
    #: Events recovery has got to the source since connect.
    recovered_total: int = 0
    created_at: str = ""
    updated_at: str = ""

    @field_validator("events", mode="before")
    @classmethod
    def _null_events(cls, v: Any) -> Any:
        return [] if v is None else v


class ConnectSourceResult(HookbaseModel):
    """What :meth:`Sources.connect` returns."""

    connection: SourceConnection
    #: Anything to fix at the provider or on the source: other webhooks that already deliver to
    #: this source (they sign with a different secret, so their deliveries now fail
    #: verification), or a Stripe source's IP allowlist, which would block recovered events.
    warnings: list[str] = []


class DisconnectSourceResult(HookbaseModel):
    """What :meth:`Sources.disconnect` returns. A provider failure doesn't fail the disconnect."""

    success: bool = True
    #: The provider's webhook is gone (or was already).
    remote_removed: bool = False
    #: The webhook couldn't be removed now; Hookbase keeps trying in the background.
    retrying: bool = False
    #: What happened to the webhook when it wasn't removed, e.g. that it must be deleted at the
    #: provider. None when it was removed.
    message: str | None = None


class RecoveryItem(HookbaseModel):
    """An event recovery found missing for a source (:meth:`Sources.list_recovery_items`)."""

    #: The provider's event id: evt_... (Stripe), the delivery guid (GitHub), the event id
    #: (Paddle).
    provider_event_id: str
    method: RecoveryMethod
    status: RecoveryItemStatus
    attempts: int = 0
    #: The provider's id for the delivery (GitHub) or notification (Paddle) that was retried.
    #: None for Stripe.
    provider_ref: str | None = None
    #: The Hookbase event it arrived as, when known.
    event_id: str | None = None
    first_seen_at: str = ""
    last_attempt_at: str | None = None
    recovered_at: str | None = None


class EventRecovery(HookbaseModel):
    """How connected-source recovery got an event to its source (``EventDetail.recovery``)."""

    method: RecoveryMethod
    recovered_at: str = ""


class Source(HookbaseModel):
    """A source as the API returns it.

    The signing secret is not included. Responses carry ``has_signing_secret`` and the last four
    characters; the full value comes back exactly twice, from :meth:`Sources.create` (which
    returns a :class:`SourceWithSecret`) and from :meth:`Sources.reveal_secret`.

    ``has_signing_secret`` being False is not always a problem. Check the two flags beside it:
    ``verifies_without_secret`` (the provider signs with a key Hookbase already holds, as Wise
    and AWS SNS do, so events are verified with nothing set) and ``awaiting_signing_secret``
    (the vendor issues the secret only after the URL is registered with it, as Asana and Notion
    do, and it has not been set yet).
    """

    id: str
    organization_id: str | None = None
    name: str
    slug: str
    #: Any string; see KNOWN_SOURCE_PROVIDERS. Never validated client-side.
    provider: SourceProvider | None = None
    #: The provider-catalog entry (client.providers.get) the source was made from, or None. It can
    #: differ from ``provider``: a catalog entry with no verifier of its own saves as Custom HMAC.
    #: Set on create only.
    catalog_provider: str | None = None
    description: str | None = None
    #: Whether a signing secret is set. The secret itself is not returned here.
    has_signing_secret: bool = False
    #: Last four characters of the signing secret, prefixed with "...", or None if unset.
    signing_secret_last4: str | None = None
    #: The provider verifies with a key Hookbase already holds (wise, wise-sandbox, aws-sns), so
    #: there is no secret to set and has_signing_secret stays False on a fully verified source.
    verifies_without_secret: bool = False
    #: The vendor issues the secret only once this source's URL is registered with it (asana,
    #: notion) and it has not been set yet. Events are not verified until it is. For Notion, see
    #: Sources.get_pending_verification.
    awaiting_signing_secret: bool = False
    #: How requests are checked: "signature" (the provider's scheme), or a static credential
    #: ("bearer", "basic" or "header") that is the source's signing secret. "signature" when the
    #: response doesn't say.
    verification_method: VerificationMethod = "signature"
    #: The header a "header" source reads its token from, lowercase. None for every other method.
    verification_header: str | None = None
    #: Reject events whose signature fails verification. Defaults to False, in which case a
    #: failing event is flagged with signature_valid=False and delivered anyway.
    reject_invalid_signatures: bool = False
    rate_limit_per_minute: int | None = None
    is_active: bool = True
    #: The source's connection to its provider (Sources.connect), or None when it isn't connected.
    #: Returned by list() and get().
    connection: SourceConnectionSummary | None = None
    custom_domain_id: str | None = None
    ip_filter_mode: IpFilterMode = "none"
    ip_allowlist: list[str] = []
    ip_denylist: list[str] = []
    #: JSONPath expressions whose values are encrypted at rest.
    encrypt_fields: list[str] = []
    #: JSONPath expressions whose values are masked in stored payloads.
    mask_fields: list[str] = []
    dedup_enabled: bool = False
    dedup_strategy: DedupStrategy = "auto"
    dedup_window_hours: int = 24
    dedup_custom_header: str | None = None
    transient_mode: bool = False
    #: HTTP verbs the ingest endpoint accepts. Empty list means any method.
    allowed_methods: list[str] = []
    event_count: int = 0
    route_count: int = 0
    #: Returned by get() and create(). Not included in list() responses.
    ingest_url: str | None = None
    created_at: str = ""
    updated_at: str = ""

    @field_validator(
        "is_active",
        "reject_invalid_signatures",
        "has_signing_secret",
        "verifies_without_secret",
        "awaiting_signing_secret",
        "dedup_enabled",
        "transient_mode",
        mode="before",
    )
    @classmethod
    def parse_bool_from_int(cls, v: Any) -> Any:
        if isinstance(v, int):
            return bool(v)
        return v

    @field_validator(
        "ip_allowlist", "ip_denylist", "encrypt_fields", "mask_fields", mode="before"
    )
    @classmethod
    def parse_json_list(cls, v: Any) -> Any:
        if v is None:
            return []
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else []
            except (json.JSONDecodeError, ValueError):
                return []
        return v

    @field_validator("allowed_methods", mode="before")
    @classmethod
    def parse_allowed_methods(cls, v: Any) -> Any:
        """Coerce null/JSON-string forms to a list; both mean "any method" when empty."""
        if v is None:
            return []
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else []
            except (json.JSONDecodeError, ValueError):
                return []
        return v


class SourceWithSecret(Source):
    """What create() returns: a source plus the one look at its signing secret you get."""

    model_config = SECRET_MODEL_CONFIG

    #: The signing secret, in full, this once. None when the source has none to show: the
    #: provider verifies without one (verifies_without_secret), the vendor issues it after
    #: registration (awaiting_signing_secret), or the provider does not sign.
    signing_secret: str | None = Field(default=None, repr=False)
    #: Meta providers (whatsapp) only: the verify token to paste into Meta's webhook setup, in
    #: full, this once. Sources.verify_token reveals it later.
    verify_token: str | None = Field(default=None, repr=False)


class PendingVerification(HookbaseModel):
    """A verification token a vendor delivered to the ingest URL during registration (Notion).

    The request that carried it was unauthenticated, so it is held rather than adopted: paste
    ``token`` into the vendor's verify form, and once the vendor accepts it, call
    :meth:`Sources.adopt_pending_verification` to make it the source's signing secret.
    """

    model_config = SECRET_MODEL_CONFIG

    provider: str
    token: str = Field(repr=False)
    received_at: str
    client_ip: str | None = None


class CreateSourceParams(HookbaseModel):
    model_config = SECRET_MODEL_CONFIG

    name: str
    #: Required: it forms the ingest URL, /ingest/<org>/<slug>, and cannot be changed later.
    slug: str
    provider: SourceProvider | None = None
    #: The provider-catalog entry id (client.providers.list) this source is made from. Set it when
    #: creating from a catalog entry, above all one with no verifier of its own that saves as
    #: Custom HMAC: its sender is still the vendor, whose addresses every customer shares, so the
    #: API then does not count the source's IP allowlist as verifying the sender for a bridge
    #: destination. An id not in the catalog is a 400. Create only: no update changes it.
    catalog_provider: str | None = None
    description: str | None = None
    #: What to supply depends on the provider (the catalog's signatureVerification.secretSource,
    #: see client.providers.get):
    #:   - "provider": the vendor issues it. Required for several (standard-webhooks and its
    #:     aliases, airtable, gitlab-signing-token, supabase-auth-hooks, discord, sendgrid); a
    #:     missing or malformed one is a 400.
    #:   - "operator": omit it and the API generates one, returned once on the created source.
    #:   - "either" (tally, sumsub, launchdarkly, bitbucket, jira, heroku, calendly): the vendor
    #:     issues a secret and also accepts one typed in. Omit it and the API generates one,
    #:     returned once on the created source, to paste into the vendor; or paste the vendor's.
    #:   - "public_key": the vendor's public key (PEM or base64).
    #:   - "built_in" (wise, wise-sandbox, aws-sns): send nothing; any secret is a 400.
    #: With a verification_method other than "signature" it is the credential instead: the bearer
    #: token, "username:password" (or its base64) for basic, or the header's token. Omit it and the
    #: API generates one. A typed one must be 16 to 1024 visible ASCII characters with at least 8
    #: different ones.
    signing_secret: str | None = Field(default=None, repr=False)
    #: Meta providers (whatsapp) only; a 400 for any other. Omit it and the API generates one.
    verify_token: str | None = Field(default=None, repr=False)
    #: Check a static credential instead of the provider's signature: "bearer", "basic" or
    #: "header" (with verification_header). None leaves it to the API, which uses "signature".
    #: Wise and aws-sns can't use header auth (400).
    verification_method: VerificationMethod | None = None
    #: Required with verification_method="header", and only allowed with it: the header the sender
    #: puts the token in, e.g. "X-Webhook-Token". Stored lowercase.
    verification_header: str | None = None
    #: Reject events whose signature fails verification. Defaults to False.
    reject_invalid_signatures: bool | None = None
    rate_limit_per_minute: int | None = None
    ip_filter_mode: IpFilterMode | None = None
    ip_allowlist: list[str] | None = None
    ip_denylist: list[str] | None = None
    encrypt_fields: list[str] | None = None
    mask_fields: list[str] | None = None
    dedup_enabled: bool | None = None
    dedup_strategy: DedupStrategy | None = None
    #: Deduplication window in hours, 1 to 168.
    dedup_window_hours: int | None = None
    #: Header to deduplicate on when dedup_strategy is "idempotency_key".
    dedup_custom_header: str | None = None
    transient_mode: bool | None = None
    #: Restrict the ingest endpoint to these verbs. None/[] accepts any method.
    allowed_methods: list[IngestMethod] | None = None


class UpdateSourceParams(HookbaseModel):
    model_config = SECRET_MODEL_CONFIG

    name: str | None = None
    description: str | None = None
    provider: SourceProvider | None = None
    is_active: bool | None = None
    signing_secret: str | None = Field(default=None, repr=False)
    #: Meta providers (whatsapp) only. "" regenerates it, as does clear=["verifyToken"].
    verify_token: str | None = Field(default=None, repr=False)
    #: Switch how requests are checked: "signature", "bearer", "basic" or "header". The new
    #: credential goes in signing_secret in the same update, except between "bearer" and "header",
    #: which share a plain token and keep it. Switching to "header" needs verification_header
    #: unless the source already has one; switching away from it removes the header. Switching
    #: back to "signature" needs the provider's secret in signing_secret where the provider has
    #: one. The API answers 400 when a switch lacks what it needs.
    verification_method: VerificationMethod | None = None
    #: The header a "header" source reads its token from. Only valid when the source's method is
    #: (or becomes) "header", which always needs one; switching the method removes it.
    #: clear=["verificationHeader"] sends the null the API accepts for it.
    verification_header: str | None = None
    reject_invalid_signatures: bool | None = None
    rate_limit_per_minute: int | None = None
    ip_filter_mode: IpFilterMode | None = None
    ip_allowlist: list[str] | None = None
    ip_denylist: list[str] | None = None
    encrypt_fields: list[str] | None = None
    mask_fields: list[str] | None = None
    dedup_enabled: bool | None = None
    dedup_strategy: DedupStrategy | None = None
    dedup_window_hours: int | None = None
    dedup_custom_header: str | None = None
    transient_mode: bool | None = None
    #: Restrict the ingest endpoint to these verbs. Pass [] to accept any method again.
    allowed_methods: list[IngestMethod] | None = None

    clear: list[ClearableSourceField] | None = None
    """Fields to send as an explicit JSON null.

    ``None`` on any field above means "leave it alone", so it cannot also mean "remove it".
    Naming a field here sends null for it, which PATCH /api/sources/:id accepts for the fields in
    ``CLEARABLE_SOURCE_FIELDS``::

        client.sources.update("src_1", UpdateSourceParams(clear=["signingSecret"]))
        client.sources.update("src_1", UpdateSourceParams(clear=["verifyToken"]))  # regenerate

    A field that is also set on this model raises rather than the SDK choosing one silently."""


def update_source_body(params: UpdateSourceParams | dict[str, Any]) -> dict[str, Any]:
    """Build the PATCH /api/sources/:id body, turning ``clear`` into explicit nulls."""
    body = _wire.dump(params)
    _wire.apply_clear(body, CLEARABLE_SOURCE_FIELDS, "source")
    return body


class ConnectSourceParams(HookbaseModel):
    """The body of :meth:`Sources.connect`.

    ``credential`` is a least-privilege provider API key. It is sent once, stored encrypted and
    never returned, and repr(), str() and validation errors leave it out.
    """

    model_config = SECRET_MODEL_CONFIG

    #: stripe, github or paddle. Must match the source's provider when it has one.
    provider: ConnectionProvider
    #: Stripe: a restricted key (rk_live_ or rk_test_) with Webhook Endpoints: Write and Events:
    #: Read. GitHub: a fine-grained personal access token (github_pat_) limited to the repository
    #: or organization, with Webhooks: Read and write. Paddle: an API key (pdl_live_apikey_ or
    #: pdl_sdbx_apikey_) with notification_setting.write and notification.write. The key's prefix
    #: sets the connection's environment.
    credential: str = Field(repr=False)
    #: Event types to subscribe the webhook to, in the provider's names (invoice.paid,
    #: pull_request, transaction.completed). None subscribes to every event (["*"]).
    events: list[str] | None = None
    #: GitHub only, this or github_organization: "owner/repo".
    github_repository: str | None = None
    #: GitHub only: an organization name, for a webhook on all its repositories.
    github_organization: str | None = None


class UpdateSourceConnectionParams(HookbaseModel):
    """The body of :meth:`Sources.update_connection`: set at least one field."""

    model_config = SECRET_MODEL_CONFIG

    #: A replacement key for the same provider account and environment, with the permissions
    #: connect needs. Left out of repr(), str() and validation errors.
    credential: str | None = Field(default=None, repr=False)
    #: Turn recovery on or off. True needs a Pro or Business plan.
    reconcile_enabled: bool | None = None


def connect_source_body(params: ConnectSourceParams | dict[str, Any]) -> dict[str, Any]:
    """Build the PUT /api/sources/:id/connection body.

    The API rejects keys it doesn't know, so a snake_case key from a plain dict is sent under its
    camelCase name.
    """
    body = _wire.dump(params)
    _wire.canonicalize(body, "githubRepository", "githubOrganization")
    return body


def update_source_connection_body(
    params: UpdateSourceConnectionParams | dict[str, Any],
) -> dict[str, Any]:
    """Build the PATCH /api/sources/:id/connection body (camelCase keys, as for connect)."""
    body = _wire.dump(params)
    _wire.canonicalize(body, "reconcileEnabled")
    return body
