"""Cursor agent CLI adapter."""

from __future__ import annotations

import json

from ..constants import READONLY, WRITE
from ..utils import assistant_lines, tool_summary
from .base import Adapter


class CursorAdapter(Adapter):
    name = "cursor"
    executable = "cursor-agent"
    supports_resume = True
    write_verified = True

    def build_command(self, prompt, *, resume_session_id, permission_mode, allow_dangerous, extra_args):
        cmd = ["cursor-agent", "-p", prompt, "--output-format", "stream-json",
               "--trust", "--approve-mcps"]
        if resume_session_id:
            cmd += ["--resume", resume_session_id]
        if permission_mode == READONLY:
            cmd += ["--mode", "ask"]
        elif allow_dangerous:
            cmd += ["--yolo"]
        else:
            cmd += ["--force", "--sandbox", "enabled"]
        return cmd + extra_args

    def on_event(self, event, acc):
        etype = event.get("type")
        if etype == "system" and event.get("subtype") == "init":
            acc.session_id = acc.session_id or event.get("session_id")
            return [f"  [init] session={event.get('session_id') or '?'}"]
        if etype == "tool_call" and event.get("subtype") == "started":
            for key, payload in (event.get("tool_call") or {}).items():
                if key.endswith("ToolCall") and isinstance(payload, dict):
                    name = key[: -len("ToolCall")]
                    args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
                    return [f"  [tool] {name} {tool_summary(args or {})}".rstrip()]
            return []
        if etype == "assistant":
            return assistant_lines(event)
        if etype == "result":
            acc.session_id = event.get("session_id") or acc.session_id
            rt = event.get("result", "")
            acc.result_text = rt if isinstance(rt, str) else json.dumps(rt)
            acc.is_error = bool(event.get("is_error"))
        return []
