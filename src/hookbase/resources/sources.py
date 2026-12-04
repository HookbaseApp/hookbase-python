from __future__ import annotations

import builtins
from typing import Any

from .._pagination import (
    AsyncOffsetPage,
    SyncOffsetPage,
    _async_fetch_offset_page,
    _fetch_offset_page,
)
from ..models.common import BulkDeleteResult, ImportResult
from ..models.sources import (
    ConnectSourceParams,
    ConnectSourceResult,
    CreateSourceParams,
    DisconnectSourceResult,
    PendingVerification,
    RecoveryItem,
    RecoveryItemStatus,
    Source,
    SourceConnection,
    SourceWithSecret,
    UpdateSourceConnectionParams,
    UpdateSourceParams,
    connect_source_body,
    update_source_body,
    update_source_connection_body,
)
from ._base import AsyncResource, SyncResource, _to_body, _warn_ignored


class Sources(SyncResource):
    def list(
        self,
        *,
        page: int | None = None,
        page_size: int | None = None,
        search: str | None = None,
        provider: str | None = None,
        is_active: bool | None = None,
    ) -> SyncOffsetPage[Source]:
        _warn_ignored(
            "sources.list()", search=search, provider=provider, is_active=is_active,
        )
        params = self._clean_params({"page": page, "pageSize": page_size})
        return _fetch_offset_page(
            self._transport, "/api/sources", params, Source,
            data_key="sources",
        )

    def get(self, id: str) -> Source:
        resp = self._request("GET", f"/api/sources/{id}")
        return self._parse(Source, resp.get("source", resp))

    def create(self, params: CreateSourceParams | dict[str, Any]) -> SourceWithSecret:
        body = _to_body(params)
        resp = self._request("POST", "/api/sources", json=body)
        return self._parse(SourceWithSecret, resp.get("source", resp))

    def update(self, id: str, params: UpdateSourceParams | dict[str, Any]) -> None:
        """Update a source. Send an explicit null with ``UpdateSourceParams(clear=[...])``."""
        body = update_source_body(params)
        self._request("PATCH", f"/api/sources/{id}", json=body)

    def delete(self, id: str) -> None:
        self._request("DELETE", f"/api/sources/{id}")

    def rotate_secret(self, id: str) -> str:
        """Replace the signing secret with a new Hookbase-generated one and return it.

        Only for providers whose secret Hookbase can generate (catalog secretSource "operator",
        "either" or "none"). The API answers 400 (:class:`~hookbase.ValidationError`) when there
        is nothing it can generate: providers that verify without a secret (wise, aws-sns),
        public-key providers (discord, sendgrid...), vendor-issued secrets (stripe,
        standard-webhooks...) and secrets issued after registration (asana, notion). Rotate those
        at the vendor, then set the new value with :meth:`update`.
        """
        resp = self._request("POST", f"/api/sources/{id}/rotate-secret")
        return resp.get("signingSecret", "")

    def reveal_secret(self, id: str) -> str:
        """The source's signing secret in full. 404 when the source has none set."""
        resp = self._request("GET", f"/api/sources/{id}/reveal-secret")
        return resp.get("signingSecret", "")

    def verify_token(self, id: str) -> str:
        """The Meta verify token (whatsapp sources only; 400 for any other provider)."""
        resp = self._request("GET", f"/api/sources/{id}/verify-token")
        return resp.get("verifyToken", "")

    def rotate_verify_token(self, id: str) -> str:
        """Generate a new Meta verify token and return it. Update it in Meta's webhook setup."""
        resp = self._request("POST", f"/api/sources/{id}/rotate-verify-token")
        return resp.get("verifyToken", "")

    def get_pending_verification(self, id: str) -> PendingVerification:
        """The verification token a vendor (Notion) posted to the ingest URL, awaiting adoption.

        Raises :class:`~hookbase.NotFoundError` when no token is waiting (they expire after 24
        hours) as well as when the source does not exist.
        """
        resp = self._request("GET", f"/api/sources/{id}/pending-verification")
        return self._parse(PendingVerification, resp)

    def adopt_pending_verification(self, id: str) -> None:
        """Make the pending verification token this source's signing secret.

        Do this only after the vendor has accepted the token (Notion's Verify form): it arrived
        unauthenticated, and that acceptance is what proves it is genuine. 404 when none is
        waiting.
        """
        self._request("POST", f"/api/sources/{id}/pending-verification/adopt")

    def get_connection(self, id: str) -> SourceConnection | None:
        """The source's connection to its provider, or None when it isn't connected.

        Connections are to Stripe, GitHub or Paddle. The stored API key is never returned.
        """
        resp = self._request("GET", f"/api/sources/{id}/connection")
        connection = resp.get("connection")
        return None if connection is None else self._parse(SourceConnection, connection)

    def connect(
        self, id: str, params: ConnectSourceParams | dict[str, Any]
    ) -> ConnectSourceResult:
        """Connect the source to its provider with a least-privilege API key.

        Hookbase registers a webhook at the source's ingest URL, takes its signing secret from the
        provider, sets the source up to verify it, and turns on recovery of events the provider
        fails to deliver (Pro and Business plans). The key is stored encrypted and never returned.
        Admin or owner only; 10 attempts an hour per organization, shared with key updates.

        Not retried after a 5xx, a timeout or a dropped connection, since a second attempt could
        register the webhook twice (a 429 is still retried). When that happens, including a 503
        with code ``CONNECT_OUTCOME_UNKNOWN``, call :meth:`get_connection` to see whether it
        connected before trying again.
        """
        body = connect_source_body(params)
        resp = self._request(
            "PUT", f"/api/sources/{id}/connection", json=body, retry_ambiguous=False,
        )
        return self._parse(ConnectSourceResult, resp)

    def update_connection(
        self, id: str, params: UpdateSourceConnectionParams | dict[str, Any]
    ) -> SourceConnection:
        """Replace the connection's API key, turn recovery on or off, or both.

        A new key must belong to the same provider account and environment. Like :meth:`connect`,
        a request that carries ``credential`` is not retried after a 5xx, a timeout or a dropped
        connection; one that only sets ``reconcile_enabled`` is.
        """
        body = update_source_connection_body(params)
        resp = self._request(
            "PATCH", f"/api/sources/{id}/connection", json=body,
            retry_ambiguous="credential" not in body,
        )
        return self._parse(SourceConnection, resp.get("connection", resp))

    def disconnect(self, id: str) -> DisconnectSourceResult:
        """Delete the webhook Hookbase registered and the stored key, and stop recovery.

        A provider failure doesn't fail the request: the result says what became of the webhook.
        The source keeps its current settings, including the signing secret.
        """
        resp = self._request("DELETE", f"/api/sources/{id}/connection")
        return self._parse(DisconnectSourceResult, resp)

    def run_recovery(self, id: str) -> bool:
        """Queue a recovery run now instead of at the next scheduled one. True when queued.

        The run starts within a minute; read :meth:`get_connection` for its result (``last_run``).
        A refusal is a :class:`~hookbase.ConflictError` whose ``details["reason"]`` is pending,
        credential_invalid, disabled, running or too_soon.
        """
        resp = self._request("POST", f"/api/sources/{id}/connection/reconcile")
        return bool(resp.get("queued", False))

    def list_recovery_items(
        self,
        id: str,
        *,
        status: RecoveryItemStatus | None = None,
        limit: int | None = None,
    ) -> builtins.list[RecoveryItem]:
        """The recovery ledger: events recovery found missing for the source, newest first.

        ``status`` is pending, recovered or gave_up (all when None); ``limit`` is 1 to 100, 50 by
        default. Empty when the source isn't connected.
        """
        params = self._clean_params({"status": status, "limit": limit})
        resp = self._request("GET", f"/api/sources/{id}/connection/items", params=params)
        return self._parse_list(RecoveryItem, resp.get("items", []))

    def export(self, *, ids: builtins.list[str] | None = None) -> dict[str, Any]:
        params = {"ids": ",".join(ids)} if ids else None
        return self._request("GET", "/api/sources/export", params=params)

    def import_sources(
        self,
        sources: builtins.list[dict[str, Any]],
        *,
        conflict_strategy: str = "skip",
        validate_only: bool = False,
    ) -> ImportResult:
        resp = self._request("POST", "/api/sources/import", json={
            "sources": sources,
            "conflictStrategy": conflict_strategy,
            "validateOnly": validate_only,
        })
        return self._parse(ImportResult, resp)

    def bulk_delete(self, ids: builtins.list[str]) -> BulkDeleteResult:
        resp = self._request("DELETE", "/api/sources/bulk", json={"ids": ids})
        return self._parse(BulkDeleteResult, resp)


