"""Pipeline and run-state datatypes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .constants import INCOMPLETE, PASS, PASS_WITH_ACTIONS


@dataclass(frozen=True)
class StepSpec:
    name: str
    resumable: bool
    optional: bool
    prompt: str
    permission_mode: str


@dataclass
class Verdict:
    status: str
    reason_class: str = INCOMPLETE
    message: str = ""

    @property
    def passed(self) -> bool:
        return self.status in (PASS, PASS_WITH_ACTIONS)

    @property
    def has_action_items(self) -> bool:
        return self.status == PASS_WITH_ACTIONS


@dataclass
class Attempt:
    attempt_no: int
    mode: str
    session_id: Optional[str]
    verdict: Verdict
    agent: Optional[str] = None
    resumed_from_session_id: Optional[str] = None
    event_file: Optional[str] = None
    exit_code: Optional[int] = None
    retry_decision: str = "initial"

    def to_dict(self) -> dict:
        fail = not self.verdict.passed
        return {
            "attempt": self.attempt_no,
            "mode": self.mode,
            "agent": self.agent,
            "session_id": self.session_id,
            "resumed_from_session_id": self.resumed_from_session_id,
            "event_file": self.event_file,
            "verdict": self.verdict.status,
            "reason_class": self.verdict.reason_class if fail else None,
            "message": self.verdict.message if fail else "",
            "exit_code": self.exit_code,
            "retry_decision": self.retry_decision,
        }


@dataclass
class StepState:
    spec: StepSpec
    agent: Optional[str] = None
    attempts: list[Attempt] = field(default_factory=list)
    agents_exhausted: set[str] = field(default_factory=set)

    @property
    def resumes_spent(self) -> int:
        return sum(1 for a in self.attempts if a.mode == "resume")

    @property
    def last(self) -> Optional[Attempt]:
        return self.attempts[-1] if self.attempts else None

    @property
    def passed(self) -> bool:
        return self.last is not None and self.last.verdict.passed

    def to_dict(self) -> dict:
        return {
            "skill": self.spec.name,
            "agent": self.agent,
            "final_status": "passed" if self.passed else "failed",
            "attempts": [a.to_dict() for a in self.attempts],
        }


@dataclass
class RetryPlan:
    mode: str
    resume_session_id: Optional[str]
    corrective_note: Optional[str]


@dataclass
class NormalizedResult:
    """Agent-neutral result folded from vendor event streams."""
    session_id: Optional[str] = None
    result_text: Optional[str] = None
    is_error: bool = False
    error_text: Optional[str] = None
