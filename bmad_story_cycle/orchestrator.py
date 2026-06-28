"""Pipeline orchestration — step retries, run summary, full story cycle."""

from __future__ import annotations

import json
import logging
from time import perf_counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .adapters import get_adapter
from .adapters.base import Adapter
from .config import StoryCycleConfig, resolve_agent, resolve_agent_candidates
from .constants import (
    CODE_REVIEW_STEP,
    HARNESS_VERDICT_INSTRUCTION,
    HEADLESS_CODE_REVIEW_APPLY_ALL_RETRY_NOTE,
    PROMPT_MODE_HARNESS,
    PROJECT_ROOT,
    VERDICT_INSTRUCTION,
    WRITE,
    is_quota_exhausted,
)
from .models import Attempt, StepSpec, StepState
from .retry import decide_retry
from .runner import run_agent
from .utils import (
    command_preview,
    estimate_tokens,
    executable_path,
    prompt_sha256,
    repo_rel,
    resolve_story_file,
)


def _adapter_for_agent(agent_name: str, spec: StepSpec) -> Adapter:
    adapter = get_adapter(agent_name)
    if spec.permission_mode == WRITE and not adapter.write_verified:
        logging.warning(
            "step=%s: agent '%s' write mode is not verified -> falling back to claude.",
            spec.name,
            agent_name,
        )
        adapter = get_adapter("claude")
    return adapter


def prompt_values(
    story_id: str,
    cycle_config: StoryCycleConfig,
    *,
    project_root: Optional[Path] = None,
) -> dict:
    values = {
        "story_id": story_id,
        "project": cycle_config.project,
        **cycle_config.variables,
    }
    if project_root is not None:
        story_file = resolve_story_file(story_id, project_root)
        values["story_file"] = repo_rel(story_file, root=project_root) or ""
    else:
        values["story_file"] = cycle_config.variables.get("story_file", "")
    return values


def render_prompt(
    spec: StepSpec,
    story_id: str,
    cycle_config: StoryCycleConfig,
    *,
    project_root: Optional[Path] = None,
) -> str:
    values = prompt_values(story_id, cycle_config, project_root=project_root)
    try:
        return spec.prompt.format(**values)
    except KeyError as exc:
        missing = exc.args[0]
        raise SystemExit(
            f"step {spec.name}: prompt references undefined variable {{{missing}}}"
        ) from exc


def render_agent_prompt(
    spec: StepSpec,
    story_id: str,
    cycle_config: StoryCycleConfig,
    *,
    project_root: Optional[Path] = None,
    prompt_mode: Optional[str] = None,
) -> str:
    values = prompt_values(story_id, cycle_config, project_root=project_root)
    mode = prompt_mode or cycle_config.prompt_mode
    intent = render_prompt(spec, story_id, cycle_config, project_root=project_root)

    if mode == PROMPT_MODE_HARNESS:
        lines = [
            "headless: true",
            f"skill: {spec.name}",
            f"story_id: {story_id}",
            f"project: {cycle_config.project}",
        ]
        for key in sorted(cycle_config.variables):
            value = values.get(key)
            if value:
                lines.append(f"{key}: {value}")
        if values.get("story_file"):
            lines.append(f"story_file: {values['story_file']}")
        lines.extend([
            f"intent: {intent}",
            f"final_output: {HARNESS_VERDICT_INSTRUCTION}",
        ])
        return "\n".join(lines)

    return intent + VERDICT_INSTRUCTION


def _legacy_render_prompt(spec: StepSpec, story_id: str, cycle_config: StoryCycleConfig) -> str:
    """Backward-compatible wrapper for older imports/tests."""
    values = {
        "story_id": story_id,
        "project": cycle_config.project,
        **cycle_config.variables,
    }
    try:
        return spec.prompt.format(**values)
    except KeyError as exc:
        missing = exc.args[0]
        raise SystemExit(
            f"step {spec.name}: prompt references undefined variable {{{missing}}}"
        ) from exc


