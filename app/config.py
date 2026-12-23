"""Load and validate config/assistant.json using only the standard library."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "assistant.json"

_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ALLOWED_PROVIDERS = {"demo", "openrouter", "ollama"}
_ALLOWED_TTS_PROVIDERS = {"none", "windows_sapi", "kokoro"}
_ALLOWED_STT_PROVIDERS = {"none", "windows_sapi"}
_ALLOWED_FREQUENCIES = {"occasional", "rare", "off"}
_ALLOWED_LENGTHS = {"concise", "detailed"}


class ConfigError(ValueError):
    """A configuration problem with a beginner-friendly explanation."""


@dataclass(frozen=True)
class AssistantSettings:
    name: str
    language: str
    style: str
    accent_direction: str
    personality: tuple[str, ...]
    japanese_expressions: tuple[str, ...]
    expression_frequency: str
    default_response_length: str
    allow_romantic_roleplay: bool


@dataclass(frozen=True)
class MemorySettings:
    backend: str
    database_path: Path
    raw_database_path: str
    store_history: bool
    store_sensitive_information: bool
    require_user_control_for_saved_memories: bool


@dataclass(frozen=True)
class SpeechSettings:
    tts_enabled: bool
    tts_provider: str
    voice_id: str
    speed: float
    output_folder: Path
    raw_output_folder: str
    stt_enabled: bool
    stt_provider: str
    push_to_talk: bool
    max_listen_seconds: float
    retain_audio: bool


@dataclass(frozen=True)
class LlmSettings:
    provider: str
    model: str
    api_key_env: str
    base_url: str
    timeout_seconds: float


@dataclass(frozen=True)
class AppConfig:
    root: Path
    source_path: Path
    assistant: AssistantSettings
    memory: MemorySettings
    speech: SpeechSettings
    llm: LlmSettings


def _fail(path: str, problem: str) -> None:
    raise ConfigError(f"config/assistant.json -> {path}: {problem}")


def _mapping(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, "expected an object with named settings.")
    return value


def _text(section: Mapping[str, Any], key: str, path: str) -> str:
    value = section.get(key)
    if not isinstance(value, str) or not value.strip():
        _fail(f"{path}.{key}", "expected a non-empty piece of text.")
    return value.strip()


def _optional_text(section: Mapping[str, Any], key: str, path: str, default: str = "") -> str:
    value = section.get(key, default)
    if not isinstance(value, str):
        _fail(f"{path}.{key}", "expected text.")
    return value.strip()


def _boolean(section: Mapping[str, Any], key: str, path: str) -> bool:
    value = section.get(key)
    if not isinstance(value, bool):
        _fail(f"{path}.{key}", "expected true or false (without quotes).")
    return value


def _text_list(section: Mapping[str, Any], key: str, path: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    value = section.get(key)
    if not isinstance(value, list):
        _fail(f"{path}.{key}", "expected a list of text items inside square brackets.")
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            _fail(f"{path}.{key}[{index}]", "each item must be non-empty text.")
        items.append(item.strip())
    if not items and not allow_empty:
        _fail(f"{path}.{key}", "expected at least one item.")
    return tuple(items)


def _number(
    section: Mapping[str, Any],
    key: str,
    path: str,
    *,
    default: float | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{path}.{key}", "expected a number.")
    number = float(value)
    if minimum is not None and number < minimum:
        _fail(f"{path}.{key}", f"must be at least {minimum}.")
    if maximum is not None and number > maximum:
        _fail(f"{path}.{key}", f"must be at most {maximum}.")
    return number


def _project_root_for(config_path: Path) -> Path:
    resolved = config_path.expanduser().resolve()
    if resolved.parent.name.lower() == "config":
        return resolved.parent.parent
    return resolved.parent


def load_dotenv_file(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE lines from a .env file without changing os.environ."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return values
    except OSError as error:
        raise ConfigError(f"Could not read {path.name}: {error}. Check that the file is readable.") from None

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            raise ConfigError(
                f"{path.name} line {line_number}: expected KEY=VALUE. "
                "Leave a line blank or add # at the start to disable it."
            )
        key, value = line.split("=", 1)
        key = key.strip()
        if not _ENV_NAME_RE.match(key):
            raise ConfigError(f"{path.name} line {line_number}: '{key}' is not a valid variable name.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def build_environ(root: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return process environment values with an optional .env fallback.

    Real environment variables take priority over values in .env. Passing an
    explicit mapping is useful for tests and avoids touching the real process
    environment or reading an unrelated .env file.
    """
    if environ is not None:
        return dict(environ)
    values = load_dotenv_file(Path(root) / ".env")
    values.update(os.environ)
    return values


