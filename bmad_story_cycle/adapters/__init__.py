"""Agent CLI adapters — normalize vendor flags and event streams."""

from __future__ import annotations

from .base import Adapter
from .claude import ClaudeAdapter
from .codex import CodexAdapter
from .cursor import CursorAdapter

DEFAULT_AGENT = "claude"

ADAPTERS: dict[str, Adapter] = {
    a.name: a for a in (ClaudeAdapter(), CodexAdapter(), CursorAdapter())
}


def get_adapter(name: str) -> Adapter:
    try:
        return ADAPTERS[name]
    except KeyError:
        raise SystemExit(f"Unknown agent '{name}'. Known agents: {', '.join(ADAPTERS)}")
