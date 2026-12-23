"""Local Windows SAPI5 TTS adapter using built-in System.Speech.

No packages, models, microphone, or network access are used. A short fixed
PowerShell script asks Windows to synthesize reply text into a WAV file. Text
is passed through a temporary UTF-8 file referenced by an environment variable,
never interpolated into the script, so quotes and Unicode are safe.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from .tts_base import TtsAdapter, TtsError, TtsSynthesis, summarize_process_output


_LIST_VOICES_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    foreach ($item in $synth.GetInstalledVoices()) {
        if ($item.Enabled) {
            [Console]::Out.WriteLine('VOICE=' + $item.VoiceInfo.Name)
        }
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    $synth.Dispose()
}
"""

_SYNTHESIZE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Speech
$text = [System.IO.File]::ReadAllText($env:JIYA_TTS_TEXT_FILE, [System.Text.Encoding]::UTF8)
$wavePath = $env:JIYA_TTS_OUTPUT_WAV
$requestedVoice = $env:JIYA_TTS_VOICE
$rate = [int]$env:JIYA_TTS_RATE
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    if ($requestedVoice) {
        $match = $synth.GetInstalledVoices() |
            Where-Object { $_.Enabled -and $_.VoiceInfo.Name -ieq $requestedVoice } |
            Select-Object -First 1
        if (-not $match) {
            throw "The configured voice '$requestedVoice' is not installed or enabled."
        }
        $synth.SelectVoice($match.VoiceInfo.Name)
    }
    $synth.Rate = $rate
    $synth.Volume = 100
    $synth.SetOutputToWaveFile($wavePath)
    $synth.Speak($text)
    $synth.SetOutputToNull()
    [Console]::Out.WriteLine('VOICE=' + $synth.Voice.Name)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    $synth.Dispose()
}
"""


def sapi_rate_for_speed(speed: float) -> int:
    """Map the config speed factor (0.5-2.0) to SAPI's -10..10 Rate scale."""
    return max(-10, min(10, int(round((float(speed) - 1.0) * 10))))


_summary_from_output = summarize_process_output


class WindowsSapiTts(TtsAdapter):
    """Use voices already installed in Windows through System.Speech (SAPI5)."""

    provider_name = "windows_sapi"
    display_name = "Windows built-in speech (SAPI5, local)"
    is_local = True
    data_handling = (
        "Reply text is synthesized locally by Windows speech on this PC. "
        "No audio or text is sent over the network."
    )
    voice_note = "Voice is a generic Windows preset, not a custom-trained Jiya voice."
    default_voice_label = "Windows default voice"

    def __init__(
        self,
        *,
        powershell_path: str | None = None,
        runner=None,
        timeout_seconds: float = 90.0,
    ):
        self._powershell_path = powershell_path
        self._runner = runner if runner is not None else subprocess.run
        self.timeout_seconds = float(timeout_seconds)
        self._voices_cache: list[str] | None = None

    def _powershell(self) -> str | None:
        if self._powershell_path:
            return self._powershell_path
        found = shutil.which("powershell.exe")
        if found:
            return found
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        candidate = system_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.is_file():
            return str(candidate)
        return None

    def _run_script(
        self,
        script: str,
        extra_env: dict[str, str] | None = None,
        *,
        timeout: float | None = None,
    ):
        powershell = self._powershell()
        if not powershell:
            raise TtsError(
                "Windows PowerShell 5.1 wasn't found, so the built-in Windows voice can't be used. "
                "Text-only mode still works."
            )
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)
        kwargs = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": self.timeout_seconds if timeout is None else timeout,
            "env": env,
            "check": False,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        command = [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ]
        try:
            return self._runner(command, **kwargs)
        except subprocess.TimeoutExpired:
            raise TtsError(
                "Windows built-in speech took too long and was stopped. "
                "The reply can still be shown as text."
            ) from None
        except FileNotFoundError:
            raise TtsError(
                "Windows PowerShell 5.1 couldn't be started, so the built-in voice is unavailable. "
                "Text-only mode still works."
            ) from None
        except OSError as error:
            raise TtsError(
                f"Windows built-in speech couldn't start ({error}). Text-only mode still works."
            ) from None

    def list_voices(self) -> list[str]:
        if self._voices_cache is not None:
            return list(self._voices_cache)
        completed = self._run_script(_LIST_VOICES_SCRIPT, timeout=30.0)
        if completed.returncode != 0:
            summary = _summary_from_output(completed.stderr or "", completed.stdout or "", completed.returncode)
            raise TtsError(
                f"Windows built-in speech couldn't list its installed voices ({summary}). "
                "Text-only mode still works."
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

        text_file: Path | None = None
        try:
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    suffix=".txt",
                    prefix="jiya_tts_text_",
                    delete=False,
                ) as handle:
                    handle.write(clean_text)
                    text_file = Path(handle.name)
            except OSError as error:
                raise TtsError(f"Couldn't prepare the text for Windows speech: {error}") from None

            completed = self._run_script(
                _SYNTHESIZE_SCRIPT,
                {
                    "JIYA_TTS_TEXT_FILE": str(text_file),
                    "JIYA_TTS_OUTPUT_WAV": str(output_path.resolve()),
                    "JIYA_TTS_VOICE": (voice_id or "").strip(),
                    "JIYA_TTS_RATE": str(sapi_rate_for_speed(speed)),
                },
            )
            if completed.returncode != 0:
                summary = _summary_from_output(completed.stderr or "", completed.stdout or "", completed.returncode)
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise TtsError(
                    f"Windows built-in speech couldn't generate audio ({summary}). "
                    "The reply can still be shown as text."
                )

            chosen_voice = ""
            for raw_line in (completed.stdout or "").splitlines():
                line = raw_line.lstrip("\ufeff").strip()
                if line.startswith("VOICE="):
                    chosen_voice = line[len("VOICE="):].strip()
            resolved_voice = chosen_voice or (voice_id or "").strip() or "Windows default voice"

            try:
                with wave.open(str(output_path), "rb") as wav_file:
                    frames = wav_file.getnframes()
                    frame_rate = wav_file.getframerate()
            except (OSError, EOFError, wave.Error):
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise TtsError(
                    "Windows speech finished, but it didn't create a readable WAV file. "
                    "The reply can still be shown as text."
                ) from None
            if frames <= 0 or frame_rate <= 0:
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise TtsError(
                    "Windows speech created an empty audio file. The reply can still be shown as text."
                )
            return TtsSynthesis(
                provider=self.provider_name,
                voice_id=resolved_voice,
                audio_path=output_path,
                duration_seconds=round(frames / frame_rate, 2),
            )
        finally:
            if text_file is not None:
                try:
                    text_file.unlink(missing_ok=True)
                except OSError:
                    pass

    def __repr__(self) -> str:
        return f"WindowsSapiTts(timeout_seconds={self.timeout_seconds!r})"
