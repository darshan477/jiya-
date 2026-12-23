"""Jiya Phase 3 entry point.

Run the assistant (text chat, optional local voice output, and push-to-talk /listen):
    python jiya.py
    python jiya.py --terminal
    python jiya.py --no-voice
    python jiya.py --say "Hello! Ohayo! Yatta! This is Jiya."

Change the OpenRouter key stored in .env:
    python jiya.py --key

Phase 1 backups are preserved as *.before_phase1.bak (including the earlier
single-file GUI/voice app as jiya.py.before_phase1.bak). Local TTS uses Kokoro-82M
(or Windows SAPI5); push-to-talk STT uses built-in Windows SAPI5 via /listen.
"""

from app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
