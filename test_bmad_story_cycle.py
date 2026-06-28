#!/usr/bin/env python3
"""
Unit checks for bmad_story_cycle.py — focused on the invariant that every command
the orchestrator builds runs FULLY NON-INTERACTIVELY (no human trust/approval/confirm
prompt can block a headless run), plus the resume wiring and the prompt detector.

Run standalone (no pytest needed):   python3 bmad-orchestrator/test_bmad_story_cycle.py
Or under pytest:                     pytest bmad-orchestrator/test_bmad_story_cycle.py
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bmad_story_cycle as bsc  # noqa: E402
from bmad_story_cycle import (  # noqa: E402
    ADAPTERS,
    DEFAULT_PIPELINE,
    INCOMPLETE,
    PIPELINE,
    READONLY,
    WRITE,
    WRONG_DIRECTION,
    StoryCycleConfig,
    Attempt,
    ClaudeAdapter,
    CodexAdapter,
    CursorAdapter,
    StepSpec,
    StepState,
    Verdict,
    failed_step_from_summary,
    decide_retry,
    interactive_prompt_reason,
    load_story_cycle_config,
    run_agent,
    run_doctor,
    parse_verdict,
    render_agent_prompt,
    render_prompt,
    resolve_agent_candidates,
    run_pipeline,
    run_step,
    story_id_from_summary,
)
from bmad_story_cycle.constants import is_quota_exhausted  # noqa: E402

RESUMABLE_SPEC = next(s for s in PIPELINE if s.resumable)
NONRESUMABLE_SPEC = next(s for s in PIPELINE if not s.resumable)

# Flags that would make any CLI wait on a human. None of our commands may contain these.
INTERACTIVE_FLAG_DENYLIST = {"-i", "--interactive", "--no-trust", "--ask"}


def _build(adapter, permission_mode, *, allow_dangerous=False, resume_session_id=None):
    return adapter.build_command(
        "do the thing",
        resume_session_id=resume_session_id,
        permission_mode=permission_mode,
        allow_dangerous=allow_dangerous,
        extra_args=[],
    )


def _all_command_variants():
    """Every (adapter, command) the orchestrator can actually emit."""
    for adapter in ADAPTERS.values():
        yield adapter, _build(adapter, READONLY)
        yield adapter, _build(adapter, WRITE)
        yield adapter, _build(adapter, WRITE, allow_dangerous=True)


def _assert_system_exit_contains(fn, text: str):
    try:
        fn()
    except SystemExit as exc:
        assert text in str(exc), str(exc)
    else:
        raise AssertionError("expected SystemExit")


def _write_fake_exe(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env python3\n" + textwrap.dedent(body).lstrip())
    path.chmod(0o755)


class _TempPath:
    def __init__(self, path: Path):
        self.path = path
        self.old_path = os.environ.get("PATH", "")

    def __enter__(self):
        os.environ["PATH"] = str(self.path) + os.pathsep + self.old_path

    def __exit__(self, exc_type, exc, tb):
        os.environ["PATH"] = self.old_path


# --------------------------------------------------------------------------- #
# Non-interactivity invariants
# --------------------------------------------------------------------------- #

def test_no_interactive_flag_in_any_command():
    for adapter, cmd in _all_command_variants():
        bad = INTERACTIVE_FLAG_DENYLIST.intersection(cmd)
        assert not bad, f"{adapter.name} command carries interactive flag(s) {bad}: {cmd}"


def test_all_adapters_close_stdin():
    # stdin=DEVNULL is what turns an unexpected prompt into a fast EOF-exit instead
    # of an indefinite hang; every adapter must opt in.
    for adapter in ADAPTERS.values():
        assert adapter.close_stdin is True, f"{adapter.name} does not close stdin"


def test_cursor_always_trusts_and_approves_mcps():
    a = CursorAdapter()
    for mode_kwargs in ({}, {"allow_dangerous": True}):
        cmd = _build(a, WRITE, **mode_kwargs)
        assert "--trust" in cmd and "--approve-mcps" in cmd, cmd
    # The read-only path is the one that actually regressed before — assert it too.
    ro = _build(a, READONLY)
    assert "--trust" in ro and "--approve-mcps" in ro and "--mode" in ro and "ask" in ro, ro


def test_codex_pins_approval_policy_on_nonbypass_modes():
    a = CodexAdapter()
    ro = _build(a, READONLY)
    assert "-s" in ro and "read-only" in ro
    assert 'approval_policy="never"' in ro, ro
    wr = _build(a, WRITE)
    assert "workspace-write" in wr and 'approval_policy="never"' in wr, wr
    # Dangerous bypass skips approvals+sandbox itself; override is redundant there.
    dang = _build(a, WRITE, allow_dangerous=True)
    assert "--dangerously-bypass-approvals-and-sandbox" in dang, dang


def test_claude_permission_modes_are_noninteractive():
    a = ClaudeAdapter()
    assert "--permission-mode" in _build(a, READONLY) and "plan" in _build(a, READONLY)
    assert "acceptEdits" in _build(a, WRITE)
    assert "--dangerously-skip-permissions" in _build(a, WRITE, allow_dangerous=True)
    # claude -p skips the workspace-trust dialog by design, so no trust flag is needed,
    # but it must be in print/headless mode.
    assert "-p" in _build(a, WRITE)


# --------------------------------------------------------------------------- #
# Subprocess integration with fake CLIs
# --------------------------------------------------------------------------- #

def test_run_agent_streams_fake_claude_cli_and_writes_events():
    tmp = Path(tempfile.mkdtemp())
    bindir = tmp / "bin"
    bindir.mkdir()
    _write_fake_exe(bindir / "claude", """
        import json
        import sys

        if "--version" in sys.argv:
            print("claude fake 1.0")
            raise SystemExit(0)

        print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-int"}), flush=True)
        print(json.dumps({
            "type": "result",
            "session_id": "sess-int",
            "result": "BMAD_VERDICT={\\"status\\":\\"pass\\"}",
            "is_error": False,
        }), flush=True)
    """)
    events_path = tmp / "events.jsonl"
    try:
        with _TempPath(bindir):
            session_id, verdict, exit_code = run_agent(
                ClaudeAdapter(),
                "prompt",
                cwd=tmp,
                resume_session_id=None,
                permission_mode=WRITE,
                allow_dangerous=False,
                extra_args=[],
                timeout=5,
                dry_run=False,
                quiet=True,
                events_path=events_path,
            )
        assert session_id == "sess-int"
        assert verdict.passed
        assert exit_code == 0
        assert "sess-int" in events_path.read_text()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_run_agent_detects_fake_interactive_prompt():
    tmp = Path(tempfile.mkdtemp())
    bindir = tmp / "bin"
    bindir.mkdir()
    _write_fake_exe(bindir / "claude", """
        print("Proceed? (y/n)", flush=True)
    """)
    try:
        with _TempPath(bindir):
            _, verdict, exit_code = run_agent(
                ClaudeAdapter(),
                "prompt",
                cwd=tmp,
                resume_session_id=None,
                permission_mode=WRITE,
                allow_dangerous=False,
                extra_args=[],
                timeout=5,
                dry_run=False,
                quiet=True,
                events_path=None,
            )
        assert not verdict.passed
        assert "interactive approval" in verdict.message
        assert exit_code == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_doctor_passes_with_configured_fake_cli():
    tmp = Path(tempfile.mkdtemp())
    bindir = tmp / "bin"
    bindir.mkdir()
    _write_fake_exe(bindir / "claude", """
        import sys
        if "--version" in sys.argv:
            print("claude fake 1.0")
    """)
    cfg = StoryCycleConfig(
        default="claude",
        skills={"bmad-dev-story": "claude"},
        pipeline=[
            StepSpec(
                name="bmad-dev-story",
                resumable=False,
                optional=False,
                permission_mode=WRITE,
                prompt="Run story {story_id}.",
            )
        ],
    )
    try:
        with _TempPath(bindir):
            assert run_doctor(cycle_config=cfg, cli_overrides={}, project_root=tmp) == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Resume wiring (only where supports_resume is verified)
# --------------------------------------------------------------------------- #

def test_resume_emitted_only_when_supported_and_supplied():
    sid = "sess-123"
    for adapter in ADAPTERS.values():
        with_id = _build(adapter, WRITE, resume_session_id=sid)
        without_id = _build(adapter, WRITE, resume_session_id=None)
        assert "--resume" not in without_id, adapter.name
        if adapter.supports_resume:
            assert "--resume" in with_id and sid in with_id, f"{adapter.name} dropped resume"
        else:
            # codex build_command must not silently emit --resume for an unverified path.
            assert "--resume" not in with_id, f"{adapter.name} emitted unverified resume"


# --------------------------------------------------------------------------- #
# Interactive-prompt detector (fail-fast signal)
# --------------------------------------------------------------------------- #

def test_detector_flags_real_cursor_trust_banner():
    banner = (
        "\n⚠ Workspace Trust Required\n\n"
        "  Cursor Agent can execute code and access files in this directory.\n"
        "  Do you trust the contents of this directory?\n"
    )
    assert interactive_prompt_reason(banner) is not None


def test_detector_flags_yes_no_prompt():
    assert interactive_prompt_reason("Proceed? (y/n)") == "(y/n)"


def test_detector_ignores_clean_output():
    assert interactive_prompt_reason("Wrote 3 files. BMAD_VERDICT={\"status\":\"pass\"}") is None
    assert interactive_prompt_reason("") is None


# --------------------------------------------------------------------------- #
# Verdict parsing
# --------------------------------------------------------------------------- #

def test_verdict_pass():
    v = parse_verdict('did the work\nBMAD_VERDICT={"status":"pass"}')
    assert v.passed and v.status == "pass" and not v.has_action_items


def test_verdict_pass_with_actions():
    v = parse_verdict('BMAD_VERDICT={"status":"pass_with_actions"}')
    assert v.passed and v.status == "pass_with_actions" and v.has_action_items


def test_verdict_accepts_colon_separator():
    v = parse_verdict('BMAD_VERDICT: {"status":"pass"}')
    assert v.passed and v.status == "pass"


def test_verdict_fail_incomplete_with_message():
    v = parse_verdict('BMAD_VERDICT={"status":"fail","reason_class":"incomplete","message":"ran out"}')
    assert not v.passed and v.reason_class == INCOMPLETE and v.message == "ran out"


def test_verdict_fail_wrong_direction():
    v = parse_verdict('BMAD_VERDICT={"status":"fail","reason_class":"wrong_direction","message":"bad approach"}')
    assert v.reason_class == WRONG_DIRECTION


def test_verdict_missing_line_defaults_to_fail_incomplete():
    v = parse_verdict("the agent rambled but never emitted a verdict line")
    assert not v.passed and v.reason_class == INCOMPLETE


def test_verdict_unparseable_json_defaults_to_fail_incomplete():
    v = parse_verdict('BMAD_VERDICT={status: not json}')
    assert not v.passed and v.reason_class == INCOMPLETE


def test_verdict_last_line_wins():
    v = parse_verdict(
        'BMAD_VERDICT={"status":"fail","reason_class":"incomplete"}\n'
        'BMAD_VERDICT={"status":"pass"}'
    )
    assert v.passed


def test_verdict_unknown_reason_class_coerced_to_incomplete():
    v = parse_verdict('BMAD_VERDICT={"status":"fail","reason_class":"banana"}')
    assert v.reason_class == INCOMPLETE


# --------------------------------------------------------------------------- #
# Retry decision
# --------------------------------------------------------------------------- #

def _state(spec, *attempts):
    """StepState whose attempts are (mode, session_id, verdict) tuples."""
    s = StepState(spec=spec)
    s.attempts = [
        Attempt(attempt_no=i + 1, mode=m, session_id=sid, verdict=v)
        for i, (m, sid, v) in enumerate(attempts)
    ]
    return s


def test_retry_resumable_incomplete_resumes():
    s = _state(RESUMABLE_SPEC, ("fresh", "sess-1", Verdict("fail", INCOMPLETE)))
    plan = decide_retry(s, agent_supports_resume=True)
    assert plan.mode == "resume" and plan.resume_session_id == "sess-1"


def test_retry_resumable_wrong_direction_goes_fresh_with_note():
    s = _state(RESUMABLE_SPEC, ("fresh", "sess-1", Verdict("fail", WRONG_DIRECTION, "bad")))
    plan = decide_retry(s, agent_supports_resume=True)
    assert plan.mode == "fresh" and plan.corrective_note and "bad" in plan.corrective_note


def test_retry_nonresumable_goes_fresh():
    s = _state(NONRESUMABLE_SPEC, ("fresh", "sess-1", Verdict("fail", INCOMPLETE)))
    assert decide_retry(s, agent_supports_resume=True).mode == "fresh"


def test_retry_agent_without_resume_goes_fresh():
    s = _state(RESUMABLE_SPEC, ("fresh", "sess-1", Verdict("fail", INCOMPLETE)))
    assert decide_retry(s, agent_supports_resume=False).mode == "fresh"


def test_retry_resume_capped_at_one():
    s = _state(
        RESUMABLE_SPEC,
        ("fresh", "sess-1", Verdict("fail", INCOMPLETE)),
        ("resume", "sess-1", Verdict("fail", INCOMPLETE)),
    )
    assert decide_retry(s, agent_supports_resume=True).mode == "fresh"


def test_retry_incomplete_without_session_id_goes_fresh():
    s = _state(RESUMABLE_SPEC, ("fresh", None, Verdict("fail", INCOMPLETE)))
    assert decide_retry(s, agent_supports_resume=True).mode == "fresh"


CODE_REVIEW_SPEC = StepSpec(
    name="bmad-code-review",
    resumable=True,
    optional=False,
    permission_mode=WRITE,
    prompt="Run bmad-code-review for story {story_id}.",
)


def test_retry_code_review_readonly_injects_headless_note():
    s = _state(
        CODE_REVIEW_SPEC,
        (
            "fresh",
            "sess-1",
            Verdict(
                "fail",
                INCOMPLETE,
                "Review found patch findings, but read-only sandbox prevented story updates.",
            ),
        ),
    )
    plan = decide_retry(s, agent_supports_resume=True)
    assert plan.mode == "fresh"
    assert plan.corrective_note and "final BMAD_VERDICT only" in plan.corrective_note


# --------------------------------------------------------------------------- #
# Quota exhaustion and agent fallback
# --------------------------------------------------------------------------- #

def test_is_quota_exhausted_detects_common_markers():
    assert is_quota_exhausted("You've hit your usage limit")
    assert is_quota_exhausted("HTTP 429 too many requests")
    assert is_quota_exhausted("rate limit exceeded")
    assert not is_quota_exhausted("network timeout")


def test_resolve_agent_candidates_primary_then_default():
    cfg = StoryCycleConfig(
        default="cursor",
        skills={"bmad-code-review": "codex"},
        pipeline=[CODE_REVIEW_SPEC],
    )
    assert resolve_agent_candidates("bmad-code-review", {}, cfg) == ["codex", "cursor"]


def test_resolve_agent_candidates_skips_duplicate_when_primary_is_default():
    cfg = StoryCycleConfig(
        default="cursor",
        skills={"bmad-dev-story": "cursor"},
        pipeline=[],
    )
    assert resolve_agent_candidates("bmad-dev-story", {}, cfg) == ["cursor"]


def test_resolve_agent_candidates_respects_excluded():
    cfg = StoryCycleConfig(
        default="cursor",
        skills={"bmad-code-review": "codex"},
        pipeline=[CODE_REVIEW_SPEC],
    )
    assert resolve_agent_candidates("bmad-code-review", {}, cfg, excluded={"codex"}) == ["cursor"]


def _run_step_with_stub(stub, *, skills, default="cursor", max_attempts=3):
    cfg = StoryCycleConfig(
        default=default,
        skills=skills,
        pipeline=[CODE_REVIEW_SPEC],
    )
    state = StepState(spec=CODE_REVIEW_SPEC)
    ok = run_step(
        state,
        story_id="3-8",
        cycle_config=cfg,
        cli_overrides={},
        max_attempts=max_attempts,
        extra_args=[],
        timeout=5,
        dry_run=False,
        quiet=True,
        allow_dangerous=False,
        events_dir=None,
        project_root=Path.cwd(),
    )
    return ok, state


def test_run_step_falls_back_codex_to_default_on_quota():
    agents_used: list[str] = []

    def stub(adapter, prompt, **kwargs):
        agents_used.append(adapter.name)
        if adapter.name == "codex":
            return (
                "s1",
                Verdict("fail", INCOMPLETE, "codex failed: You've hit your usage limit"),
                1,
            )
        return ("s2", Verdict("pass"), 0)

    saved = bsc.orchestrator.run_agent
    bsc.orchestrator.run_agent = stub
    try:
        ok, state = _run_step_with_stub(
            stub, skills={"bmad-code-review": "codex"}, max_attempts=3
        )
        assert ok
        assert agents_used == ["codex", "cursor"]
        assert state.agent == "cursor"
        assert state.attempts[1].retry_decision == "fresh:fallback_agent"
    finally:
        bsc.orchestrator.run_agent = saved


def test_run_step_falls_back_claude_to_default_on_quota():
    agents_used: list[str] = []

    def stub(adapter, prompt, **kwargs):
        agents_used.append(adapter.name)
        if adapter.name == "claude":
            return ("s1", Verdict("fail", INCOMPLETE, "rate limit exceeded"), 1)
        return ("s2", Verdict("pass"), 0)

    saved = bsc.orchestrator.run_agent
    bsc.orchestrator.run_agent = stub
    try:
        ok, state = _run_step_with_stub(
            stub, skills={"bmad-code-review": "claude"}, default="cursor", max_attempts=3
        )
        assert ok
        assert agents_used == ["claude", "cursor"]
        assert state.agent == "cursor"
    finally:
        bsc.orchestrator.run_agent = saved


def test_run_step_no_duplicate_attempts_on_quota():
    agents_used: list[str] = []

    def stub(adapter, prompt, **kwargs):
        agents_used.append(adapter.name)
        return ("s1", Verdict("fail", INCOMPLETE, "You've hit your usage limit"), 1)

    saved = bsc.orchestrator.run_agent
    bsc.orchestrator.run_agent = stub
    try:
        ok, state = _run_step_with_stub(
            stub, skills={"bmad-code-review": "codex"}, default="cursor", max_attempts=3
        )
        assert not ok
        assert agents_used == ["codex", "cursor"]
        assert len(state.attempts) == 2
    finally:
        bsc.orchestrator.run_agent = saved


def test_default_code_review_prompt_applies_patches():
    review = next(s for s in DEFAULT_PIPELINE if s.name == "bmad-code-review")
    assert "Target code paths" in review.prompt
    assert "Apply every patch" not in review.prompt
    assert "HEADLESS ORCHESTRATOR MODE" not in review.prompt


def test_harness_prompt_is_structured_and_compact():
    spec = StepSpec(
        name="bmad-dev-story",
        resumable=True,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-dev-story for story {story_id}.",
    )
    cfg = StoryCycleConfig(project="Acme", prompt_mode="harness", pipeline=[spec])
    prompt = render_agent_prompt(spec, "3-8", cfg, project_root=Path.cwd())
    assert "headless: true" in prompt
    assert "skill: bmad-dev-story" in prompt
    assert "Final line exactly: BMAD_VERDICT=" in prompt
    assert len(prompt) < 300


def test_run_step_code_review_retries_apply_all_on_pass_with_actions():
    prompts: list[str] = []

    def stub(adapter, prompt, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            return ("s1", Verdict("pass_with_actions"), 0)
        return ("s2", Verdict("pass"), 0)

    saved = bsc.orchestrator.run_agent
    bsc.orchestrator.run_agent = stub
    try:
        ok, state = _run_step_with_stub(
            stub, skills={"bmad-code-review": "claude"}, max_attempts=3
        )
        assert ok
        assert len(prompts) == 2
        assert state.attempts[0].verdict.status == "pass_with_actions"
        assert state.attempts[1].verdict.status == "pass"
        assert state.attempts[1].retry_decision == "fresh:apply_all"
        assert "Apply remaining patches" in prompts[1]
        assert "HEADLESS ORCHESTRATOR MODE" not in prompts[1]
    finally:
        bsc.orchestrator.run_agent = saved


def test_pipeline_pass_with_actions_continues():
    custom = [
        StepSpec(
            name="bmad-code-review",
            resumable=True,
            optional=False,
            permission_mode=WRITE,
            prompt="Run bmad-code-review for story {story_id}.",
        ),
        StepSpec(
            name="bmad-testarch-automate",
            resumable=False,
            optional=False,
            permission_mode=WRITE,
            prompt="Run bmad-testarch-automate for story {story_id}.",
        ),
    ]
    calls = {"n": 0}

    def _stub(adapter, prompt, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return ("sess-1", Verdict("pass_with_actions"), 0)
        if calls["n"] == 2:
            return ("sess-1b", Verdict("pass"), 0)
        return ("sess-2", Verdict("pass"), 0)

    saved_agent = bsc.orchestrator.run_agent
    saved_root = bsc.constants.PROJECT_ROOT
    tmp = Path(tempfile.mkdtemp())
    bsc.orchestrator.run_agent = _stub
    bsc.constants.PROJECT_ROOT = tmp
    bsc.orchestrator.PROJECT_ROOT = tmp
    try:
        rc = run_pipeline(
            "3-8",
            skip_optional=False,
            start_at="bmad-code-review",
            stop_after=None,
            max_attempts=2,
            extra_args=[],
            timeout=5,
            dry_run=False,
            quiet=True,
            cli_overrides={},
            cycle_config=StoryCycleConfig(pipeline=custom),
            allow_dangerous=False,
        )
        summary = json.loads(
            (tmp / ".bmad" / "runs" / "3-8" / "summary.json").read_text()
        )
        assert rc == 0
        assert summary["final_status"] == "completed"
        assert summary["steps"][0]["attempts"][0]["verdict"] == "pass_with_actions"
        assert summary["steps"][0]["attempts"][1]["verdict"] == "pass"
        assert calls["n"] == 3
    finally:
        bsc.orchestrator.run_agent = saved_agent
        bsc.constants.PROJECT_ROOT = saved_root
        bsc.orchestrator.PROJECT_ROOT = saved_root
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Pipeline integration (stubbed agent — no live CLI, no .bmad writes)
# --------------------------------------------------------------------------- #

class _StubAgent:
    """Replaces module-level run_agent so run_pipeline drives no real CLI."""

    def __init__(self, verdict: Verdict, pipeline=None):
        self.verdict = verdict
        self.skills_run: list[str] = []
        self.pipeline = pipeline or PIPELINE

    def __call__(self, adapter, prompt, **kwargs):
        # The skill name is embedded in the step prompt ("Run <skill> ...").
        for spec in self.pipeline:
            if spec.name in prompt:
                self.skills_run.append(spec.name)
                break
        return ("stub-session", self.verdict, 0)  # (session_id, verdict, exit_code)


def _run_pipeline_with_stub(stub, story_id="TEST-NOOP", *, pipeline=None, **kwargs):
    """Run run_pipeline with run_agent stubbed and PROJECT_ROOT redirected to a temp
    dir (so summary.json / .bmad writes never touch the repo). Returns (rc, summary)."""
    saved_agent = bsc.orchestrator.run_agent
    saved_root = bsc.constants.PROJECT_ROOT
    tmp = Path(tempfile.mkdtemp())
    bsc.orchestrator.run_agent = stub
    bsc.constants.PROJECT_ROOT = tmp
    bsc.orchestrator.PROJECT_ROOT = tmp
    steps = pipeline or DEFAULT_PIPELINE
    try:
        defaults = dict(
            skip_optional=False, start_at=None, stop_after=None, max_attempts=1,
            extra_args=[], timeout=5, dry_run=False, quiet=True, cli_overrides={},
            cycle_config=StoryCycleConfig(pipeline=list(steps)), allow_dangerous=False,
        )
        defaults.update(kwargs)
        rc = run_pipeline(story_id, **defaults)
        summary_file = tmp / ".bmad" / "runs" / story_id / "summary.json"
        summary = json.loads(summary_file.read_text()) if summary_file.exists() else None
        return rc, summary
    finally:
        bsc.orchestrator.run_agent = saved_agent
        bsc.constants.PROJECT_ROOT = saved_root
        bsc.orchestrator.PROJECT_ROOT = saved_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_pipeline_halts_on_missing_verdict():
    # A missing BMAD_VERDICT parses to fail/incomplete; the pipeline must halt at the
    # first step and never advance to later (writing) steps.
    stub = _StubAgent(parse_verdict("agent produced output but no verdict line"))
    rc, summary = _run_pipeline_with_stub(stub, stop_after="bmad-create-story")
    assert rc == 1, "pipeline should signal failure when the verdict is missing"
    assert stub.skills_run == ["bmad-create-story"], stub.skills_run
    assert summary["final_status"] == "failed"
    assert summary["steps"][0]["final_status"] == "failed"


def test_pipeline_stop_after_runs_single_step():
    stub = _StubAgent(Verdict("pass"))
    rc, summary = _run_pipeline_with_stub(
        stub, start_at="bmad-create-story", stop_after="bmad-create-story"
    )
    assert rc == 0
    assert stub.skills_run == ["bmad-create-story"], stub.skills_run
    assert summary["final_status"] == "stopped"


def test_pipeline_pass_runs_all_steps_in_order():
    stub = _StubAgent(Verdict("pass"))
    rc, summary = _run_pipeline_with_stub(stub)
    assert rc == 0
    assert stub.skills_run == [s.name for s in PIPELINE], stub.skills_run
    assert summary["final_status"] == "completed"


def test_summary_json_shape_and_fields():
    stub = _StubAgent(Verdict("pass"))
    _, summary = _run_pipeline_with_stub(
        stub, start_at="bmad-create-story", stop_after="bmad-create-story"
    )
    assert set(summary) >= {
        "story_id", "project_root", "started_at", "finished_at", "final_status",
        "config", "steps",
    }
    assert summary["config"]["pipeline"][0]["name"] == "bmad-create-story"
    step = summary["steps"][0]
    assert step["skill"] == "bmad-create-story"
    assert step["agent"]  # an agent name was recorded
    att = step["attempts"][0]
    # every documented per-attempt field must be present
    for key in (
        "attempt", "mode", "agent", "session_id", "resumed_from_session_id", "event_file",
        "verdict", "reason_class", "message", "exit_code", "retry_decision",
        "started_at", "finished_at", "duration_seconds", "prompt_sha256", "cwd",
        "prompt_chars", "prompt_tokens_estimate", "executable", "command",
    ):
        assert key in att, f"summary attempt missing '{key}'"
    assert att["attempt"] == 1 and att["mode"] == "fresh"
    assert att["verdict"] == "pass" and att["retry_decision"] == "initial"
    assert att["exit_code"] == 0
    assert len(att["prompt_sha256"]) == 64
    assert att["prompt_chars"] > 0
    assert att["prompt_tokens_estimate"] > 0
    assert any(str(part).startswith("<prompt sha256=") for part in att["command"])


def test_no_events_skips_jsonl_but_writes_summary():
    stub = _StubAgent(Verdict("pass"))
    rc, summary = _run_pipeline_with_stub(
        stub,
        start_at="bmad-create-story",
        stop_after="bmad-create-story",
        no_events=True,
    )
    assert rc == 0
    assert summary["steps"][0]["attempts"][0]["event_file"] is None


def test_preflight_requires_story_file_for_non_create_steps():
    spec = StepSpec(
        name="bmad-dev-story",
        resumable=False,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-dev-story for story {story_id}.",
    )
    stub = _StubAgent(Verdict("pass"), pipeline=[spec])
    _assert_system_exit_contains(
        lambda: _run_pipeline_with_stub(
            stub,
            story_id="9-9",
            pipeline=[spec],
            cycle_config=StoryCycleConfig(pipeline=[spec], preflight=True),
        ),
        "preflight: no story file found",
    )


def test_project_root_controls_agent_cwd_and_summary_location():
    tmp = Path(tempfile.mkdtemp())
    seen_cwds: list[Path] = []
    custom = [
        StepSpec(
            name="bmad-dev-story",
            resumable=False,
            optional=False,
            permission_mode=WRITE,
            prompt="Run bmad-dev-story for story {story_id}.",
        )
    ]

    def stub(adapter, prompt, **kwargs):
        seen_cwds.append(kwargs["cwd"])
        return ("stub-session", Verdict("pass"), 0)

    saved_agent = bsc.orchestrator.run_agent
    bsc.orchestrator.run_agent = stub
    try:
        rc = run_pipeline(
            "3-8",
            skip_optional=False,
            start_at=None,
            stop_after=None,
            max_attempts=1,
            extra_args=[],
            timeout=5,
            dry_run=False,
            quiet=True,
            cli_overrides={},
            cycle_config=StoryCycleConfig(pipeline=custom),
            allow_dangerous=False,
            project_root=tmp,
        )
        assert rc == 0
        assert seen_cwds == [tmp.resolve()]
        assert (tmp / ".bmad" / "runs" / "3-8" / "summary.json").exists()
    finally:
        bsc.orchestrator.run_agent = saved_agent
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Story cycle config (bmad-orchestrator/bmad_agents.json)
# --------------------------------------------------------------------------- #

def test_load_config_reads_project_and_pipeline():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "project": "Acme",
            "default": "claude",
            "pipeline": [
                {
                    "name": "bmad-dev-story",
                    "resumable": True,
                    "optional": False,
                    "permission_mode": "write",
                    "prompt": "Implement story {story_id}.",
                }
            ],
        }))
        cfg = load_story_cycle_config(cfg_path)
        assert cfg.project == "Acme"
        assert len(cfg.pipeline) == 1
        assert cfg.pipeline[0].name == "bmad-dev-story"
        assert cfg.pipeline[0].resumable is True


def test_config_variables_render_into_prompts():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "project": "Acme",
            "variables": {
                "code_paths": ["apps/api", "apps/web"],
            },
            "pipeline": [
                {
                    "name": "bmad-code-review",
                    "resumable": True,
                    "optional": False,
                    "permission_mode": "write",
                    "prompt": "Review story {story_id} in {project}: {code_paths}.",
                }
            ],
        }))
        cfg = load_story_cycle_config(cfg_path)
        prompt = render_prompt(cfg.pipeline[0], "3-8", cfg)
        assert prompt == "Review story 3-8 in Acme: apps/api, apps/web."


def test_config_reads_harness_controls():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "prompt_mode": "harness",
            "no_events": True,
            "preflight": True,
            "pipeline": [
                {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
            ],
        }))
        cfg = load_story_cycle_config(cfg_path)
        assert cfg.prompt_mode == "harness"
        assert cfg.no_events is True
        assert cfg.preflight is True


def test_config_rejects_duplicate_pipeline_steps():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "pipeline": [
                {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
                {"name": "bmad-dev-story", "prompt": "Run story {story_id} again."},
            ],
        }))
        _assert_system_exit_contains(
            lambda: load_story_cycle_config(cfg_path),
            "duplicate pipeline step",
        )


def test_config_rejects_unknown_top_level_key():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({"banana": True}))
        _assert_system_exit_contains(
            lambda: load_story_cycle_config(cfg_path),
            "unknown top-level key",
        )


def test_config_rejects_non_boolean_step_flags():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "pipeline": [
                {
                    "name": "bmad-dev-story",
                    "resumable": "yes",
                    "prompt": "Run story {story_id}.",
                },
            ],
        }))
        _assert_system_exit_contains(
            lambda: load_story_cycle_config(cfg_path),
            "'resumable' must be true or false",
        )


def test_config_rejects_skill_not_in_pipeline():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "bmad_agents.json"
        cfg_path.write_text(json.dumps({
            "skills": {"not-a-step": "claude"},
            "pipeline": [
                {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
            ],
        }))
        _assert_system_exit_contains(
            lambda: load_story_cycle_config(cfg_path),
            "skills references step",
        )


def test_pipeline_runs_custom_config_steps():
    custom = [
        bsc.StepSpec(
            name="bmad-create-story",
            resumable=False,
            optional=False,
            permission_mode=WRITE,
            prompt="Run bmad-create-story for story {story_id}.",
        ),
        bsc.StepSpec(
            name="bmad-dev-story",
            resumable=False,
            optional=False,
            permission_mode=WRITE,
            prompt="Run bmad-dev-story for story {story_id}.",
        ),
    ]
    stub = _StubAgent(Verdict("pass"), pipeline=custom)
    rc, summary = _run_pipeline_with_stub(stub, pipeline=custom)
    assert rc == 0
    assert stub.skills_run == ["bmad-create-story", "bmad-dev-story"]
    assert summary["final_status"] == "completed"


def test_recovery_extracts_failed_step_and_story_id():
    summary = {
        "story_id": "3-8",
        "steps": [
            {"skill": "bmad-create-story", "final_status": "passed"},
            {"skill": "bmad-dev-story", "final_status": "failed"},
        ],
    }
    path = Path("summary.json")
    assert story_id_from_summary(summary, path) == "3-8"
    assert failed_step_from_summary(summary, path) == "bmad-dev-story"


def test_cli_rerun_step_maps_to_start_and_stop():
    import bmad_story_cycle.cli as cli_module

    tmp = Path(tempfile.mkdtemp())
    cfg_path = tmp / "bmad_agents.json"
    cfg_path.write_text(json.dumps({
        "default": "claude",
        "pipeline": [
            {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
        ],
    }))
    captured = {}

    def fake_run_pipeline(story_id, **kwargs):
        captured["story_id"] = story_id
        captured.update(kwargs)
        return 0

    saved = cli_module.run_pipeline
    cli_module.run_pipeline = fake_run_pipeline
    try:
        rc = cli_module.main([
            "3-8",
            "--agent-config", str(cfg_path),
            "--rerun-step", "bmad-dev-story",
        ])
        assert rc == 0
        assert captured["story_id"] == "3-8"
        assert captured["start_at"] == "bmad-dev-story"
        assert captured["stop_after"] == "bmad-dev-story"
    finally:
        cli_module.run_pipeline = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_cli_retry_failed_from_summary_starts_at_failed_step():
    import bmad_story_cycle.cli as cli_module

    tmp = Path(tempfile.mkdtemp())
    project_root = tmp / "project"
    project_root.mkdir()
    cfg_path = tmp / "bmad_agents.json"
    cfg_path.write_text(json.dumps({
        "default": "claude",
        "pipeline": [
            {"name": "bmad-create-story", "prompt": "Create story {story_id}."},
            {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
        ],
    }))
    summary_path = tmp / "summary.json"
    summary_path.write_text(json.dumps({
        "story_id": "3-8",
        "project_root": str(project_root),
        "steps": [
            {"skill": "bmad-create-story", "final_status": "passed"},
            {"skill": "bmad-dev-story", "final_status": "failed"},
        ],
    }))
    captured = {}

    def fake_run_pipeline(story_id, **kwargs):
        captured["story_id"] = story_id
        captured.update(kwargs)
        return 0

    saved = cli_module.run_pipeline
    cli_module.run_pipeline = fake_run_pipeline
    try:
        rc = cli_module.main([
            "--agent-config", str(cfg_path),
            "--retry-failed-from-summary", str(summary_path),
        ])
        assert rc == 0
        assert captured["story_id"] == "3-8"
        assert captured["start_at"] == "bmad-dev-story"
        assert captured["stop_after"] is None
        assert captured["project_root"] == project_root
    finally:
        cli_module.run_pipeline = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_cli_harness_sets_prompt_mode_quiet_and_no_events():
    import bmad_story_cycle.cli as cli_module

    tmp = Path(tempfile.mkdtemp())
    cfg_path = tmp / "bmad_agents.json"
    cfg_path.write_text(json.dumps({
        "default": "claude",
        "pipeline": [
            {"name": "bmad-dev-story", "prompt": "Run story {story_id}."},
        ],
    }))
    captured = {}

    def fake_run_pipeline(story_id, **kwargs):
        captured["story_id"] = story_id
        captured.update(kwargs)
        return 0

    saved = cli_module.run_pipeline
    cli_module.run_pipeline = fake_run_pipeline
    try:
        rc = cli_module.main([
            "3-8",
            "--agent-config", str(cfg_path),
            "--harness",
            "--no-events",
            "--preflight",
        ])
        assert rc == 0
        assert captured["quiet"] is True
        assert captured["no_events"] is True
        assert captured["cycle_config"].prompt_mode == "harness"
        assert captured["cycle_config"].preflight is True
    finally:
        cli_module.run_pipeline = saved
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Standalone runner (so this works without pytest installed)
# --------------------------------------------------------------------------- #

def _main() -> int:
    logging.disable(logging.CRITICAL)
    tests = sorted(
        (name, obj)
        for name, obj in globals().items()
        if name.startswith("test_") and callable(obj)
    )
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failures += 1
            print(f"  FAIL  {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  ERROR {name}: {exc!r}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
