"""System health check (--doctor / /doctor), inspired by VoiceOS."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import AppConfig, ConfigError, build_environ, load_config
from .providers import create_provider
from .speech import SpeechGateway


@dataclass(frozen=True)
class DoctorCheck:
    name: str
    status: str  # "PASS" | "WARN" | "FAIL"
    detail: str


def run_doctor(config_path: str | Path | None = None) -> tuple[list[DoctorCheck], int]:
    """Run non-destructive environment and subsystem checks.

    Returns (checks, exit_code) where exit_code is 1 if any check failed.
    """
    checks: list[DoctorCheck] = []

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    checks.append(
        DoctorCheck(
            "Python",
            "PASS" if sys.version_info >= (3, 10) else "FAIL",
            f"Python {py_ver} ({sys.executable})",
        )
    )

    config: AppConfig | None = None
    try:
        config = load_config(config_path)
        checks.append(DoctorCheck("Config", "PASS", f"Loaded {config.source_path}"))
    except ConfigError as error:
        checks.append(DoctorCheck("Config", "FAIL", str(error)))
        return checks, 1

    # Disk space check
    try:
        usage = shutil.disk_usage(config.root)
        free_gb = usage.free / (1024 ** 3)
        status = "PASS" if free_gb >= 1.0 else "WARN"
        checks.append(DoctorCheck("Disk space", status, f"{free_gb:.1f} GB free in {config.root}"))
    except OSError as error:
        checks.append(DoctorCheck("Disk space", "WARN", f"Could not inspect disk space: {error}"))

    # Memory DB folder check
    db_dir = config.memory.database_path.parent
    try:
        db_dir.mkdir(parents=True, exist_ok=True)
        checks.append(DoctorCheck("Memory DB", "PASS", f"Ready at {config.memory.database_path}"))
    except OSError as error:
        checks.append(DoctorCheck("Memory DB", "FAIL", f"Cannot access {db_dir}: {error}"))

    # Provider / API key check
    env = build_environ(config.root)
    provider = create_provider(config, environ=env)
    if config.llm.provider == "openrouter" and not provider.is_remote:
        checks.append(
            DoctorCheck(
                "LLM Provider",
                "WARN",
                f"{provider.display_name} — {config.llm.api_key_env} not set in .env (Demo fallback active)",
            )
        )
    else:
        checks.append(DoctorCheck("LLM Provider", "PASS", provider.display_name))

    # Speech (TTS & STT)
    speech = SpeechGateway(config.speech).status()
    if speech.tts_available:
        checks.append(
            DoctorCheck(
                "Voice Output (TTS)",
                "PASS",
                f"{speech.tts_provider} (voice: {speech.voice_id or speech.default_voice_label})",
            )
        )
    else:
        checks.append(DoctorCheck("Voice Output (TTS)", "WARN", speech.reason))

    if speech.stt_available:
        checks.append(
            DoctorCheck(
                "Voice Input (STT)",
                "PASS",
                f"{speech.stt_provider} push-to-talk (/listen / F2, up to {speech.max_listen_seconds:g}s)",
            )
        )
    else:
        checks.append(DoctorCheck("Voice Input (STT)", "WARN", speech.stt_reason))

    # Desktop GUI (tkinter + Pillow)
    try:
        import tkinter  # noqa: F401

        tk_ok = True
    except Exception:
        tk_ok = False
    try:
        from PIL import Image, ImageTk  # noqa: F401

        pil_ok = True
    except Exception:
        pil_ok = False

    if tk_ok and pil_ok:
        checks.append(DoctorCheck("Desktop GUI", "PASS", "tkinter + Pillow ready"))
    elif tk_ok:
        checks.append(DoctorCheck("Desktop GUI", "PASS", "tkinter ready (Pillow optional)"))
    else:
        checks.append(DoctorCheck("Desktop GUI", "WARN", "tkinter unavailable; use --terminal or --web"))

    # Web Avatar GUI
    web_index = config.root / "web" / "index.html"
    if web_index.is_file():
        checks.append(DoctorCheck("Web Avatar GUI", "PASS", f"Ready at {web_index.parent}"))
    else:
        checks.append(DoctorCheck("Web Avatar GUI", "WARN", f"Not found at {web_index}"))

    exit_code = 1 if any(c.status == "FAIL" for c in checks) else 0
    return checks, exit_code


def format_doctor_report(checks: list[DoctorCheck]) -> str:
    lines = ["Jiya System Doctor:"]
    for check in checks:
        lines.append(f"  [{check.status}] {check.name}: {check.detail}")
    return "\n".join(lines)
