"""Local Windows SAPI5 speech-to-text adapter using built-in System.Speech.

No packages, models, or network access are used. A short fixed PowerShell
script compiles a small C# helper (Add-Type) that opens the default microphone
through System.Speech, recognizes one push-to-talk window, prints progress
lines (STT_STATE=...), and prints the transcript base64-encoded so quotes and
Unicode are safe. Microphone audio is never written to disk and never leaves
the PC; the microphone is open only while this one command runs.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import threading
from pathlib import Path

from .stt_base import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    SttAdapter,
    SttError,
    SttResult,
    StateCallback,
)


_LISTEN_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$code = @'
using System;
using System.Diagnostics;
using System.Globalization;
using System.Speech.Recognition;
using System.Text;
using System.Threading;

public static class JiyaSttListener {
    private static string Flatten(string message) {
        if (message == null) return "unknown error";
        string[] parts = message.Split(new char[] { '\r', '\n', '\t' }, StringSplitOptions.RemoveEmptyEntries);
        return string.Join(" ", parts).Trim();
    }

    public static int Run(double maxSeconds, string cultureName) {
        SpeechRecognitionEngine engine = null;
        Stopwatch sw = Stopwatch.StartNew();
        try {
            CultureInfo culture = CultureInfo.GetCultureInfo(cultureName);
            engine = new SpeechRecognitionEngine(culture);
            engine.LoadGrammar(new DictationGrammar());
            engine.InitialSilenceTimeout = TimeSpan.FromSeconds(maxSeconds);
            engine.BabbleTimeout = TimeSpan.FromSeconds(maxSeconds);
            engine.EndSilenceTimeout = TimeSpan.FromMilliseconds(500);
            engine.EndSilenceTimeoutAmbiguous = TimeSpan.FromMilliseconds(800);

            ManualResetEvent completed = new ManualResetEvent(false);
            RecognizeCompletedEventArgs completedArgs = null;
            object gate = new object();
            bool listeningPrinted = false;

            engine.RecognizeCompleted += delegate(object sender, RecognizeCompletedEventArgs e) {
                lock (gate) { completedArgs = e; }
                completed.Set();
            };
            engine.AudioStateChanged += delegate(object sender, AudioStateChangedEventArgs e) {
                if (e.AudioState == AudioState.Silence || e.AudioState == AudioState.Speech) {
                    if (!listeningPrinted) {
                        listeningPrinted = true;
                        Console.Out.WriteLine("STT_STATE=LISTENING");
                        Console.Out.Flush();
                    }
                }
            };

            Console.Out.WriteLine("STT_STATE=STARTING");
            Console.Out.Flush();
            engine.SetInputToDefaultAudioDevice();
            engine.RecognizeAsync(RecognizeMode.Single);

            int waitMs = (int)Math.Min(maxSeconds * 1000.0 + 500.0, 60000.0);
            bool signaled = completed.WaitOne(waitMs);
            if (!signaled) {
                Console.Out.WriteLine("STT_STATE=CANCELLING");
                Console.Out.Flush();
                engine.RecognizeAsyncCancel();
                signaled = completed.WaitOne(4000);
            }
            if (!signaled) {
                Console.Error.WriteLine("STT_ERROR=recognition did not stop in time");
                return 1;
            }
            RecognizeCompletedEventArgs args = null;
            lock (gate) { args = completedArgs; }
            if (args != null && args.Error != null) {
                Console.Error.WriteLine("STT_ERROR=" + Flatten(args.Error.Message));
                return 1;
            }
            if (args != null && args.Result != null && !string.IsNullOrEmpty(args.Result.Text)) {
                string b64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(args.Result.Text));
                Console.Out.WriteLine("STT_TEXT_B64=" + b64);
                Console.Out.WriteLine("STT_CONFIDENCE=" + args.Result.Confidence.ToString("0.###", CultureInfo.InvariantCulture));
                Console.Out.WriteLine("STT_DURATION=" + sw.Elapsed.TotalSeconds.ToString("0.00", CultureInfo.InvariantCulture));
            } else {
                Console.Out.WriteLine("STT_EMPTY=1");
                Console.Out.WriteLine("STT_DURATION=" + sw.Elapsed.TotalSeconds.ToString("0.00", CultureInfo.InvariantCulture));
            }
            Console.Out.Flush();
            return 0;
        } catch (Exception ex) {
            Console.Error.WriteLine("STT_ERROR=" + Flatten(ex.Message));
            return 1;
        } finally {
            if (engine != null) {
                try { engine.SetInputToNull(); } catch {}
                try { engine.Dispose(); } catch {}
            }
        }
    }
}
'@
Add-Type -TypeDefinition $code -ReferencedAssemblies 'System.Speech'
$listenerExit = [JiyaSttListener]::Run([double]$env:JIYA_STT_MAX_SECONDS, 'en-US')
exit $listenerExit
"""


