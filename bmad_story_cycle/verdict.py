"""BMAD_VERDICT line parsing."""

from __future__ import annotations

import json
import re

from .constants import INCOMPLETE, PASS, PASS_WITH_ACTIONS, WRONG_DIRECTION
from .models import Verdict

_VERDICT_RE = re.compile(r"\bBMAD_VERDICT\s*[:=]\s*(\{[^\r\n]*\})\s*$", re.MULTILINE)


def parse_verdict(result_text: str) -> Verdict:
    """Extract the last BMAD_VERDICT line; default to fail/incomplete if absent."""
    matches = _VERDICT_RE.findall(result_text or "")
    if not matches:
        return Verdict(
            status="fail",
            reason_class=INCOMPLETE,
            message="no BMAD_VERDICT line found in step output",
        )
    try:
        data = json.loads(matches[-1])
    except json.JSONDecodeError as exc:
        return Verdict("fail", INCOMPLETE, f"unparseable verdict json: {exc}")

    status = data.get("status", "fail")
    if status == PASS:
        return Verdict(PASS)
    if status == PASS_WITH_ACTIONS:
        return Verdict(PASS_WITH_ACTIONS)
    reason = data.get("reason_class", INCOMPLETE)
    if reason not in (INCOMPLETE, WRONG_DIRECTION):
        reason = INCOMPLETE
    return Verdict("fail", reason, str(data.get("message", "")))
