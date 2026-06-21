"""Run one agent CLI attempt — subprocess, streaming, timeout, verdict."""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Optional

from .adapters.base import Adapter
from .constants import INCOMPLETE, interactive_prompt_reason
from .models import NormalizedResult, Verdict
from .utils import quote_shell_arg, agent_failure_message
from .verdict import parse_verdict


def run_agent(
    adapter: Adapter,
    prompt: str,
    *,
    cwd: Path,
    resume_session_id: Optional[str],
    permission_mode: str,
    allow_dangerous: bool,
    extra_args: list[str],
    timeout: int,
    dry_run: bool,
    quiet: bool,
    events_path: Optional[Path],
) -> tuple[Optional[str], Verdict, Optional[int]]:
    cmd = adapter.build_command(
        prompt,
        resume_session_id=resume_session_id if adapter.supports_resume else None,
        permission_mode=permission_mode,
        allow_dangerous=allow_dangerous,
        extra_args=extra_args,
    )

    if dry_run:
        logging.info("[dry-run] would exec: %s", " ".join(quote_shell_arg(c) for c in cmd))
        return ("dry-run-session", Verdict("pass"), None)

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL if adapter.close_stdin else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            start_new_session=True,
        )
    except FileNotFoundError:
        logging.error("`%s` CLI not found on PATH.", cmd[0])
        return (None, Verdict("fail", INCOMPLETE, f"{cmd[0]} CLI not found on PATH"), None)

    stderr_chunks: list[str] = []
    stderr_thread = threading.Thread(
        target=lambda: stderr_chunks.extend(proc.stderr), daemon=True
    )
    stderr_thread.start()

    timed_out = threading.Event()

    def _on_timeout() -> None:
        timed_out.set()
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()

    watchdog = threading.Timer(timeout, _on_timeout)
    watchdog.start()

    events_file = None
    if events_path is not None:
        events_path.parent.mkdir(parents=True, exist_ok=True)
        events_file = events_path.open("w")

    acc = NormalizedResult()
    stdout_noise: list[str] = []
    try:
        for raw in proc.stdout:
            if events_file is not None:
                events_file.write(raw if raw.endswith("\n") else raw + "\n")
            line = raw.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                stdout_noise.append(line)
                continue
            progress = adapter.on_event(event, acc)
            if progress and not quiet:
                for pl in progress:
                    logging.info(pl)
    finally:
        watchdog.cancel()
        proc.wait()
        stderr_thread.join()
        if events_file is not None:
            events_file.close()

    stderr_text = "".join(stderr_chunks)
    exit_code = proc.returncode

    if timed_out.is_set():
        marker = interactive_prompt_reason(stderr_text + "\n" + "\n".join(stdout_noise))
        if marker:
            return (acc.session_id, Verdict(
                "fail", INCOMPLETE,
                f"{adapter.name} timed out blocked on an interactive prompt "
                f"('{marker}'); this run requires fully non-interactive execution",
            ), None)
        return (acc.session_id, Verdict("fail", INCOMPLETE, f"step timed out after {timeout}s"), None)

    marker = interactive_prompt_reason(stderr_text + "\n" + "\n".join(stdout_noise))
    if marker:
        return (acc.session_id, Verdict(
            "fail", INCOMPLETE,
            f"{adapter.name} requires interactive approval ('{marker}') but the run is "
            f"headless; check the adapter's non-interactive flags (trust/approval/sandbox)",
        ), exit_code)
    if exit_code != 0 or acc.is_error:
        return (
            acc.session_id,
            Verdict(
                "fail",
                INCOMPLETE,
                agent_failure_message(
                    adapter.name,
                    acc,
                    stderr_text=stderr_text,
                    exit_code=exit_code,
                ),
            ),
            exit_code,
        )
    if acc.result_text is None:
        return (acc.session_id, Verdict("fail", INCOMPLETE, "stream ended without a final message"), exit_code)
    return (acc.session_id, parse_verdict(acc.result_text), exit_code)
