"""Local HTTP server for Jiya's interactive Web Avatar GUI (stdlib only).

Serves the static avatar UI from ``web/`` on ``127.0.0.1`` and exposes local
JSON/WAV endpoints backed by the real ``Assistant`` and ``SpeechGateway``:
- GET  /api/status  -> assistant, provider, memory counts, and speech status
- POST /api/chat    -> routes through Assistant (skills, memory, OpenRouter/Ollama/Demo)
- POST /api/tts     -> synthesizes local Kokoro/SAPI5 WAV audio (if enabled)
- POST /api/listen  -> runs one local push-to-talk STT window (if enabled)
"""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

from .assistant import Assistant
from .speech import SpeechUnavailable

_MAX_BODY_BYTES = 256 * 1024


def _json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def make_handler(assistant: Assistant, web_root: Path):
    """Build a request handler class bound to one Assistant and web_root."""
    resolved_root = Path(web_root).resolve()
    lock = threading.Lock()

    class JiyaWebHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            # Keep terminal clean unless debugging.
            return

        def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, status: int, payload: dict) -> None:
            self._send_bytes(status, "application/json; charset=utf-8", _json_bytes(payload))

        def _read_json_body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("Invalid Content-Length.") from None
            if length < 0 or length > _MAX_BODY_BYTES:
                raise ValueError("Request body is too large.")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError("Expected valid JSON.") from None
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            return data

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "name": assistant.name,
                        "provider": assistant.provider.display_name,
                    },
                )
                return
            if path == "/api/status":
                speech = assistant.speech.status()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "name": assistant.name,
                        "provider": assistant.provider.display_name,
                        "is_remote": assistant.provider.is_remote,
                        "details": assistant.provider.details,
                        "memories": assistant.memory.memory_count(),
                        "history": assistant.memory.history_count(),
                        "tts_available": speech.tts_available,
                        "tts_provider": speech.tts_provider,
                        "voice_id": speech.voice_id,
                        "stt_available": speech.stt_available,
                        "stt_provider": speech.stt_provider,
                    },
                )
                return

            rel = "index.html" if path in {"", "/"} else unquote(path.lstrip("/"))
            candidate = (resolved_root / rel).resolve()
            try:
                candidate.relative_to(resolved_root)
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Access denied."})
                return
            if not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return
            ctype, _ = mimetypes.guess_type(str(candidate))
            if ctype and ctype.startswith("text/"):
                ctype = f"{ctype}; charset=utf-8"
            elif candidate.suffix.lower() == ".js":
                ctype = "application/javascript; charset=utf-8"
            try:
                data = candidate.read_bytes()
            except OSError:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Could not read file."})
                return
            self._send_bytes(HTTPStatus.OK, ctype or "application/octet-stream", data)

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            try:
                body = self._read_json_body()
            except ValueError as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            if path == "/api/chat":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Please enter a message."})
                    return
                with lock:
                    response = assistant.handle_input(text)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "reply": response.text,
                        "speak_text": response.speak_text,
                        "should_exit": response.should_exit,
                        "provider": assistant.provider.display_name,
                        "is_remote": assistant.provider.is_remote,
                    },
                )
                return

            if path == "/api/tts":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No text to speak."})
                    return
                try:
                    wav_bytes = assistant.speech.synthesize_wav_bytes(text)
                except SpeechUnavailable as error:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)})
                    return
                self._send_bytes(HTTPStatus.OK, "audio/wav", wav_bytes)
                return

            if path == "/api/listen":
                try:
                    result = assistant.speech.listen()
                except SpeechUnavailable as error:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "text": result.text,
                        "empty": result.empty,
                        "duration_seconds": result.duration_seconds,
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint."})

    return JiyaWebHandler


class JiyaWebServer:
    """Manage a local ThreadingHTTPServer for Jiya's Web Avatar GUI."""

    def __init__(
        self,
        assistant: Assistant,
        *,
        host: str = "127.0.0.1",
        port: int = 8080,
        web_root: Path | None = None,
    ):
        self.assistant = assistant
        self.host = host
        self.web_root = Path(web_root) if web_root is not None else assistant.config.root / "web"
        handler = make_handler(assistant, self.web_root)
        try:
            self.httpd = ThreadingHTTPServer((host, port), handler)
        except OSError:
            # Fall back to an ephemeral port if 8080 is already taken.
            self.httpd = ThreadingHTTPServer((host, 0), handler)
        self.port = int(self.httpd.server_address[1])
        self.url = f"http://{self.host}:{self.port}/"
        self._thread: threading.Thread | None = None

    def start_background(self) -> str:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self._thread.start()
        return self.url

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def close(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


def run_web(
    assistant: Assistant,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    open_browser: bool = True,
    output: Callable[[str], None] = print,
    error_output: Callable[[str], None] = print,
) -> int:
    """Start the local Web Avatar GUI server and open it in the default browser."""
    web_root = assistant.config.root / "web"
    if not (web_root / "index.html").is_file():
        error_output(f"Web Avatar files were not found in {web_root}.")
        return 1

    server = JiyaWebServer(assistant, host=host, port=port, web_root=web_root)
    output(f"{assistant.name} Web Avatar GUI running at {server.url}")
    output(f"Provider: {assistant.provider.display_name}")
    output("Press Ctrl+C in this window to stop the server.")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(server.url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        output("\nStopping Jiya Web Avatar server...")
    finally:
        assistant.skills.timers.cancel_all()
        server.close()
    return 0
