JIYA - PHASE 2 TEXT + LOCAL VOICE ASSISTANT (WINDOWS)

Jiya is a privacy-first, local voice companion for Windows with a desktop GUI,
web avatar, and terminal interface. It supports natural text chat, push-to-talk
voice input, local or cloud AI providers, SQLite memory, customizable persona
settings, timers, screenshots, clipboard controls, built-in system skills, and
local text-to-speech. It can run completely offline in Demo mode and keeps
conversations, memories, and audio on your computer.

Phase 2 originally added local text-to-speech using the Windows SAPI5 voices
already installed on this PC. After the user approved a voice upgrade, Jiya's
active voice became the open Kokoro-82M model running locally on CPU through
an isolated ONNX runtime, with the warm, conversational "af_heart" preset at
speed 1.0. The main app still uses the Python standard library; the Kokoro
packages live only in anime-voice-assistant-setup/.venv and the model files in
models/kokoro (see KOKORO_VOICE.md). Push-to-talk speech input, a desktop GUI,
and a web avatar are also available. Jiya does not include a custom-trained or
cloned voice. Text chat keeps working even if audio is unavailable.

WHAT IS NEW IN PHASE 2
- A TTS adapter boundary (app/speech/) lets voice engines be changed without
  rewriting the assistant, memory, or CLI.
- Replies are spoken locally. The active preset is Kokoro-82M voice
  "af_heart" (bright, warm, conversational at speed 1.0; not a cloned anime character
  voice). The built-in Windows SAPI5 voice ("Microsoft Zira Desktop") remains
  available as an offline alternative. No audio is sent to a provider.
- Voice engine, voice ID, speed, output folder, and audio retention are
  configurable in config/assistant.json.
- Automatic text-only fallback if TTS is off, the configured voice or runtime
  is missing, synthesis fails, or playback is unavailable.
- New --no-voice option forces text-only for one run, and --say speaks a short
  test sentence without using the chat provider or conversation history.
- Phase 2 itself downloaded nothing. The later approved Kokoro addition is
  recorded in KOKORO_VOICE.md (about 478 MB installed locally).


HOW TO RUN

1. Install Python 3.10 or newer and enable "Add Python to PATH".
2. Clone Jiya with Git:

       git clone https://github.com/darshan477/jiya-.git
       cd jiya-

   If you already downloaded Jiya as a ZIP, extract it and open Command Prompt
   inside the extracted jiya- folder.

3. Create and activate a virtual environment:

       py -3 -m venv .venv
       .venv\Scripts\activate
       python -m pip install --upgrade pip
       python -m pip install -r requirements.txt
       python -m pip install pillow

4. Run the health check:

       python jiya.py --doctor

5. Start Jiya:

       Desktop GUI:  python jiya.py --gui
                     or double-click START.bat
       Web Avatar:   python jiya.py --web
                     or double-click WEB_GUI.bat
                     open http://127.0.0.1:8080
       Terminal:     python jiya.py --terminal
                     or double-click TERMINAL.bat

To start Jiya again later, open the project folder, activate .venv, and run
one of the commands above.

If no API key is configured, Jiya starts in Local Demo Mode. To connect
OpenRouter, double-click CHANGE_KEY.bat or run:

       python jiya.py --key

You can also run:  python -m app

Text-only for one run (no audio files, no playback):

    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 jiya.py --no-voice

Test the configured local voice with one sentence:

    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 jiya.py --say "Hello! Ohayo! Yatta! This is Jiya."

--voice-test is accepted as another name for --say. The test displays the
sentence as text and plays it locally. It does not call the chat provider,
save chat history, or use the network. It exits with code 1 and shows the
text-only result if voice output is unavailable.

Other command-line options: --config <file>, --terminal (kept for TERMINAL.bat),
and --key (or --change-key) to save an OpenRouter key in .env.


VOICE OUTPUT (KOKORO ACTIVE, WINDOWS SAPI5 ALTERNATIVE)