def config_snapshot(cycle_config: StoryCycleConfig) -> dict:
    return {
        "project": cycle_config.project,
        "default": cycle_config.default,
        "variables": dict(cycle_config.variables),
        "skills": dict(cycle_config.skills),
        "prompt_mode": cycle_config.prompt_mode,
        "no_events": cycle_config.no_events,
        "preflight": cycle_config.preflight,
        "pipeline": [
            {
                "name": spec.name,
                "resumable": spec.resumable,
                "optional": spec.optional,
                "permission_mode": spec.permission_mode,
                "prompt": spec.prompt,
            }
            for spec in cycle_config.pipeline
        ],
    }


def run_step(
    state: StepState,
    *,
    story_id: str,
    cycle_config: StoryCycleConfig,
    cli_overrides: dict,
    max_attempts: int,
    extra_args: list[str],
    timeout: int,
    dry_run: bool,
    quiet: bool,
    allow_dangerous: bool,
    events_dir: Optional[Path],
    project_root: Path,
) -> bool:
    spec = state.spec
    base_prompt = render_agent_prompt(
        spec,
        story_id,
        cycle_config,
        project_root=project_root,
    )

    attempt_no = 0
    apply_all_retry_used = False
    pending_note: Optional[str] = None
    while attempt_no < max_attempts:
        attempt_no += 1
        candidates = resolve_agent_candidates(
            spec.name,
            cli_overrides,
            cycle_config,
            excluded=state.agents_exhausted,
        )
        if not candidates:
            logging.error(
                "step=%s no agent candidates left (exhausted: %s)",
                spec.name,
                ", ".join(sorted(state.agents_exhausted)) or "(none)",
            )
            break

        if pending_note is not None:
            agent_name = (state.last.agent if state.last else None) or candidates[0]
            mode, resume_id, note = "fresh", None, pending_note
            retry_decision = "fresh:apply_all"
            pending_note = None
        elif attempt_no == 1:
            agent_name = candidates[0]
            mode, resume_id, note = "fresh", None, None
            retry_decision = "initial"
        else:
            last = state.last
            assert last is not None
            if is_quota_exhausted(last.verdict.message):
                agent_name = candidates[0]
                prev_agent = last.agent or "?"
                if prev_agent != agent_name:
                    logging.info(
                        "step=%s agent fallback %s->%s (quota exhausted)",
                        spec.name,
                        prev_agent,
                        agent_name,
                    )
                mode, resume_id, note = "fresh", None, None
                retry_decision = "fresh:fallback_agent"
            else:
                agent_name = last.agent or candidates[0]
                adapter_for_retry = _adapter_for_agent(agent_name, spec)
                plan = decide_retry(
                    state,
                    agent_supports_resume=adapter_for_retry.supports_resume,
                )
                mode, resume_id, note = plan.mode, plan.resume_session_id, plan.corrective_note
                if mode == "resume":
                    retry_decision = "resume"
                elif note:
                    retry_decision = "fresh:wrong_direction"
                else:
                    retry_decision = "fresh:retry"

        adapter = _adapter_for_agent(agent_name, spec)
        eff_extra = extra_args if adapter.name == "claude" else []
        prompt = base_prompt + (note or "")
        prompt_hash = prompt_sha256(prompt)
        prompt_chars = len(prompt)
        prompt_tokens_estimate = estimate_tokens(prompt)
        cmd_preview = command_preview(
            adapter.build_command(
                prompt,
                resume_session_id=resume_id if adapter.supports_resume else None,
                permission_mode=spec.permission_mode,
                allow_dangerous=allow_dangerous,
                extra_args=eff_extra,
            ),
            prompt,
            prompt_hash,
        )
        events_path = (
            events_dir / f"{adapter.name}-{spec.name}-a{attempt_no}.jsonl"
            if events_dir is not None
            else None
        )

        logging.info(
            "step=%s agent=%s attempt=%d/%d mode=%s prompt_chars=%d prompt_tokens_est=%d%s",
            spec.name,
            adapter.name,
            attempt_no,
            max_attempts,
            mode,
            prompt_chars,
            prompt_tokens_estimate,
            f" resume={resume_id}" if resume_id else "",
        )

        attempt_started = datetime.now(timezone.utc)
        started_perf = perf_counter()
        session_id, verdict, exit_code = run_agent(
            adapter,
            prompt,
            cwd=project_root,
            resume_session_id=resume_id,
            permission_mode=spec.permission_mode,
            allow_dangerous=allow_dangerous,
            extra_args=eff_extra,
            timeout=timeout,
            dry_run=dry_run,
            quiet=quiet,
            events_path=events_path,
        )
        attempt_finished = datetime.now(timezone.utc)
        duration_seconds = round(perf_counter() - started_perf, 3)

        logging.info(
            "step=%s attempt=%d session_id=%s verdict=%s%s",
            spec.name,
            attempt_no,
            session_id,
            verdict.status,
            "" if verdict.passed else f" ({verdict.reason_class}: {verdict.message})",
        )
        if verdict.has_action_items:
            if (
                spec.name == CODE_REVIEW_STEP
                and not apply_all_retry_used
                and attempt_no < max_attempts
            ):
                logging.info(
                    "step=%s attempt=%d left action items; retrying apply-all (fresh)",
                    spec.name,
                    attempt_no,
                )
                apply_all_retry_used = True
                pending_note = HEADLESS_CODE_REVIEW_APPLY_ALL_RETRY_NOTE
            else:
                logging.info(
                    "step=%s attempt=%d completed with action items; pipeline continues",
                    spec.name,
                    attempt_no,
                )

        state.attempts.append(Attempt(
            attempt_no=attempt_no,
            mode=mode,
            session_id=session_id,
            verdict=verdict,
            agent=adapter.name,
            resumed_from_session_id=resume_id,
            event_file=repo_rel(events_path),
            exit_code=exit_code,
            retry_decision=retry_decision,
            started_at=attempt_started.isoformat(),
            finished_at=attempt_finished.isoformat(),
            duration_seconds=duration_seconds,
            prompt_sha256=prompt_hash,
            prompt_chars=prompt_chars,
            prompt_tokens_estimate=prompt_tokens_estimate,
            cwd=str(project_root),
            executable=executable_path(cmd_preview[0]),
            command=cmd_preview,
        ))

        if verdict.passed:
            if pending_note is not None:
                continue
            state.agent = adapter.name
            return True

        if is_quota_exhausted(verdict.message):
            state.agents_exhausted.add(adapter.name)
            continue

    logging.error("step=%s FAILED after %d attempt(s)", spec.name, len(state.attempts))
    if state.attempts:
        state.agent = state.last.agent if state.last else None
    return False


