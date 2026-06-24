# BMad story-cycle orchestrator

Headless runner for a BMad story pipeline. The orchestrator is intended to be reusable
from any BMad-dependent repository by pointing it at that repository with
`--project-root` and supplying a project-specific `bmad_agents.json`.

## Quick start

Install the orchestrator in editable mode while developing it:

```bash
python3 -m pip install -e /path/to/bmad-orchestrator
```

From the BMad-dependent repo you want agents to edit:

```bash
bmad-story-cycle <story-id> \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --dry-run
```

Run the pipeline for real:

```bash
bmad-story-cycle <story-id> \
  --project-root . \
  --agent-config ./bmad_agents.json
```

The legacy script entry point still works:

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py <story-id> \
  --project-root . \
  --agent-config ./bmad_agents.json
```

Run tests for this orchestrator:

```bash
python3 /path/to/bmad-orchestrator/test_bmad_story_cycle.py
```

Check local agent CLI availability before running a story:

```bash
bmad-story-cycle --doctor \
  --project-root . \
  --agent-config ./bmad_agents.json
```

## Project Config

Create a `bmad_agents.json` in each BMad-dependent repo. Start from the checked-in
example and adjust the project name, target code paths, agent routing, and pipeline
prompts.

```json
{
  "project": "My Product",
  "default": "cursor",
  "variables": {
    "code_paths": "apps/api, apps/web"
  },
  "skills": {
    "bmad-create-story": "codex",
    "bmad-dev-story": "cursor",
    "bmad-code-review": "claude"
  }
}
```

If `pipeline` is omitted, the built-in BMad story lifecycle is used. If you need a
custom lifecycle, define `pipeline` entries with:

- `name`: BMad skill name
- `resumable`: whether retry can resume the same agent session
- `optional`: whether `--skip-optional` skips the step
- `permission_mode`: `readonly` or `write`
- `prompt`: agent prompt template

Prompt templates can use:

- `{story_id}`: the CLI story identifier
- `{project}`: the config project label
- Any key under `variables`, such as `{code_paths}`

Config is validated before a run starts. Unknown top-level keys, unknown pipeline
entry keys, duplicate step names, non-boolean `resumable`/`optional` values, invalid
agents, stale `skills` mappings, and unknown prompt variables fail fast with a
specific error message.

Example custom prompt:

```json
{
  "name": "bmad-code-review",
  "resumable": true,
  "optional": false,
  "permission_mode": "write",
  "prompt": "Run bmad-code-review for story {story_id}. Target code paths: {code_paths}."
}
```

## Common Commands

Run exactly one step:

```bash
bmad-story-cycle 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --rerun-step bmad-dev-story
```

Skip optional steps:

```bash
bmad-story-cycle 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --skip-optional
```

Override an agent for one run:

```bash
bmad-story-cycle 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --agent bmad-dev-story=codex
```

Retry a failed run from the failed step recorded in `summary.json`:

```bash
bmad-story-cycle \
  --agent-config ./bmad_agents.json \
  --retry-failed-from-summary .bmad/runs/3-7/summary.json
```

## Layout

| Path | Purpose |
|------|---------|
| `bmad_agents.json` | Generic example config: project name, variables, agent routing, pipeline steps |
| `bmad_story_cycle.py` | CLI entry point |
| `pyproject.toml` | Installable package metadata and `bmad-story-cycle` console script |
| `bmad_story_cycle/` | Python package (see `bmad_story_cycle/README.md`) |
| `test_bmad_story_cycle.py` | Unit tests |

Run artifacts are written under the target project root:

```text
.bmad/runs/<story-id>/events/*.jsonl
.bmad/runs/<story-id>/summary.json
```

`summary.json` includes the story id, project root, config snapshot, final status,
per-step status, per-attempt timing, exit code, prompt SHA-256, command preview with
the prompt redacted, executable path, and event file path.