At startup, and in /status, Jiya shows whether TTS is on or in text-only mode,
which provider and voice are active, and that audio is generated locally on
this PC.

Current speech settings in config/assistant.json:

    "tts_enabled": true
    "tts_provider": "kokoro"
    "voice_id": "af_heart"
    "speed": 1.0
    "output_folder": "output"
    "stt_enabled": true
    "stt_provider": "windows_sapi"
    "push_to_talk": true
    "max_listen_seconds": 8
    "retain_audio": false

How to configure voice output:
- tts_enabled: true to speak normal chat replies; false for text-only mode.
- tts_provider: "kokoro" uses the local Kokoro-82M ONNX voice (active);
  "windows_sapi" uses the built-in Windows SAPI5 engine through PowerShell's
  System.Speech (no downloads); "none" is only allowed when tts_enabled is
  false. Engines are implemented behind app/speech/tts_base.py.
- voice_id: for Kokoro, a preset name from the downloaded voices file, such as
  "af_heart" (warm, bright, lively; active), "af_bella" (louder/more
  projected), "af_nicole" (slow, breathy), or "af_sky" (lighter). Leave blank
  ("") to use Kokoro's default "af_nicole". For windows_sapi, use an installed
  Windows voice name such as "Microsoft Zira Desktop" or "Microsoft David
  Desktop"; blank uses the Windows default. If the configured voice is
  missing, Jiya lists the available voices and falls back to text-only.
- speed: 0.5 to 2.0. Kokoro uses it as a speaking-rate multiplier (1.0 is
  normal conversational speed); SAPI maps it to its -10..+10 Rate.
- output_folder: a folder relative to the project folder (default "output").
  It must stay inside the project folder.
- retain_audio: false by default. A temporary WAV is made in output_folder,
  played once, and deleted. Set true only if you want assistant reply WAVs
  kept in output_folder; the CLI then prints each saved path.
- stt_enabled: true enables push-to-talk voice input through /listen (or /mic)
  using the built-in Windows SAPI5 recognizer ("windows_sapi"). No packages or
  models are downloaded, microphone audio is never saved to disk, and nothing is
  sent online. push_to_talk must stay true when stt_enabled is true; Jiya never
  listens in the background. Set stt_enabled to false for typed-only input.
- max_listen_seconds: 1 to 30 seconds (default 8) per /listen window.

Kokoro voice details and setup are recorded in KOKORO_VOICE.md:
- The runtime is installed from official sources only (kokoro-onnx 0.6.1,
  onnxruntime, phonemizer, espeakng-loader and dependencies) in
  anime-voice-assistant-setup/.venv using Python 3.12; model files are in
  models/kokoro/ and their SHA256 hashes were verified.
- Kokoro-82M model/repo is Apache-2.0; the runtime is MIT; phonemizer/eSpeak NG
  components are GPL-3.0-or-later. Review licences before redistribution.
- The active voice "af_heart" is a generic model preset, not a custom-trained
  Jiya/Airi voice and not a cloned anime character. No anime clips, community
  voice packs, or reference audio were used.
- Reply text is passed to the local Kokoro worker through stdin, and
  OPENROUTER_API_KEY is removed from that worker's environment. No audio or
  text is sent online by TTS.
- The first installed preset "af_nicole" (slow/breathy) was replaced after
  listening feedback with the brighter, quicker "af_heart", now configured at
  normal conversational speed 1.0.
  Candidate WAVs for comparison are in output/voice_candidates/ (Git-ignored).

Local versus online, and voice ownership:
- Audio is generated locally on this PC. Reply text is not sent to any TTS
  service, and no audio is uploaded.
- The Windows SAPI5 preset is Microsoft's built-in generic voice and is not
  redistributed by this project. See TTS_OPTIONS.md for the Phase 2 option
  comparison, licence review, and test results, and KOKORO_VOICE.md for the
  approved Kokoro addition and measured speed.

