# BMad story-cycle orchestrator

Headless runner for a BMad story pipeline. The orchestrator is intended to be reusable
from any BMad-dependent repository by pointing it at that repository with
`--project-root` and supplying a project-specific `bmad_agents.json`.

## Quick start

From the BMad-dependent repo you want agents to edit:

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py <story-id> \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --dry-run
```

Run the pipeline for real:

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py <story-id> \
  --project-root . \
  --agent-config ./bmad_agents.json
```

Run tests for this orchestrator:

```bash
python3 /path/to/bmad-orchestrator/test_bmad_story_cycle.py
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
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --start-at bmad-dev-story \
  --stop-after bmad-dev-story
```

Skip optional steps:

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --skip-optional
```

Override an agent for one run:

```bash
python3 /path/to/bmad-orchestrator/bmad_story_cycle.py 3-7 \
  --project-root . \
  --agent-config ./bmad_agents.json \
  --agent bmad-dev-story=codex
```

## Layout

| Path | Purpose |
|------|---------|
| `bmad_agents.json` | Generic example config: project name, variables, agent routing, pipeline steps |
| `bmad_story_cycle.py` | CLI entry point |
| `bmad_story_cycle/` | Python package (see `bmad_story_cycle/README.md`) |
| `test_bmad_story_cycle.py` | Unit tests |

Run artifacts are written under the target project root:

```text
.bmad/runs/<story-id>/events/*.jsonl
.bmad/runs/<story-id>/summary.json
```
