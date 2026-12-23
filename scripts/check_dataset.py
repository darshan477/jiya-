#!/usr/bin/env python3
"""Check a pipe-separated TTS metadata file and referenced WAV files."""
import argparse
import csv
from pathlib import Path
import wave

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--audio-dir", required=True)
    args = parser.parse_args()

    metadata = Path(args.metadata)
    audio_dir = Path(args.audio_dir)
    if not metadata.is_file():
        raise SystemExit(f"Metadata file not found: {metadata}")

    errors = []
    seen = set()
    count = 0
    with metadata.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="|")
        for line_no, row in enumerate(reader, start=1):
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if len(row) != 2:
                errors.append(f"Line {line_no}: expected filename|text")
                continue
            filename, transcript = row[0].strip(), row[1].strip()
            if line_no == 1 and filename.lower() == "filename":
                continue
            if not filename or not transcript:
                errors.append(f"Line {line_no}: filename and transcript must be non-empty")
                continue
            if filename in seen:
                errors.append(f"Line {line_no}: duplicate filename {filename}")
                continue
            seen.add(filename)
            path = audio_dir / filename
            if not path.is_file():
                errors.append(f"Line {line_no}: missing audio file {path}")
                continue
            try:
                with wave.open(str(path), "rb") as wav:
                    if wav.getnchannels() != 1:
                        errors.append(f"{filename}: expected mono audio, got {wav.getnchannels()} channels")
                    if wav.getsampwidth() != 2:
                        errors.append(f"{filename}: expected 16-bit PCM WAV")
                    if wav.getnframes() == 0:
                        errors.append(f"{filename}: audio file is empty")
            except (wave.Error, EOFError) as exc:
                errors.append(f"{filename}: invalid/unreadable WAV ({exc})")
            count += 1

    if errors:
        print("Dataset check found issues:")
        for error in errors:
            print(f"- {error}")
        raise SystemExit(1)
    print(f"Checked {count} metadata entries. File existence and basic WAV checks passed.")
    print("This does not verify consent, copyright, transcript accuracy, or model compatibility.")

if __name__ == "__main__":
    main()
