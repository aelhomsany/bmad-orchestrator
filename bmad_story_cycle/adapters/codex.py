"""OpenAI Codex CLI adapter."""

from __future__ import annotations

import json

from ..constants import READONLY, WRITE
from ..utils import truncate, record_stream_error
from .base import Adapter


class CodexAdapter(Adapter):
    name = "codex"
    executable = "codex"
    supports_resume = False
    write_verified = True

    def build_command(self, prompt, *, resume_session_id, permission_mode, allow_dangerous, extra_args):
        cmd = ["codex", "exec", prompt, "--json", "--skip-git-repo-check"]
        if permission_mode == READONLY:
            cmd += ["-s", "read-only", "-c", 'approval_policy="never"']
        elif allow_dangerous:
            cmd += ["--dangerously-bypass-approvals-and-sandbox"]
        else:
            cmd += ["-s", "workspace-write", "-c", 'approval_policy="never"']
        return cmd + extra_args

    def on_event(self, event, acc):
        etype = event.get("type")
        if etype == "thread.started":
            acc.session_id = acc.session_id or event.get("thread_id")
            return [f"  [init] session={event.get('thread_id') or '?'}"]
        if etype == "item.completed":
            item = event.get("item", {}) or {}
            itype = item.get("type")
            if itype == "agent_message":
                acc.result_text = item.get("text", acc.result_text)
                text = (item.get("text") or "").strip()
                return [f"  [text] {truncate(text)}"] if text else []
            if itype in ("command_execution", "local_shell_call"):
                return [f"  [tool] {truncate(str(item.get('command', '')), 60)}".rstrip()]
            if itype in ("file_change", "patch"):
                return ["  [edit] file change"]
            if itype == "reasoning":
                return []
            return [f"  [item] {itype}"] if itype else []
        if etype in ("error", "turn.failed", "stream.error"):
            preview = record_stream_error(acc, event)
            return [f"  [error] {truncate(preview or json.dumps(event), 120)}"]
        return []
