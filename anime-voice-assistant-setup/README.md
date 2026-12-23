# Local AI Anime Voice Assistant Setup

This bundle configures a local, open-source voice pipeline using **GPT-SoVITS** (`api_v2.py` on `127.0.0.1:9880`) for zero-shot anime voice cloning, plus a lightweight **Kokoro-82M** fallback preset for CPU-only machines.

## Recommended Soft Voice Profile

1. **Primary (GPT-SoVITS zero-shot clone):**
   - Record or place a clean, dry 3-to-10-second `.wav` clip (no background music or reverb) at `voices/soft_anime_ref.wav`.
   - Look for a gentle, warm, calm speaking cadence (sometimes tagged "soft", "whisper", "calm", or "iyashikei" in community packs).
   - Write the exact spoken words of that clip inside `voices/soft_anime_ref.txt`.
   - Tuning parameters pre-set in `config.json`:
     - `top_k`: `10` (stable, smooth delivery)
     - `top_p`: `0.85` (controls randomness without harsh spikes)
     - `temperature`: `0.7` (calmer, softer intonation than `1.0`)
     - `speed_factor`: `0.95` (slightly unhurried, gentle pacing)
     - `fragment_interval`: `0.35` (natural breathing pause between clauses)

2. **Lightweight Preset Alternative (Kokoro-82M, Apache-2.0, CPU-friendly):**
   - English soft/warm voices: `af_heart` (Grade A, warm default), `af_nicole` (Grade B-, soft breathy/ASMR tone), or `af_bella` (Grade A-).
   - Japanese female voice: `jf_alpha` (Grade C+, natural Japanese).
   - Run `python kokoro_soft_tts.py "Good evening. How can I help?"` for instant local audio without a GPU.

## Quick Setup (GPT-SoVITS)

1. Run the installer script for your OS:
   - Linux / macOS: `bash setup_gpt_sovits.sh` (pass `CPU` as the first argument if you have no NVIDIA GPU, e.g. `bash setup_gpt_sovits.sh CPU`).
   - Windows (PowerShell): `.\setup_gpt_sovits.ps1` (pass `-Device CPU` for CPU-only).
2. Place your 3-to-10-second reference clip at `voices/soft_anime_ref.wav` and update `voices/soft_anime_ref.txt` with its exact transcript.
3. Start the GPT-SoVITS API server inside the cloned `GPT-SoVITS` folder:
   ```bash
   python api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml
   ```
4. Test speech generation from this folder:
   ```bash
   pip install -r requirements.txt
   python speak_assistant.py "Welcome back! Tell me what you are working on today."
   ```
