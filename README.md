# Jiya — Local Voice OS & Desktop AI Companion

<p align="center">
  <img src="web/assets/jiya-banner.jpg" alt="Jiya anime companion banner" width="900">
</p>

**Jiya is a privacy-first, local voice companion for Windows with a desktop GUI, web avatar, and terminal interface.**

It supports natural text chat, push-to-talk voice input, local or cloud AI providers, SQLite memory, customizable persona settings, built-in system skills, timers, clipboard controls, screenshots, and local text-to-speech. Jiya can run completely offline in Demo mode and keeps conversations, memories, and audio on your computer.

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
  - **Voice Output (TTS)**: Local **Kokoro-82M** ONNX neural voice (`af_heart`, warm and conversational) or built-in Windows SAPI5.
  - **Voice Input (STT)**: Push-to-talk via **Windows SAPI5** (`F2` in GUI or `/listen` in CLI). No background listening; audio is never saved to disk.
- **Privacy & Safety**
  - Local SQLite memory & history (`data/airi_memory.sqlite3`) with confirmation prompts before deletions.
  - Privacy filter blocks passwords, API keys, card numbers, and sensitive medical/ID info before saving or sending online.
  - Local audit log (`data/audit.jsonl`) for OS actions and deletions (`/audit`).

---

## Quick Start (Windows)

### 1. Install Python

Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/).
During installation, enable **Add Python to PATH**.

Open Command Prompt and verify it:

```bat
py -3 --version
```

### 2. Download Jiya

Clone the repository with Git:

```bat
git clone https://github.com/darshan477/jiya-.git
cd jiya-
```

If you already downloaded Jiya as a ZIP, extract it and open Command Prompt inside
the extracted `jiya-` folder. That folder must contain `jiya.py`, `START.bat`,
`WEB_GUI.bat`, and `requirements.txt`.

### 3. Create the local environment

From the repository folder:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pillow
python jiya.py --doctor
```

The Pillow package adds optional desktop avatar screenshot support. Jiya can run
without it, but the Pillow check above ensures the desktop GUI is fully supported.

Jiya is configured to use Kokoro for natural local speech. Install its runtime
and model from the repository root before using voice output. This downloads
about 350 MB of model files and keeps speech generation on your computer:

```bat
py -3.12 -m venv anime-voice-assistant-setup\.venv
anime-voice-assistant-setup\.venv\Scripts\python.exe -m pip install kokoro-onnx==0.6.1
mkdir models\kokoro
curl.exe -L -o models\kokoro\kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx
curl.exe -L -o models\kokoro\voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin
python jiya.py --doctor
```

The Kokoro runtime uses Python 3.12 in its own virtual environment; the main
assistant continues to use your regular environment.

If you skip the download, text chat still works, but Kokoro speech is
unavailable. To use the built-in Windows voice instead, set
`"tts_provider": "windows_sapi"` in `config/assistant.json`. Kokoro `af_heart`
is an independent preset and does not imitate OpenAI's Sky voice.

### 4. Choose a provider

Jiya starts in **Local Demo Mode** if no API key is configured.

To enable OpenRouter:

1. Create a key at [openrouter.ai/keys](https://openrouter.ai/keys).
2. Double-click `CHANGE_KEY.bat`, or run:

   ```bat
   python jiya.py --key
   ```

3. Enter the key at the hidden prompt. It is saved only to the local `.env` file.

To use Ollama:

1. Install [Ollama](https://ollama.com).
2. Run `ollama pull llama3.2:1b`.
3. Set `"provider": "ollama"` and `"model": "llama3.2:1b"` in `config/assistant.json`.

### 5. Start Jiya

Keep the virtual environment activated, then choose one interface:

**Desktop GUI**

```bat
python jiya.py --gui
```

Or double-click `START.bat`.

**Web Avatar**

```bat
python jiya.py --web
```

Or double-click `WEB_GUI.bat`. It opens at `http://127.0.0.1:8080`.

**Terminal**

```bat
python jiya.py --terminal
```

Or double-click `TERMINAL.bat`.

### 6. Start Jiya again later

Open Command Prompt in the Jiya folder:

```bat
.venv\Scripts\activate
python jiya.py --gui
```

Stop Jiya with `/exit` in the terminal or close the GUI/window.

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
