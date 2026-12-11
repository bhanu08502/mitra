"""Text to speech using the built-in macOS `say` command."""

import re
import subprocess
import threading

from .config import CONFIG


class Voice:
    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def speak(self, text: str) -> None:
        """Speak and block until finished (or stopped)."""
        text = _clean(text)
        if not text:
            return
        with self._lock:
            self._proc = subprocess.Popen(
                ["say", "-v", CONFIG.voice, "-r", str(CONFIG.speech_rate), text]
            )
        self._proc.wait()
        with self._lock:
            self._proc = None

    def stop(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()


def chime(kind: str = "wake") -> None:
    sound = {"wake": "Tink", "done": "Pop", "error": "Basso"}.get(kind, "Tink")
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{sound}.aiff"])


def _clean(text: str) -> str:
    # Strip markdown so `say` doesn't read out asterisks and hashes.
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()
