"""Shared constants and headless-run guard markers."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

# Orchestrator tool root (bmad-orchestrator/) and repo root (parent).
ORCHESTRATOR_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ORCHESTRATOR_ROOT.parent

INCOMPLETE = "incomplete"
WRONG_DIRECTION = "wrong_direction"
PASS = "pass"
PASS_WITH_ACTIONS = "pass_with_actions"
PROMPT_MODE_LEGACY = "legacy"
PROMPT_MODE_HARNESS = "harness"
PROMPT_MODES = (PROMPT_MODE_LEGACY, PROMPT_MODE_HARNESS)

VERDICT_INSTRUCTION = (
    '\n\nFinal output only: BMAD_VERDICT={"status":"pass|pass_with_actions|fail",'
    '"reason_class":"incomplete|wrong_direction","message":"<short reason>"}'
)

HARNESS_VERDICT_INSTRUCTION = (
    'Final line exactly: BMAD_VERDICT={"status":"pass|pass_with_actions|fail",'
    '"reason_class":"incomplete|wrong_direction","message":"..."}'
)

HEADLESS_CODE_REVIEW_CONTRACT = (
    "HEADLESS ORCHESTRATOR MODE: write Review Findings to the story file. "
    "For each [Review][Decision] finding, choose the best fix aligned with "
    "project-context.md, architecture, and story ACs; record a one-line rationale; "
    "reclassify as [Review][Patch] or dismiss; do NOT HALT. "
    "Auto-select option 1 (Apply every patch) for patch findings: implement fixes in "
    "the configured project code paths, check off each item in the story file. "
    "Leave [Review][Defer] items as-is. "
    "If all decision and patch items are resolved, set story status to done and sync "
    "sprint-status.yaml; only use in-progress if a patch could not be applied. "
    "Do NOT HALT for user input. "
    "Emit a final line exactly like BMAD_VERDICT={...}; use pass when clean and "
    "pass_with_actions only when apply-all genuinely failed partway."
)

HEADLESS_CODE_REVIEW_PROMPT_SUFFIX = HEADLESS_CODE_REVIEW_CONTRACT

HEADLESS_CODE_REVIEW_RETRY_NOTE = (
    "\n\nNOTE: A previous attempt failed because the session was read-only and could not "
    "write Review Findings to the story file. This attempt runs in WRITE mode. "
    "Apply configured bmad-code-review headless behavior; final BMAD_VERDICT only."
)

HEADLESS_CODE_REVIEW_APPLY_ALL_RETRY_NOTE = (
    "\n\nNOTE: The previous attempt completed with pass_with_actions but left unchecked "
    "[Review][Patch] or [Review][Decision] items in the story file. "
    "Apply remaining patches, check resolved items, set story status to done and sync "
    "sprint-status.yaml when clean. Final BMAD_VERDICT only."
)

CODE_REVIEW_STEP = "bmad-code-review"

# Step permission levels (orchestrator-neutral). Each adapter translates these into
# its own *conservative* CLI flags.
READONLY = "readonly"
WRITE = "write"

QUOTA_MARKERS = (
    "usage limit",
    "rate limit",
    "quota",
    "too many requests",
    "429",
    "capacity",
    "billing",
)

# Matched case-insensitively against combined stderr + non-JSON stdout noise.
INTERACTIVE_PROMPT_MARKERS = (
    "workspace trust required",
    "do you trust",
    "trust this workspace",
    "trust the contents",
    "approval required",
    "requires approval",
    "approve this",
    "permission to run",
    "allow this command",
    "press enter to continue",
    "(y/n)",
    "[y/n]",
    "(yes/no)",
)


def interactive_prompt_reason(text: str) -> Optional[str]:
    """Return the first interactive-prompt marker found in `text`, else None."""
    low = (text or "").lower()
    for marker in INTERACTIVE_PROMPT_MARKERS:
        if marker in low:
            return marker
    return None


def is_quota_exhausted(message: str) -> bool:
    """True when agent output indicates quota/rate-limit exhaustion (any agent)."""
    low = (message or "").lower()
    return any(marker in low for marker in QUOTA_MARKERS)
