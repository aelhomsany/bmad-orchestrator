"""Small helpers for logging previews and path display."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Optional

from .constants import PROJECT_ROOT


def truncate(s: str, n: int = 100) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def repo_rel(path: Optional[Path], *, root: Path = PROJECT_ROOT) -> Optional[str]:
    """Path as a repo-root-relative string (or absolute if outside the repo)."""
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path)


def tool_summary(tool_input: dict) -> str:
    """Most informative field of a tool_use input, for a one-line preview."""
    for key in ("file_path", "path", "notebook_path", "command", "pattern", "query", "url"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            if key in ("file_path", "path", "notebook_path"):
                val = val.rsplit("/", 1)[-1]
            return truncate(val, 60)
    return ""


def assistant_lines(event: dict) -> list[str]:
    """Progress lines for a claude/cursor `assistant` message event."""
    lines: list[str] = []
    for block in event.get("message", {}).get("content", []):
        if block.get("type") == "text":
            text = block.get("text", "").strip()
            if text:
                lines.append(f"  [text] {truncate(text)}")
        elif block.get("type") == "tool_use":
            name = block.get("name", "tool")
            lines.append(f"  [tool] {name} {tool_summary(block.get('input') or {})}".rstrip())
    return lines


def quote_shell_arg(s: str) -> str:
    return f'"{s}"' if " " in s else s


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def command_preview(cmd: list[str], prompt: str, prompt_hash: str) -> list[str]:
    """Return argv with the giant prompt replaced by a stable hash placeholder."""
    placeholder = f"<prompt sha256={prompt_hash}>"
    return [placeholder if part == prompt else part for part in cmd]


def executable_path(command_name: str) -> Optional[str]:
    return shutil.which(command_name)


def estimate_tokens(text: str) -> int:
    # Cheap, deterministic approximation for prompt budget telemetry.
    return max(1, (len(text) + 3) // 4) if text else 0


def resolve_story_file(story_id: str, project_root: Path) -> Optional[Path]:
    """Best-effort lookup for a story markdown file under common BMad locations."""
    root = project_root.resolve()
    variants = {story_id, story_id.replace("-", "."), story_id.replace(".", "-")}
    bases = [
        root / "_bmad-output",
        root / "_bmad",
        root / ".bmad",
        root / "docs",
    ]
    patterns = []
    for value in variants:
        patterns.extend([
            f"**/*{value}*.md",
            f"**/{value}.md",
        ])
    for base in bases:
        if not base.exists():
            continue
        matches = []
        for pattern in patterns:
            matches.extend(p for p in base.glob(pattern) if p.is_file())
        if matches:
            return sorted(matches, key=lambda p: (len(p.parts), str(p)))[0].resolve()
    return None


def record_stream_error(acc, event: dict) -> Optional[str]:
    """Capture error text from a stream error event; return the message for logging."""
    from .models import NormalizedResult

    assert isinstance(acc, NormalizedResult)
    acc.is_error = True
    message = event.get("message")
    if not isinstance(message, str) or not message.strip():
        err = event.get("error")
        if isinstance(err, dict):
            message = err.get("message")
    if isinstance(message, str) and message.strip():
        acc.error_text = message.strip()
    return acc.error_text


def agent_failure_message(
    adapter_name: str,
    acc,
    *,
    stderr_text: str = "",
    exit_code: Optional[int] = None,
) -> str:
    """Build a single failure string for verdict parsing (incl. quota detection)."""
    parts: list[str] = []
    if acc.error_text:
        parts.append(acc.error_text.strip())
    stderr = (stderr_text or "").strip()
    if stderr:
        parts.append(stderr[:500])
    if parts:
        return f"{adapter_name} failed: {' | '.join(parts)}"
    if exit_code is not None:
        return f"{adapter_name} exited {exit_code}"
    return f"{adapter_name} reported an error"
