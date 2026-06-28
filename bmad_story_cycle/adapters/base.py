"""Agent adapter base class."""

from __future__ import annotations

from typing import Optional

from ..models import NormalizedResult


class Adapter:
    name: str = "adapter"
    executable: str = "adapter"
    version_args: tuple[str, ...] = ("--version",)
    supports_resume: bool = False
    write_verified: bool = False
    close_stdin: bool = True

    def build_command(
        self,
        prompt: str,
        *,
        resume_session_id: Optional[str],
        permission_mode: str,
        allow_dangerous: bool,
        extra_args: list[str],
    ) -> list[str]:
        raise NotImplementedError

    def on_event(self, event: dict, acc: NormalizedResult) -> list[str]:
        raise NotImplementedError
