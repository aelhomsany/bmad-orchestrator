"""Command-line interface for the BMad story-cycle orchestrator."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from .adapters import ADAPTERS
from .config import DEFAULT_CONFIG_PATH, load_story_cycle_config
from .constants import PROMPT_MODE_HARNESS
from .doctor import run_doctor
from .orchestrator import run_pipeline
from .recovery import failed_step_from_summary, load_summary, story_id_from_summary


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
    parser.add_argument(
        "story_id",
        nargs="?",
        help='Story identifier, e.g. "3-7" or "3.7". Not required with --doctor or '
        "--retry-failed-from-summary.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Check configured agent CLIs, versions, and command shapes; do not run a story.",
    )
    parser.add_argument(
        "--retry-failed-from-summary",
        type=Path,
        metavar="SUMMARY",
        help="Load a previous summary.json and resume the pipeline from its failed step.",
    )
    parser.add_argument(
        "--rerun-step",
        choices=step_names,
        help="Run exactly this step for the story (equivalent to --start-at and --stop-after).",
    )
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
        default=None,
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
        "--harness",
        action="store_true",
        help="Use compact headless prompt envelopes, default quiet output, and harness-friendly summaries.",
    )
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="Validate story-file prerequisites before invoking any agent.",
    )
    parser.add_argument(
        "--no-events",
        action="store_true",
        help="Do not write per-attempt raw JSONL event streams; summary.json is still written.",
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

    project_root = args.project_root or Path.cwd()

    if args.doctor:
        return run_doctor(
            cycle_config=cycle_config,
            cli_overrides=cli_overrides,
            project_root=project_root,
        )

    story_id = args.story_id
    start_at = args.start_at
    stop_after = args.stop_after

    if args.retry_failed_from_summary:
        if args.rerun_step:
            parser.error("--retry-failed-from-summary cannot be combined with --rerun-step")
        summary_path = args.retry_failed_from_summary
        summary = load_summary(summary_path)
        summary_story_id = story_id_from_summary(summary, summary_path)
        failed_step = failed_step_from_summary(summary, summary_path)
        if story_id is not None and story_id != summary_story_id:
            parser.error(
                f"story_id {story_id!r} does not match summary story_id {summary_story_id!r}"
            )
        if start_at is not None or stop_after is not None:
            parser.error("--retry-failed-from-summary cannot be combined with --start-at/--stop-after")
        story_id = summary_story_id
        start_at = failed_step
        if args.project_root is None and isinstance(summary.get("project_root"), str):
            project_root = Path(summary["project_root"])

    if args.rerun_step:
        if start_at is not None or stop_after is not None:
            parser.error("--rerun-step cannot be combined with --start-at/--stop-after")
        start_at = args.rerun_step
        stop_after = args.rerun_step

    if story_id is None:
        parser.error("story_id is required unless --doctor or --retry-failed-from-summary is used")

    if args.harness:
        cycle_config.prompt_mode = PROMPT_MODE_HARNESS
    if args.preflight:
        cycle_config.preflight = True
    if args.no_events:
        cycle_config.no_events = True
    quiet = args.quiet or args.harness

    return run_pipeline(
        story_id,
        skip_optional=args.skip_optional,
        start_at=start_at,
        stop_after=stop_after,
        max_attempts=args.max_attempts,
        extra_args=args.extra_args,
        timeout=args.timeout,
        dry_run=args.dry_run,
        quiet=quiet,
        cli_overrides=cli_overrides,
        cycle_config=cycle_config,
        allow_dangerous=args.allow_dangerous_bypass,
        no_events=args.no_events,
        project_root=project_root,
    )