def parse_listener_output(
    stdout: str,
    stderr: str,
    returncode: int,
    *,
    state_callback: StateCallback | None = None,
) -> SttResult:
    """Turn one listener run's output into an SttResult or raise SttError."""
    text = ""
    confidence = 0.0
    duration = 0.0
    empty = False
    saw_error = ""

    def notify(state: str) -> None:
        if state_callback is None:
            return
        try:
            state_callback(state)
        except Exception:
            # A broken status callback must never break listening.
            pass

    for raw_line in (stdout or "").splitlines():
        line = raw_line.lstrip("\ufeff").strip()
        if line == "STT_STATE=STARTING":
            notify(LISTEN_STATE_STARTING)
        elif line == "STT_STATE=LISTENING":
            notify(LISTEN_STATE_LISTENING)
        elif line.startswith("STT_TEXT_B64="):
            encoded = line[len("STT_TEXT_B64="):].strip()
            try:
                text = base64.b64decode(encoded).decode("utf-8", errors="replace").strip()
            except (ValueError, UnicodeDecodeError):
                raise SttError(
                    "Windows speech recognition returned a transcript that couldn't be read. "
                    "Please try /listen again, or just type your message."
                ) from None
        elif line.startswith("STT_CONFIDENCE="):
            try:
                confidence = float(line[len("STT_CONFIDENCE="):].strip())
            except ValueError:
                confidence = 0.0
        elif line.startswith("STT_DURATION="):
            try:
                duration = float(line[len("STT_DURATION="):].strip())
            except ValueError:
                duration = 0.0
        elif line.startswith("STT_EMPTY="):
            empty = True
        elif line.startswith("STT_ERROR="):
            saw_error = line[len("STT_ERROR="):].strip()

    if returncode != 0:
        detail = saw_error or " ".join((stderr or "").split()) or f"exit code {returncode}"
        if len(detail) > 240:
            detail = detail[:237].rstrip() + "..."
        raise SttError(
            f"Windows speech recognition couldn't finish listening ({detail}). "
            "Typed chat still works; you can also try /listen again."
        )
    return SttResult(
        provider="windows_sapi",
        text=text,
        confidence=confidence,
        duration_seconds=duration,
        empty=empty or not text,
    )


class WindowsSapiStt(SttAdapter):
    """Push-to-talk recognition through the recognizer already installed in Windows."""

    provider_name = "windows_sapi"
    display_name = "Windows built-in speech recognition (SAPI5, local)"
    is_local = True
    data_handling = (
        "Speech is recognized locally by Windows on this PC. The microphone opens only "
        "for one /listen push-to-talk window at a time, audio is never saved to disk, "
        "and nothing is sent over the network."
    )

    def __init__(
        self,
        *,
        powershell_path: str | None = None,
        popen_factory=None,
        max_listen_seconds: float = 8.0,
        setup_grace_seconds: float = 20.0,
    ):
        self._powershell_path = powershell_path
        self._popen_factory = popen_factory if popen_factory is not None else subprocess.Popen
        self.max_listen_seconds = float(max_listen_seconds)
        self.setup_grace_seconds = float(setup_grace_seconds)

    def _powershell(self) -> str | None:
        if self._powershell_path:
            return self._powershell_path
        found = shutil.which("powershell.exe")
        if found:
            return found
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        candidate = system_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.is_file():
            return str(candidate)
        return None

    def _command(self) -> list[str]:
        powershell = self._powershell()
        if not powershell:
            raise SttError(
                "Windows PowerShell 5.1 wasn't found, so the built-in speech recognition "
                "can't be used. Typed chat still works."
            )
        return [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            base64.b64encode(_LISTEN_SCRIPT.encode("utf-16-le")).decode("ascii"),
        ]

    def listen(self, *, state_callback: StateCallback | None = None) -> SttResult:
        seconds = max(1.0, min(30.0, self.max_listen_seconds))
        env = os.environ.copy()
        env["JIYA_STT_MAX_SECONDS"] = f"{seconds:.2f}"
        popen_kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "env": env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            process = self._popen_factory(self._command(), **popen_kwargs)
        except FileNotFoundError:
            raise SttError(
                "Windows PowerShell 5.1 couldn't be started, so speech recognition is "
                "unavailable. Typed chat still works."
            ) from None
        except OSError as error:
            raise SttError(
                f"Windows speech recognition couldn't start ({error}). Typed chat still works."
            ) from None

        # Watchdog: the listener normally bounds itself, but never hang the CLI.
        timeout_seconds = seconds + self.setup_grace_seconds
        watchdog = threading.Timer(timeout_seconds, _kill_process, args=(process,))
        watchdog.daemon = True
        watchdog.start()
        try:
            stdout_text, stderr_text = process.communicate()
        except KeyboardInterrupt:
            _kill_process(process)
            raise
        finally:
            watchdog.cancel()

        result = parse_listener_output(
            stdout_text or "",
            stderr_text or "",
            process.returncode if process.returncode is not None else 1,
            state_callback=state_callback,
        )
        return result

    def __repr__(self) -> str:
        return f"WindowsSapiStt(max_listen_seconds={self.max_listen_seconds!r})"


def _kill_process(process: subprocess.Popen) -> None:
    try:
        process.kill()
    except Exception:
        pass
