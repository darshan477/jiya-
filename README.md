# Jiya — Local Voice OS & Desktop AI Companion

A lightweight, privacy-first Windows voice assistant built with the **Python standard library** (`tkinter` desktop GUI, local HTTP Web Avatar UI, SQLite memory, push-to-talk speech input, and local/cloud AI support).

---

## Features

- **Three Interfaces**
  - **Desktop GUI (`START.bat`)**: Starry midnight-navy `tkinter` window with a 5-expression reactive avatar (`idle`, `listening`, `thinking`, `talking`, `happy`), live 28-bar waveform visualizer, `F2` push-to-talk mic, quick-action chips, and a draggable always-on-top **Floating Avatar Mode**.
  - **Web Avatar GUI (`WEB_GUI.bat`)**: Interactive browser UI on `http://127.0.0.1:8080` with starfield backdrop, audio-reactive halo & waveform, blinking/breathing animations, and lip-sync.
  - **Terminal CLI (`TERMINAL.bat`)**: Fast text + `/listen` push-to-talk mode.
- **VoiceOS Modes (Desktop GUI)**
  - **Agent**: Chat, run local skills, and manage memory.
  - **Dictation**: Speak or type to strip filler words (`um`, `uh`, `you know`), auto-format punctuation, and copy straight to clipboard.
  - **Edit**: Rewrite or polish text with a spoken/typed instruction and copy to clipboard.
- **Local & Cloud AI Backends**
  - **OpenRouter** (`openrouter/free` default) — free-tier cloud chat via `.env`.
  - **Ollama** (`ollama` provider) — 100% offline local models (e.g. `llama3.2:1b`).
  - **Local Demo Mode** — works out-of-the-box with no API key; all built-in skills work offline.
- **Speech I/O**
  - **Voice Output (TTS)**: Instant local **Windows SAPI5** (`Microsoft Zira Desktop`, default) or **Kokoro-82M** ONNX (`af_heart`).
  - **Voice Input (STT)**: Push-to-talk via **Windows SAPI5** (`F2` in GUI or `/listen` in CLI). No background listening; audio is never saved to disk.
- **Privacy & Safety**
  - Local SQLite memory & history (`data/airi_memory.sqlite3`) with confirmation prompts before deletions.
  - Privacy filter blocks passwords, API keys, card numbers, and sensitive medical/ID info before saving or sending online.
  - Local audit log (`data/audit.jsonl`) for OS actions and deletions (`/audit`).

---

## Quick Start (Windows)

### 1. Prerequisites
- **Windows 10/11** with **Python 3.10+** (3.12 / 3.13 recommended).
- Optional (already included in most setups for reactive GUI sprites & screenshots):
  ```powershell
  pip install pillow
  ```

### 2. Optional: Connect an AI Model
- **OpenRouter (Cloud, Free Tier):**
  1. Get a key at [openrouter.ai/keys](https://openrouter.ai/keys).
  2. Double-click **`CHANGE_KEY.bat`** (or run `python -X utf8 jiya.py --key`) and paste your key at the hidden prompt. It saves locally to `.env` (ignored by Git).
- **Ollama (100% Offline):**
  1. Install [Ollama](https://ollama.com) and run `ollama pull llama3.2:1b`.
  2. Set `"provider": "ollama"` and `"model": "llama3.2:1b"` under `"llm"` in `config/assistant.json`.
- **No Key:** Jiya automatically runs in **Local Demo Mode** with all built-in skills enabled.

### 3. Launch Jiya
- **Desktop GUI (Recommended):** Double-click **`START.bat`** (or run `python -X utf8 jiya.py --gui`).
- **Web Avatar GUI:** Double-click **`WEB_GUI.bat`** (or run `python -X utf8 jiya.py --web`) and open `http://127.0.0.1:8080`.
- **Terminal CLI:** Double-click **`TERMINAL.bat`** (or run `python -X utf8 jiya.py --terminal`).

---

## Built-in Skills & Commands

| Category | Examples |
|---|---|
| **Voice & System** | `/listen` (or `F2` in GUI), `/status`, `/doctor`, `/audit`, `/help`, `/exit` |
| **Memory & Notes** | `/remember <text>`, `remember that ...`, `/memory`, `/forget <#>`, `/forget all`, `/history`, `/clear-history` |
| **Time & Timers** | `time`, `date`, `set a timer for 5 minutes tea`, `timers`, `cancel timers`, `start stopwatch`, `stop stopwatch` |
| **Math & Units** | `calculate 25 * 4 + 10`, `what is 15% of 200?`, `convert 100 c to f`, `convert 10 km to miles` |
| **OS Controls** | `take a screenshot`, `volume up`, `volume down`, `mute volume`, `read clipboard`, `copy <text>`, `system info`, `battery` |
| **Apps & Web** | `open notepad`, `open chrome`, `open vscode`, `open youtube`, `search for <query>`, `play <song> on youtube`, `wiki <topic>`, `weather in <city>` |
| **Quick Helpers** | `flip a coin`, `roll a d20`, `tell me a joke` |

---

## Health Check & Tests

Check your environment anytime:
```powershell
python -X utf8 jiya.py --doctor
```

Run the full offline unit test suite (167 tests):
```powershell
python -X utf8 -m unittest discover -s tests -v
```

---

## Project Structure

```text
Jiya/
├── app/
│   ├── assistant.py      # Command routing, memory, privacy checks, LLM calls
│   ├── audit.py          # Local JSONL audit log for OS & deletion actions
│   ├── cli.py            # CLI & launcher flags (--gui, --web, --terminal, --doctor, --say, --key)
│   ├── config.py         # Config loader & .env helpers
│   ├── doctor.py         # System health check (--doctor)
│   ├── gui.py            # Tkinter Desktop GUI with reactive avatar & waveform
│   ├── memory.py         # Local SQLite memories & conversation history
│   ├── persona.py        # System prompt builder
│   ├── privacy.py        # Sensitive content detector
│   ├── providers.py      # Demo, OpenRouter, and Ollama providers
│   ├── skills.py         # Local & OS control skills + Dictation cleaner
│   ├── web.py            # Local HTTP server for the Web Avatar GUI
│   └── speech/           # TTS (Windows SAPI5 / Kokoro-82M) & STT (Windows SAPI5) adapters
├── config/
│   ├── assistant.json
│   └── assistant.example.json
├── web/                  # Interactive Web Avatar UI (HTML/CSS/JS + expression sprites)
├── tests/                # Offline unittest suite
├── START.bat             # Launch Desktop GUI
├── WEB_GUI.bat           # Launch Web Avatar GUI (port 8080)
├── TERMINAL.bat          # Launch Terminal CLI
└── CHANGE_KEY.bat        # Save OpenRouter API key to .env
```
