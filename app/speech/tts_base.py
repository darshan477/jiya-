"""Shared TTS adapter interface so voice engines can be swapped safely."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


class TtsError(RuntimeError):
    """A voice-output problem with a beginner-friendly message."""


@dataclass(frozen=True)
class TtsSynthesis:
    """Result of asking one TTS engine to write a WAV file."""

    provider: str
    voice_id: str
    audio_path: Path
    duration_seconds: float


class TtsAdapter(ABC):
    """Minimal interface every text-to-speech engine implements.

    Adapters only generate audio. Voice selection, file retention, playback,
    and text-only fallback stay in the speech gateway so an engine can be
    replaced without changing the assistant or CLI.
    """

    provider_name: str
    display_name: str
    is_local: bool
    data_handling: str

    @abstractmethod
    def list_voices(self) -> list[str]:
        """Return the enabled voice names this engine can use."""

    @abstractmethod
    def synthesize(self, text: str, output_path: Path, voice_id: str = "", speed: float = 1.0) -> TtsSynthesis:
        """Generate a WAV file at output_path and return its details."""


def summarize_process_output(stderr: str, stdout: str, returncode: int) -> str:
    """Collapse engine error output into one short, readable line."""
    combined = "\n".join(part for part in (stderr, stdout) if part)
    ignored_prefixes = ("At line:", "+ CategoryInfo", "+ FullyQualifiedErrorId", "CategoryInfo")
    lines = []
    for raw in combined.splitlines():
        line = " ".join(raw.strip().split())
        if not line or line.startswith(ignored_prefixes):
            continue
        lines.append(line)
    if lines:
        text = " ".join(lines)
        return text if len(text) <= 240 else text[:237].rstrip() + "..."
    return f"exit code {returncode}"
