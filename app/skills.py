"""Safe, explicit local and on-request skills using only the standard library.

Skills never run in the background, never execute arbitrary shell commands,
and run the privacy filter before sending any query to a browser or Wikipedia.
"""

from __future__ import annotations

import ast
import json
import operator
import os
import platform
import random
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .audit import AuditLog
from .privacy import detect_sensitive

SAFE_SITES: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://en.wikipedia.org",
    "stackoverflow": "https://stackoverflow.com",
}

SAFE_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "edge": ["cmd.exe", "/c", "start", "", "msedge"],
    "microsoft edge": ["cmd.exe", "/c", "start", "", "msedge"],
    "chrome": ["cmd.exe", "/c", "start", "", "chrome"],
    "google chrome": ["cmd.exe", "/c", "start", "", "chrome"],
    "vscode": ["cmd.exe", "/c", "start", "", "code"],
    "vs code": ["cmd.exe", "/c", "start", "", "code"],
    "settings": ["cmd.exe", "/c", "start", "", "ms-settings:"],
    "task manager": ["taskmgr.exe"],
}

_MAX_TIMER_SECONDS = 24 * 60 * 60

_TIMER_RE = re.compile(
    r"^(?:/timer|set\s+(?:a\s+)?timer(?:\s+for)?|timer(?:\s+for)?)\s+"
    r"(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)"
    r"(?:\s+(?:for|called|named)?\s*(.+))?$",
    re.IGNORECASE,
)
_OPEN_RE = re.compile(r"^(?:/open|open)\s+(.+)$", re.IGNORECASE)
_YOUTUBE_RE = re.compile(
    r"^(?:/youtube\s+(.+)|play\s+(.+?)\s+on\s+youtube|youtube\s+(.+))$",
    re.IGNORECASE,
)
_SEARCH_RE = re.compile(
    r"^(?:/search\s+(.+)|(?:web\s+search|search\s+(?:the\s+web\s+)?for|google)\s+(.+))$",
    re.IGNORECASE,
)
_WIKI_RE = re.compile(
    r"^(?:/wiki\s+(.+)|(?:wikipedia|wiki)\s+(?:for\s+)?(.+))$",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"^(?:/time|time|what\s+time\s+is\s+it(?:\s+now)?|what(?:'s|\s+is)\s+the\s+time(?:\s+now)?|current\s+time)\??$",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"^(?:/date|date|what(?:'s|\s+is)\s+(?:the\s+date|today(?:'s)?\s+date)|today(?:'s)?\s+date)\??$",
    re.IGNORECASE,
)
_CALC_RE = re.compile(
    r"^(?:/calc|calc(?:ulate)?|compute|math)\s+(.+)$|^what(?:'s|\s+is)\s+([\d\s\.\+\-\*/%\(\)\^]+)\??$",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(
    r"^(?:what(?:'s|\s+is)\s+)?(\d+(?:\.\d+)?)\s*%\s+of\s+(\d+(?:\.\d+)?)\??$",
    re.IGNORECASE,
)
_CONVERT_RE = re.compile(
    r"^(?:/convert|convert)\s+(-?\d+(?:\.\d+)?)\s*([a-zA-Z°]+)\s+(?:to|in|into)\s+([a-zA-Z°]+)\??$",
    re.IGNORECASE,
)
_WEATHER_RE = re.compile(
    r"^(?:/weather(?:\s+(.+))?|(?:what(?:'s|\s+is)\s+the\s+)?weather(?:\s+(?:in|for|at)\s+(.+))?)\??$",
    re.IGNORECASE,
)
_ROLL_RE = re.compile(r"^(?:/roll|roll(?:\s+a)?)\s+(?:die|dice|d(\d+))\.?$", re.IGNORECASE)

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

_JOKES = (
    "Why did the programmer quit their job? Because they didn't get arrays!",
    "Why do Java developers wear glasses? Because they don't C sharp.",
    "I tried to catch some fog earlier. I mist.",
    "Why did the computer go to the doctor? Because it caught a byte!",
    "What do you call a fake noodle? An impasta!",
    "Why are stars so good at school? They're always bright!",
)

# Unit conversion factors to a base unit per category.
_LENGTH_TO_M = {
    "m": 1.0, "meter": 1.0, "meters": 1.0,
    "km": 1000.0, "kilometer": 1000.0, "kilometers": 1000.0,
    "cm": 0.01, "mm": 0.001,
    "mi": 1609.344, "mile": 1609.344, "miles": 1609.344,
    "ft": 0.3048, "foot": 0.3048, "feet": 0.3048,
    "in": 0.0254, "inch": 0.0254, "inches": 0.0254,
}
_MASS_TO_KG = {
    "kg": 1.0, "kilogram": 1.0, "kilograms": 1.0,
    "g": 0.001, "gram": 0.001, "grams": 0.001,
    "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237,
    "oz": 0.028349523125, "ounce": 0.028349523125, "ounces": 0.028349523125,
}
_TIME_TO_S = {
    "s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0,
    "min": 60.0, "mins": 60.0, "minute": 60.0, "minutes": 60.0,
    "h": 3600.0, "hr": 3600.0, "hour": 3600.0, "hours": 3600.0,
    "d": 86400.0, "day": 86400.0, "days": 86400.0,
}


def safe_eval_math(expression: str) -> float:
    """Safely evaluate basic arithmetic using AST (no eval, bounded exponents)."""
    cleaned = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    tree = ast.parse(cleaned, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
            return _SAFE_UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent is too large.")
            return float(_SAFE_OPS[type(node.op)](left, right))
        raise ValueError("Only basic numbers and +, -, *, /, %, ** operators are supported.")

    return _eval(tree)


def _format_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def convert_units(amount: float, src: str, dst: str) -> str:
    """Convert between common length, mass, time, and temperature units."""
    s = src.lower().lstrip("°")
    d = dst.lower().lstrip("°")
    if s in {"c", "celsius"} and d in {"f", "fahrenheit"}:
        return f"{_format_number(amount)}°C is {_format_number(amount * 9 / 5 + 32)}°F."
    if s in {"f", "fahrenheit"} and d in {"c", "celsius"}:
        return f"{_format_number(amount)}°F is {_format_number((amount - 32) * 5 / 9)}°C."
    if s in {"c", "celsius"} and d in {"k", "kelvin"}:
        return f"{_format_number(amount)}°C is {_format_number(amount + 273.15)} K."
    if s in {"k", "kelvin"} and d in {"c", "celsius"}:
        return f"{_format_number(amount)} K is {_format_number(amount - 273.15)}°C."
    for table in (_LENGTH_TO_M, _MASS_TO_KG, _TIME_TO_S):
        if s in table and d in table:
            result = amount * table[s] / table[d]
            return f"{_format_number(amount)} {src} is {_format_number(result)} {dst}."
    raise ValueError(f"I don't know how to convert '{src}' to '{dst}' yet.")


def _default_weather_fetcher(location: str) -> str:
    loc = urllib.parse.quote(location.strip(), safe="") if location.strip() else ""
    url = f"https://wttr.in/{loc}?format=3"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "curl/8.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            text = response.read().decode("utf-8", errors="replace").strip()
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("I couldn't reach the weather service right now. Check your internet connection.") from None
    if not text:
        raise RuntimeError("The weather service returned an empty answer.")
    return text


def _default_battery_checker() -> str:
    try:
        out = subprocess.check_output(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-Command",
                "$b = Get-CimInstance Win32_Battery; if ($b) { \"$($b.EstimatedChargeRemaining)%|$($b.BatteryStatus)\" } else { 'NONE' }",
            ],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "I couldn't check the battery status right now."
    if not out or out == "NONE":
        return "No battery detected (this PC appears to be plugged into desktop power)."
    percent, _, status_code = out.partition("|")
    charging = "charging" if status_code in {"2", "6", "7", "8", "9"} else "on battery"
    return f"Battery is at {percent}% ({charging})."


def _default_screenshot_taker(output_dir: Path) -> Path:
    try:
        from PIL import ImageGrab
    except ImportError:
        raise RuntimeError("Pillow is required for screenshots.") from None
    target_dir = Path(output_dir) / "screenshots"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = target_dir / f"screenshot_{stamp}.png"
    image = ImageGrab.grab()
    image.save(dest, format="PNG")
    return dest


def _default_volume_controller(action: str) -> str:
    key_codes = {"up": 175, "down": 174, "mute": 173}
    code = key_codes.get(action)
    if code is None:
        raise ValueError(f"Unsupported volume action: {action}")
    repeats = 3 if action in {"up", "down"} else 1
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        + " ".join(f"$ws.SendKeys([char]{code});" for _ in range(repeats))
    )
    subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", script],
        check=True,
        timeout=5,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if action == "up":
        return "Turned volume up."
    if action == "down":
        return "Turned volume down."
    return "Toggled volume mute."


def _default_clipboard_reader() -> str:
    return subprocess.check_output(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        text=True,
        timeout=5,
        stderr=subprocess.DEVNULL,
    )


def _default_clipboard_writer(text: str) -> None:
    subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
        input=text,
        text=True,
        check=True,
        timeout=5,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@dataclass(frozen=True)
class SkillResult:
    text: str
    speak_text: str | None = None


@dataclass
class _ActiveTimer:
    timer_id: int
    label: str
    duration_seconds: float
    handle: threading.Timer


class TimerManager:
    """Thread-safe manager for one-shot reminder timers."""

    def __init__(self, notify: Callable[[str], None] | None = None):
        self._notify = notify
        self._lock = threading.Lock()
        self._next_id = 1
        self._timers: dict[int, _ActiveTimer] = {}

    def set_notifier(self, notify: Callable[[str], None] | None) -> None:
        with self._lock:
            self._notify = notify

    def start(self, duration_seconds: float, label: str = "") -> int:
        clean_label = label.strip() or "timer"
        with self._lock:
            timer_id = self._next_id
            self._next_id += 1
            handle = threading.Timer(duration_seconds, self._fire, args=(timer_id,))
            handle.daemon = True
            self._timers[timer_id] = _ActiveTimer(
                timer_id=timer_id,
                label=clean_label,
                duration_seconds=duration_seconds,
                handle=handle,
            )
        handle.start()
        return timer_id

    def _fire(self, timer_id: int) -> None:
        with self._lock:
            item = self._timers.pop(timer_id, None)
            notify = self._notify
        if item is None or notify is None:
            return
        label = item.label if item.label != "timer" else f"#{item.timer_id}"
        try:
            notify(f"Timer done: {label}!")
        except Exception:
            pass

    def list_active(self) -> list[tuple[int, str, float]]:
        with self._lock:
            return [
                (t.timer_id, t.label, t.duration_seconds)
                for t in self._timers.values()
            ]

    def cancel_all(self) -> int:
        with self._lock:
            items = list(self._timers.values())
            self._timers.clear()
        for item in items:
            item.handle.cancel()
        return len(items)


_FILLER_RE = re.compile(
    r"\b(?:um+|uh+|er+|ah+|you\s+know|i\s+mean)\b[, ]*",
    re.IGNORECASE,
)


def clean_dictation(text: str) -> str:
    """Clean raw speech/text into tidy, ready-to-paste prose (VoiceOS Dictation mode)."""
    raw = (text or "").strip()
    if not raw:
        return ""
    cleaned = _FILLER_RE.sub(" ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    if not cleaned:
        return ""
    # Capitalize the first character and any sentence start.
    cleaned = cleaned[0].upper() + cleaned[1:]
    cleaned = re.sub(
        r"([.!?]\s+)([a-z])",
        lambda m: m.group(1) + m.group(2).upper(),
        cleaned,
    )
    if cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def _format_duration(seconds: float) -> str:
    total = int(round(seconds))
    if total >= 3600:
        hours, rem = divmod(total, 3600)
        minutes = rem // 60
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if total >= 60:
        minutes, rem = divmod(total, 60)
        return f"{minutes}m {rem}s" if rem else f"{minutes}m"
    return f"{total}s"


def _default_wiki_fetcher(topic: str) -> str:
    slug = urllib.parse.quote(topic.strip().replace(" ", "_"), safe="")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "JiyaLocalAssistant/1.0 (local Windows client)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise RuntimeError(f"I couldn't find a Wikipedia article for '{topic}'.") from None
        raise RuntimeError(f"Wikipedia returned HTTP {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("I couldn't reach Wikipedia right now. Check your internet connection.") from None
    except json.JSONDecodeError:
        raise RuntimeError("Wikipedia returned an unexpected response.") from None

    extract = (payload.get("extract") or "").strip()
    if not extract:
        raise RuntimeError(f"No short summary was found on Wikipedia for '{topic}'.")
    # Keep spoken answers short and friendly (first 2 sentences, capped).
    sentences = re.split(r"(?<=[.!?])\s+", extract)
    short = " ".join(sentences[:2]).strip()
    if len(short) > 400:
        short = short[:397].rstrip() + "..."
    return short


def _default_url_opener(url: str) -> bool:
    return bool(webbrowser.open(url))


def _default_app_launcher(command: list[str]) -> None:
    subprocess.Popen(command)


class SkillRouter:
    """Matches explicit user commands/phrases to safe local & web skills."""

    def __init__(
        self,
        *,
        url_opener: Callable[[str], bool] | None = None,
        app_launcher: Callable[[list[str]], None] | None = None,
        wiki_fetcher: Callable[[str], str] | None = None,
        weather_fetcher: Callable[[str], str] | None = None,
        battery_checker: Callable[[], str] | None = None,
        screenshot_taker: Callable[[Path], Path] | None = None,
        volume_controller: Callable[[str], str] | None = None,
        clipboard_reader: Callable[[], str] | None = None,
        clipboard_writer: Callable[[str], None] | None = None,
        output_dir: Path | None = None,
        audit_log: AuditLog | None = None,
        clock: Callable[[], datetime] | None = None,
        timer_notify: Callable[[str], None] | None = None,
        rng: random.Random | None = None,
    ):
        self._open_url = url_opener if url_opener is not None else _default_url_opener
        self._launch_app = app_launcher if app_launcher is not None else _default_app_launcher
        self._fetch_wiki = wiki_fetcher if wiki_fetcher is not None else _default_wiki_fetcher
        self._fetch_weather = weather_fetcher if weather_fetcher is not None else _default_weather_fetcher
        self._check_battery = battery_checker if battery_checker is not None else _default_battery_checker
        self._take_screenshot = screenshot_taker if screenshot_taker is not None else _default_screenshot_taker
        self._control_volume = volume_controller if volume_controller is not None else _default_volume_controller
        self._read_clipboard = clipboard_reader if clipboard_reader is not None else _default_clipboard_reader
        self._write_clipboard = clipboard_writer if clipboard_writer is not None else _default_clipboard_writer
        self._output_dir = Path(output_dir) if output_dir is not None else Path("output")
        self._audit = audit_log
        self._clock = clock if clock is not None else datetime.now
        self._rng = rng if rng is not None else random.Random()
        self._stopwatch_start: float | None = None
        self.timers = TimerManager(notify=timer_notify)

    def _log(self, action: str, detail: str = "", *, outcome: str = "ok") -> None:
        if self._audit is not None:
            self._audit.record(action, detail, outcome=outcome)

    def handle(self, text: str) -> SkillResult | None:
        """Return a SkillResult if text matches a skill, or None to fall through to chat."""
        clean = (text or "").strip()
        if not clean:
            return None
        lowered = clean.lower()

        if _TIME_RE.match(clean):
            now = self._clock()
            reply = f"It's {now.strftime('%I:%M %p').lstrip('0')}."
            return SkillResult(reply, speak_text=reply)

        if _DATE_RE.match(clean):
            now = self._clock()
            reply = f"Today is {now.strftime('%A, %B %d, %Y').replace(' 0', ' ')}."
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/stopwatch", "stopwatch", "start stopwatch"}:
            self._stopwatch_start = time.monotonic()
            reply = "Stopwatch started! Say 'stop stopwatch' when you're done."
            return SkillResult(reply, speak_text=reply)

        if lowered in {"stop stopwatch", "check stopwatch", "lap"}:
            if self._stopwatch_start is None:
                reply = "No stopwatch is running. Say 'start stopwatch' to begin."
                return SkillResult(reply, speak_text=reply)
            elapsed = time.monotonic() - self._stopwatch_start
            if lowered == "stop stopwatch":
                self._stopwatch_start = None
                reply = f"Stopwatch stopped at {_format_duration(elapsed)} ({elapsed:.1f}s)."
            else:
                reply = f"Stopwatch is at {_format_duration(elapsed)} ({elapsed:.1f}s)."
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/coin", "flip a coin", "toss a coin", "coin flip"}:
            side = self._rng.choice(["Heads", "Tails"])
            reply = f"It's {side}!"
            return SkillResult(reply, speak_text=reply)

        roll_match = _ROLL_RE.match(clean)
        if roll_match:
            sides = int(roll_match.group(1) or 6)
            if sides < 2 or sides > 1000:
                reply = "Pick a die size between 2 and 1000 sides."
                return SkillResult(reply, speak_text=reply)
            rolled = self._rng.randint(1, sides)
            reply = f"You rolled a {rolled} (d{sides})."
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/joke", "tell me a joke", "tell a joke", "joke"}:
            joke = self._rng.choice(_JOKES)
            return SkillResult(joke, speak_text=joke)

        if lowered in {"/battery", "battery", "battery level", "battery status"}:
            reply = self._check_battery()
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/sysinfo", "system info", "system status", "disk space", "check disk"}:
            usage = shutil.disk_usage(self._output_dir if self._output_dir.exists() else Path("."))
            free_gb = usage.free / (1024 ** 3)
            total_gb = usage.total / (1024 ** 3)
            reply = (
                f"System: {platform.system()} {platform.release()} | "
                f"Python {platform.python_version()} | "
                f"Disk: {free_gb:.1f} GB free of {total_gb:.1f} GB."
            )
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/screenshot", "screenshot", "take a screenshot", "take screenshot"}:
            try:
                saved = self._take_screenshot(self._output_dir)
            except Exception as error:
                self._log("screenshot", str(error), outcome="error")
                reply = f"I couldn't take a screenshot: {error}"
                return SkillResult(reply, speak_text=reply)
            self._log("screenshot", str(saved))
            reply = f"Saved screenshot to {saved}."
            return SkillResult(reply, speak_text="Screenshot saved locally.")

        if lowered in {"volume up", "turn volume up", "louder", "/vol-up"}:
            try:
                reply = self._control_volume("up")
                self._log("volume", "up")
            except Exception as error:
                self._log("volume", str(error), outcome="error")
                reply = f"I couldn't change the volume: {error}"
            return SkillResult(reply, speak_text=reply)

        if lowered in {"volume down", "turn volume down", "quieter", "/vol-down"}:
            try:
                reply = self._control_volume("down")
                self._log("volume", "down")
            except Exception as error:
                self._log("volume", str(error), outcome="error")
                reply = f"I couldn't change the volume: {error}"
            return SkillResult(reply, speak_text=reply)

        if lowered in {"mute volume", "unmute volume", "toggle mute", "/mute"}:
            try:
                reply = self._control_volume("mute")
                self._log("volume", "mute")
            except Exception as error:
                self._log("volume", str(error), outcome="error")
                reply = f"I couldn't toggle mute: {error}"
            return SkillResult(reply, speak_text=reply)

        if lowered in {"/clipboard", "read clipboard", "what is on my clipboard", "what's on my clipboard"}:
            try:
                clip = (self._read_clipboard() or "").strip()
            except Exception as error:
                reply = f"I couldn't read the clipboard: {error}"
                return SkillResult(reply, speak_text=reply)
            if not clip:
                reply = "Your clipboard is empty."
                return SkillResult(reply, speak_text=reply)
            category = detect_sensitive(clip)
            if category:
                self._log("clipboard_read", f"blocked {category}", outcome="blocked")
                reply = f"Your clipboard looks like it contains {category}, so I won't display or speak it."
                return SkillResult(reply, speak_text="Clipboard contains sensitive data, so I kept it hidden.")
            preview = clip if len(clip) <= 300 else clip[:297].rstrip() + "..."
            self._log("clipboard_read", f"{len(clip)} chars")
            reply = f"Clipboard: {preview}"
            return SkillResult(reply, speak_text=reply)

        if lowered.startswith("copy "):
            to_copy = clean[5:].strip()
            if to_copy:
                category = detect_sensitive(to_copy)
                if category:
                    self._log("clipboard_write", f"blocked {category}", outcome="blocked")
                    reply = f"I won't copy that because it looks like it contains {category}."
                    return SkillResult(reply, speak_text=reply)
                try:
                    self._write_clipboard(to_copy)
                    self._log("clipboard_write", f"{len(to_copy)} chars")
                    reply = f"Copied to clipboard: {to_copy}"
                    return SkillResult(reply, speak_text="Copied to clipboard.")
                except Exception as error:
                    reply = f"I couldn't write to the clipboard: {error}"
                    return SkillResult(reply, speak_text=reply)

        percent_match = _PERCENT_RE.match(clean)
        if percent_match:
            pct = float(percent_match.group(1))
            base = float(percent_match.group(2))
            reply = f"{_format_number(pct)}% of {_format_number(base)} is {_format_number(pct * base / 100.0)}."
            return SkillResult(reply, speak_text=reply)

        calc_match = _CALC_RE.match(clean)
        if calc_match:
            expr = next(g for g in calc_match.groups() if g).strip()
            try:
                value = safe_eval_math(expr)
            except ZeroDivisionError:
                reply = "You can't divide by zero!"
                return SkillResult(reply, speak_text=reply)
            except Exception as error:
                reply = f"I couldn't calculate '{expr}': {error}"
                return SkillResult(reply, speak_text=reply)
            reply = f"{expr} = {_format_number(value)}."
            return SkillResult(reply, speak_text=reply)

        convert_match = _CONVERT_RE.match(clean)
        if convert_match:
            amount = float(convert_match.group(1))
            src = convert_match.group(2)
            dst = convert_match.group(3)
            try:
                reply = convert_units(amount, src, dst)
            except ValueError as error:
                reply = str(error)
            return SkillResult(reply, speak_text=reply)

        weather_match = _WEATHER_RE.match(clean)
        if weather_match:
            location = (weather_match.group(1) or weather_match.group(2) or "").strip()
            if location:
                category = detect_sensitive(location)
                if category:
                    reply = f"I won't look up weather for that because it looks like it contains {category}."
                    return SkillResult(reply, speak_text=reply)
            try:
                report = self._fetch_weather(location)
            except Exception as error:
                reply = str(error)
                return SkillResult(reply, speak_text=reply)
            return SkillResult(report, speak_text=report)

        if lowered in {"/timers", "timers", "list timers", "active timers"}:
            active = self.timers.list_active()
            if not active:
                reply = "You don't have any active timers right now."
                return SkillResult(reply, speak_text=reply)
            lines = ["Active timers:"]
            for timer_id, label, dur in active:
                lines.append(f"  #{timer_id}: {label} ({_format_duration(dur)})")
            return SkillResult("\n".join(lines), speak_text=f"You have {len(active)} active timer(s).")

        if lowered in {"/cancel-timers", "cancel timer", "cancel timers", "stop timers", "clear timers"}:
            count = self.timers.cancel_all()
            reply = f"Cancelled {count} timer(s)." if count else "There were no active timers to cancel."
            return SkillResult(reply, speak_text=reply)

        timer_match = _TIMER_RE.match(clean)
        if timer_match:
            amount = float(timer_match.group(1))
            unit = timer_match.group(2).lower()
            label = (timer_match.group(3) or "").strip()
            multiplier = 1.0
            if unit.startswith("m"):
                multiplier = 60.0
            elif unit.startswith("h"):
                multiplier = 3600.0
            seconds = amount * multiplier
            if seconds <= 0 or seconds > _MAX_TIMER_SECONDS:
                reply = "Please choose a timer duration between 1 second and 24 hours."
                return SkillResult(reply, speak_text=reply)
            timer_id = self.timers.start(seconds, label)
            pretty = _format_duration(seconds)
            if label:
                reply = f"Timer #{timer_id} set for {pretty} ({label})."
            else:
                reply = f"Timer #{timer_id} set for {pretty}."
            return SkillResult(reply, speak_text=reply)

        youtube_match = _YOUTUBE_RE.match(clean)
        if youtube_match:
            query = next(g for g in youtube_match.groups() if g).strip()
            return self._open_search(
                query,
                base_url="https://www.youtube.com/results?search_query=",
                label=f"YouTube search for '{query}'",
            )

        wiki_match = _WIKI_RE.match(clean)
        if wiki_match:
            topic = next(g for g in wiki_match.groups() if g).strip()
            category = detect_sensitive(topic)
            if category:
                reply = (
                    f"I won't search Wikipedia for that because it looks like it contains {category}."
                )
                return SkillResult(reply, speak_text=reply)
            try:
                summary = self._fetch_wiki(topic)
            except Exception as error:
                reply = str(error)
                return SkillResult(reply, speak_text=reply)
            return SkillResult(summary, speak_text=summary)

        search_match = _SEARCH_RE.match(clean)
        if search_match:
            query = next(g for g in search_match.groups() if g).strip()
            return self._open_search(
                query,
                base_url="https://www.google.com/search?q=",
                label=f"web search for '{query}'",
            )

        open_match = _OPEN_RE.match(clean)
        if open_match:
            target = open_match.group(1).strip().lower().rstrip(".!?")
            if target in SAFE_SITES:
                try:
                    self._open_url(SAFE_SITES[target])
                    self._log("open_site", target)
                except Exception as error:
                    self._log("open_site", f"{target}: {error}", outcome="error")
                    reply = f"I couldn't open {target}: {error}"
                    return SkillResult(reply, speak_text=reply)
                reply = f"Opening {target} in your browser."
                return SkillResult(reply, speak_text=reply)
            if target in SAFE_APPS:
                try:
                    self._launch_app(SAFE_APPS[target])
                    self._log("open_app", target)
                except Exception as error:
                    self._log("open_app", f"{target}: {error}", outcome="error")
                    reply = f"I couldn't launch {target}: {error}"
                    return SkillResult(reply, speak_text=reply)
                reply = f"Opening {target}."
                return SkillResult(reply, speak_text=reply)
            allowed = ", ".join(sorted(set(SAFE_SITES) | set(SAFE_APPS)))
            if clean.startswith("/open"):
                reply = f"I can only open these safe apps/sites: {allowed}."
                return SkillResult(reply, speak_text=reply)
            return None

        return None

    def _open_search(self, query: str, *, base_url: str, label: str) -> SkillResult:
        if not query:
            return SkillResult("Please include what you'd like to search for.")
        category = detect_sensitive(query)
        if category:
            reply = f"I won't search for that because it looks like it contains {category}."
            return SkillResult(reply, speak_text=reply)
        url = base_url + urllib.parse.quote_plus(query)
        try:
            self._open_url(url)
        except Exception as error:
            reply = f"I couldn't open your browser for the {label}: {error}"
            return SkillResult(reply, speak_text=reply)
        reply = f"Opening {label} in your browser."
        return SkillResult(reply, speak_text=reply)
