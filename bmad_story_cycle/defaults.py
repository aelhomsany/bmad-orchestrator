"""Built-in default pipeline when bmad_agents.json omits \"pipeline\"."""

from __future__ import annotations

from .constants import HEADLESS_CODE_REVIEW_CONTRACT, WRITE
from .models import StepSpec

DEFAULT_PIPELINE: list[StepSpec] = [
    StepSpec(
        name="bmad-create-story",
        resumable=False,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-create-story for story {story_id}. Produce the story file "
        "including the ## Testing & Validation section and the planned validation "
        "matrix rows.",
    ),
    StepSpec(
        name="bmad-testarch-atdd",
        resumable=False,
        optional=True,
        permission_mode=WRITE,
        prompt="Run bmad-testarch-atdd for story {story_id}. Scaffold the P0 red-phase "
        "acceptance tests before development.",
    ),
    StepSpec(
        name="bmad-dev-story",
        resumable=True,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-dev-story to implement story {story_id} following its spec "
        "file.",
    ),
    StepSpec(
        name="bmad-code-review",
        resumable=True,
        optional=False,
        permission_mode=WRITE,
        prompt=(
            "Run bmad-code-review for story {story_id} now that the implementation is "
            "ready for review. Target code paths: {code_paths}. "
            + HEADLESS_CODE_REVIEW_CONTRACT
        ),
    ),
    StepSpec(
        name="bmad-testarch-automate",
        resumable=False,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-testarch-automate (Create) for story {story_id} to fill in the "
        "validation tests.",
    ),
    StepSpec(
        name="bmad-testarch-trace",
        resumable=False,
        optional=False,
        permission_mode=WRITE,
        prompt="Run bmad-testarch-trace for story {story_id} to produce the traceability "
        "JSON and the quality gate decision.",
    ),
]

# Backward-compatible alias.
PIPELINE = DEFAULT_PIPELINE
