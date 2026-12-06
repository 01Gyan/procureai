"""Specialist registry — one table of every T20–T29 specialist.

Each entry declares what Kaya §9 asks every specialist to document: the
method actually used, whether it is local, cost per run and whether it
persists anything. REST, worker and MCP all resolve specialists here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.specialists.contract import SpecialistContext, SpecialistResult


@dataclass(frozen=True)
class SpecialistSpec:
    name: str                 # agent name stored in agent_run.agent
    mcp_tool: str | None      # MCP tool name (None = not exposed over MCP)
    version: str
    task: str                 # roadmap task id, e.g. "T20"
    description: str
    method: str               # human-readable algorithm description
    model_kind: str           # "deterministic" | "statistical" | "hybrid"
    local: bool               # runs fully offline
    approx_cost_usd: str      # per run
    requires_project: bool
    writes: bool              # persists data (never exposed on read-only MCP)
    disclaimer: str
    fn: Callable[[SpecialistContext, dict[str, Any]], SpecialistResult]


_REGISTRY: dict[str, SpecialistSpec] = {}
_LOADED = False


def register(spec: SpecialistSpec) -> SpecialistSpec:
    if spec.name in _REGISTRY:
        raise ValueError(f"specialist already registered: {spec.name}")
    _REGISTRY[spec.name] = spec
    return spec


def _load() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    # Imported for their register() side effects.
    from app.specialists import (  # noqa: F401
        alternatives,
        document_ocr,
        leadtime,
        prequalification,
        rerank,
        schedule_risk,
        semantic_speccheck,
    )


def get_spec(name: str) -> SpecialistSpec:
    _load()
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown specialist: {name}") from None


def all_specs() -> list[SpecialistSpec]:
    _load()
    return sorted(_REGISTRY.values(), key=lambda s: s.task + s.name)


__all__ = ["SpecialistSpec", "all_specs", "get_spec", "register"]
