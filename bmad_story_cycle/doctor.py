"""Environment checks for configured agent CLIs."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from .adapters import get_adapter
from .config import StoryCycleConfig, resolve_agent_candidates
from .constants import READONLY, WRITE
from .utils import executable_path


def configured_agent_names(cycle_config: StoryCycleConfig, cli_overrides: dict) -> list[str]:
    names: list[str] = []
    for spec in cycle_config.pipeline:
        for name in resolve_agent_candidates(spec.name, cli_overrides, cycle_config):
            if name not in names:
                names.append(name)
    return names


def _version_text(executable: str, args: tuple[str, ...]) -> str:
    try:
        proc = subprocess.run(
            [executable, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"version check failed: {exc}"
    text = (proc.stdout or proc.stderr or "").strip().splitlines()
    return text[0] if text else f"version check exited {proc.returncode}"


def run_doctor(
    *,
    cycle_config: StoryCycleConfig,
    cli_overrides: dict,
    project_root: Path,
) -> int:
    logging.info("Doctor check for project=%s root=%s", cycle_config.project, project_root.resolve())
    ok = True
    for agent_name in configured_agent_names(cycle_config, cli_overrides):
        adapter = get_adapter(agent_name)
        exe_path = executable_path(adapter.executable)
        if exe_path is None:
            ok = False
            logging.error("agent=%s executable `%s` not found on PATH", agent_name, adapter.executable)
            continue

        logging.info(
            "agent=%s executable=%s version=%s",
            agent_name,
            exe_path,
            _version_text(adapter.executable, adapter.version_args),
        )
        for permission_mode in (READONLY, WRITE):
            cmd = adapter.build_command(
                "doctor prompt",
                resume_session_id=None,
                permission_mode=permission_mode,
                allow_dangerous=False,
                extra_args=[],
            )
            if cmd[0] != adapter.executable:
                ok = False
                logging.error(
                    "agent=%s command executable mismatch: expected %s got %s",
                    agent_name,
                    adapter.executable,
                    cmd[0],
                )
            logging.info("agent=%s mode=%s command-shape=ok", agent_name, permission_mode)
    return 0 if ok else 1
