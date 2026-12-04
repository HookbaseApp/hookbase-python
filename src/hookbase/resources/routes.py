from __future__ import annotations

import builtins
from typing import Any

from .._pagination import (
    AsyncCursorPage,
    AsyncOffsetPage,
    SyncCursorPage,
    SyncOffsetPage,
    _async_fetch_cursor_page,
    _async_fetch_offset_page,
    _fetch_cursor_page,
    _fetch_offset_page,
)
from ..models.common import BulkDeleteResult, ImportResult
from ..models.routes import (
    CircuitBreakerConfig,
    CircuitStatusInfo,
    CreateRouteParams,
    Route,
    ShadowDelivery,
    UpdateRouteParams,
)
from ._base import AsyncResource, SyncResource, _to_body, _warn_ignored


class Routes(SyncResource):
    def list(
        self,
        *,
        page: int | None = None,
        page_size: int | None = None,
        source_id: str | None = None,
        destination_id: str | None = None,
        is_active: bool | None = None,
    ) -> SyncOffsetPage[Route]:
        _warn_ignored(
            "routes.list()", source_id=source_id, destination_id=destination_id,
            is_active=is_active,
        )
        params = self._clean_params({"page": page, "pageSize": page_size})
        return _fetch_offset_page(
            self._transport, "/api/routes", params, Route,
            data_key="routes",
        )

    def get(self, id: str) -> Route:
        resp = self._request("GET", f"/api/routes/{id}")
        return self._parse(Route, resp.get("route", resp))

    def create(self, params: CreateRouteParams | dict[str, Any]) -> Route:
        body = _to_body(params)
        resp = self._request("POST", "/api/routes", json=body)
        return self._parse(Route, resp.get("route", resp))

    def update(self, id: str, params: UpdateRouteParams | dict[str, Any]) -> None:
        body = _to_body(params)
        self._request("PATCH", f"/api/routes/{id}", json=body)

    def delete(self, id: str) -> None:
        self._request("DELETE", f"/api/routes/{id}")

    def get_circuit_status(self, id: str) -> CircuitStatusInfo:
        resp = self._request("GET", f"/api/routes/{id}/circuit-status")
        return self._parse(CircuitStatusInfo, resp)

    def reset_circuit(self, id: str) -> None:
        self._request("POST", f"/api/routes/{id}/reset-circuit")

    def update_circuit_config(
        self, id: str, params: CircuitBreakerConfig | dict[str, Any],
    ) -> None:
        body = _to_body(params)
        self._request("PATCH", f"/api/routes/{id}/circuit-config", json=body)

    def list_shadow_deliveries(
        self,
        id: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> SyncCursorPage[ShadowDelivery]:
        """A shadow route's copies, newest first.

        A shadow route (one whose destination has purpose "shadow") sends sampled copies of
        matching events with personal data replaced by fakes, once each with no retries. Copies
        never create deliveries, so this log is their only record; a live route's log is empty.

        Cursor-paginated: pass ``next_cursor`` from the previous page as ``cursor``, or iterate
        ``auto_paging_iter()``. ``limit`` is 1 to 100 (the API's default is 50). An unknown route
        raises :class:`~hookbase.NotFoundError`, and a cursor the API didn't issue a 400 with code
        ``INVALID_CURSOR``.
        """
        params = self._clean_params({"limit": limit, "cursor": cursor})
        return _fetch_cursor_page(
            self._transport, f"/api/routes/{id}/shadow-deliveries", params, ShadowDelivery,
            data_key="shadowDeliveries",
        )

    def bulk_update(
        self, ids: list[str], is_active: bool,
    ) -> dict[str, Any]:
        return self._request(
            "PATCH", "/api/routes/bulk",
            json={"ids": ids, "isActive": is_active},
        )

    def bulk_delete(self, ids: builtins.list[str]) -> BulkDeleteResult:
        resp = self._request("DELETE", "/api/routes/bulk", json={"ids": ids})
        return self._parse(BulkDeleteResult, resp)

    def export(self, *, ids: builtins.list[str] | None = None) -> dict[str, Any]:
        params = {"ids": ",".join(ids)} if ids else None
        return self._request("GET", "/api/routes/export", params=params)

    def import_routes(
        self,
        routes: builtins.list[dict[str, Any]],
        *,
        conflict_strategy: str = "skip",
        validate_only: bool = False,
    ) -> ImportResult:
        resp = self._request("POST", "/api/routes/import", json={
            "routes": routes,
            "conflictStrategy": conflict_strategy,
            "validateOnly": validate_only,
        })
        return self._parse(ImportResult, resp)


class AsyncRoutes(AsyncResource):
    async def list(
        self,
        *,
        page: int | None = None,
        page_size: int | None = None,
        source_id: str | None = None,
        destination_id: str | None = None,
        is_active: bool | None = None,
    ) -> AsyncOffsetPage[Route]:
        _warn_ignored(
            "routes.list()", source_id=source_id, destination_id=destination_id,
            is_active=is_active,
        )
        params = self._clean_params({"page": page, "pageSize": page_size})
        return await _async_fetch_offset_page(
            self._transport, "/api/routes", params, Route,
            data_key="routes",
        )

    async def get(self, id: str) -> Route:
        resp = await self._request("GET", f"/api/routes/{id}")
        return self._parse(Route, resp.get("route", resp))

    async def create(self, params: CreateRouteParams | dict[str, Any]) -> Route:
        body = _to_body(params)
        resp = await self._request("POST", "/api/routes", json=body)
        return self._parse(Route, resp.get("route", resp))

    async def update(self, id: str, params: UpdateRouteParams | dict[str, Any]) -> None:
        body = _to_body(params)
        await self._request("PATCH", f"/api/routes/{id}", json=body)

    async def delete(self, id: str) -> None:
        await self._request("DELETE", f"/api/routes/{id}")

    async def get_circuit_status(self, id: str) -> CircuitStatusInfo:
        resp = await self._request("GET", f"/api/routes/{id}/circuit-status")
        return self._parse(CircuitStatusInfo, resp)

    async def reset_circuit(self, id: str) -> None:
        await self._request("POST", f"/api/routes/{id}/reset-circuit")

    async def update_circuit_config(
        self, id: str, params: CircuitBreakerConfig | dict[str, Any],
    ) -> None:
        body = _to_body(params)
        await self._request("PATCH", f"/api/routes/{id}/circuit-config", json=body)

    async def list_shadow_deliveries(
        self,
        id: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> AsyncCursorPage[ShadowDelivery]:
        """A shadow route's copies, newest first.

        A shadow route (one whose destination has purpose "shadow") sends sampled copies of
        matching events with personal data replaced by fakes, once each with no retries. Copies
        never create deliveries, so this log is their only record; a live route's log is empty.

        Cursor-paginated: pass ``next_cursor`` from the previous page as ``cursor``, or iterate
        ``auto_paging_iter()``. ``limit`` is 1 to 100 (the API's default is 50). An unknown route
        raises :class:`~hookbase.NotFoundError`, and a cursor the API didn't issue a 400 with code
        ``INVALID_CURSOR``.
        """
        params = self._clean_params({"limit": limit, "cursor": cursor})
        return await _async_fetch_cursor_page(
            self._transport, f"/api/routes/{id}/shadow-deliveries", params, ShadowDelivery,
            data_key="shadowDeliveries",
        )

    async def bulk_update(
        self, ids: list[str], is_active: bool,
    ) -> dict[str, Any]:
        return await self._request(
            "PATCH", "/api/routes/bulk",
            json={"ids": ids, "isActive": is_active},
        )

    async def bulk_delete(self, ids: builtins.list[str]) -> BulkDeleteResult:
        resp = await self._request("DELETE", "/api/routes/bulk", json={"ids": ids})
        return self._parse(BulkDeleteResult, resp)

    async def export(self, *, ids: builtins.list[str] | None = None) -> dict[str, Any]:
        params = {"ids": ",".join(ids)} if ids else None
        return await self._request("GET", "/api/routes/export", params=params)

    async def import_routes(
        self,
        routes: builtins.list[dict[str, Any]],
        *,
        conflict_strategy: str = "skip",
        validate_only: bool = False,
    ) -> ImportResult:
        resp = await self._request("POST", "/api/routes/import", json={
            "routes": routes,
            "conflictStrategy": conflict_strategy,
            "validateOnly": validate_only,
        })
        return self._parse(ImportResult, resp)
