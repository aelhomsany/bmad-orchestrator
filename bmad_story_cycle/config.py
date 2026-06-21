"""Load bmad_agents.json — project label, variables, agent routing, pipeline steps."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from string import Formatter
from typing import Optional

from .adapters import ADAPTERS, DEFAULT_AGENT
from .constants import ORCHESTRATOR_ROOT, READONLY, WRITE
from .defaults import DEFAULT_PIPELINE
from .models import StepSpec

DEFAULT_CONFIG_PATH = ORCHESTRATOR_ROOT / "bmad_agents.json"
DEFAULT_VARIABLES = {
    "code_paths": "the target project code paths",
}


@dataclass
class StoryCycleConfig:
    project: str = "project"
    default: str = DEFAULT_AGENT
    variables: dict = field(default_factory=lambda: dict(DEFAULT_VARIABLES))
    skills: dict = field(default_factory=dict)
    pipeline: list = field(default_factory=lambda: list(DEFAULT_PIPELINE))


AgentConfig = StoryCycleConfig


def _parse_pipeline_step(entry: object, index: int, config_path: Path) -> StepSpec:
    if not isinstance(entry, dict):
        raise SystemExit(f"{config_path}: pipeline[{index}] must be an object")
    name = entry.get("name")
    if not name:
        raise SystemExit(f"{config_path}: pipeline[{index}]: missing 'name'")
    perm = entry.get("permission_mode", WRITE)
    if perm not in (READONLY, WRITE):
        raise SystemExit(
            f"{config_path}: pipeline[{index}] {name}: permission_mode must be "
            f"'{READONLY}' or '{WRITE}'"
        )
    prompt = entry.get("prompt")
    if not prompt:
        raise SystemExit(f"{config_path}: pipeline[{index}] {name}: missing 'prompt'")
    if "{story_id}" not in prompt:
        raise SystemExit(
            f"{config_path}: pipeline[{index}] {name}: prompt must include '{{story_id}}'"
        )
    return StepSpec(
        name=name,
        resumable=bool(entry.get("resumable", False)),
        optional=bool(entry.get("optional", False)),
        permission_mode=perm,
        prompt=prompt,
    )


def _stringify_variable(value: object) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _parse_variables(data: dict, config_path: Path) -> dict:
    raw = data.get("variables", {}) or {}
    if not isinstance(raw, dict):
        raise SystemExit(f"{config_path}: 'variables' must be an object")
    variables = dict(DEFAULT_VARIABLES)
    variables.update({str(key): _stringify_variable(value) for key, value in raw.items()})
    return variables


def _template_fields(template: str) -> set[str]:
    fields: set[str] = set()
    for _, field_name, _, _ in Formatter().parse(template):
        if not field_name:
            continue
        fields.add(field_name.split(".", 1)[0].split("[", 1)[0])
    return fields


def validate_pipeline_templates(
    pipeline: list[StepSpec],
    variables: dict,
    config_path: Path,
) -> None:
    allowed = {"story_id", "project", *variables}
    for index, spec in enumerate(pipeline):
        fields = _template_fields(spec.prompt)
        missing = sorted(fields - allowed)
        if missing:
            raise SystemExit(
                f"{config_path}: pipeline[{index}] {spec.name}: unknown prompt "
                f"variable(s): {', '.join(missing)}"
            )


def _validate_agents(config_path: Path, default: str, skills: dict) -> None:
    for label, agent in [("default", default), *skills.items()]:
        if agent not in ADAPTERS:
            raise SystemExit(
                f"{config_path}: unknown agent '{agent}' for '{label}'. "
                f"Known agents: {', '.join(ADAPTERS)}"
            )


def load_story_cycle_config(path: Optional[Path]) -> StoryCycleConfig:
    """Load bmad_agents.json from --agent-config or the tool default path."""
    target = path or DEFAULT_CONFIG_PATH
    if not target.exists():
        if path is not None:
            raise SystemExit(f"story cycle config not found: {target}")
        return StoryCycleConfig()

    try:
        data = json.loads(target.read_text())
    except json.JSONDecodeError as exc:
        raise SystemExit(f"story cycle config {target} is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise SystemExit(f"story cycle config {target} must be a JSON object")

    project = str(data.get("project", "project"))
    default = data.get("default", DEFAULT_AGENT)
    variables = _parse_variables(data, target)
    skills = data.get("skills", {}) or {}
    if not isinstance(skills, dict):
        raise SystemExit(f"{target}: 'skills' must be an object")

    _validate_agents(target, default, skills)

    raw_pipeline = data.get("pipeline")
    if raw_pipeline is None:
        pipeline = list(DEFAULT_PIPELINE)
    else:
        if not isinstance(raw_pipeline, list) or not raw_pipeline:
            raise SystemExit(f"{target}: 'pipeline' must be a non-empty array")
        pipeline = [_parse_pipeline_step(entry, i, target) for i, entry in enumerate(raw_pipeline)]
    validate_pipeline_templates(pipeline, variables, target)

    return StoryCycleConfig(
        project=project,
        default=default,
        variables=variables,
        skills=dict(skills),
        pipeline=pipeline,
    )


def load_agent_config(path: Optional[Path]) -> StoryCycleConfig:
    return load_story_cycle_config(path)


def resolve_agent(skill: str, cli_overrides: dict, config: StoryCycleConfig) -> str:
    if skill in cli_overrides:
        return cli_overrides[skill]
    if skill in config.skills:
        return config.skills[skill]
    return config.default


def resolve_agent_candidates(
    skill: str,
    cli_overrides: dict,
    config: StoryCycleConfig,
    *,
    excluded: set[str] | None = None,
) -> list[str]:
    """Primary agent for the skill, then config.default when different and not excluded."""
    excluded = excluded or set()
    primary = resolve_agent(skill, cli_overrides, config)
    candidates: list[str] = []
    for agent in (primary, config.default):
        if agent not in candidates and agent not in excluded:
            candidates.append(agent)
    return candidates
