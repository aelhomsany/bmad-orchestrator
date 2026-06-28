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
| `doctor.py` | Check configured agent CLI executables and command shapes |
| `orchestrator.py` | `run_pipeline`, `run_step`, run summary JSON |
| `recovery.py` | Load `summary.json` and find the failed step for replay |
| `runner.py` | Subprocess + stream-json + timeout per attempt |
| `retry.py` | Fresh-vs-resume decision after failure |
| `verdict.py` | Parse `BMAD_VERDICT=...` from agent output (`pass`, `pass_with_actions`, `fail`) |
| `adapters/` | Claude, Codex, Cursor CLI flags and event normalization |
| `models.py` | StepSpec, Verdict, Attempt, StepState |
| `constants.py` | Default roots, permission modes, headless markers |
| `utils.py` | Log preview helpers |

## Entry points

```bash
bmad-story-cycle <story-id> \
  --project-root /path/to/bmad-dependent-repo \
  --agent-config /path/to/bmad-dependent-repo/bmad_agents.json \
  [--dry-run]
python3 bmad-orchestrator/test_bmad_story_cycle.py
```

Install the console script during development with:

```bash
python3 -m pip install -e /path/to/bmad-orchestrator
```

The legacy `python3 /path/to/bmad-orchestrator/bmad_story_cycle.py ...` entry point is
kept for compatibility.

## Artifacts

Per run: `.bmad/runs/<story-id>/events/*.jsonl` and `summary.json` under
`--project-root`.

`summary.json` records the config snapshot, project root, step states, attempt timing,
exit codes, executable path, redacted command preview, prompt SHA-256, prompt
character/token estimates, and event file path. Replay from the failed step with:

```bash
bmad-story-cycle \
  --agent-config /path/to/repo/bmad_agents.json \
  --retry-failed-from-summary /path/to/repo/.bmad/runs/<story-id>/summary.json
```

**Prompt variables:** `project` and `variables` in `bmad_agents.json` are available to
pipeline prompt templates. Built-ins include `{story_id}` from the CLI, `{project}`
from the config, and best-effort `{story_file}` when a project root is known. Add
project-specific values under `variables`, for example `{code_paths}`.

**Agent routing:** `skills` in `bmad_agents.json` sets each step's primary agent. The
`default` agent is used when a skill has no explicit mapping and as the
quota/rate-limit fallback when the primary agent returns a quota error. The
orchestrator switches immediately without retrying the exhausted agent.

**Config validation:** unknown config keys, duplicate step names, non-boolean step
flags, invalid agents, stale `skills` mappings, and unknown prompt variables fail
before any agent command starts.

**Harness mode:** use `--harness` or `"prompt_mode": "harness"` for compact structured
prompts with `headless: true`, skill/story fields, and a tiny `BMAD_VERDICT` contract.
Use `--preflight` to fail before agent tokens are spent when a non-create step lacks a
story file, and `--no-events` to skip raw JSONL event files while preserving
`summary.json`.

**Doctor check:** run `bmad-story-cycle --doctor --project-root <repo>
--agent-config <repo>/bmad_agents.json` to verify that configured agent CLIs are
available and read/write command shapes can be built.

**Code review in headless runs:** `bmad-code-review` uses `permission_mode: write` and
an apply-all headless contract. The reviewing agent auto-resolves
`[Review][Decision]` items and applies every `[Review][Patch]` in-session; stories
should reach `done` when clean. If the agent still emits
`BMAD_VERDICT={"status":"pass_with_actions"}`, the orchestrator retries once with a
corrective apply-all note before continuing to automate/trace.
