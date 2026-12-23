"""Shared STT adapter interface so speech-to-text engines can be swapped safely."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

# States reported through the optional listen() callback so the CLI can show a
# visible recording state. "listening" means the microphone is live right now.
LISTEN_STATE_STARTING = "starting"
LISTEN_STATE_LISTENING = "listening"

StateCallback = Callable[[str], None]


class SttError(RuntimeError):
    """A speech-to-text problem with a beginner-friendly message."""


@dataclass(frozen=True)
class SttResult:
    """Outcome of one push-to-talk listening window."""

    provider: str
    text: str
    confidence: float
    duration_seconds: float
    empty: bool


class SttAdapter(ABC):
    """Minimal interface every speech-to-text engine implements.

    Adapters only turn one push-to-talk window into text. They must never write
    microphone audio to disk, never listen in the background, and never send
    audio anywhere. Timing, visible state, and text fallback stay in the speech
    gateway and CLI.
    """

    provider_name: str
    display_name: str
    is_local: bool
    data_handling: str

    @abstractmethod
    def listen(self, *, state_callback: StateCallback | None = None) -> SttResult:
        """Open the microphone once, wait for speech, and return the transcript.

        Implementations call state_callback(LISTEN_STATE_LISTENING) when the
        microphone is actually live, and must close the microphone before
        returning. An empty result (no speech heard) is reported with empty=True,
        not as an exception.
        """