class AsyncSources(AsyncResource):
    async def list(
        self,
        *,
        page: int | None = None,
        page_size: int | None = None,
        search: str | None = None,
        provider: str | None = None,
        is_active: bool | None = None,
    ) -> AsyncOffsetPage[Source]:
        _warn_ignored(
            "sources.list()", search=search, provider=provider, is_active=is_active,
        )
        params = self._clean_params({"page": page, "pageSize": page_size})
        return await _async_fetch_offset_page(
            self._transport, "/api/sources", params, Source,
            data_key="sources",
        )

    async def get(self, id: str) -> Source:
        resp = await self._request("GET", f"/api/sources/{id}")
        return self._parse(Source, resp.get("source", resp))

    async def create(self, params: CreateSourceParams | dict[str, Any]) -> SourceWithSecret:
        body = _to_body(params)
        resp = await self._request("POST", "/api/sources", json=body)
        return self._parse(SourceWithSecret, resp.get("source", resp))

    async def update(self, id: str, params: UpdateSourceParams | dict[str, Any]) -> None:
        """Update a source. Send an explicit null with ``UpdateSourceParams(clear=[...])``."""
        body = update_source_body(params)
        await self._request("PATCH", f"/api/sources/{id}", json=body)

    async def delete(self, id: str) -> None:
        await self._request("DELETE", f"/api/sources/{id}")

    async def rotate_secret(self, id: str) -> str:
        """Replace the signing secret with a new Hookbase-generated one and return it.

        Only for providers whose secret Hookbase can generate (catalog secretSource "operator",
        "either" or "none"). The API answers 400 (:class:`~hookbase.ValidationError`) when there
        is nothing it can generate: providers that verify without a secret (wise, aws-sns),
        public-key providers (discord, sendgrid...), vendor-issued secrets (stripe,
        standard-webhooks...) and secrets issued after registration (asana, notion). Rotate those
        at the vendor, then set the new value with :meth:`update`.
        """
        resp = await self._request("POST", f"/api/sources/{id}/rotate-secret")
        return resp.get("signingSecret", "")

    async def reveal_secret(self, id: str) -> str:
        """The source's signing secret in full. 404 when the source has none set."""
        resp = await self._request("GET", f"/api/sources/{id}/reveal-secret")
        return resp.get("signingSecret", "")

    async def verify_token(self, id: str) -> str:
        """The Meta verify token (whatsapp sources only; 400 for any other provider)."""
        resp = await self._request("GET", f"/api/sources/{id}/verify-token")
        return resp.get("verifyToken", "")

    async def rotate_verify_token(self, id: str) -> str:
        """Generate a new Meta verify token and return it. Update it in Meta's webhook setup."""
        resp = await self._request("POST", f"/api/sources/{id}/rotate-verify-token")
        return resp.get("verifyToken", "")

    async def get_pending_verification(self, id: str) -> PendingVerification:
        """The verification token a vendor (Notion) posted to the ingest URL, awaiting adoption.

        Raises :class:`~hookbase.NotFoundError` when no token is waiting (they expire after 24
        hours) as well as when the source does not exist.
        """
        resp = await self._request("GET", f"/api/sources/{id}/pending-verification")
        return self._parse(PendingVerification, resp)

    async def adopt_pending_verification(self, id: str) -> None:
        """Make the pending verification token this source's signing secret.

        Do this only after the vendor has accepted the token (Notion's Verify form): it arrived
        unauthenticated, and that acceptance is what proves it is genuine. 404 when none is
        waiting.
        """
        await self._request("POST", f"/api/sources/{id}/pending-verification/adopt")

    async def get_connection(self, id: str) -> SourceConnection | None:
        """The source's connection to its provider, or None when it isn't connected.

        Connections are to Stripe, GitHub or Paddle. The stored API key is never returned.
        """
        resp = await self._request("GET", f"/api/sources/{id}/connection")
        connection = resp.get("connection")
        return None if connection is None else self._parse(SourceConnection, connection)

    async def connect(
        self, id: str, params: ConnectSourceParams | dict[str, Any]
    ) -> ConnectSourceResult:
        """Connect the source to its provider with a least-privilege API key.

        Hookbase registers a webhook at the source's ingest URL, takes its signing secret from the
        provider, sets the source up to verify it, and turns on recovery of events the provider
        fails to deliver (Pro and Business plans). The key is stored encrypted and never returned.
        Admin or owner only; 10 attempts an hour per organization, shared with key updates.

        Not retried after a 5xx, a timeout or a dropped connection, since a second attempt could
        register the webhook twice (a 429 is still retried). When that happens, including a 503
        with code ``CONNECT_OUTCOME_UNKNOWN``, call :meth:`get_connection` to see whether it
        connected before trying again.
        """
        body = connect_source_body(params)
        resp = await self._request(
            "PUT", f"/api/sources/{id}/connection", json=body, retry_ambiguous=False,
        )
        return self._parse(ConnectSourceResult, resp)

    async def update_connection(
        self, id: str, params: UpdateSourceConnectionParams | dict[str, Any]
    ) -> SourceConnection:
        """Replace the connection's API key, turn recovery on or off, or both.

        A new key must belong to the same provider account and environment. Like :meth:`connect`,
        a request that carries ``credential`` is not retried after a 5xx, a timeout or a dropped
        connection; one that only sets ``reconcile_enabled`` is.
        """
        body = update_source_connection_body(params)
        resp = await self._request(
            "PATCH", f"/api/sources/{id}/connection", json=body,
            retry_ambiguous="credential" not in body,
        )
        return self._parse(SourceConnection, resp.get("connection", resp))

    async def disconnect(self, id: str) -> DisconnectSourceResult:
        """Delete the webhook Hookbase registered and the stored key, and stop recovery.

        A provider failure doesn't fail the request: the result says what became of the webhook.
        The source keeps its current settings, including the signing secret.
        """
        resp = await self._request("DELETE", f"/api/sources/{id}/connection")
        return self._parse(DisconnectSourceResult, resp)

    async def run_recovery(self, id: str) -> bool:
        """Queue a recovery run now instead of at the next scheduled one. True when queued.

        The run starts within a minute; read :meth:`get_connection` for its result (``last_run``).
        A refusal is a :class:`~hookbase.ConflictError` whose ``details["reason"]`` is pending,
        credential_invalid, disabled, running or too_soon.
        """
        resp = await self._request("POST", f"/api/sources/{id}/connection/reconcile")
        return bool(resp.get("queued", False))

    async def list_recovery_items(
        self,
        id: str,
        *,
        status: RecoveryItemStatus | None = None,
        limit: int | None = None,
    ) -> builtins.list[RecoveryItem]:
        """The recovery ledger: events recovery found missing for the source, newest first.

        ``status`` is pending, recovered or gave_up (all when None); ``limit`` is 1 to 100, 50 by
        default. Empty when the source isn't connected.
        """
        params = self._clean_params({"status": status, "limit": limit})
        resp = await self._request("GET", f"/api/sources/{id}/connection/items", params=params)
        return self._parse_list(RecoveryItem, resp.get("items", []))

    async def export(self, *, ids: builtins.list[str] | None = None) -> dict[str, Any]:
        params = {"ids": ",".join(ids)} if ids else None
        return await self._request("GET", "/api/sources/export", params=params)

    async def import_sources(
        self,
        sources: builtins.list[dict[str, Any]],
        *,
        conflict_strategy: str = "skip",
        validate_only: bool = False,
    ) -> ImportResult:
        resp = await self._request("POST", "/api/sources/import", json={
            "sources": sources,
            "conflictStrategy": conflict_strategy,
            "validateOnly": validate_only,
        })
        return self._parse(ImportResult, resp)

    async def bulk_delete(self, ids: builtins.list[str]) -> BulkDeleteResult:
        resp = await self._request("DELETE", "/api/sources/bulk", json={"ids": ids})
        return self._parse(BulkDeleteResult, resp)
