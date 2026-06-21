#!/usr/bin/env python3
"""Entry point — implementation lives in the bmad_story_cycle/ package."""

from __future__ import annotations

import sys
from pathlib import Path

_ORCH_ROOT = Path(__file__).resolve().parent
if str(_ORCH_ROOT) not in sys.path:
    sys.path.insert(0, str(_ORCH_ROOT))

from bmad_story_cycle.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
