# Phase 2 TTS Options, Licence Review, and Decision

> **POST-PHASE-2 UPDATE (2026-12-23):** After explicit user approval, a local
> Kokoro-82M ONNX voice was added as provider `kokoro`. The first preset
> `af_nicole` was replaced after listening feedback with `af_heart` at speed
> 1.1. See `KOKORO_VOICE.md` for installed files, hashes, licences, measured
> speed, and tests. The sections below remain the Phase 2 research/decision
> record for the built-in Windows SAPI5 voice, which is still available as
> `windows_sapi`.

Checked on 2026-12-23 for the Jiya Windows assistant. This document records
why Phase 2 uses the built-in Windows voice and why nothing was downloaded.
It is a research summary, not legal advice.

## PC constraints measured

- Windows 11 Home Single Language, build 26300, 64-bit.
- AMD Ryzen 3 7320U with integrated Radeon graphics (4 cores, 8 logical
  processors, 512 MB reported adapter memory).
- 7.21 GB usable RAM (8 GB class), about 260 GB free on C:.
- Python 3.13.14 and 3.12.10 already installed.
- Built-in Windows SAPI5 voices found: `Microsoft David Desktop` and
  `Microsoft Zira Desktop` (both en-US, enabled; default was David).
- Audio output devices present: Realtek Audio and AMD High Definition Audio
  Device. No microphone was used or recorded.

## Options compared

| Option | Local or cloud | Footprint / requirements | Licence and voice rights checked | Phase 2 decision |
| --- | --- | --- | --- | --- |
| Windows built-in SAPI5 via `System.Speech` (Microsoft David/Zira Desktop) | Local | Already installed; zero downloads; standard-library Python + PowerShell 5.1 | Windows/SAPI component under Microsoft's EULA, not an open-source model; voices are generic Microsoft presets and not redistributed by this project | **Chosen.** Works offline now, smallest footprint, and fits the PC limits. |
| Piper (`OHF-Voice/piper1-gpl`) | Local | Requires a Piper package/runtime and one or more voice model downloads; CPU-friendly but adds dependencies and disk use | Engine is GPL-3.0-or-later. The project's licensing notes say the engine does not grant rights to voice models; each voice's `MODEL_CARD` lists its dataset licence and fine-tuning lineage, which must be reviewed per voice | Not installed in Phase 2. Viable later, but needs approval for downloads and model-by-model licence checks. |
| Kokoro-82M | Local | 82M-parameter model plus a PyTorch or ONNX runtime and model files; downloads and memory use are much larger than the built-in voice | Official model card/repository states Apache-2.0 for the model/repo; third-party runtimes and any extra assets keep their own licences | Not chosen for Phase 2 on this 8 GB RAM / limited-storage guidance; no packages or model downloaded. |
| Hosted/cloud TTS service | Cloud | Small local footprint, but needs an account/API key and internet; sends reply text to a third party | Service-specific terms, data handling, free limits, and possible costs apply; no service was selected or configured | Not chosen. Keeps text/audio local and avoids new accounts, costs, and cloud data sharing in Phase 2. |

## Official references reviewed

- Microsoft SAPI 5.1 End-User License Agreement (Windows component terms):
  https://learn.microsoft.com/en-us/previous-versions/ms985690(v=msdn.10)
- Microsoft `System.Speech.Synthesis.SpeechSynthesizer` (.NET API used through
  Windows PowerShell 5.1):
  https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer
- Piper licensing notes (engine GPL-3.0-or-later; model-card dataset and
  fine-tuning lineage review):
  https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md
- Kokoro-82M model card and licence (Apache-2.0):
  https://huggingface.co/hexgrad/Kokoro-82M
  https://github.com/hexgrad/kokoro/blob/main/LICENSE

## Decision and boundaries

- Engine: `windows_sapi`, implemented behind `app/speech/tts_base.py` and
  `app/speech/tts_windows.py`; `app/speech/gateway.py` owns playback, output
  retention, and text-only fallback.
- Default voice ID: `Microsoft Zira Desktop` (a generic Windows preset).
  `Microsoft David Desktop` is also available; leaving `voice_id` blank uses
  the Windows default.
- This is **not** a custom-trained Jiya/Airi voice and does not claim to be an
  original trained character voice. The Windows voice is a local preset only.
  Any later custom voice would require a lawful, consenting single-speaker
  dataset (Phase 4/5) and is not started here.
- No microphone, speech recognition, model download, package install, account
  signup, or training occurred.
- Reply text is synthesized locally. Nothing is sent over the network by TTS.
- `speed` (0.5-2.0) maps to SAPI `Rate` -10..10 with
  `round((speed - 1.0) * 10)`, clamped to -10..10.
- Temporary WAVs are deleted after playback by default (`retain_audio: false`).
  Setting `retain_audio: true` keeps reply WAVs in the configured
  `output_folder` (default `output`, relative to the project and ignored by
  `.gitignore`).

## Test evidence

- Initial SAPI probe (no playback, no downloads): Zira generated mono 16-bit
  22,050 Hz WAV files for an English line and a Japanese-expression line
  (8.48 s and 10.78 s).
- Adapter verification with `WindowsSapiTts` after implementation:
  - Installed voices returned: `Microsoft David Desktop`,
    `Microsoft Zira Desktop`.
  - English test line: 6.06 s, mono, 16-bit, 22,050 Hz, 267,230 bytes.
  - Japanese-expression line ("Ohayo! Yatta! Sugoi! Daijobu? Ehehe."):
    10.30 s, mono, 16-bit, 22,050 Hz, 454,208 bytes.
- `jiya.py --say "Hello! Ohayo! Yatta! This is Jiya speaking locally."`
  printed the status lines, reported playback with `Microsoft Zira Desktop`
  (6.4 s), deleted the temporary WAV, and exited 0. The playback call
  completed without error; use `--say` on your speakers to confirm volume and
  sound quality.
- Automated tests use fake adapters and players, so they do not play sound,
  depend on installed voices, or touch the real database or network.
