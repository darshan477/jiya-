"""Shared helpers for the standard-library unittest suite."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from unittest import mock

from app.speech import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    SttAdapter,
    SttResult,
    TtsAdapter,
    TtsSynthesis,
)

VALID_CONFIG = {
    "assistant": {
        "name": "Jiya",
        "language": "English",
        "style": "warm, soft, casual and clear",
        "accent_direction": "subtle Japanese-influenced English; intelligible and never exaggerated",
        "personality": ["cheerful", "curious", "patient", "respectful"],
        "japanese_expressions": ["Ohayo", "Yatta!", "Ehehe"],
        "expression_frequency": "occasional",
        "default_response_length": "concise",
        "allow_romantic_roleplay": False,
    },
    "memory": {
        "backend": "sqlite",
        "database_path": "data/test_memory.sqlite3",
        "store_history": True,
        "store_sensitive_information": False,
        "require_user_control_for_saved_memories": True,
    },
    "speech": {
        "tts_enabled": False,
        "tts_provider": "none",
        "voice_id": "",
        "speed": 1.0,
        "output_folder": "output",
        "stt_enabled": False,
        "stt_provider": "none",
        "push_to_talk": True,
        "max_listen_seconds": 8,
        "retain_audio": False,
    },
    "llm": {
        "provider": "demo",
        "model": "",
        "api_key_env": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1/chat/completions",
        "timeout_seconds": 60,
    },
}


def config_dict(**section_updates):
    """Return a fresh valid config dict with optional section updates."""
    data = copy.deepcopy(VALID_CONFIG)
    for section, updates in section_updates.items():
        data[section].update(updates)
    return data


def write_config(root: Path, data: dict | None = None, *, name: str = "assistant.json") -> Path:
    path = root / "config" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data if data is not None else VALID_CONFIG, indent=2), encoding="utf-8")
    return path


def no_openrouter_env():
    """Patch environment so a leftover real key cannot affect a test."""
    patcher = mock.patch.dict(os.environ, {}, clear=False)
    patcher.start()

    def cleanup():
        os.environ.pop("OPENROUTER_API_KEY", None)
        patcher.stop()

    return cleanup


class FakeTtsAdapter(TtsAdapter):
    """In-memory test adapter; never starts PowerShell or touches audio devices."""

    provider_name = "fake_local"
    display_name = "Fake local TTS (tests)"
    is_local = True
    data_handling = "Test audio stays local and is never sent online."
    voice_note = "Voice is a generic Windows preset, not a custom-trained Jiya voice."
    default_voice_label = "Windows default voice"

    def __init__(
        self,
        voices=("Microsoft Zira Desktop", "Microsoft David Desktop"),
        *,
        list_error=None,
        synth_error=None,
        chosen_voice=None,
        duration_seconds=1.25,
    ):
        self.voices = list(voices)
        self.list_error = list_error
        self.synth_error = synth_error
        self.chosen_voice = chosen_voice
        self.duration_seconds = duration_seconds
        self.list_calls = 0
        self.calls = []

    def list_voices(self):
        self.list_calls += 1
        if self.list_error is not None:
            raise self.list_error
        return list(self.voices)

    def synthesize(self, text, output_path, voice_id="", speed=1.0):
        output_path = Path(output_path)
        self.calls.append(
            {
                "text": text,
                "output_path": output_path,
                "voice_id": voice_id,
                "speed": speed,
            }
        )
        if self.synth_error is not None:
            raise self.synth_error
        output_path.write_bytes(b"RIFF-fake-wav-data")
        return TtsSynthesis(
            provider=self.provider_name,
            voice_id=self.chosen_voice or voice_id or "Fake default voice",
            audio_path=output_path,
            duration_seconds=self.duration_seconds,
        )


class FakeSttAdapter(SttAdapter):
    """In-memory STT test adapter; never opens a microphone or starts PowerShell."""

    provider_name = "fake_stt"
    display_name = "Fake local STT (tests)"
    is_local = True
    data_handling = "Test STT stays local and never records audio to disk."

    def __init__(
        self,
        *,
        text: str = "",
        confidence: float = 0.9,
        duration_seconds: float = 1.1,
        empty: bool | None = None,
        error=None,
        emit_states: bool = True,
    ):
        self.text = text
        self.confidence = confidence
        self.duration_seconds = duration_seconds
        self.empty = empty if empty is not None else not bool(text.strip())
        self.error = error
        self.emit_states = emit_states
        self.calls = 0

    def listen(self, *, state_callback=None):
        self.calls += 1
        if state_callback is not None and self.emit_states:
            state_callback(LISTEN_STATE_STARTING)
            state_callback(LISTEN_STATE_LISTENING)
        if self.error is not None:
            raise self.error
        return SttResult(
            provider=self.provider_name,
            text=self.text,
            confidence=self.confidence,
            duration_seconds=self.duration_seconds,
            empty=self.empty,
        )

