"""Desktop GUI for Jiya using only the Python standard library (tkinter).

Styled with a starry midnight-navy and ice-cyan palette inspired by the user's
anime avatar video. Features:
- Animated anime avatar (jiya.gif) with dynamic state-glow border:
  idle (midnight blue), thinking (sky blue), listening (coral rose),
  speaking (ice cyan).
- Header bar with live provider/local/cloud, TTS, and Mic badges.
- Quick-action chip bar (Time, Date, Memories, Mute, Float, Status).
- Responsive worker threads for chat, local TTS playback, and push-to-talk
  STT listening (F2 or Mic button).
- Floating, draggable, always-on-top mini avatar mode (right-click or
  double-click to toggle back).
- Safe shutdown that cancels pending timers and animation callbacks.
"""

from __future__ import annotations

import math
import queue
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable

from .assistant import Assistant
from .skills import clean_dictation
from .speech import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    SpeechUnavailable,
)

# Starry midnight-navy & ice-cyan palette inspired by the reference video
_BG = "#080d1a"
_HEADER_BG = "#0c1426"
_SURFACE = "#101a30"
_INPUT_BG = "#16233d"
_CHIP_BG = "#162440"
_CHIP_ACTIVE = "#22365e"
_BORDER_IDLE = "#233659"
_BORDER_THINK = "#38bdf8"
_BORDER_SPEAK = "#5eead4"
_BORDER_LISTEN = "#fb7185"
_ACCENT = "#38bdf8"
_ACCENT_ACTIVE = "#7dd3fc"
_ACCENT_TEXT = "#06101f"
_MIC_LISTENING = "#e11d48"
_TEXT = "#eaf2ff"
_MUTED = "#8ba3c7"
_USER_TAG = "#7dd3fc"
_BOT_TAG = "#99f6e4"
_SYS_TAG = "#8ba3c7"


def load_gif_frames(tk_module, path: Path) -> list:
    """Load all animation frames from a GIF file using tk.PhotoImage."""
    frames: list = []
    if not path.is_file():
        return frames
    index = 0
    while True:
        try:
            frame = tk_module.PhotoImage(file=str(path), format=f"gif -index {index}")
        except tk_module.TclError:
            break
        frames.append(frame)
        index += 1
        if index > 500:
            break
    return frames


def _gif_frame_delay_ms(path: Path, default_ms: int = 100) -> int:
    """Read frame delay from GIF metadata if Pillow is available, else default."""
    try:
        from PIL import Image

        with Image.open(path) as img:
            duration = int(img.info.get("duration") or default_ms)
            return max(40, min(500, duration))
    except Exception:
        return default_ms


def load_avatar_sprites(assets_dir: Path, size: tuple[int, int] = (500, 281)) -> dict[str, object]:
    """Load reactive expression sprites (idle, listening, thinking, talking, happy)."""
    sprites: dict[str, object] = {}
    if not assets_dir.is_dir():
        return sprites
    try:
        from PIL import Image, ImageTk
    except ImportError:
        return sprites

    for name in ("idle", "listening", "thinking", "talking", "happy"):
        candidate = assets_dir / f"{name}.jpg"
        if not candidate.is_file():
            continue
        try:
            with Image.open(candidate) as img:
                resized = img.convert("RGB").resize(size, Image.Resampling.LANCZOS)
                sprites[name] = ImageTk.PhotoImage(resized)
        except Exception:
            continue
    return sprites


