from __future__ import annotations

import json
from typing import Any

from pydantic import field_validator

from ._base import HookbaseModel


class FilterCondition(HookbaseModel):
    field: str
    operator: str
    value: Any = None


class Filter(HookbaseModel):
    id: str
    organization_id: str | None = None
    name: str
    slug: str
    description: str | None = None
    conditions: list[FilterCondition] = []
    logic: str = "AND"
    is_active: bool = True
    """Whether the filter is on. While it is off, routes that use it by filter id stop applying it
    and forward every event that passes their schema; inline route conditions are unaffected."""
    created_at: str = ""
    updated_at: str = ""

    @field_validator("conditions", mode="before")
    @classmethod
    def _parse_conditions(cls, v: Any) -> Any:
        if isinstance(v, str):
            return json.loads(v)
        return v


class CreateFilterParams(HookbaseModel):
    name: str
    slug: str | None = None
    description: str | None = None
    conditions: list[FilterCondition]
    logic: str | None = None
    """``"AND"`` (default) or ``"OR"``; sent uppercase whatever the case given."""


class UpdateFilterParams(HookbaseModel):
    name: str | None = None
    description: str | None = None
    conditions: list[FilterCondition] | None = None
    logic: str | None = None
    is_active: bool | None = None
    """Turn the filter off or back on (a filter is always created on); sent as ``isActive``, None
    is not sent. While it is off, routes that use it by filter id forward every event that passes
    their schema, which can mean more deliveries; inline route conditions are unaffected. True
    re-checks the saved conditions and is a 400 if a saved regex is unsafe: send new
    ``conditions`` with it."""


class FilterTestInput(HookbaseModel):
    conditions: list[FilterCondition]
    logic: str | None = None
    payload: Any = None


class FilterTestResult(HookbaseModel):
    matches: bool
    results: list[dict[str, Any]] = []
    logic: str = "AND"
