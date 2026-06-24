"""Helpers for replaying failed or selected pipeline steps."""

from __future__ import annotations

import json
from pathlib import Path


def load_summary(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise SystemExit(f"summary not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise SystemExit(f"summary {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit(f"summary {path} must be a JSON object")
    return data


def failed_step_from_summary(summary: dict, path: Path) -> str:
    steps = summary.get("steps")
    if not isinstance(steps, list):
        raise SystemExit(f"summary {path} has no steps array")
    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("final_status") != "passed":
            name = step.get("skill")
            if isinstance(name, str) and name:
                return name
    raise SystemExit(f"summary {path} has no failed step to retry")


def story_id_from_summary(summary: dict, path: Path) -> str:
    story_id = summary.get("story_id")
    if not isinstance(story_id, str) or not story_id:
        raise SystemExit(f"summary {path} has no story_id")
    return story_id