class JiyaGui:
    """Tkinter desktop window wrapping an Assistant instance."""

    def __init__(
        self,
        assistant: Assistant,
        *,
        avatar_path: Path | None = None,
        migration_note: str | None = None,
        tk_module=None,
    ):
        if tk_module is None:
            import tkinter as tk_mod

            tk_module = tk_mod
        self.tk = tk_module
        self.assistant = assistant
        self.avatar_path = (
            Path(avatar_path)
            if avatar_path is not None
            else assistant.config.root / "jiya.gif"
        )
        self.migration_note = migration_note

        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._busy = False
        self._listening = False
        self._speaking = False
        self._closed = False
        self._always_on_top = False
        self._floating_mode = False
        self._mode = "agent"  # VoiceOS modes: "agent" | "dictation" | "edit"
        self._last_reply_text = ""
        self._voice_muted = not assistant.speech.status().tts_available
        self._drag_origin: tuple[int, int] | None = None
        self._anim_after_id: str | None = None
        self._poll_after_id: str | None = None
        self._wave_after_id: str | None = None
        self._frame_index = 0
        self._wave_tick = 0.0
        self._visual_mode = "idle"
        self._listen_started_at: float | None = None
        self._web_server = None
        self._frame_delay_ms = _gif_frame_delay_ms(self.avatar_path)

        self.assistant.skills.timers.set_notifier(
            lambda message: self._events.put(("timer", message))
        )

        self.root = self.tk.Tk()
        self.root.title(f"{assistant.name} - Voice OS Companion")
        self.root.configure(bg=_BG)
        self.root.geometry("540x680")
        self.root.minsize(420, 480)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self._sprites = load_avatar_sprites(assistant.config.root / "web" / "assets")
        self._frames = [] if self._sprites else load_gif_frames(self.tk, self.avatar_path)
        self._lip_index = 0
        self._build_ui()
        self._build_context_menu()
        self._bind_events()
        self._post_startup_messages()

        if self._sprites or len(self._frames) > 1:
            self._animate()
        self._animate_waveform()
        self._poll_events()

    def _build_ui(self) -> None:
        tk = self.tk

        # Header bar
        self._header_frame = tk.Frame(self.root, bg=_HEADER_BG, padx=14, pady=8)
        self._header_frame.pack(fill="x")

        title_lbl = tk.Label(
            self._header_frame,
            text=f"✦ {self.assistant.name}",
            font=("Segoe UI", 12, "bold"),
            fg=_BOT_TAG,
            bg=_HEADER_BG,
        )
        title_lbl.pack(side="left")

        mode_label = "CLOUD API" if self.assistant.provider.is_remote else "LOCAL DEMO"
        self._mode_badge = tk.Label(
            self._header_frame,
            text=mode_label,
            font=("Segoe UI", 8, "bold"),
            fg=_ACCENT_TEXT,
            bg=_ACCENT,
            padx=7,
            pady=2,
        )
        self._mode_badge.pack(side="right", padx=(6, 0))

        self._state_badge = tk.Label(
            self._header_frame,
            text="● READY",
            font=("Segoe UI", 8, "bold"),
            fg=_BOT_TAG,
            bg=_SURFACE,
            padx=7,
            pady=2,
        )
        self._state_badge.pack(side="right")

        # Avatar banner with state-glow border
        self._avatar_outer = tk.Frame(self.root, bg=_BORDER_IDLE, padx=2, pady=2)
        self._avatar_outer.pack(padx=14, pady=(10, 8))

        initial_image = self._sprites.get("idle") or (self._frames[0] if self._frames else None)
        if initial_image is not None:
            self._avatar_label = tk.Label(
                self._avatar_outer,
                image=initial_image,
                bg=_BG,
                bd=0,
                cursor="fleur",
            )
        else:
            self._avatar_label = tk.Label(
                self._avatar_outer,
                text=f"✦ {self.assistant.name} ✦",
                font=("Segoe UI", 22, "bold"),
                fg=_BOT_TAG,
                bg=_SURFACE,
                width=24,
                height=5,
                cursor="fleur",
            )
        self._avatar_label.pack()

        # Body (hidden in floating avatar mode)
        self._body_frame = tk.Frame(self.root, bg=_BG)
        self._body_frame.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        # VoiceOS mode bar (Agent / Dictation / Edit)
        mode_row = tk.Frame(self._body_frame, bg=_BG)
        mode_row.pack(fill="x", pady=(0, 6))
        self._mode_buttons: dict[str, object] = {}
        for mode_id, mode_label in (("agent", "Agent"), ("dictation", "Dictation"), ("edit", "Edit")):
            btn = tk.Button(
                mode_row,
                text=mode_label,
                command=lambda m=mode_id: self.set_mode(m),
                bg=_CHIP_BG,
                fg=_MUTED,
                activebackground=_CHIP_ACTIVE,
                activeforeground=_TEXT,
                relief="flat",
                padx=11,
                pady=3,
                font=("Segoe UI", 8, "bold"),
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5))
            self._mode_buttons[mode_id] = btn
        self._refresh_mode_buttons()

        copy_btn = tk.Button(
            mode_row,
            text="Copy Last",
            command=self._copy_last_reply,
            bg=_CHIP_BG,
            fg=_MUTED,
            activebackground=_CHIP_ACTIVE,
            activeforeground=_TEXT,
            relief="flat",
            padx=9,
            pady=3,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        copy_btn.pack(side="right")

        # Status line + live waveform dock
        self._wave_canvas = tk.Canvas(
            self._body_frame,
            height=42,
            bg=_HEADER_BG,
            highlightthickness=1,
            highlightbackground=_BORDER_IDLE,
        )
        self._wave_canvas.pack(fill="x", pady=(0, 6))
        self._wave_bars: list[int] = []
        self._wave_bar_count = 28
        for i in range(self._wave_bar_count):
            bar = self._wave_canvas.create_rectangle(0, 18, 4, 24, fill=_BORDER_IDLE, width=0)
            self._wave_bars.append(bar)

        self._status_var = tk.StringVar(value=self._idle_status_text())
        self._status_label = tk.Label(
            self._body_frame,
            textvariable=self._status_var,
            font=("Segoe UI", 9),
            fg=_MUTED,
            bg=_BG,
            anchor="w",
        )
        self._status_label.pack(fill="x", pady=(0, 6))

        # Input row (packed FIRST with side="bottom" so it is NEVER pushed off-screen)
        input_row = tk.Frame(self._body_frame, bg=_BG)
        input_row.pack(side="bottom", fill="x", pady=(8, 0))

        self._mic_button = tk.Button(
            input_row,
            text="Mic (F2)",
            command=self._on_listen,
            bg=_CHIP_BG,
            fg=_TEXT,
            activebackground=_ACCENT,
            activeforeground=_ACCENT_TEXT,
            relief="flat",
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self._mic_button.pack(side="right")

        self._send_button = tk.Button(
            input_row,
            text="Send",
            command=self._on_send,
            bg=_ACCENT,
            fg=_ACCENT_TEXT,
            activebackground=_ACCENT_ACTIVE,
            activeforeground=_ACCENT_TEXT,
            relief="flat",
            padx=14,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self._send_button.pack(side="right", padx=(0, 6))

        entry_border = tk.Frame(input_row, bg=_BORDER_THINK, padx=1, pady=1)
        entry_border.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._entry = tk.Entry(
            entry_border,
            bg=_INPUT_BG,
            fg=_TEXT,
            insertbackground=_ACCENT,
            font=("Segoe UI", 10),
            relief="flat",
            state="normal",
        )
        self._entry.pack(fill="x", ipady=7, ipadx=6)
        self._entry.bind("<Button-1>", lambda _e: self._entry.focus_set())
        self.root.after(150, self._entry.focus_force)

        # Quick-action chip bar (also pinned above input row)
        chip_row = tk.Frame(self._body_frame, bg=_BG)
        chip_row.pack(side="bottom", fill="x", pady=(8, 0))

        chips = [
            ("Time", lambda: self._submit_text("/time")),
            ("Date", lambda: self._submit_text("/date")),
            ("Memories", lambda: self._submit_text("/memory")),
            ("Status", lambda: self._submit_text("/status")),
            ("Mute", self.toggle_mute),
            ("Float", self.toggle_floating_mode),
            ("Web UI", self.open_web_gui),
        ]
        self._mute_chip = None
        for label, command in chips:
            btn = tk.Button(
                chip_row,
                text=label,
                command=command,
                bg=_CHIP_BG,
                fg=_TEXT,
                activebackground=_CHIP_ACTIVE,
                activeforeground=_TEXT,
                relief="flat",
                padx=9,
                pady=3,
                font=("Segoe UI", 8),
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5))
            if label == "Mute":
                self._mute_chip = btn
        self._refresh_mute_chip()

        # Scrollable chat transcript inside subtle border (expands into remaining space)
        chat_border = tk.Frame(self._body_frame, bg=_BORDER_IDLE, padx=1, pady=1)
        chat_border.pack(fill="both", expand=True)
        chat_container = tk.Frame(chat_border, bg=_SURFACE)
        chat_container.pack(fill="both", expand=True)

        self._chat_text = tk.Text(
            chat_container,
            wrap="word",
            state="disabled",
            bg=_SURFACE,
            fg=_TEXT,
            font=("Segoe UI", 10),
            relief="flat",
            padx=12,
            pady=10,
            insertbackground=_TEXT,
            selectbackground="#284673",
        )
        scrollbar = tk.Scrollbar(chat_container, command=self._chat_text.yview, bg=_SURFACE)
        self._chat_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self._chat_text.pack(side="left", fill="both", expand=True)

        self._chat_text.tag_configure("user", foreground=_USER_TAG, font=("Segoe UI", 10, "bold"))
        self._chat_text.tag_configure("bot", foreground=_BOT_TAG, font=("Segoe UI", 10, "bold"))
        self._chat_text.tag_configure("system", foreground=_SYS_TAG, font=("Segoe UI", 9, "italic"))
        self._chat_text.tag_configure("time", foreground="#5d7496", font=("Segoe UI", 8))
        self._chat_text.tag_configure("body", foreground=_TEXT, font=("Segoe UI", 10))

    def _build_context_menu(self) -> None:
        tk = self.tk
        self._menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=_SURFACE,
            fg=_TEXT,
            activebackground=_ACCENT,
            activeforeground=_ACCENT_TEXT,
        )
        self._menu.add_command(label="Listen (F2)", command=self._on_listen)
        self._menu.add_separator()
        self._menu.add_command(label="Mode: Agent", command=lambda: self.set_mode("agent"))
        self._menu.add_command(label="Mode: Dictation (clean + copy)", command=lambda: self.set_mode("dictation"))
        self._menu.add_command(label="Mode: Edit (rewrite + copy)", command=lambda: self.set_mode("edit"))
        self._menu.add_separator()
        self._menu.add_command(label="Copy Last Reply", command=self._copy_last_reply)
        self._menu.add_command(label="Open Web Avatar (port 8080)", command=self.open_web_gui)
        self._menu.add_command(label="Toggle Always on Top", command=self.toggle_always_on_top)
        self._menu.add_command(label="Toggle Floating Avatar Mode", command=self.toggle_floating_mode)
        self._menu.add_command(label="Toggle Voice Reply Mute", command=self.toggle_mute)
        self._menu.add_separator()
        self._menu.add_command(label="Show Status", command=lambda: self._submit_text("/status"))
        self._menu.add_command(label="Show Memories", command=lambda: self._submit_text("/memory"))
        self._menu.add_command(label="Show Help", command=lambda: self._submit_text("/help"))
        self._menu.add_separator()
        self._menu.add_command(label="Exit", command=self.close)

    def _bind_events(self) -> None:
        self._entry.bind("<Return>", lambda _e: self._on_send())
        self.root.bind("<F2>", lambda _e: self._on_listen())
        self.root.bind("<Button-3>", self._show_context_menu)
        self._avatar_label.bind("<Button-3>", self._show_context_menu)
        self._avatar_label.bind("<ButtonPress-1>", self._on_drag_start)
        self._avatar_label.bind("<B1-Motion>", self._on_drag_motion)
        self._avatar_label.bind("<Double-Button-1>", lambda _e: self.toggle_floating_mode())

    def _show_context_menu(self, event) -> None:
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _on_drag_start(self, event) -> None:
        self._drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag_motion(self, event) -> None:
        if not self._floating_mode or self._drag_origin is None:
            return
        x = event.x_root - self._drag_origin[0]
        y = event.y_root - self._drag_origin[1]
        self.root.geometry(f"+{x}+{y}")

    def _set_avatar_state(self, mode: str) -> None:
        self._visual_mode = mode if mode in {"idle", "thinking", "speaking", "listening", "happy"} else "idle"
        if self._visual_mode == "listening":
            self._avatar_outer.configure(bg=_BORDER_LISTEN)
            self._state_badge.configure(text="● LISTENING", fg=_BORDER_LISTEN)
            self._wave_canvas.configure(highlightbackground=_BORDER_LISTEN)
            if self._listen_started_at is None:
                self._listen_started_at = time.monotonic()
        elif self._visual_mode == "speaking":
            self._avatar_outer.configure(bg=_BORDER_SPEAK)
            self._state_badge.configure(text="● SPEAKING", fg=_BORDER_SPEAK)
            self._wave_canvas.configure(highlightbackground=_BORDER_SPEAK)
            self._listen_started_at = None
        elif self._visual_mode == "thinking":
            self._avatar_outer.configure(bg=_BORDER_THINK)
            self._state_badge.configure(text="● THINKING", fg=_BORDER_THINK)
            self._wave_canvas.configure(highlightbackground=_BORDER_THINK)
            self._listen_started_at = None
        elif self._visual_mode == "happy":
            self._avatar_outer.configure(bg=_BORDER_SPEAK)
            self._state_badge.configure(text="● HAPPY", fg=_BORDER_SPEAK)
            self._wave_canvas.configure(highlightbackground=_BORDER_SPEAK)
            self._listen_started_at = None
        else:
            self._avatar_outer.configure(bg=_BORDER_IDLE)
            self._state_badge.configure(text="● READY", fg=_BOT_TAG)
            self._wave_canvas.configure(highlightbackground=_BORDER_IDLE)
            self._listen_started_at = None

        if self._sprites:
            sprite_key = "talking" if self._visual_mode == "speaking" else self._visual_mode
            sprite = self._sprites.get(sprite_key) or self._sprites.get("idle")
            if sprite is not None:
                self._avatar_label.configure(image=sprite)

    def _animate_waveform(self) -> None:
        if self._closed:
            return
        self._wave_tick += 0.24
        width = max(self._wave_canvas.winfo_width(), 320)
        height = 42
        mid = height / 2.0
        n = self._wave_bar_count
        slot = width / n
        bar_w = max(3.0, slot * 0.48)

        mode = self._visual_mode
        if mode == "listening":
            color = _BORDER_LISTEN
            amp_base, amp_var, speed = 7.0, 11.5, 2.2
        elif mode == "speaking":
            color = _BORDER_SPEAK
            amp_base, amp_var, speed = 6.0, 10.0, 1.7
        elif mode == "thinking":
            color = _BORDER_THINK
            amp_base, amp_var, speed = 4.0, 6.5, 1.2
        else:
            color = "#2e4873"
            amp_base, amp_var, speed = 2.0, 2.2, 0.55

        for i, rect_id in enumerate(self._wave_bars):
            center_weight = 1.0 - abs((i / max(n - 1, 1)) - 0.5) * 1.45
            center_weight = max(0.25, center_weight)
            phase = self._wave_tick * speed + i * 0.52
            wave = (math.sin(phase) * 0.65 + math.cos(phase * 1.7 - i * 0.3) * 0.35 + 1.0) * 0.5
            half_h = (amp_base + amp_var * wave) * center_weight
            x0 = i * slot + (slot - bar_w) * 0.5
            x1 = x0 + bar_w
            self._wave_canvas.coords(rect_id, x0, mid - half_h, x1, mid + half_h)
            self._wave_canvas.itemconfigure(rect_id, fill=color)

        if mode == "listening" and self._listen_started_at is not None:
            secs = int(time.monotonic() - self._listen_started_at)
            mins, rem = divmod(secs, 60)
            self._status_var.set(f"LISTENING  {mins}:{rem:02d} — speak now, pause when done...")

        self._wave_after_id = self.root.after(55, self._animate_waveform)

    def set_mode(self, mode: str) -> None:
        if mode not in {"agent", "dictation", "edit"}:
            return
        self._mode = mode
        self._refresh_mode_buttons()
        notes = {
            "agent": "Agent mode: chat, run skills, and use local memory.",
            "dictation": "Dictation mode: speak or type to clean fillers and copy to clipboard.",
            "edit": "Edit mode: speak or type an instruction + text to polish and copy to clipboard.",
        }
        self._append_message("System", notes[mode], "system")
        self._set_idle_status()

    def _refresh_mode_buttons(self) -> None:
        for mode_id, btn in self._mode_buttons.items():
            if mode_id == self._mode:
                btn.configure(bg=_ACCENT, fg=_ACCENT_TEXT)
            else:
                btn.configure(bg=_CHIP_BG, fg=_MUTED)

    def _copy_to_clipboard(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            pass

    def _copy_last_reply(self) -> None:
        if not self._last_reply_text:
            self._append_message("System", "No reply to copy yet.", "system")
            return
        self._copy_to_clipboard(self._last_reply_text)
        self._append_message("System", "Copied last reply to clipboard.", "system")

    def _refresh_mute_chip(self) -> None:
        if self._mute_chip is None:
            return
        if self._voice_muted:
            self._mute_chip.configure(text="Muted", fg=_BORDER_LISTEN)
        else:
            self._mute_chip.configure(text="Voice On", fg=_BOT_TAG)

    def open_web_gui(self) -> None:
        from .web import JiyaWebServer

        if self._web_server is None:
            web_root = self.assistant.config.root / "web"
            if not (web_root / "index.html").is_file():
                self._append_message("System", f"Web Avatar files not found in {web_root}.", "system")
                return
            self._web_server = JiyaWebServer(self.assistant, port=8080, web_root=web_root)
            self._web_server.start_background()
        webbrowser.open(self._web_server.url)
        self._append_message("System", f"Opened Web Avatar GUI at {self._web_server.url}", "system")

    def toggle_always_on_top(self) -> None:
        self._always_on_top = not self._always_on_top
        self.root.attributes("-topmost", self._always_on_top)
        state = "on" if self._always_on_top else "off"
        self._append_message("System", f"Always on top: {state}.", "system")

    def toggle_floating_mode(self) -> None:
        self._floating_mode = not self._floating_mode
        if self._floating_mode:
            self._header_frame.pack_forget()
            self._body_frame.pack_forget()
            self._avatar_outer.pack_configure(padx=2, pady=2)
            self.root.overrideredirect(True)
            self.root.attributes("-topmost", True)
            self._always_on_top = True
            self.root.minsize(120, 120)
            self.root.geometry("508x300")
        else:
            self.root.overrideredirect(False)
            self._avatar_outer.pack_forget()
            self._header_frame.pack(fill="x")
            self._avatar_outer.pack(padx=14, pady=(10, 8))
            self._body_frame.pack(fill="both", expand=True, padx=14, pady=(0, 12))
            self.root.minsize(420, 480)
            self.root.geometry("540x680")
            self._entry.focus_set()

    def toggle_mute(self) -> None:
        self._voice_muted = not self._voice_muted
        label = "muted (text-only)" if self._voice_muted else "enabled"
        self._append_message("System", f"Voice replies {label}.", "system")
        self._refresh_mute_chip()
        self._set_idle_status()

    def _idle_status_text(self) -> str:
        speech = self.assistant.speech.status()
        tts = (
            "TTS muted"
            if self._voice_muted
            else (f"TTS: {speech.tts_provider}" if speech.tts_available else "TTS: off")
        )
        stt = f"Mic: F2 / /listen ({speech.stt_provider})" if speech.stt_available else "Mic: off"
        return f"{self.assistant.provider.display_name}  •  {tts}  •  {stt}"

    def _set_idle_status(self) -> None:
        self._status_var.set(self._idle_status_text())
        self._mic_button.configure(text="Mic (F2)", bg=_CHIP_BG)
        if not self._speaking and not self._busy and not self._listening:
            self._set_avatar_state("idle")

    def _post_startup_messages(self) -> None:
        self._append_message(
            "System",
            f"Ohayo! {self.assistant.name} is ready. Type a message, use the quick chips, "
            "or press F2 to speak. Double-click or right-click the avatar for floating mode.",
            "system",
        )
        if self.migration_note:
            self._append_message("System", self.migration_note, "system")

    def _append_message(self, speaker: str, body: str, tag: str) -> None:
        stamp = datetime.now().strftime("%H:%M")
        self._chat_text.configure(state="normal")
        self._chat_text.insert("end", f"{speaker} ", tag)
        self._chat_text.insert("end", f"{stamp}\n", "time")
        self._chat_text.insert("end", f"{body}\n\n", "body")
        self._chat_text.see("end")
        self._chat_text.configure(state="disabled")

    def _on_send(self) -> None:
        text = self._entry.get().strip()
        if not text:
            return
        self._entry.delete(0, "end")
        if text.lower() in {"/listen", "/mic"}:
            self._on_listen()
            return
        self._submit_text(text)

    def _submit_text(self, text: str, *, label: str = "You") -> None:
        if self._busy or self._listening:
            self._append_message("System", "Please wait for the current reply or recording to finish.", "system")
            return
        if self._mode == "dictation" and not text.startswith("/"):
            cleaned = clean_dictation(text)
            self._append_message(label, text, "user")
            if cleaned:
                self._last_reply_text = cleaned
                self._copy_to_clipboard(cleaned)
                self._append_message("Dictation (copied)", cleaned, "bot")
            else:
                self._append_message("System", "Nothing left after cleanup.", "system")
            return
        self._append_message(label, text, "user")
        dispatch_text = text
        if self._mode == "edit" and not text.startswith("/"):
            dispatch_text = (
                "Edit or rewrite the following text clearly and concisely according to the user's "
                f"instruction. Return only the improved text.\n\n{text}"
            )
        self._busy = True
        self._status_var.set("Thinking...")
        self._set_avatar_state("thinking")
        thread = threading.Thread(target=self._run_chat_worker, args=(dispatch_text,), daemon=True)
        thread.start()

    def _run_chat_worker(self, text: str) -> None:
        try:
            response = self.assistant.handle_input(text)
        except Exception as error:
            self._events.put(("error", f"Something went wrong: {error}"))
            return
        self._events.put(("reply", response))
        if response.should_exit:
            return
        if response.speak_text and not self._voice_muted and self.assistant.speech.status().tts_available:
            self._events.put(("speak_state", True))
            try:
                spoken = self.assistant.speech.speak(response.speak_text)
            except SpeechUnavailable as error:
                self._events.put(("voice_note", f"Voice output skipped: {error}"))
            except Exception:
                self._events.put(("voice_note", "Voice output failed; replies will stay as text."))
            else:
                if spoken.retained and spoken.audio_path is not None:
                    self._events.put(("voice_note", f"Saved local audio: {spoken.audio_path}"))
            finally:
                self._events.put(("speak_state", False))

    def _on_listen(self) -> None:
        if self._listening or self._busy:
            return
        self._listening = True
        self._status_var.set("Starting microphone...")
        self._mic_button.configure(text="Starting...", bg=_ACCENT)
        self._set_avatar_state("thinking")
        thread = threading.Thread(target=self._run_listen_worker, daemon=True)
        thread.start()

    def _run_listen_worker(self) -> None:
        def on_state(state: str) -> None:
            self._events.put(("mic_state", state))

        try:
            result = self.assistant.speech.listen(state_callback=on_state)
        except SpeechUnavailable as error:
            self._events.put(("mic_error", str(error)))
            return
        except Exception:
            self._events.put(("mic_error", "Voice input failed unexpectedly. Typed chat still works."))
            return
        self._events.put(("mic_result", result))

    def _animate(self) -> None:
        if self._closed:
            return
        if self._sprites:
            if self._visual_mode == "speaking":
                seq = ("talking", "idle", "talking", "listening")
                self._lip_index = (self._lip_index + 1) % len(seq)
                sprite = self._sprites.get(seq[self._lip_index]) or self._sprites.get("idle")
                if sprite is not None:
                    self._avatar_label.configure(image=sprite)
            self._anim_after_id = self.root.after(140, self._animate)
            return
        if not self._frames:
            return
        self._frame_index = (self._frame_index + 1) % len(self._frames)
        self._avatar_label.configure(image=self._frames[self._frame_index])
        self._anim_after_id = self.root.after(self._frame_delay_ms, self._animate)

    def _poll_events(self) -> None:
        if self._closed:
            return
        while True:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(kind, payload)
        self._poll_after_id = self.root.after(50, self._poll_events)

    def _handle_event(self, kind: str, payload: object) -> None:
        if kind == "reply":
            response = payload
            self._busy = False
            if response.text:
                self._last_reply_text = response.text
                if self._mode == "edit":
                    self._copy_to_clipboard(response.text)
                    self._append_message(f"{self.assistant.name} (copied)", response.text, "bot")
                else:
                    self._append_message(self.assistant.name, response.text, "bot")
            self._set_idle_status()
            if response.should_exit:
                self.close()
        elif kind == "error":
            self._busy = False
            self._append_message("System", str(payload), "system")
            self._set_idle_status()
        elif kind == "speak_state":
            self._speaking = bool(payload)
            if self._speaking:
                self._status_var.set("Speaking...")
                self._set_avatar_state("speaking")
            else:
                if self._sprites.get("happy") is not None and not self._busy and not self._listening:
                    self._set_avatar_state("happy")
                    self.root.after(1200, self._set_idle_status)
                else:
                    self._set_idle_status()
        elif kind == "voice_note":
            self._append_message("System", str(payload), "system")
        elif kind == "timer":
            message = str(payload)
            self._append_message("System", message, "system")
            if not self._voice_muted and self.assistant.speech.status().tts_available:
                threading.Thread(target=self._safe_speak, args=(message,), daemon=True).start()
        elif kind == "mic_state":
            state = str(payload)
            if state == LISTEN_STATE_STARTING:
                self._status_var.set("Starting microphone...")
                self._mic_button.configure(text="Starting...", bg=_ACCENT)
                self._set_avatar_state("thinking")
            elif state == LISTEN_STATE_LISTENING:
                self._status_var.set("LISTENING — speak now, pause when done...")
                self._mic_button.configure(text="Listening...", bg=_MIC_LISTENING)
                self._set_avatar_state("listening")
        elif kind == "mic_error":
            self._listening = False
            self._append_message("System", f"Voice input unavailable: {payload}", "system")
            self._set_idle_status()
        elif kind == "mic_result":
            self._listening = False
            result = payload
            self._set_idle_status()
            if result.empty or not result.text.strip():
                self._append_message(
                    "System",
                    "I didn't hear any words. Try F2 again or type your message.",
                    "system",
                )
                return
            self._submit_text(result.text.strip(), label="You (voice)")

    def _safe_speak(self, text: str) -> None:
        self._events.put(("speak_state", True))
        try:
            self.assistant.speech.speak(text)
        except Exception:
            pass
        finally:
            self._events.put(("speak_state", False))

    def run(self) -> int:
        self.root.mainloop()
        return 0

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.assistant.skills.timers.cancel_all()
        if self._web_server is not None:
            self._web_server.close()
            self._web_server = None
        for after_id in (self._anim_after_id, self._poll_after_id, self._wave_after_id):
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
        try:
            self.root.destroy()
        except Exception:
            pass


def run_gui(
    assistant: Assistant,
    *,
    avatar_path: Path | None = None,
    migration_note: str | None = None,
    error_output: Callable[[str], None] | None = None,
) -> int:
    """Launch the tkinter desktop GUI, failing gracefully if tkinter is unavailable."""
    try:
        app = JiyaGui(assistant, avatar_path=avatar_path, migration_note=migration_note)
    except Exception as error:
        if error_output is not None:
            error_output(
                f"Desktop GUI couldn't start ({error}). "
                "You can still use terminal mode with: python jiya.py --terminal"
            )
        return 1
    return app.run()
