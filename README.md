# BMad story-cycle orchestrator

Headless runner for the BMad story pipeline. Configure per project in `bmad_agents.json`.

## Quick start

```bash
python3 bmad-orchestrator/bmad_story_cycle.py <story-id> --dry-run
python3 bmad-orchestrator/test_bmad_story_cycle.py
```

## Layout

| Path | Purpose |
|------|---------|
| `bmad_agents.json` | Project name, agent routing, pipeline steps |
| `bmad_story_cycle.py` | CLI entry point |
| `bmad_story_cycle/` | Python package (see `bmad_story_cycle/README.md`) |
| `test_bmad_story_cycle.py` | Unit tests |

Run artifacts: `.bmad/runs/<story-id>/` under the repo root.
