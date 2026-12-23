import json
import pathlib
import sys
import requests

ROOT = pathlib.Path(__file__).resolve().parent


def synthesize(text: str, out_path: str = "reply.wav", lang: str | None = None) -> pathlib.Path:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    ref_audio = (ROOT / cfg["ref_audio_path"]).resolve()
    prompt_text = (ROOT / cfg["prompt_text_file"]).read_text(encoding="utf-8").strip()

    if not ref_audio.exists():
        raise FileNotFoundError(
            f"Missing reference clip: {ref_audio}. Add a clean 3-10s .wav clip first."
        )

    payload = {
        "text": text,
        "text_lang": lang or cfg["text_lang"],
        "ref_audio_path": str(ref_audio),
        "prompt_text": prompt_text,
        "prompt_lang": cfg["prompt_lang"],
        "text_split_method": cfg["text_split_method"],
        "media_type": cfg["media_type"],
        "streaming_mode": cfg["streaming_mode"],
        "top_k": cfg["top_k"],
        "top_p": cfg["top_p"],
        "temperature": cfg["temperature"],
        "speed_factor": cfg["speed_factor"],
        "fragment_interval": cfg["fragment_interval"],
        "repetition_penalty": cfg["repetition_penalty"],
    }

    resp = requests.post(cfg["api_url"], json=payload, timeout=120)
    resp.raise_for_status()
    target = pathlib.Path(out_path)
    target.write_bytes(resp.content)
    return target


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]).strip() or "Hi there. Take a breath, and tell me what you need."
    saved = synthesize(message)
    print(f"Saved audio to {saved}")
