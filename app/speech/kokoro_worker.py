"""Isolated worker that runs inside Jiya's optional Kokoro ONNX runtime.

This file uses only the standard library plus the packages installed in
anime-voice-assistant-setup/.venv (kokoro-onnx, numpy, onnxruntime, espeak).
Jiya's main Python process never imports these third-party packages.

Commands:
    list       Print one VOICE=<name> line per voice in the voices file.
    synthesize Read UTF-8 text from stdin and write a 16-bit mono WAV.

Errors are reported as one "KOKORO_ERROR: <message>" line on stderr so the
main app can show a short, friendly message. No network access is used.
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

MIN_KOKORO_SPEED = 0.5
MAX_KOKORO_SPEED = 2.0


def _fail(message: object) -> int:
    text = " ".join(str(message).split())
    print(f"KOKORO_ERROR: {text[:500]}", file=sys.stderr)
    return 1


def _load_voice_names(voices_path: Path) -> list[str]:
    import numpy as np

    with np.load(str(voices_path), allow_pickle=False) as voices:
        return sorted(str(name) for name in voices.files)


def _write_wav(output_path: Path, samples, sample_rate: int) -> None:
    import numpy as np

    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        raise ValueError("the engine generated no audio samples")
    if sample_rate <= 0:
        raise ValueError(f"invalid sample rate {sample_rate}")
    audio = np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(int(sample_rate))
        wav_file.writeframes(pcm.tobytes())


def _command_list(args: argparse.Namespace) -> int:
    voices_path = Path(args.voices)
    if not voices_path.is_file():
        return _fail(f"Kokoro voices file was not found: {voices_path}")
    try:
        names = _load_voice_names(voices_path)
    except Exception as error:  # pragma: no cover - exercised by real models only
        return _fail(f"Kokoro couldn't read its voices file: {error}")
    if not names:
        return _fail("Kokoro's voices file contains no voices.")
    for name in names:
        print(f"VOICE={name}")
    return 0


def _command_synthesize(args: argparse.Namespace) -> int:
    model_path = Path(args.model)
    voices_path = Path(args.voices)
    output_path = Path(args.output)
    if not model_path.is_file():
        return _fail(f"Kokoro model file was not found: {model_path}")
    if not voices_path.is_file():
        return _fail(f"Kokoro voices file was not found: {voices_path}")
    if not MIN_KOKORO_SPEED <= args.speed <= MAX_KOKORO_SPEED:
        return _fail(
            f"Kokoro speed must be between {MIN_KOKORO_SPEED} and {MAX_KOKORO_SPEED}, got {args.speed}."
        )

    text = sys.stdin.read().strip()
    if not text:
        return _fail("There is no text to speak.")

    try:
        names = _load_voice_names(voices_path)
        if args.voice not in names:
            return _fail(
                f"The voice '{args.voice}' isn't in Kokoro's voices file. Available voices: "
                + ", ".join(names)
            )
        from kokoro_onnx import Kokoro

        engine = Kokoro(str(model_path), str(voices_path))
        audio, sample_rate = engine.create(
            text,
            voice=args.voice,
            speed=args.speed,
            lang=args.lang,
        )
        _write_wav(output_path, audio, sample_rate)
    except Exception as error:
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
        return _fail(f"Kokoro couldn't generate audio: {error}")

    print(f"VOICE={args.voice}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Jiya's isolated Kokoro ONNX worker.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List voice names in a voices file.")
    list_parser.add_argument("--voices", required=True)
    list_parser.set_defaults(handler=_command_list)

    synth_parser = subparsers.add_parser(
        "synthesize", help="Read text from stdin and write a WAV file."
    )
    synth_parser.add_argument("--model", required=True)
    synth_parser.add_argument("--voices", required=True)
    synth_parser.add_argument("--output", required=True)
    synth_parser.add_argument("--voice", default="af_nicole")
    synth_parser.add_argument("--speed", type=float, default=0.95)
    synth_parser.add_argument("--lang", default="en-us")
    synth_parser.set_defaults(handler=_command_synthesize)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 2
    try:
        return int(args.handler(args))
    except Exception as error:  # pragma: no cover - last-resort friendly error
        return _fail(f"Kokoro worker failed: {error}")


if __name__ == "__main__":
    raise SystemExit(main())
