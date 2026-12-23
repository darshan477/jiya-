"""Local Kokoro-82M neural TTS adapter (ONNX runtime, CPU-friendly).

The third-party Kokoro runtime lives in its own Python 3.12 virtualenv at
anime-voice-assistant-setup/.venv and the model files live in models/kokoro/.
Jiya's main standard-library process calls kokoro_worker.py in that virtualenv
through subprocess. Reply text is written to the worker's stdin, never passed
on the command line, and no network access is used.

Kokoro-82M is an Apache-2.0 open model with preset voices (for example
"af_nicole", a soft/breathy female preset). It is not a cloned anime character
voice, and this adapter does not clone or imitate any real person or character.
"""

from __future__ import annotations

import os
import subprocess
import wave
from pathlib import Path

from ..config import PROJECT_ROOT
from .tts_base import TtsAdapter, TtsError, TtsSynthesis, summarize_process_output

DEFAULT_KOKORO_VOICE = "af_nicole"
DEFAULT_KOKORO_LANGUAGE = "en-us"
KOKORO_MODEL_FILENAME = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILENAME = "voices-v1.0.bin"


def _default_python_path(project_root: Path) -> Path:
    venv = project_root / "anime-voice-assistant-setup" / ".venv"
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _worker_error_from_output(stderr: str, stdout: str, returncode: int) -> str:
    for stream in (stderr or "", stdout or ""):
        for raw_line in stream.splitlines():
            line = raw_line.strip()
            if line.startswith("KOKORO_ERROR:"):
                message = line[len("KOKORO_ERROR:"):].strip()
                if message:
                    return message
    return summarize_process_output(stderr or "", stdout or "", returncode)


