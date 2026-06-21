"""Command-line interface for the BMad story-cycle orchestrator."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from .adapters import ADAPTERS
from .config import DEFAULT_CONFIG_PATH, load_story_cycle_config
from .orchestrator import run_pipeline


def main(argv: Optional[list[str]] = None) -> int:
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--agent-config", type=Path, default=None)
    pre_args, remaining = pre.parse_known_args(argv)
    cycle_config = load_story_cycle_config(pre_args.agent_config)
    pipeline = cycle_config.pipeline
    step_names = [s.name for s in pipeline]
    optional_steps = [s.name for s in pipeline if s.optional]

    parser = argparse.ArgumentParser(
        description=(
            f"Run the {cycle_config.project} BMad story cycle with fresh-vs-resume retries."
        ),
    )
    parser.add_argument("story_id", help='Story identifier, e.g. "3-7" or "3.7".')
    parser.add_argument(
        "--skip-optional",
        action="store_true",
        help=(
            "Skip optional steps"
            + (f" ({', '.join(optional_steps)})." if optional_steps else ".")
        ),
    )
    parser.add_argument(
        "--start-at",
        choices=step_names,
        help="Resume the pipeline from this step (earlier steps are skipped).",
    )
    parser.add_argument(
        "--stop-after",
        choices=step_names,
        help="Stop cleanly after this step (later steps are not run). Combine with "
        "--start-at <step> to run exactly one step.",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="Max attempts per step including the first (default: 3).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Per-attempt timeout in seconds (default: 1800).",
    )
    parser.add_argument(
        "--agent",
        action="append",
        default=[],
        metavar="SKILL=AGENT",
        help="Override the agent for a skill (repeatable), e.g. "
        "--agent bmad-dev-story=codex. Highest precedence. "
        f"Agents: {', '.join(ADAPTERS)}.",
    )
    parser.add_argument(
        "--agent-config",
        type=Path,
        default=None,
        help=f"Path to the story cycle JSON (default: {DEFAULT_CONFIG_PATH}).",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="BMad-dependent project root where agents run and .bmad/runs is written "
        "(default: current directory).",
    )
    parser.add_argument(
        "--allow-dangerous-bypass",
        action="store_true",
        help="Escalate WRITE steps to each agent's full sandbox/approval bypass "
        "(claude --dangerously-skip-permissions, codex --dangerously-bypass-..., "
        "cursor --yolo). Off by default; conservative write modes are used otherwise.",
    )
    parser.add_argument(
        "--claude-arg",
        action="append",
        default=[],
        dest="extra_args",
        help="Extra arg appended only to `claude` invocations (repeatable), "
        "e.g. --claude-arg --model --claude-arg claude-opus-4-8.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        help="Also write the run log (incl. every session_id) to this file.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the commands that would run; do not invoke any agent.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-line streamed progress; only log step start/end "
        "(useful when piping to a file for CI).",
    )
    args = parser.parse_args(remaining)

    if args.agent_config != pre_args.agent_config:
        cycle_config = load_story_cycle_config(args.agent_config)
        pipeline = cycle_config.pipeline

    cli_overrides: dict = {}
    pipeline_skills = {s.name for s in pipeline}
    for item in args.agent:
        if "=" not in item:
            parser.error(f"--agent expects SKILL=AGENT, got {item!r}")
        skill, agent = item.split("=", 1)
        if agent not in ADAPTERS:
            parser.error(f"--agent {item!r}: unknown agent {agent!r}. Known: {', '.join(ADAPTERS)}")
        if skill not in pipeline_skills:
            parser.error(
                f"--agent {item!r}: unknown skill {skill!r}. "
                f"Pipeline: {', '.join(pipeline_skills)}"
            )
        cli_overrides[skill] = agent

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )

    return run_pipeline(
        args.story_id,
        skip_optional=args.skip_optional,
        start_at=args.start_at,
        stop_after=args.stop_after,
        max_attempts=args.max_attempts,
        extra_args=args.extra_args,
        timeout=args.timeout,
        dry_run=args.dry_run,
        quiet=args.quiet,
        cli_overrides=cli_overrides,
        cycle_config=cycle_config,
        allow_dangerous=args.allow_dangerous_bypass,
        project_root=args.project_root,
    )