Text-only fallback:
- Voice output is skipped when tts_enabled is false, --no-voice is used, the
  configured voice or provider runtime/model files are missing, synthesis
  fails or times out, playback fails, or a reply is longer than 1000
  characters for speech.
- If a voice error happens during chat, Jiya prints a friendly note once and
  keeps handling replies as text for that session. It never crashes text chat
  or pretends speech succeeded.
- Kokoro is CPU-only here and slower than Windows SAPI5 (several seconds per
  reply; the 240 s timeout covers long replies). For instant replies use
  --no-voice or switch tts_provider to "windows_sapi".


PROVIDERS AND PRIVACY

The startup banner and /status always show whether the active mode is local
or cloud-based.

Local Demo mode:
- Used automatically when no API key is configured, or when llm.provider is
  set to "demo" in config/assistant.json.
- Clearly labelled "Local Demo mode (no AI model connected)".
- Gives simple built-in replies (greetings, time/date, examples) and never
  pretends to be a real language model.
- Nothing is sent to the internet. Memories, chat history, and local TTS work.

OpenRouter (cloud) mode:
- Used only when llm.provider is "openrouter" AND OPENROUTER_API_KEY is set.
- When you chat, your message and recent conversation history are sent to
  OpenRouter at openrouter.ai. Only text is sent; Jiya's local TTS does not
  send audio to OpenRouter. OpenRouter's free tier has daily limits.
- The default model is openrouter/free. You can change llm.model in
  config/assistant.json if you have access to another model.
- The API key is not saved in this project's source, SQLite database, logs,
  config files, or spoken audio.


OPTIONAL: CONNECT OPENROUTER

1. Get a key from https://openrouter.ai/keys (external site).
2. Double-click CHANGE_KEY.bat, or run:

    cd /d "C:\Users\darshan j\Downloads\Jiya\Jiya"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 jiya.py --key

3. Paste the key at the hidden prompt. It is saved only to the project's
   .env file, which is listed in .gitignore. Leave it blank to cancel.

You can also copy .env.example to .env and fill in OPENROUTER_API_KEY
yourself. Real environment variables take priority over .env. Do not paste
keys into chat, source files, or config/assistant.json.

The old encrypted key from the previous Jiya version is not imported. Use
CHANGE_KEY.bat / --key once to save your key in the new .env location.

To stay in Demo mode even if a key exists, set "provider": "demo" under "llm"
in config/assistant.json.


COMMANDS

  /help              Show available commands
  /status            Show active provider, storage path, counts, and speech status
  /listen            Listen once with the microphone (push-to-talk, local)
  /memory            List saved memories
  /remember <text>   Save a short memory
  /forget            Ask which memory to remove and list memory numbers
  /forget <number>   Delete one saved memory (for example /forget 1)
  /forget all        Delete all saved memories (asks for confirmation)
  /history [n]       Show the latest n messages (default 10, maximum 50)
  /clear-history     Delete all conversation history (asks for confirmation)
  /confirm           Confirm a pending deletion (or type yes)
  /cancel            Cancel a pending deletion (or type no)
  /exit              Quit

Normal chat replies are spoken when TTS is on; command output such as /help
and /status stays as text only. Small history-storage notes are not read aloud.
Natural phrases also work in chat:
- "remember that I prefer short answers" saves a memory without calling AI.
- "forget everything" asks before deleting all memories and history.

Deletions always ask first. Typing any other input cancels an old confirmation
prompt, so a later /confirm cannot delete something you forgot about.


LOCAL DATA AND PRIVACY

- Saved memories and conversation history live in:
      data/airi_memory.sqlite3
  This is a local SQLite database created on first run. It is ignored by Git.
- Previous Jiya chat history is imported once, read-only, from:
      %USERPROFILE%\.jiya_memory.jsonl
      %USERPROFILE%\.jiya_friend.json
  The old files are left unchanged. API key fields are ignored, and import
  markers in SQLite prevent duplicate imports. If you clear history later,
  the old files are not imported again.
