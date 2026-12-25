# Jiya Natural Voice: Kokoro-82M (`af_heart`)

Updated 2026-12-25. Kokoro is now Jiya's configured default voice. `af_heart`
is an independent preset selected for a warm, natural conversational sound; it
does not copy or clone OpenAI's Sky voice.

## Voice revision after listening feedback

The first preset tried was `af_nicole` at speed `0.95` (slow, breathy). The
user did not like it and asked for a **more active and sweeter** voice, so the
active choice is now:

- **`af_heart`** at speed **`1.0`** - highest-graded Kokoro American English
  female preset (grade A), bright, warm, lively and sweet. The default 1.0
  rate keeps the delivery conversational rather than artificially sped up.
- Comparison at the same speed (`1.10`) on the same test sentence (generated
  locally before the default-rate adjustment, saved in the Git-ignored
  `output/voice_candidates/`):

  | Voice | Audio length | Median pitch | Brightness (spectral centroid) | Grade |
  | --- | --- | --- | --- | --- |
  | **af_heart** | **4.54 s** (fastest/most active) | 196.7 Hz | **4379 Hz** (brightest/warm+sweet) | A |
  | af_bella | 4.75 s | 205.1 Hz | 3863 Hz | A- |
  | af_sky | 4.71 s | 154.8 Hz | 2570 Hz | C- |
  | af_nicole (old) | 6.75 s (slowest/breathy) | 166.7 Hz | 3116 Hz | B- |

  `af_heart` was picked because it is the quickest/brightest of the tested
  presets while also being the highest quality grade. `af_bella` is the
  alternative if a louder/more projected tone is wanted.

## What changed

- Active voice output in `config/assistant.json` is now:

  ```json
  "tts_enabled": true,
  "tts_provider": "kokoro",
  "voice_id": "af_heart",
  "speed": 1.0,
  "output_folder": "output",
  "retain_audio": false
  ```

- New files:
  - `app/speech/tts_kokoro.py` - `KokoroTts` adapter behind `tts_base.TtsAdapter`.
  - `app/speech/kokoro_worker.py` - isolated worker run by the separate
    Python 3.12 virtualenv; reads reply text from stdin and writes a WAV.
  - `KOKORO_VOICE.md` - this file.
  - `tests/test_kokoro.py` - unit tests using fake workers; no audio playback.
- Edited files: `app/speech/gateway.py`, `app/config.py`,
  `app/speech/__init__.py`, `app/speech/tts_base.py`,
  `app/speech/tts_windows.py`, `config/assistant.json`,
  `config/assistant.example.json`, `tests/helpers.py`,
  `tests/test_config.py`, `tests/test_speech.py`, `README.txt`,
  `TTS_OPTIONS.md`, `.gitignore`, and
  `anime-voice-assistant-setup/README_JIYA.txt`.
- Backups of every edited file are saved beside it as `*.before_kokoro.bak`
  (ignored by Git).

The original Phase 2 Windows SAPI5 voice is still available as an alternative.
This voice change does not add voice cloning or a custom-trained voice.

## Voice and honesty

- `af_heart` is a built-in female preset tagged warm/gentle in the official
  `VOICES.md` (overall grade A). It is not a cloned anime character, not a
  custom-trained Jiya/Airi voice, and does not imitate OpenAI's Sky voice or
  any other specific person.
- Other built-in English presets already in the downloaded voices file:
  - `af_heart` - warm/gentle, overall grade A; bright and lively at speed 1.1
    (the active config uses normal conversational speed 1.0)
  - `af_bella` - expressive/projected, overall grade A-; louder alternative
  - `af_nicole` - soft/breathy, overall grade B-; the slower preset tried first
  - `af_sky` - light/younger tone, overall grade C-
  - Japanese female preset: `jf_alpha`
  Change `speech.voice_id` to try one; no extra download is needed. Keep the
  tone labels in `VOICES.md` as the source of truth rather than guarantees.
- The app banner, `/status`, and `--say` now say the voice is a local
  Kokoro-82M preset and **not** a custom-trained Jiya voice or a cloned anime
  character.

## Licences checked (not legal advice)

| Component | Source | Licence noted |
| --- | --- | --- |
| kokoro-onnx `0.6.1` | https://github.com/thewh1teagle/kokoro-onnx (PyPI package points to this repo) | MIT (repo `LICENSE`; PyPI metadata empty) |
| Kokoro-82M model + voices | https://huggingface.co/hexgrad/Kokoro-82M and official kokoro-onnx release files | Model card: Apache-2.0 |
| onnxruntime `1.32.0` | https://onnxruntime.ai (PyPI: Microsoft) | MIT |
| numpy `2.5.5` | https://numpy.org | BSD-3-Clause (with bundled permissive components) |
| phonemizer `3.6.0` | PyPI package pulled in by kokoro-onnx | GPL-3.0-or-later in package metadata |
| espeakng-loader `0.2.4` | PyPI package pulled in by kokoro-onnx | Loads eSpeak NG (GPL-3.0-or-later) |
| Other transitive packages | attrs, cloudpickle, dlinfo, flatbuffers, joblib, packaging, protobuf, typing_extensions | Their own permissive licences |

