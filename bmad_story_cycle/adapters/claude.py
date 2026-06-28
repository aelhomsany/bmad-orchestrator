"""Claude Code CLI adapter."""

from __future__ import annotations

import json

from ..constants import READONLY, WRITE
from ..utils import assistant_lines
from .base import Adapter


class ClaudeAdapter(Adapter):
    name = "claude"
    executable = "claude"
    supports_resume = True
    write_verified = True

    def build_command(self, prompt, *, resume_session_id, permission_mode, allow_dangerous, extra_args):
        cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose"]
        if resume_session_id:
            cmd += ["--resume", resume_session_id]
        if permission_mode == READONLY:
            cmd += ["--permission-mode", "plan"]
        elif allow_dangerous:
            cmd += ["--dangerously-skip-permissions"]
        else:
            cmd += ["--permission-mode", "acceptEdits"]
        return cmd + extra_args

    def on_event(self, event, acc):
        etype = event.get("type")
        if etype == "system" and event.get("subtype") == "init":
            acc.session_id = acc.session_id or event.get("session_id")
            return [f"  [init] session={event.get('session_id') or '?'}"]
        if etype == "assistant":
            return assistant_lines(event)
        if etype == "user":
            has_result = any(
                b.get("type") == "tool_result"
                for b in event.get("message", {}).get("content", [])
            )
            return ["  [tool] -> result"] if has_result else []
        if etype == "result":
            acc.session_id = event.get("session_id") or acc.session_id
            rt = event.get("result", "")
            acc.result_text = rt if isinstance(rt, str) else json.dumps(rt)
            acc.is_error = bool(event.get("is_error"))
        return []