- The privacy filter runs before text is sent to a provider or saved. It blocks
  passwords/PINs, API keys/tokens, card numbers, government IDs, bank account
  details, and personal medical information. It is a safety net, not a
  guarantee, so do not type secrets into the assistant.
- No telemetry, no hidden background microphone use, and no automatic uploads.
- Local TTS generates WAVs for assistant replies. Temporary WAVs are deleted
  after playback unless retain_audio is true. Generated audio is written under
  output_folder, which is ignored by .gitignore. The approved Kokoro runtime
  (anime-voice-assistant-setup/.venv) and model files (models/kokoro) are
  local, Git-ignored, and use no telemetry.
- In cloud mode, only message text and recent history are sent to OpenRouter.
  No audio, microphone recording, or screen capture is used or sent.


PERSONA CONFIGURATION

Edit config/assistant.json to change the assistant's name, style, personality
traits, Japanese expressions, expression frequency, response length, memory
path, speech settings, or provider settings. config/assistant.example.json is
a backup/sample. The startup prompt and /status use the configured name.

The default keeps the name "Jiya" so existing Jiya setup and shortcuts continue
to work, with a warm, casual style and optional Japanese expressions such as
Ohayo, Yatta!, and Ehehe used sparingly. Romantic or sexual roleplay is
disabled and cannot be enabled in config.

Phase 1 and Phase 2 decisions:
- The earlier single-file GUI/voice version is preserved as
  jiya.py.before_phase1.bak, and the old README as README.txt.before_phase1.bak.
- jiya.py is a small launcher for the modular app/ package.
- START.bat, TERMINAL.bat, and CHANGE_KEY.bat still work; all launch the new
  CLI. --terminal is accepted for compatibility.
- Speech stays behind app/speech/: tts_base.py defines the adapter interface,
  tts_windows.py implements local Windows SAPI5, tts_kokoro.py and
  kokoro_worker.py implement the approved Kokoro-82M voice, and gateway.py
  handles voice settings, playback, retention, and text-only fallback.
  Assistant logic, CLI, memory, and providers stay separate from audio code.
- Phase 2 originally chose the built-in Windows SAPI5 voice because it needed
  zero downloads and fit the PC's limits; no third-party TTS engine was
  installed then. Backups of files edited for Phase 2 are saved as
  *.before_phase2.bak (ignored by Git).
- After Phase 2, the user approved installing the local Kokoro-82M ONNX voice.
  The first preset "af_nicole" was replaced with the sweeter, more active
  "af_heart" at speed 1.0 after listening feedback. Backups of files edited
  for that change are saved as *.before_kokoro.bak (ignored by Git).
  Microphone/STT remained off and no voice cloning occurred.


RUN THE TESTS

From the project folder:

    cd /d "C:\Users\darshan j\Downloads\Jiya\Jiya"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 -m unittest discover -s tests -v

Tests use temporary folders and fake speech adapters/players. They never read
the real conversation database, play audio, or send network requests.

Manual voice test (optional, plays sound on the default speaker):

    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 jiya.py --say "Hello! Ohayo! Yatta! This is Jiya."


TROUBLESHOOTING

- "Python was not found": install Python 3.12/3.13 from python.org, or edit
  START.bat with your python.exe path.
- "Configuration problem": check config/assistant.json for missing commas,
  quotes, or invalid values. The message names the setting.
- "Storage problem": check that the data folder is writable. If the database
  is damaged, move data/airi_memory.sqlite3 aside and restart to create a new one.
- "TTS: text-only" at startup: read the message beside it. Common causes are
  tts_enabled set to false, --no-voice, a mistyped voice_id, missing Kokoro
  runtime/model files, Windows PowerShell 5.1 not found, or no audio device.
  Text chat still works. For Kokoro use a voice name from the available list
  (current config: "af_heart"); for windows_sapi copy an installed name such
  as "Microsoft Zira Desktop" or "Microsoft David Desktop", or leave voice_id
  as "" for the default.
