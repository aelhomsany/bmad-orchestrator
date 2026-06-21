# BMad Story-Cycle Orchestrator Package

Runs a configured BMad pipeline through headless agent CLIs. The target repository is
selected with `--project-root`; the project-specific pipeline and prompt variables are
selected with `--agent-config`.

## Layout

| Module | Role |
|--------|------|
| `cli.py` | Argument parsing, logging setup |
| `config.py` | Load `bmad_agents.json` (project, variables, skills, pipeline) |
| `defaults.py` | Built-in pipeline when JSON omits `pipeline` |
| `orchestrator.py` | `run_pipeline`, `run_step`, run summary JSON |
| `runner.py` | Subprocess + stream-json + timeout per attempt |
| `retry.py` | Fresh-vs-resume decision after failure |
| `verdict.py` | Parse `BMAD_VERDICT=...` from agent output (`pass`, `pass_with_actions`, `fail`) |
| `adapters/` | Claude, Codex, Cursor CLI flags and event normalization |
| `models.py` | StepSpec, Verdict, Attempt, StepState |
| `constants.py` | Default roots, permission modes, headless markers |
| `utils.py` | Log preview helpers |

## Entry points

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py <story-id> \
  --project-root /path/to/bmad-dependent-repo \
  --agent-config /path/to/bmad-dependent-repo/bmad_agents.json \
  [--dry-run]
python3 bmad-orchestrator/test_bmad_story_cycle.py
```

## Artifacts

Per run: `.bmad/runs/<story-id>/events/*.jsonl` and `summary.json` under
`--project-root`.

**Prompt variables:** `project` and `variables` in `bmad_agents.json` are available to
pipeline prompt templates. Built-ins include `{story_id}` from the CLI and `{project}`
from the config. Add project-specific values under `variables`, for example
`{code_paths}`.

**Agent routing:** `skills` in `bmad_agents.json` sets each step's primary agent. The
`default` agent is used when a skill has no explicit mapping and as the
quota/rate-limit fallback when the primary agent returns a quota error. The
orchestrator switches immediately without retrying the exhausted agent.

**Code review in headless runs:** `bmad-code-review` uses `permission_mode: write` and
an apply-all headless contract. The reviewing agent auto-resolves
`[Review][Decision]` items and applies every `[Review][Patch]` in-session; stories
should reach `done` when clean. If the agent still emits
`BMAD_VERDICT={"status":"pass_with_actions"}`, the orchestrator retries once with a
corrective apply-all note before continuing to automate/trace.
