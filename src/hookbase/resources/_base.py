from __future__ import annotations

import warnings
from typing import Any, TypeVar

from pydantic import TypeAdapter

from .._client import AsyncTransport, SyncTransport
from .._pagination import _parse_list
from ..models import _wire

T = TypeVar("T")


def _to_body(params: Any) -> Any:
    """Convert a Pydantic model or dict to a JSON-serializable dict.

    Resources whose request body needs renaming or pruning to match what the
    API accepts build it with a dedicated body builder in the matching models
    module instead (see `models/_wire.py`).
    """
    if hasattr(params, "model_dump"):
        return _wire.dump(params)
    return params


class SyncResource:
    """Base class for synchronous API resources."""

    def __init__(self, transport: SyncTransport) -> None:
        self._transport = transport

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        retry_ambiguous: bool = True,
    ) -> Any:
        return self._transport.request(
            method, path, json=json, params=params, idempotency_key=idempotency_key,
            retry_ambiguous=retry_ambiguous,
        )

    def _parse(self, model: type[T], data: Any) -> T:
        adapter = TypeAdapter(model)
        return adapter.validate_python(data)

    def _parse_list(self, model: type[T], data: Any) -> list[T]:
        return _parse_list(data, model)

    @staticmethod
    def _clean_params(params: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in params.items() if v is not None}


class AsyncResource:
    """Base class for asynchronous API resources."""

    def __init__(self, transport: AsyncTransport) -> None:
        self._transport = transport

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        retry_ambiguous: bool = True,
    ) -> Any:
        return await self._transport.request(
            method, path, json=json, params=params, idempotency_key=idempotency_key,
            retry_ambiguous=retry_ambiguous,
        )

    def _parse(self, model: type[T], data: Any) -> T:
        adapter = TypeAdapter(model)
        return adapter.validate_python(data)

    def _parse_list(self, model: type[T], data: Any) -> list[T]:
        return _parse_list(data, model)

    @staticmethod
    def _clean_params(params: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in params.items() if v is not None}


def _warn_ignored(method: str, **filters: Any) -> None:
    """Warn that the API does not read the given (non-None) arguments.

    Kept for callers that already pass them; sending them would only look like it filtered.
    """
    ignored = [name for name, value in filters.items()
               if value is not None]
    if ignored:
        warnings.warn(
            f"{method} ignores {', '.join(ignored)}: the API has no such filter.",
            DeprecationWarning,
            stacklevel=3,
        )
