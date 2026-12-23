import json
import pathlib
import sys
import soundfile as sf
from kokoro import KPipeline

ROOT = pathlib.Path(__file__).resolve().parent


def speak_soft(text: str, out_path: str = "soft_reply.wav", voice: str | None = None, lang_code: str = "a") -> None:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["kokoro_fallback"]
    chosen_voice = voice or cfg["english_soft_voice"]
    pipeline = KPipeline(lang_code=lang_code)
    chunks = [audio for _, _, audio in pipeline(text, voice=chosen_voice, speed=cfg["speed"])]
    if not chunks:
        raise RuntimeError("No audio generated.")
    import numpy as np
    combined = np.concatenate(chunks)
    sf.write(out_path, combined, 24000)
    print(f"Saved audio to {out_path} using voice '{chosen_voice}'")


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]).strip() or "Good evening. Let me know how I can help."
    speak_soft(message)
