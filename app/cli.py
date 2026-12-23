"""Command-line interface and entry point for the Phase 3 assistant.

Text chat stays available at all times. When configured, assistant replies are
spoken locally and /listen opens the microphone for one push-to-talk turn.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path
from typing import Callable, TextIO

from .assistant import Assistant
from .config import (
    DEFAULT_CONFIG_PATH,
    PROJECT_ROOT,
    AppConfig,
    ConfigError,
    load_config,
    save_env_value,
)
from .doctor import format_doctor_report, run_doctor
from .memory import MemoryStore, migrate_legacy_files
from .providers import create_provider
from .speech import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    SpeechGateway,
    SpeechUnavailable,
    format_speech_status_lines,
)


def _default_error_output(message: str) -> None:
    print(message, file=sys.stderr)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jiya.py",
        description=(
            "Jiya Phase 3 assistant: text chat with persona, SQLite memory, "
            "optional local voice output, and push-to-talk /listen voice input."
        ),
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to the assistant configuration JSON (default: config/assistant.json).",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Launch the desktop GUI window with the animated anime avatar (jiya.gif).",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Launch the interactive Web Avatar GUI on http://127.0.0.1:8080 and open it in your browser.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for --web (default: 8080).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Network interface for --web (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Run a non-destructive system health check and exit.",
    )
    parser.add_argument(
        "--terminal",
        action="store_true",
        help="Accepted for the existing TERMINAL.bat shortcut; runs the text/voice CLI.",
    )
    parser.add_argument(
        "--no-voice",
        action="store_true",
        help="Force text-only mode for this run without changing config/assistant.json.",
    )
    parser.add_argument(
        "--say",
        "--voice-test",
        dest="say",
        metavar="TEXT",
        help="Speak a short test sentence with the configured local voice, show it as text, and exit.",
    )
    parser.add_argument(
        "--key",
        "--set-key",
        "--change-key",
        dest="set_key",
        action="store_true",
        help="Prompt for an OpenRouter API key and save it to the local .env file (hidden input).",
    )
    return parser


def _startup_migration(config, memory: MemoryStore, home: Path | None = None) -> str | None:
    """One-time, read-only import from the old Jiya JSONL/JSON files."""
    legacy_home = home if home is not None else Path.home()
    report = migrate_legacy_files(
        memory,
        memory_jsonl=legacy_home / ".jiya_memory.jsonl",
        friend_json=legacy_home / ".jiya_friend.json",
    )
    return report.summary()


def _print_banner(assistant: Assistant, output: Callable[[str], None], migration_note: str | None) -> None:
    provider = assistant.provider
    output(f"{assistant.name} - Phase 3 assistant (text chat + optional local voice I/O)")
    output(f"Provider: {provider.display_name}")
    output(f"Details: {provider.details}")
    output(f"Memory: {assistant.memory.path} (local SQLite)")
    for line in format_speech_status_lines(assistant.speech.status()):
        output(line)
    if migration_note:
        output(migration_note)
    output("Type /help for commands, /listen for push-to-talk voice input, or /exit to quit.")


def _listen_once(assistant: Assistant, output: Callable[[str], None]) -> str | None:
    """Handle one /listen push-to-talk turn with a visible recording state."""
    def show_state(state: str) -> None:
        if state == LISTEN_STATE_STARTING:
            output("[Mic: starting...]")
        elif state == LISTEN_STATE_LISTENING:
            output("[Mic: LISTENING - speak now, pause when done]")

    try:
        result = assistant.speech.listen(state_callback=show_state)
    except SpeechUnavailable as error:
        output(f"(Voice input unavailable, keeping typed chat: {error})")
        return None
    except Exception:
        output("(Voice input failed unexpectedly. Typed chat still works; try /listen again.)")
        return None
    finally:
        # Ensure the user always sees that recording stopped when the call ends.
        pass

    output("[Mic: stopped]")
    if result.empty or not result.text.strip():
        output("(I didn't hear any words. You can try /listen again or type your message.)")
        return None
    transcript = result.text.strip()
    output(f"You (voice): {transcript}")
    return transcript


def run_chat(
    assistant: Assistant,
    *,
    input_fn: Callable[[str], str] = input,
    output: Callable[[str], None] = print,
    migration_note: str | None = None,
) -> int:
    """Conversation loop, separated from I/O so it can be tested."""
    _print_banner(assistant, output, migration_note)
    voice_available = assistant.speech.status().tts_available
    assistant.skills.timers.set_notifier(lambda msg: output(f"\n[{msg}]"))
    try:
        while True:
            try:
                user_text = input_fn("You: ")
            except EOFError:
                output("")
                output(f"{assistant.name}: Goodbye!")
                return 0
            except KeyboardInterrupt:
                output("")
                output(f"{assistant.name}: Goodbye!")
                return 0

            if not user_text.strip():
                continue
            if user_text.strip().lower() in {"/listen", "/mic"}:
                try:
                    transcript = _listen_once(assistant, output)
                except KeyboardInterrupt:
                    output("")
                    output("[Mic: stopped]")
                    output(f"{assistant.name}: Goodbye!")
                    return 0
                if not transcript:
                    continue
                user_text = transcript
            try:
                response = assistant.handle_input(user_text)
            except KeyboardInterrupt:
                output("")
                output(f"{assistant.name}: Goodbye!")
                return 0
            if response.text:
                output(f"{assistant.name}: {response.text}")
            if response.should_exit:
                return 0

            if response.speak_text and voice_available:
                try:
                    spoken = assistant.speech.speak(response.speak_text)
                except KeyboardInterrupt:
                    output("")
                    output(f"{assistant.name}: Goodbye!")
                    return 0
                except SpeechUnavailable as error:
                    output(f"(Voice output failed, so replies will stay text-only: {error})")
                    voice_available = False
                except Exception:
                    output(
                        "(Voice output failed, so replies will stay text-only. "
                        "Type /status to check the speech settings.)"
                    )
                    voice_available = False
                else:
                    if spoken.retained and spoken.audio_path is not None:
                        output(f"(Saved local audio: {spoken.audio_path})")
    finally:
        assistant.skills.timers.cancel_all()


def set_api_key_interactive(config_path: str) -> int:
    """Save an OpenRouter API key to the project's .env without echoing it."""
    try:
        config = load_config(config_path)
    except ConfigError as error:
        print(f"Configuration problem: {error}", file=sys.stderr)
        return 1
    env_name = config.llm.api_key_env
    print("Optional: get an OpenRouter key at https://openrouter.ai/keys")
    print(f"The key will be saved only in {config.root / '.env'} (ignored by Git) as {env_name}.")
    try:
        key = getpass.getpass("Paste OpenRouter API key (hidden; blank to cancel): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        print("No key entered. Nothing was changed.")
        return 1
    except Exception:
        # getpass can fail in unusual redirected terminals; fall back to a
        # normal prompt while warning that it may be visible.
        print("Hidden input isn't available here, so the key may be visible while typing.")
        try:
            key = input("Paste OpenRouter API key (blank to cancel): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            print("No key entered. Nothing was changed.")
            return 1
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    if not key:
        print("No key entered. Nothing was changed.")
        return 1
    if any(character.isspace() for character in key):
        print("That doesn't look like a single API key (it contains spaces or line breaks). Nothing was changed.")
        return 1
    try:
        save_env_value(config.root / ".env", env_name, key)
    except ConfigError as error:
        print(f"I couldn't save the key: {error}", file=sys.stderr)
        return 1
    print(f"OpenRouter key saved to .env as {env_name}. Nothing was sent online.")
    if config.llm.provider != "openrouter":
        print("Note: llm.provider is not 'openrouter' in config/assistant.json, so Demo mode stays active.")
    return 0


def run_voice_test(
    config: AppConfig,
    text: str,
    *,
    output: Callable[[str], None] = print,
    error_output: Callable[[str], None] = _default_error_output,
    speech: SpeechGateway | None = None,
) -> int:
    """Speak one local test sentence. No chat provider or network is used."""
    clean_text = (text or "").strip()
    if not clean_text:
        error_output('Voice test needs some text. Example: jiya.py --say "Hello! Yatta! This is Jiya."')
        return 1
    gateway = speech if speech is not None else SpeechGateway(config.speech)
    status = gateway.status()
    for line in format_speech_status_lines(status):
        output(line)
    if not status.tts_available:
        error_output(f"Voice test couldn't speak because voice output is unavailable: {status.reason}")
        error_output(f"Text-only result: {clean_text}")
        return 1
    try:
        result = gateway.speak(clean_text)
    except SpeechUnavailable as error:
        error_output(f"Voice test failed: {error}")
        error_output(f"Text-only result: {clean_text}")
        return 1
    output(
        f"Played locally with {result.voice_id} using {result.provider} "
        f"({result.duration_seconds:.1f}s): {clean_text}"
    )
    if result.retained and result.audio_path is not None:
        output(f"Saved local WAV: {result.audio_path}")
    else:
        output("Temporary WAV was deleted after playback (retain_audio is false).")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    input_fn: Callable[[str], str] | None = None,
    output: Callable[[str], None] | None = None,
    home: Path | None = None,
) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 2

    if args.doctor:
        checks, exit_code = run_doctor(args.config)
        out = output if output is not None else print
        out(format_doctor_report(checks))
        return exit_code

    if args.set_key:
        return set_api_key_interactive(args.config)

    if args.say is not None:
        if args.no_voice:
            print("Choose either --say (voice test) or --no-voice (text-only), not both.", file=sys.stderr)
            return 2
        try:
            config = load_config(args.config)
        except ConfigError as error:
            print(f"Configuration problem: {error}", file=sys.stderr)
            print("The voice test was not started. Fix the settings and run it again.", file=sys.stderr)
            return 1
        return run_voice_test(
            config,
            args.say,
            output=output if output is not None else print,
            error_output=_default_error_output,
        )

    try:
        config = load_config(args.config)
        memory = MemoryStore(config.memory.database_path)
        migration_note = _startup_migration(config, memory, home=home)
        provider = create_provider(config)
        speech = SpeechGateway(config.speech, force_text_only=args.no_voice)
        assistant = Assistant(config, memory, provider, speech=speech)
    except ConfigError as error:
        print(f"Configuration problem: {error}", file=sys.stderr)
        print("The assistant was not started. Fix the settings and run it again.", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(f"Storage problem: {error}", file=sys.stderr)
        print("The assistant was not started. Check the data folder and try again.", file=sys.stderr)
        return 1

    if args.web and not args.terminal:
        from .web import run_web

        return run_web(
            assistant,
            host=args.host,
            port=args.port,
            output=output if output is not None else print,
            error_output=_default_error_output,
        )

    if args.gui and not args.terminal:
        from .gui import run_gui

        return run_gui(
            assistant,
            migration_note=migration_note,
            error_output=_default_error_output,
        )

    return run_chat(
        assistant,
        input_fn=input_fn if input_fn is not None else input,
        output=output if output is not None else print,
        migration_note=migration_note,
    )


if __name__ == "__main__":
    raise SystemExit(main())