- Kokoro feels slow on this CPU: it takes several seconds per reply. Use
  --no-voice for instant text-only chat or set tts_provider to "windows_sapi"
  in config/assistant.json to use the built-in Windows voice. See
  KOKORO_VOICE.md for measured speed.
- Voice test fails to play: check speakers/headphones are connected and volume
  is up, then try --say again. If it still fails, run with --no-voice for
  text-only chat. No microphone is needed or used.
- OpenRouter errors: confirm the key in .env, your internet connection, and any
  free-tier daily limit. The assistant never prints the full key.


OPTIONAL THIRD-PARTY VOICE SETUP BUNDLE (ADDED BEFORE KOKORO INSTALL)

The supplied anime-voice-assistant-setup.zip was extracted unchanged into:

    anime-voice-assistant-setup\

The original eight files in that folder remain byte-for-byte unchanged. Its
own installers (setup_gpt_sovits.ps1/.sh), requirements.txt (requests,
soundfile, kokoro), speak_assistant.py, and kokoro_soft_tts.py were NOT run or
installed. GPT-SoVITS is not installed.

After separate user approval, Kokoro-82M was set up with the lighter official
kokoro-onnx runtime in anime-voice-assistant-setup/.venv and model files in
models/kokoro; Jiya's active voice is the local "af_heart" preset through
app/speech/tts_kokoro.py + kokoro_worker.py. Details, licences, hashes, and
measured speed are in KOKORO_VOICE.md and README_JIYA.txt.

The bundle mentions GPT-SoVITS "zero-shot anime voice cloning" and community
voice packs. Do not use anime clips, voice-actor/streamer recordings, or
community packs without documented permission and rights. Any future voice
reference must be a self-created recording from a consenting speaker or a
dataset with documented rights for the intended use. The PC has integrated
AMD graphics (no NVIDIA/CUDA found) and about 7.21 GB usable RAM; GPT-SoVITS
needs third-party packages/models and explicit download approval. Do not run
the included setup scripts until that is reviewed and approved.

No Phase 3 microphone or speech-recognition work was started.


PHASE 3 PUSH-TO-TALK VOICE INPUT (WINDOWS SAPI5)

Phase 3 adds one-shot push-to-talk voice input using Windows' built-in
System.Speech recognizer (app/speech/stt_base.py and app/speech/stt_windows.py):
- Type /listen (or /mic) at the "You: " prompt to open the microphone once.
- Visible states show [Mic: starting...], [Mic: LISTENING - speak now, pause when done],
  and [Mic: stopped].
- Audio is processed locally on this PC, never saved to disk, and never sent
  over the network. Typed chat always works if STT is off, no microphone is
  present, or recognition fails.


PHASE 4 DESKTOP GUI AND LOCAL SKILLS

Desktop GUI (app/gui.py, standard-library tkinter):
- Double-click START.bat (or run python jiya.py --gui) to open the desktop
  window with the animated jiya.gif avatar, chat log, Send button, and
  Mic (F2) push-to-talk button.
- Right-click the window or avatar for Always on Top, Floating Avatar Mode
  (compact, draggable, borderless), Voice Reply Mute, /status, /help, and Exit.
- TERMINAL.bat (or python jiya.py --terminal) still runs the terminal CLI.

Local & on-request skills (app/skills.py):
- time / date: local clock.
- timer <duration> [label], timers, cancel timers: non-blocking reminders.
- open <app or site>: allowlisted safe sites (google, youtube, github, gmail,
  reddit, wikipedia, stackoverflow) and Windows apps (notepad, calculator,
  paint, explorer). No arbitrary shell execution.
- search <query> / play <query> on youtube: opens browser after privacy check.
- wiki <topic>: short summary from Wikipedia REST API after privacy check.