Notes:
- The bundle's `requirements.txt` listed the heavier `kokoro` PyPI package
  (`kokoro 0.9.4` requires Python `<3.13` and pulls PyTorch, transformers,
  misaki). To avoid that footprint, the approved plan used the lighter
  `kokoro-onnx` runtime with ONNX Runtime on CPU.
- `phonemizer` and eSpeak NG are GPL-3.0-or-later. They are invoked locally as
  part of the separate virtualenv. Review obligations before redistributing a
  bundled application.
- Model card/voice-file rights: model/repo state Apache-2.0; per-voice
  training-data provenance is not individually listed for every English voice
  in `VOICES.md`. Review the model card and any commercial/redistribution use.
- No anime clips, community voice packs, voice-actor recordings, or reference
  audio were downloaded or used. GPT-SoVITS was not installed or run.

## What was installed (with approval)

- Venv: `anime-voice-assistant-setup/.venv` using Python 3.12.10.
  - Installed with: `pip install kokoro-onnx==0.6.1`
  - Packages: kokoro-onnx 0.6.1, onnxruntime 1.32.0, numpy 2.5.5,
    espeakng-loader 0.2.4, phonemizer 3.6.0, attrs 26.1.0, cloudpickle 3.1.3,
    dlinfo 2.0.0, flatbuffers 26.12.11, joblib 1.6.0, packaging 26.4,
    protobuf 7.37.1, typing_extensions 4.16.0.
  - `pip check`: `No broken requirements found.`
  - Size: about 141 MB.
- Model files in `models/kokoro/` from the official kokoro-onnx GitHub release
  `model-files-v1.1`:
  - `kokoro-v1.0.onnx` - 325,505,369 bytes,
    SHA256 `beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a`
  - `voices-v1.0.bin` - 28,214,398 bytes,
    SHA256 `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d`
  - Size: about 337 MB.
- Total local footprint added: about 478 MB (Git-ignored).
- No extra `soundfile` package was needed: the worker writes 24 kHz mono
  16-bit PCM WAV using Python's standard `wave` module.
- `OPENROUTER_API_KEY` is removed from the worker's environment; reply text is
  sent through stdin and never placed in the worker command line.

## Measured behavior on this PC

- Voice list through worker: 54 voices, including `af_nicole`, `af_heart`,
  `af_bella`, `af_sky`, and `jf_alpha`.
- Warm probe: import ~1.2 s, model init ~2.9 s, synthesis ~3.0 s for 2.64 s of
  audio (about 7.0 s total for a short line).
- First real worker probe (before OS file cache warmed): 16.25 s for 5.88 s of
  audio, 282,060-byte WAV, 24,000 Hz mono 16-bit.
- Real CLI test after the first install (old voice):
  `jiya.py --say "Hello! Ohayo! Yatta! Ehehe. This is Jiya, speaking locally with my new soft voice."`
  -> exit 0, played locally with `af_nicole` using `kokoro` (9.0 s audio),
  total wall time ~25.0 s, temporary WAV deleted, `output/` has 0 WAVs.
- New active voice check (`af_heart`, speed 1.1) on 2026-12-23:
  `jiya.py --say "Hi! I'm Jiya! Ehehe, it's so nice to talk to you! What should we do today?"`
  -> exit 0, played locally with `af_heart` using `kokoro` (4.5 s audio),
  total wall time ~16.4 s, temporary WAV deleted, `output/` has 0 WAVs.
- Candidate samples from the comparison are in `output/voice_candidates/`
  (Git-ignored): `af_heart_speed1.10.wav`, `af_bella_speed1.10.wav`,
  `af_sky_speed1.10.wav`, `af_nicole_speed1.10.wav`.
- Isolated interactive smoke (`hello`, `/status`, `/exit`) with a temporary
  config/DB: exit 0, reply spoken with Kokoro, 2 history rows in the temporary
  DB only, no WAVs left behind.
- Kokoro on this CPU-only PC is slower than Windows SAPI5 (seconds per reply,
  not instant). Text chat is never blocked by it.

## Configuration and fallback

- Use Kokoro preset: `"tts_provider": "kokoro"`, `"voice_id": "af_heart"` (or
  another name from the voices list), `"speed": 1.0` by default (0.5-2.0
  allowed).
- Use built-in Windows voice instead:
  `"tts_provider": "windows_sapi"`, `"voice_id": "Microsoft Zira Desktop"`,
  `"speed": 1.0`.
- Force text-only for a run without editing config: `jiya.py --no-voice`.
- If the Kokoro virtualenv, model files, or worker are missing, the configured
  voice is unknown, synthesis fails, or it times out (240 s), Jiya shows a
  friendly message and keeps the reply as text. After a runtime voice failure
  in chat, the session stays text-only.
- Temporary WAVs stay in `output/` (Git-ignored) only while playing and are
  deleted unless `retain_audio` is true.

## Tests

- `python -m unittest discover -s tests` -> **140 tests pass** on Python 3.13.14.
- New tests cover: factory selection, voice-list parsing/caching, missing
  runtime/model messages, text via stdin, key removal from worker env, WAV
  validation, failure/timeout cleanup, worker CLI error lines, gateway voice
  matching, status wording, text-only fallback, and missing configured voice.
- Tests use fake runners; they do not play audio or touch the real DB/network.
