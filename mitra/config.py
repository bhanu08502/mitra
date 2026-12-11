"""Settings, read from environment variables or a .env file in the project root."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path.home() / ".mitra"
DATA_DIR.mkdir(exist_ok=True)

load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Config:
    name: str = _env("MITRA_NAME", "Mitra")
    user_name: str = _env("MITRA_USER_NAME", "")

    # Brain (Ollama)
    model: str = _env("MITRA_MODEL", "llama3.1")
    ollama_host: str = _env("OLLAMA_HOST", "http://localhost:11434")
    keep_alive: str = _env("MITRA_KEEP_ALIVE", "1h")  # keep model warm for fast replies

    # Ears
    # "name" = wake when you say the assistant's name; or an openWakeWord model (hey_jarvis, alexa…) / .onnx path
    wake_word: str = _env("MITRA_WAKE_WORD", "name")
    wake_threshold: float = float(_env("MITRA_WAKE_THRESHOLD", "0.5"))
    whisper_model: str = _env("MITRA_WHISPER_MODEL", "base.en")  # tiny.en / base.en / small.en
    follow_up_seconds: float = float(_env("MITRA_FOLLOW_UP_SECONDS", "5"))

    # Voice
    voice: str = _env("MITRA_VOICE", "Samantha")  # see `say -v '?'`
    speech_rate: int = int(_env("MITRA_SPEECH_RATE", "190"))

    # Safety: shell commands always need a spoken "yes" unless this is set to 1
    auto_approve_shell: bool = _env("MITRA_AUTO_APPROVE_SHELL", "0") == "1"


CONFIG = Config()
MEMORY_FILE = DATA_DIR / "memory.json"
LOG_FILE = DATA_DIR / "mitra.log"
