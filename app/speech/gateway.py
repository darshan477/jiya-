"""Phase 3 speech gateway: local TTS/STT adapters, playback, and text fallback."""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..config import SpeechSettings
from .stt_base import StateCallback, SttAdapter, SttError, SttResult
from .stt_windows import WindowsSapiStt
from .tts_base import TtsAdapter, TtsError
from .tts_kokoro import KokoroTts
from .tts_windows import WindowsSapiTts


MAX_TTS_TEXT_LENGTH = 1000
_DEFAULT_VOICE_NOTE = "Voice is a generic preset, not a custom-trained Jiya voice."
_DEFAULT_VOICE_LABEL = "default voice"
_STT_OFF_REASON = (
    "Microphone input is off in config/assistant.json (typed input only); "
    "no audio is recorded. Set speech.stt_enabled to true and speech.stt_provider "
    "to 'windows_sapi' to enable /listen push-to-talk."
)


class SpeechUnavailable(RuntimeError):
    """Voice input/output is off or could not be used; text chat still works."""


@dataclass(frozen=True)
class SpeechStatus:
    tts_available: bool
    stt_available: bool
    reason: str
    tts_provider: str = "none"
    voice_id: str = ""
    speed: float = 1.0
    output_folder: Path | None = None
    retain_audio: bool = False
    tts_local: bool = True
    stt_reason: str = _STT_OFF_REASON
    voice_note: str = _DEFAULT_VOICE_NOTE
    default_voice_label: str = _DEFAULT_VOICE_LABEL
    stt_provider: str = "none"
    stt_local: bool = True
    max_listen_seconds: float = 8.0


@dataclass(frozen=True)
class SpeechResult:
    provider: str
    voice_id: str
    duration_seconds: float
    played: bool
    retained: bool
    audio_path: Path | None


def create_tts_adapter(settings: SpeechSettings) -> TtsAdapter | None:
    """Build the configured TTS engine. Add new engines here behind TtsAdapter."""
    provider = settings.tts_provider.strip().lower()
    if provider == "none":
        return None
    if provider == "windows_sapi":
        return WindowsSapiTts()
    if provider == "kokoro":
        return KokoroTts()
    raise TtsError(
        f"Unknown TTS provider '{settings.tts_provider}'. Use 'kokoro', 'windows_sapi', or 'none'."
    )


def create_stt_adapter(settings: SpeechSettings) -> SttAdapter | None:
    """Build the configured STT engine. Add new engines here behind SttAdapter."""
    provider = settings.stt_provider.strip().lower()
    if provider == "none":
        return None
    if provider == "windows_sapi":
        return WindowsSapiStt(max_listen_seconds=settings.max_listen_seconds)
    raise SttError(
        f"Unknown STT provider '{settings.stt_provider}'. Use 'windows_sapi' or 'none'."
    )


def _play_wave_file(path: Path) -> None:
    """Play a WAV file on the default Windows audio output (no recording)."""
    try:
        import winsound
    except ImportError:
        raise TtsError(
            "Windows audio playback isn't available in this Python build. "
            "The reply will stay as text."
        ) from None
    try:
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    except Exception as error:
        raise TtsError(
            f"Windows couldn't play audio on the default speaker ({error}). "
            "Check that speakers or headphones are connected and volume is up."
        ) from None


def format_speech_status_lines(status: SpeechStatus) -> list[str]:
    """Human-readable status shared by the startup banner, /status, and --say."""
    if status.tts_available:
        voice = status.voice_id or status.default_voice_label
        lines = [
            f"TTS: on - {status.tts_provider} (local), voice: {voice}, speed: {status.speed:g}",
            "     Audio is generated locally on this PC and is never sent online.",
            f"     {status.voice_note}",
        ]
        if status.retain_audio and status.output_folder is not None:
            lines.append(f"     Generated WAVs are kept in: {status.output_folder}")
        else:
            lines.append("     Temporary WAVs are deleted after playback (retain_audio is false).")
    else:
        lines = [f"TTS: text-only - {status.reason}"]
    if status.stt_available:
        lines.append(
            f"STT: on (push-to-talk) - {status.stt_provider} (local), "
            f"up to {status.max_listen_seconds:g}s per /listen"
        )
        lines.append(
            "     Microphone opens only when you type /listen; audio is never saved to disk."
        )
    else:
        lines.append(f"STT: off - {status.stt_reason}")
    return lines