def save_env_value(env_path: Path, key: str, value: str) -> None:
    """Create or update one KEY=VALUE line in a local .env file."""
    if not _ENV_NAME_RE.match(key):
        raise ConfigError(f"'{key}' is not a valid environment variable name.")
    if not isinstance(value, str) or not value or any(ch.isspace() for ch in value) or "\x00" in value:
        raise ConfigError("The key must be a non-empty value without spaces or line breaks.")
    if any(ch in value for ch in "\r\n"):
        raise ConfigError("The key must be on a single line.")

    env_path = Path(env_path)
    lines: list[str] = []
    if env_path.exists():
        try:
            lines = env_path.read_text(encoding="utf-8-sig").splitlines()
        except OSError as error:
            raise ConfigError(f"Could not read {env_path}: {error}") from None

    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(key)}\s*=")
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if pattern.match(line):
            if not replaced:
                new_lines.append(f"{key}={value}")
                replaced = True
            continue
        new_lines.append(line)
    if not replaced:
        new_lines.append(f"{key}={value}")

    try:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"Could not save {env_path}: {error}. Check folder permissions.") from None


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load and validate the assistant configuration.

    Relative database paths are resolved against the project folder, which is
    the parent of the folder containing assistant.json.
    """
    path = Path(config_path) if config_path is not None else DEFAULT_CONFIG_PATH
    path = path.expanduser()
    if not path.exists():
        raise ConfigError(
            f"I couldn't find {path}. Restore config/assistant.json "
            "(you can copy config/assistant.example.json) and try again."
        )
    if not path.is_file():
        raise ConfigError(f"{path} is not a file. Point --config at a JSON configuration file.")
    try:
        raw_text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ConfigError(f"I couldn't read {path}: {error}. Check file permissions.") from None
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"{path.name} is not valid JSON (line {error.lineno}, column {error.colno}). "
            "Check for missing commas, quotes, or brackets."
        ) from None

    root = _project_root_for(path)
    data = _mapping(raw, "top level")
    for section in ("assistant", "memory", "speech", "llm"):
        if section not in data:
            _fail(section, "this section is missing.")

    assistant_raw = _mapping(data["assistant"], "assistant")
    name = _text(assistant_raw, "name", "assistant")
    language = _text(assistant_raw, "language", "assistant")
    style = _text(assistant_raw, "style", "assistant")
    accent_direction = _optional_text(assistant_raw, "accent_direction", "assistant")
    personality = _text_list(assistant_raw, "personality", "assistant")
    japanese_expressions = _text_list(
        assistant_raw, "japanese_expressions", "assistant", allow_empty=True
    )
    expression_frequency = _text(assistant_raw, "expression_frequency", "assistant").lower()
    if expression_frequency not in _ALLOWED_FREQUENCIES:
        _fail(
            "assistant.expression_frequency",
            "use 'occasional', 'rare', or 'off'.",
        )
    default_response_length = _text(assistant_raw, "default_response_length", "assistant").lower()
    if default_response_length not in _ALLOWED_LENGTHS:
        _fail("assistant.default_response_length", "use 'concise' or 'detailed'.")
    allow_romantic_roleplay = _boolean(assistant_raw, "allow_romantic_roleplay", "assistant")
    if allow_romantic_roleplay:
        _fail(
            "assistant.allow_romantic_roleplay",
            "must be false; romantic or sexual roleplay is not supported.",
        )
    assistant = AssistantSettings(
        name=name,
        language=language,
        style=style,
        accent_direction=accent_direction,
        personality=personality,
        japanese_expressions=japanese_expressions,
        expression_frequency=expression_frequency,
        default_response_length=default_response_length,
        allow_romantic_roleplay=allow_romantic_roleplay,
    )

    memory_raw = _mapping(data["memory"], "memory")
    backend = _text(memory_raw, "backend", "memory").lower()
    if backend != "sqlite":
        _fail("memory.backend", "use 'sqlite'. Other memory backends are not supported.")
    raw_database_path = _text(memory_raw, "database_path", "memory")
    relative_db = Path(raw_database_path)
    if relative_db.is_absolute():
        _fail("memory.database_path", "use a path relative to the project folder, such as data/airi_memory.sqlite3.")
    resolved_root = root.resolve()
    database_path = (resolved_root / relative_db).resolve()
    try:
        database_path.relative_to(resolved_root)
    except ValueError:
        _fail("memory.database_path", "must stay inside the project folder (do not use .. to leave it).")
    store_history = _boolean(memory_raw, "store_history", "memory")
    store_sensitive_information = _boolean(memory_raw, "store_sensitive_information", "memory")
    if store_sensitive_information:
        _fail(
            "memory.store_sensitive_information",
            "must be false; passwords, API keys, card numbers, and medical details are never saved.",
        )
    require_user_control = _boolean(
        memory_raw, "require_user_control_for_saved_memories", "memory"
    )
    memory = MemorySettings(
        backend=backend,
        database_path=database_path,
        raw_database_path=raw_database_path,
        store_history=store_history,
        store_sensitive_information=store_sensitive_information,
        require_user_control_for_saved_memories=require_user_control,
    )

    speech_raw = _mapping(data["speech"], "speech")
    tts_enabled = _boolean(speech_raw, "tts_enabled", "speech")
    tts_provider = _text(speech_raw, "tts_provider", "speech").lower()
    if tts_provider not in _ALLOWED_TTS_PROVIDERS:
        _fail("speech.tts_provider", "use 'kokoro', 'windows_sapi', or 'none'.")
    if tts_enabled and tts_provider == "none":
        _fail(
            "speech.tts_provider",
            "cannot be 'none' when tts_enabled is true. Use 'kokoro' or 'windows_sapi', or set tts_enabled to false.",
        )
    voice_id = _optional_text(speech_raw, "voice_id", "speech")
    speed = _number(speech_raw, "speed", "speech", minimum=0.5, maximum=2.0)
    raw_output_folder = (
        _optional_text(speech_raw, "output_folder", "speech", default="output") or "output"
    )
    relative_output = Path(raw_output_folder)
    if relative_output.is_absolute():
        _fail(
            "speech.output_folder",
            "use a path relative to the project folder, such as output.",
        )
    output_folder = (resolved_root / relative_output).resolve()
    try:
        output_folder.relative_to(resolved_root)
    except ValueError:
        _fail(
            "speech.output_folder",
            "must stay inside the project folder (do not use .. to leave it).",
        )
    stt_enabled = _boolean(speech_raw, "stt_enabled", "speech")
    stt_provider = _optional_text(speech_raw, "stt_provider", "speech", default="none").lower() or "none"
    if stt_provider not in _ALLOWED_STT_PROVIDERS:
        _fail("speech.stt_provider", "use 'windows_sapi' (the built-in Windows recognizer) or 'none'.")
    if stt_enabled and stt_provider == "none":
        _fail(
            "speech.stt_provider",
            "cannot be 'none' when stt_enabled is true. Use 'windows_sapi', or set stt_enabled to false.",
        )
    push_to_talk = _boolean(speech_raw, "push_to_talk", "speech")
    if stt_enabled and not push_to_talk:
        _fail(
            "speech.push_to_talk",
            "must be true when stt_enabled is true. Jiya only listens after you type /listen "
            "(push-to-talk); it never listens in the background.",
        )
    max_listen_seconds = _number(
        speech_raw,
        "max_listen_seconds",
        "speech",
        default=8,
        minimum=1,
        maximum=30,
    )
    retain_audio = _boolean(speech_raw, "retain_audio", "speech")
    speech = SpeechSettings(
        tts_enabled=tts_enabled,
        tts_provider=tts_provider,
        voice_id=voice_id,
        speed=speed,
        output_folder=output_folder,
        raw_output_folder=raw_output_folder,
        stt_enabled=stt_enabled,
        stt_provider=stt_provider,
        push_to_talk=push_to_talk,
        max_listen_seconds=max_listen_seconds,
        retain_audio=retain_audio,
    )

    llm_raw = _mapping(data["llm"], "llm")
    provider = _text(llm_raw, "provider", "llm").lower()
    if provider not in _ALLOWED_PROVIDERS:
        _fail("llm.provider", "use 'demo', 'openrouter', or 'ollama'.")
    model = _optional_text(llm_raw, "model", "llm")
    if provider == "openrouter" and not model:
        _fail("llm.model", "OpenRouter needs a model name, such as openrouter/free.")
    if provider == "ollama" and not model:
        _fail("llm.model", "Ollama needs a model name, such as llama3.2:1b.")
    api_key_env = _text(llm_raw, "api_key_env", "llm")
    if not _ENV_NAME_RE.match(api_key_env):
        _fail("llm.api_key_env", "use a valid environment variable name such as OPENROUTER_API_KEY.")
    default_url = "https://openrouter.ai/api/v1/chat/completions"
    base_url = _optional_text(llm_raw, "base_url", "llm", default_url) or default_url
    if not (base_url.startswith("https://") or base_url.startswith("http://localhost") or base_url.startswith("http://127.0.0.1")):
        _fail("llm.base_url", "use an https:// address (http://localhost is allowed for local testing).")
    timeout_seconds = _number(
        llm_raw,
        "timeout_seconds",
        "llm",
        default=60,
        minimum=5,
        maximum=180,
    )
    llm = LlmSettings(
        provider=provider,
        model=model,
        api_key_env=api_key_env,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
    )

    return AppConfig(
        root=resolved_root,
        source_path=path.expanduser().resolve(),
        assistant=assistant,
        memory=memory,
        speech=speech,
        llm=llm,
    )
