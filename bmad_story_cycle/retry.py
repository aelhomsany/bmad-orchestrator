"""Fresh-vs-resume retry decision after a failed step attempt."""

from __future__ import annotations

from .constants import HEADLESS_CODE_REVIEW_RETRY_NOTE, INCOMPLETE, WRONG_DIRECTION, is_quota_exhausted
from .models import RetryPlan, StepState


def _is_readonly_sandbox_failure(message: str) -> bool:
    low = (message or "").lower()
    return "read-only" in low or "readonly" in low or "read only sandbox" in low


def decide_retry(state: StepState, *, agent_supports_resume: bool) -> RetryPlan:
    last = state.last
    assert last is not None, "decide_retry called before any attempt"
    verdict = last.verdict
    spec = state.spec

    can_resume = (
        spec.resumable
        and agent_supports_resume
        and verdict.reason_class == INCOMPLETE
        and last.session_id is not None
        and state.resumes_spent < 1
        and not is_quota_exhausted(verdict.message)
    )

    if (
        spec.name == "bmad-code-review"
        and verdict.reason_class == INCOMPLETE
        and _is_readonly_sandbox_failure(verdict.message)
    ):
        return RetryPlan("fresh", None, HEADLESS_CODE_REVIEW_RETRY_NOTE)

    if can_resume:
        return RetryPlan("resume", last.session_id, None)

    note = None
    if verdict.reason_class == WRONG_DIRECTION:
        note = (
            "\n\nNOTE: A previous attempt was rejected as the WRONG APPROACH for this "
            f"reason: {verdict.message or '(no detail given)'}. Start fresh and choose a "
            "different approach; do not repeat the rejected one."
        )
    return RetryPlan("fresh", None, note)