def write_run_summary(
    summary_path: Path,
    *,
    story_id: str,
    started_at: str,
    finished_at: str,
    final_status: str,
    states: list[StepState],
    project_root: Path,
    cycle_config: StoryCycleConfig,
) -> None:
    summary = {
        "story_id": story_id,
        "project_root": str(project_root),
        "started_at": started_at,
        "finished_at": finished_at,
        "final_status": final_status,
        "config": config_snapshot(cycle_config),
        "steps": [s.to_dict() for s in states],
    }
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    logging.info("Wrote run summary -> %s", repo_rel(summary_path, root=project_root))


def run_pipeline(
    story_id: str,
    *,
    skip_optional: bool,
    start_at: Optional[str],
    stop_after: Optional[str] = None,
    max_attempts: int,
    extra_args: list[str],
    timeout: int,
    dry_run: bool,
    quiet: bool,
    cli_overrides: dict,
    cycle_config: StoryCycleConfig,
    allow_dangerous: bool,
    no_events: bool = False,
    project_root: Optional[Path] = None,
) -> int:
    project_root = (project_root or PROJECT_ROOT).resolve()
    pipeline = cycle_config.pipeline
    events_dir = None if no_events or cycle_config.no_events else (
        project_root / ".bmad" / "runs" / story_id / "events"
    )

    pipeline_names = [s.name for s in pipeline]
    for label, step_name in (("--start-at", start_at), ("--stop-after", stop_after)):
        if step_name is not None and step_name not in pipeline_names:
            raise SystemExit(
                f"{label} {step_name!r} is not in the configured pipeline: "
                f"{', '.join(pipeline_names)}"
            )
    if start_at is not None and stop_after is not None:
        if pipeline_names.index(start_at) > pipeline_names.index(stop_after):
            raise SystemExit("--start-at must not come after --stop-after")

    def _index_of(name: str) -> int:
        return next(i for i, s in enumerate(pipeline) if s.name == name)

    def will_run(spec: StepSpec) -> bool:
        idx = pipeline.index(spec)
        if start_at is not None and idx < _index_of(start_at):
            return False
        if stop_after is not None and idx > _index_of(stop_after):
            return False
        if spec.optional and skip_optional:
            return False
        return True

    if cycle_config.preflight:
        story_file = resolve_story_file(story_id, project_root)
        planned_names = [s.name for s in pipeline if will_run(s)]
        if story_file is None and any(name != "bmad-create-story" for name in planned_names):
            raise SystemExit(
                f"preflight: no story file found for {story_id} under {project_root}"
            )

    def primary_agent_for(spec: StepSpec) -> str:
        return _adapter_for_agent(
            resolve_agent(spec.name, cli_overrides, cycle_config),
            spec,
        ).name

    plan = [
        (s.name, primary_agent_for(s), s.permission_mode)
        for s in pipeline
        if will_run(s)
    ]
    default_agent = cycle_config.default
    logging.info(
        "Execution plan (story=%s, default=%s): %s",
        story_id,
        default_agent,
        ", ".join(f"{name}->{agent}[{perm}]" for name, agent, perm in plan),
    )
    writers = [name for name, _, perm in plan if perm == WRITE]
    if allow_dangerous and writers:
        logging.warning(
            "DANGEROUS BYPASS ENABLED (--allow-dangerous-bypass): write steps %s will run "
            "with each agent's full sandbox/approval bypass.",
            ", ".join(writers),
        )

    summary_path = project_root / ".bmad" / "runs" / story_id / "summary.json"
    started_at = datetime.now(timezone.utc).isoformat()
    states: list[StepState] = []

    def persist(final_status: str) -> None:
        if dry_run:
            return
        write_run_summary(
            summary_path,
            story_id=story_id,
            started_at=started_at,
            finished_at=datetime.now(timezone.utc).isoformat(),
            final_status=final_status,
            states=states,
            project_root=project_root,
            cycle_config=cycle_config,
        )

    started = start_at is None
    for spec in pipeline:
        if not started:
            if spec.name == start_at:
                started = True
            else:
                logging.info("step=%s SKIPPED (before --start-at)", spec.name)
                continue
        if spec.optional and skip_optional:
            logging.info("step=%s SKIPPED (optional, --skip-optional)", spec.name)
            continue

        state = StepState(
            spec=spec,
            agent=primary_agent_for(spec),
        )
        states.append(state)
        ok = run_step(
            state,
            story_id=story_id,
            cycle_config=cycle_config,
            cli_overrides=cli_overrides,
            max_attempts=max_attempts,
            extra_args=extra_args,
            timeout=timeout,
            dry_run=dry_run,
            quiet=quiet,
            allow_dangerous=allow_dangerous,
            events_dir=events_dir,
            project_root=project_root,
        )
        if not ok:
            logging.error("Pipeline halted at step=%s for story=%s", spec.name, story_id)
            persist("failed")
            return 1

        if stop_after is not None and spec.name == stop_after:
            logging.info("step=%s reached --stop-after; stopping cleanly.", spec.name)
            persist("stopped")
            return 0

    logging.info("Pipeline complete for story=%s", story_id)
    persist("completed")
    return 0