class KokoroTts(TtsAdapter):
    """Use the open Kokoro-82M model locally through an isolated ONNX worker."""

    provider_name = "kokoro"
    display_name = "Kokoro-82M local neural voice (ONNX, CPU)"
    is_local = True
    data_handling = (
        "Reply text is synthesized locally by Kokoro-82M on this PC. "
        "No audio or text is sent over the network."
    )
    voice_note = (
        "Voice is a local Kokoro-82M preset (Apache-2.0), not a custom-trained "
        "Jiya voice or a cloned anime character."
    )
    default_voice_label = "Kokoro default voice"

    def __init__(
        self,
        *,
        project_root: Path | str | None = None,
        python_path: Path | str | None = None,
        model_path: Path | str | None = None,
        voices_path: Path | str | None = None,
        worker_path: Path | str | None = None,
        language: str = DEFAULT_KOKORO_LANGUAGE,
        runner=None,
        timeout_seconds: float = 240.0,
    ):
        root = Path(project_root) if project_root is not None else PROJECT_ROOT
        self.python_path = (
            Path(python_path) if python_path is not None else _default_python_path(root)
        )
        self.model_path = (
            Path(model_path)
            if model_path is not None
            else root / "models" / "kokoro" / KOKORO_MODEL_FILENAME
        )
        self.voices_path = (
            Path(voices_path)
            if voices_path is not None
            else root / "models" / "kokoro" / KOKORO_VOICES_FILENAME
        )
        self.worker_path = (
            Path(worker_path)
            if worker_path is not None
            else Path(__file__).with_name("kokoro_worker.py")
        )
        self.language = language
        self.timeout_seconds = float(timeout_seconds)
        self._runner = runner if runner is not None else subprocess.run
        self._voices_cache: list[str] | None = None

    def _require_runtime_files(self) -> None:
        if not self.python_path.is_file():
            raise TtsError(
                "Kokoro's local Python runtime wasn't found "
                f"({self.python_path}). Text-only mode still works. "
                "Switch speech.tts_provider to 'windows_sapi' for the built-in "
                "Windows voice, or restore the Kokoro runtime (see KOKORO_VOICE.md)."
            )
        if not self.worker_path.is_file():
            raise TtsError(
                "Kokoro's worker script wasn't found "
                f"({self.worker_path}). Text-only mode still works."
            )
        missing = [
            str(path)
            for path in (self.model_path, self.voices_path)
            if not path.is_file()
        ]
        if missing:
            raise TtsError(
                "Kokoro's model files are missing (" + ", ".join(missing) + "). "
                "Text-only mode still works. Restore the files (see KOKORO_VOICE.md) "
                "or switch speech.tts_provider to 'windows_sapi' in config/assistant.json."
            )

    def _run_worker(
        self,
        args: list[str],
        *,
        stdin_text: str | None = None,
        timeout: float | None = None,
    ):
        self._require_runtime_files()
        env = os.environ.copy()
        # The local worker never needs cloud credentials; keep API keys out of it.
        env.pop("OPENROUTER_API_KEY", None)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        kwargs = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": self.timeout_seconds if timeout is None else timeout,
            "env": env,
            "check": False,
        }
        if stdin_text is not None:
            kwargs["input"] = stdin_text
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        command = [str(self.python_path), str(self.worker_path), *args]
        try:
            return self._runner(command, **kwargs)
        except subprocess.TimeoutExpired:
            raise TtsError(
                "Kokoro took too long to generate speech and was stopped. "
                "The reply can still be shown as text."
            ) from None
        except FileNotFoundError:
            raise TtsError(
                "Kokoro's local Python runtime couldn't be started. "
                "Text-only mode still works."
            ) from None
        except OSError as error:
            raise TtsError(
                f"Kokoro's local runtime couldn't start ({error}). Text-only mode still works."
            ) from None

    def list_voices(self) -> list[str]:
        if self._voices_cache is not None:
            return list(self._voices_cache)
        completed = self._run_worker(
            ["list", "--voices", str(self.voices_path)],
            timeout=min(30.0, self.timeout_seconds),
        )
        if completed.returncode != 0:
            summary = _worker_error_from_output(
                completed.stderr or "", completed.stdout or "", completed.returncode
            )
            raise TtsError(
                f"Kokoro couldn't list its voices ({summary}). Text-only mode still works."
            )
        voices: list[str] = []
        seen: set[str] = set()
        for raw_line in (completed.stdout or "").splitlines():
            line = raw_line.lstrip("\ufeff").strip()
            if not line.startswith("VOICE="):
                continue
            name = line[len("VOICE="):].strip()
            folded = name.casefold()
            if name and folded not in seen:
                seen.add(folded)
                voices.append(name)
        if not voices:
            raise TtsError(
                "Kokoro reported no usable voices. Text-only mode still works."
            )
        self._voices_cache = voices
        return list(voices)

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice_id: str = "",
        speed: float = 1.0,
    ) -> TtsSynthesis:
        clean_text = (text or "").strip()
        if not clean_text:
            raise TtsError("There is no text to speak.")
        output_path = Path(output_path)
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise TtsError(f"Couldn't create the audio output folder: {error}") from None

        requested_voice = (voice_id or "").strip() or DEFAULT_KOKORO_VOICE
        args = [
            "synthesize",
            "--model",
            str(self.model_path),
            "--voices",
            str(self.voices_path),
            "--output",
            str(output_path.resolve()),
            "--voice",
            requested_voice,
            "--speed",
            f"{float(speed):g}",
            "--lang",
            self.language,
        ]
        try:
            completed = self._run_worker(args, stdin_text=clean_text)
        except TtsError:
            self._remove(output_path)
            raise
        if completed.returncode != 0:
            summary = _worker_error_from_output(
                completed.stderr or "", completed.stdout or "", completed.returncode
            )
            self._remove(output_path)
            raise TtsError(
                f"Kokoro couldn't generate audio ({summary}). The reply can still be shown as text."
            )

        chosen_voice = ""
        for raw_line in (completed.stdout or "").splitlines():
            line = raw_line.lstrip("\ufeff").strip()
            if line.startswith("VOICE="):
                chosen_voice = line[len("VOICE="):].strip()
        resolved_voice = chosen_voice or requested_voice

        try:
            with wave.open(str(output_path), "rb") as wav_file:
                frames = wav_file.getnframes()
                frame_rate = wav_file.getframerate()
        except (OSError, EOFError, wave.Error):
            self._remove(output_path)
            raise TtsError(
                "Kokoro finished, but it didn't create a readable WAV file. "
                "The reply can still be shown as text."
            ) from None
        if frames <= 0 or frame_rate <= 0:
            self._remove(output_path)
            raise TtsError(
                "Kokoro created an empty audio file. The reply can still be shown as text."
            )
        return TtsSynthesis(
            provider=self.provider_name,
            voice_id=resolved_voice,
            audio_path=output_path,
            duration_seconds=round(frames / frame_rate, 2),
        )

    @staticmethod
    def _remove(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def __repr__(self) -> str:
        return (
            f"KokoroTts(language={self.language!r}, timeout_seconds={self.timeout_seconds!r})"
        )
