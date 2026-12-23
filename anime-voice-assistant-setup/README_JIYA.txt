OPTIONAL THIRD-PARTY VOICE SETUP BUNDLE - JIYA NOTES

This folder was added from the user-supplied file
anime-voice-assistant-setup.zip on 2026-12-23, before Phase 3.
The original eight files were extracted unchanged (byte-for-byte verified
against the archive).

STATUS AFTER SEPARATE KOKORO APPROVAL (2026-12-23)

- This bundle's own scripts were NOT run and its requirements.txt packages
  (requests, soundfile, kokoro) were NOT installed:
  - setup_gpt_sovits.ps1 / setup_gpt_sovits.sh: NOT run.
  - speak_assistant.py: NOT run; GPT-SoVITS is not installed.
  - kokoro_soft_tts.py: NOT used; the `kokoro` package was not installed.
  - voices/soft_anime_ref.txt remains a placeholder transcript only; there
    is no reference WAV and no voice clone.
- After explicit user approval, Kokoro-82M was set up using the lighter
  official `kokoro-onnx` runtime instead of the bundle's heavier `kokoro`
  package:
  - Runtime: this folder's `.venv` (Python 3.12, kokoro-onnx 0.6.1,
    onnxruntime, numpy, phonemizer, espeakng-loader).
  - Models: `../models/kokoro/kokoro-v1.0.onnx` and `voices-v1.0.bin`
    (official kokoro-onnx release, SHA256 verified).
  - Jiya integration: `../app/speech/tts_kokoro.py` and
    `../app/speech/kokoro_worker.py`.
  - Active voice in `../config/assistant.json`: `af_heart` at speed 1.1
    (selected after the first preset `af_nicole` was disliked for being too
    slow/breathy). This is a built-in Kokoro preset, not an anime-character
    clone and not a custom-trained Jiya voice.
  - See `../KOKORO_VOICE.md` for full details, licences, hashes, and tests.
- Still NOT done: no microphone input, no speech-to-text, no Phase 3 work,
  no GPT-SoVITS install/run, no voice cloning, no reference audio.

WHAT THE BUNDLE CONTAINS (ORIGINAL FILES, UNCHANGED)

- README.md: third-party quick setup notes for GPT-SoVITS and Kokoro.
- config.json: local GPT-SoVITS API settings (127.0.0.1:9880) and Kokoro
  fallback voice names.
- speak_assistant.py: sends text to a local GPT-SoVITS API and saves reply.wav.
- kokoro_soft_tts.py: optional script using the `kokoro` package; unused.
- requirements.txt: requests, soundfile, and kokoro (not installed by Jiya).
- setup_gpt_sovits.ps1 / setup_gpt_sovits.sh: clone and install scripts for
  GPT-SoVITS. These would perform large downloads and install a separate
  Python environment. They were NOT run.

RIGHTS, SAFETY, AND VOICE RULES

- The bundle mentions "zero-shot anime voice cloning" and looking for
  "community packs". Do NOT use anime audio, voice-actor clips, streamer or
  YouTube recordings, or community voice packs unless the recordings and the
  intended use have clearly documented permission and rights.
- Only use a reference recording you created with a consenting speaker who
  gave permission for recording and machine-learning use, or a dataset whose
  licence explicitly permits the intended use and whose underlying audio
  rights are documented.
- Do not clone or imitate a real person or an existing fictional character.
- Keep the default text-only fallback and do not upload private audio.
- The active Kokoro voice is a generic model preset (model/repo Apache-2.0).
  Runtime dependencies include GPL-3.0-or-later phonemizer/eSpeak NG
  components; review licences before redistributing a bundled app.

HARDWARE AND INSTALLATION CAUTIONS

- This PC has an AMD Ryzen 3 7320U with integrated Radeon graphics, no
  NVIDIA/CUDA GPU, and about 7.21 GB usable RAM. Kokoro runs on CPU through
  ONNX Runtime and is slower than Windows SAPI5 (several seconds per reply).
  GPT-SoVITS would be much heavier and slower here; the Windows installer's
  default "-Device CU126" is not appropriate.
- GPT-SoVITS requires third-party packages/models and explicit approval before
  any download or install. Do not run the included setup scripts until that
  is reviewed and approved.
- Keep generated WAVs and cloned tool folders out of version control (see the
  project .gitignore: `anime-voice-assistant-setup/.venv/`,
  `anime-voice-assistant-setup/GPT-SoVITS/`, `models/*`, `output/*`).