class SpeechGateway:
    """Stable boundary between the assistant/CLI and any TTS/STT engine."""

    def __init__(
        self,
        settings: SpeechSettings,
        *,
        adapter: TtsAdapter | None = None,
        stt_adapter: SttAdapter | None = None,
        player: Callable[[Path], None] | None = None,
        force_text_only: bool = False,
    ):
        self.settings = settings
        self._adapter = adapter
        self._stt_adapter = stt_adapter
        self._player = player
        self._force_text_only = force_text_only
        self._status_cache: SpeechStatus | None = None
        self._adapter_built = adapter is not None
        self._stt_adapter_built = stt_adapter is not None

    def _get_adapter(self) -> TtsAdapter | None:
        if not self._adapter_built:
            self._adapter = create_tts_adapter(self.settings)
            self._adapter_built = True
        return self._adapter

    def _get_stt_adapter(self) -> SttAdapter | None:
        if not self._stt_adapter_built:
            self._stt_adapter = create_stt_adapter(self.settings)
            self._stt_adapter_built = True
        return self._stt_adapter

    def _stt_status(self) -> dict[str, object]:
        if not self.settings.stt_enabled:
            return {
                "stt_available": False,
                "stt_reason": _STT_OFF_REASON,
                "stt_provider": "none",
                "stt_local": True,
                "max_listen_seconds": self.settings.max_listen_seconds,
            }
        try:
            stt = self._get_stt_adapter()
        except SttError as error:
            return {
                "stt_available": False,
                "stt_reason": f"Text-only fallback: {error}",
                "stt_provider": self.settings.stt_provider,
                "stt_local": True,
                "max_listen_seconds": self.settings.max_listen_seconds,
            }
        if stt is None:
            return {
                "stt_available": False,
                "stt_reason": (
                    "Text-only fallback: speech.stt_provider is 'none'. "
                    "Set speech.stt_provider to 'windows_sapi' to enable /listen push-to-talk."
                ),
                "stt_provider": "none",
                "stt_local": True,
                "max_listen_seconds": self.settings.max_listen_seconds,
            }
        return {
            "stt_available": True,
            "stt_reason": f"Push-to-talk STT is available via {stt.display_name}. {stt.data_handling}",
            "stt_provider": stt.provider_name,
            "stt_local": stt.is_local,
            "max_listen_seconds": self.settings.max_listen_seconds,
        }

    def status(self) -> SpeechStatus:
        if self._status_cache is not None:
            return self._status_cache
        stt_info = self._stt_status()
        if self._force_text_only:
            status = SpeechStatus(
                tts_available=False,
                reason="Voice output was turned off for this run with --no-voice.",
                **stt_info,
            )
            self._status_cache = status
            return status
        if not self.settings.tts_enabled:
            status = SpeechStatus(
                tts_available=False,
                reason=(
                    "Voice output is off in config/assistant.json (text-only fallback). "
                    "Set speech.tts_enabled to true and speech.tts_provider to 'kokoro' "
                    "or 'windows_sapi' to turn it on."
                ),
                **stt_info,
            )
            self._status_cache = status
            return status

        try:
            adapter = self._get_adapter()
        except TtsError as error:
            status = SpeechStatus(
                tts_available=False,
                reason=f"Text-only fallback: {error}",
                **stt_info,
            )
            self._status_cache = status
            return status
        if adapter is None:
            status = SpeechStatus(
                tts_available=False,
                reason=(
                    "Text-only fallback: speech.tts_provider is 'none'. "
                    "Use 'kokoro' or 'windows_sapi' to enable a local voice."
                ),
                **stt_info,
            )
            self._status_cache = status
            return status

        try:
            voices = adapter.list_voices()
        except TtsError as error:
            status = SpeechStatus(
                tts_available=False,
                reason=f"Text-only fallback: {error}",
                tts_provider=adapter.provider_name,
                output_folder=self.settings.output_folder,
                retain_audio=self.settings.retain_audio,
                tts_local=adapter.is_local,
                **stt_info,
            )
            self._status_cache = status
            return status

        if not voices:
            status = SpeechStatus(
                tts_available=False,
                reason=(
                    f"Text-only fallback: {adapter.display_name} reported no usable voices. "
                    "Install or configure a voice for that engine, set speech.voice_id to an "
                    "available voice, or turn tts_enabled off."
                ),
                tts_provider=adapter.provider_name,
                output_folder=self.settings.output_folder,
                retain_audio=self.settings.retain_audio,
                tts_local=adapter.is_local,
                **stt_info,
            )
            self._status_cache = status
            return status

        requested = self.settings.voice_id.strip()
        matched_voice = ""
        if requested:
            for name in voices:
                if name.casefold() == requested.casefold():
                    matched_voice = name
                    break
            if not matched_voice:
                installed = ", ".join(voices)
                default_label = getattr(adapter, "default_voice_label", _DEFAULT_VOICE_LABEL)
                status = SpeechStatus(
                    tts_available=False,
                    reason=(
                        f"Text-only fallback: the configured voice '{requested}' isn't available "
                        f"from {adapter.display_name}. Available voices: {installed}. "
                        "Set speech.voice_id in config/assistant.json to one of those names, "
                        f"leave it blank for the {default_label}, or turn tts_enabled off."
                    ),
                    tts_provider=adapter.provider_name,
                    output_folder=self.settings.output_folder,
                    retain_audio=self.settings.retain_audio,
                    tts_local=adapter.is_local,
                    **stt_info,
                )
                self._status_cache = status
                return status
        # A blank configured voice lets the engine choose its default voice;
        # the actual name is reported by the adapter after synthesis.

        status = SpeechStatus(
            tts_available=True,
            reason=f"Local TTS is available via {adapter.display_name}. {adapter.data_handling}",
            tts_provider=adapter.provider_name,
            voice_id=matched_voice,
            speed=self.settings.speed,
            output_folder=self.settings.output_folder,
            retain_audio=self.settings.retain_audio,
            tts_local=adapter.is_local,
            voice_note=getattr(adapter, "voice_note", _DEFAULT_VOICE_NOTE),
            default_voice_label=getattr(adapter, "default_voice_label", _DEFAULT_VOICE_LABEL),
            **stt_info,
        )
        self._status_cache = status
        return status

    def _new_output_path(self) -> Path:
        folder = Path(self.settings.output_folder)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise SpeechUnavailable(
                f"I couldn't create the audio output folder {folder}: {error}. "
                "Check folder permissions or change speech.output_folder in config/assistant.json."
            ) from None

        if self.settings.retain_audio:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = folder / f"jiya_tts_{stamp}_{uuid.uuid4().hex[:8]}.wav"
            if not path.exists():
                return path
        try:
            handle, raw_path = tempfile.mkstemp(prefix="jiya_tts_tmp_", suffix=".wav", dir=str(folder))
        except OSError as error:
            raise SpeechUnavailable(
                f"I couldn't create a temporary audio file in {folder}: {error}. "
                "Check folder permissions or change speech.output_folder in config/assistant.json."
            ) from None
        os.close(handle)
        return Path(raw_path)

    def speak(self, text: str, *, play: bool = True) -> SpeechResult:
        """Speak text locally. Raises SpeechUnavailable so callers keep text chat."""
        status = self.status()
        if not status.tts_available:
            raise SpeechUnavailable(status.reason)
        clean_text = (text or "").strip()
        if not clean_text:
            raise SpeechUnavailable("There is no text to speak.")
        if len(clean_text) > MAX_TTS_TEXT_LENGTH:
            raise SpeechUnavailable(
                f"That reply is too long to speak ({len(clean_text)} characters; the limit is "
                f"{MAX_TTS_TEXT_LENGTH}). It is still shown as text."
            )

        adapter = self._get_adapter()
        if adapter is None:
            raise SpeechUnavailable("No TTS adapter is configured.")

        output_path = self._new_output_path()
        retained = bool(self.settings.retain_audio)
        try:
            synthesis = adapter.synthesize(
                clean_text,
                output_path,
                voice_id=status.voice_id,
                speed=self.settings.speed,
            )
        except TtsError as error:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SpeechUnavailable(str(error)) from None
        except Exception:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SpeechUnavailable(
                "The configured voice engine had an unexpected problem, so this reply stays text-only. "
                "Check config/assistant.json and try again."
            ) from None

        if synthesis.audio_path != output_path:
            output_path = Path(synthesis.audio_path)
        if not output_path.exists():
            raise SpeechUnavailable(
                "The voice engine reported success but no audio file appeared. The reply stays as text."
            )

        played = False
        if play:
            player = self._player if self._player is not None else _play_wave_file
            try:
                player(output_path)
                played = True
            except TtsError as error:
                if not retained:
                    try:
                        output_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    kept_path = None
                else:
                    kept_path = output_path
                suffix = f" The generated WAV was kept at {kept_path}." if kept_path else ""
                raise SpeechUnavailable(f"{error}{suffix}") from None
            except Exception as error:
                if not retained:
                    try:
                        output_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    kept_path = None
                else:
                    kept_path = output_path
                suffix = f" The generated WAV was kept at {kept_path}." if kept_path else ""
                raise SpeechUnavailable(
                    f"Windows couldn't play the generated audio ({error}).{suffix} "
                    "The reply stays available as text."
                ) from None

        final_path: Path | None = output_path
        if not retained:
            try:
                output_path.unlink(missing_ok=True)
                final_path = None
            except OSError:
                # Keep the path visible if cleanup failed instead of hiding a
                # leftover temporary file.
                final_path = output_path

        return SpeechResult(
            provider=synthesis.provider,
            voice_id=synthesis.voice_id or status.voice_id or status.default_voice_label,
            duration_seconds=synthesis.duration_seconds,
            played=played,
            retained=retained,
            audio_path=final_path,
        )

    def synthesize_wav_bytes(self, text: str) -> bytes:
        """Synthesize text into WAV bytes using the local TTS adapter (for Web GUI)."""
        status = self.status()
        if not status.tts_available:
            raise SpeechUnavailable(status.reason)
        clean_text = (text or "").strip()
        if not clean_text:
            raise SpeechUnavailable("There is no text to speak.")
        if len(clean_text) > MAX_TTS_TEXT_LENGTH:
            raise SpeechUnavailable(
                f"Reply is too long to speak ({len(clean_text)} chars; limit {MAX_TTS_TEXT_LENGTH})."
            )
        adapter = self._get_adapter()
        if adapter is None:
            raise SpeechUnavailable("No TTS adapter is configured.")
        output_path = self._new_output_path()
        try:
            synthesis = adapter.synthesize(
                clean_text,
                output_path,
                voice_id=status.voice_id,
                speed=self.settings.speed,
            )
            wav_path = Path(synthesis.audio_path)
            if not wav_path.exists():
                raise SpeechUnavailable("No audio file was generated.")
            return wav_path.read_bytes()
        except TtsError as error:
            raise SpeechUnavailable(str(error)) from None
        except SpeechUnavailable:
            raise
        except Exception:
            raise SpeechUnavailable("Local voice synthesis failed unexpectedly.") from None
        finally:
            if not self.settings.retain_audio:
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def listen(self, *, state_callback: StateCallback | None = None) -> SttResult:
        """Open the microphone for one push-to-talk window and return the result."""
        status = self.status()
        if not status.stt_available:
            raise SpeechUnavailable(status.stt_reason)
        stt = self._get_stt_adapter()
        if stt is None:
            raise SpeechUnavailable("No STT adapter is configured. Typed chat still works.")
        try:
            return stt.listen(state_callback=state_callback)
        except SttError as error:
            raise SpeechUnavailable(str(error)) from None
        except Exception:
            raise SpeechUnavailable(
                "Windows speech recognition had an unexpected problem. "
                "Typed chat still works; you can also try /listen again."
            ) from None
