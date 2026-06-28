"""
BMad story-cycle orchestrator package.

Drives a project BMad story cycle one step at a time. Pipeline steps, prompts, prompt
variables, and project label are defined in bmad_agents.json. See README.md in this
package for module layout and the verdict/retry contracts.
"""

from __future__ import annotations

from .adapters import (
    ADAPTERS,
    DEFAULT_AGENT,
    ClaudeAdapter,
    CodexAdapter,
    CursorAdapter,
    get_adapter,
)
from .config import (
    AgentConfig,
    DEFAULT_CONFIG_PATH,
    StoryCycleConfig,
    load_agent_config,
    load_story_cycle_config,
    resolve_agent,
    resolve_agent_candidates,
)
from .constants import (
    INCOMPLETE,
    INTERACTIVE_PROMPT_MARKERS,
    PROMPT_MODE_HARNESS,
    PROMPT_MODE_LEGACY,
    PROMPT_MODES,
    PROJECT_ROOT,
    READONLY,
    VERDICT_INSTRUCTION,
    WRITE,
    WRONG_DIRECTION,
    interactive_prompt_reason,
    is_quota_exhausted,
)
from .defaults import DEFAULT_PIPELINE, PIPELINE
from .doctor import configured_agent_names, run_doctor
from .models import Attempt, NormalizedResult, RetryPlan, StepSpec, StepState, Verdict
from .orchestrator import (
    config_snapshot,
    render_agent_prompt,
    render_prompt,
    run_pipeline,
    run_step,
    write_run_summary,
)
from .recovery import failed_step_from_summary, load_summary, story_id_from_summary
from .retry import decide_retry
from .runner import run_agent
from .verdict import parse_verdict

__all__ = [
    "ADAPTERS",
    "AgentConfig",
    "Attempt",
    "ClaudeAdapter",
    "CodexAdapter",
    "CursorAdapter",
    "DEFAULT_AGENT",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_PIPELINE",
    "INCOMPLETE",
    "INTERACTIVE_PROMPT_MARKERS",
    "NormalizedResult",
    "PIPELINE",
    "PROMPT_MODE_HARNESS",
    "PROMPT_MODE_LEGACY",
    "PROMPT_MODES",
    "PROJECT_ROOT",
    "READONLY",
    "RetryPlan",
    "StepSpec",
    "StepState",
    "StoryCycleConfig",
    "VERDICT_INSTRUCTION",
    "Verdict",
    "WRITE",
    "WRONG_DIRECTION",
    "config_snapshot",
    "configured_agent_names",
    "decide_retry",
    "failed_step_from_summary",
    "get_adapter",
    "interactive_prompt_reason",
    "is_quota_exhausted",
    "load_agent_config",
    "load_story_cycle_config",
    "load_summary",
    "parse_verdict",
    "resolve_agent",
    "resolve_agent_candidates",
    "render_agent_prompt",
    "render_prompt",
    "run_doctor",
    "run_agent",
    "run_pipeline",
    "run_step",
    "story_id_from_summary",
    "write_run_summary",
]
