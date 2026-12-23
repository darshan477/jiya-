"""Speech boundary: local TTS/STT engines, playback, and text-only fallback.

TTS engines implement tts_base.TtsAdapter and STT engines implement
stt_base.SttAdapter, while the gateway owns configuration, voice matching,
file retention, playback, push-to-talk listening, and text-only fallback.
"""

from .gateway import (
    MAX_TTS_TEXT_LENGTH,
    SpeechGateway,
    SpeechResult,
    SpeechStatus,
    SpeechUnavailable,
    create_stt_adapter,
    create_tts_adapter,
    format_speech_status_lines,
)
from .stt_base import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    StateCallback,
    SttAdapter,
    SttError,
    SttResult,
)
from .stt_windows import WindowsSapiStt
from .tts_base import TtsAdapter, TtsError, TtsSynthesis
from .tts_kokoro import DEFAULT_KOKORO_VOICE, KokoroTts
from .tts_windows import WindowsSapiTts, sapi_rate_for_speed

__all__ = [
    "DEFAULT_KOKORO_VOICE",
    "LISTEN_STATE_LISTENING",
    "LISTEN_STATE_STARTING",
    "MAX_TTS_TEXT_LENGTH",
    "KokoroTts",
    "SpeechGateway",
    "SpeechResult",
    "SpeechStatus",
    "SpeechUnavailable",
    "StateCallback",
    "SttAdapter",
    "SttError",
    "SttResult",
    "TtsAdapter",
    "TtsError",
    "TtsSynthesis",
    "WindowsSapiStt",
    "WindowsSapiTts",
    "create_stt_adapter",
    "create_tts_adapter",
    "format_speech_status_lines",
    "sapi_rate_for_speed",
]
