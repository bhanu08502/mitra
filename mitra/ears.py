"""Microphone, wake word and speech-to-text."""

import collections
import logging
import queue
import re
import time

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from openwakeword.model import Model as WakeModel
from openwakeword.utils import download_models

from .config import CONFIG

log = logging.getLogger("mitra.ears")

RATE = 16000
CHUNK = 1280  # 80 ms, what openWakeWord expects


class Ears:
    def __init__(self, on_level=None):
        self.on_level = on_level or (lambda level: None)
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self.noise_floor = 300.0

        # Wake mode "name": listen for the assistant's name in transcribed speech.
        # Anything else: an openWakeWord model such as hey_jarvis.
        self.name_mode = CONFIG.wake_word.lower() in ("name", CONFIG.name.lower())
        self.wake = None
        if not self.name_mode:
            if not CONFIG.wake_word.endswith(".onnx"):
                download_models(model_names=[CONFIG.wake_word])
            self.wake = WakeModel(wakeword_models=[CONFIG.wake_word], inference_framework="onnx")
        self._name_re = _name_pattern(CONFIG.name)
        self._reset_segment()
        self.whisper = WhisperModel(CONFIG.whisper_model, device="cpu", compute_type="int8")

        self.stream = sd.InputStream(
            samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=self._callback
        )
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        self._q.put(indata[:, 0].copy())

    def read(self, timeout: float = 0.1) -> np.ndarray | None:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self) -> None:
        """Drop buffered audio (e.g. our own voice while speaking) and reset the wake model."""
        while not self._q.empty():
            self._q.get_nowait()
        if self.wake:
            self.wake.reset()
        self._reset_segment()

    # ---- wake word -------------------------------------------------------
    def check_wake(self, chunk: np.ndarray) -> str | None:
        """Feed one idle chunk. Returns None (not woken), "" (woken, no command yet)
        or the command spoken together with the name ("Mitra, open Safari" -> "open Safari")."""
        if self.wake:
            self._track_noise(_rms(chunk))
            scores = self.wake.predict(chunk)
            return "" if max(scores.values()) >= CONFIG.wake_threshold else None

        audio = self._segment(chunk)
        if audio is None:
            return None
        text = self.transcribe(audio, log_text=False)
        m = self._name_re.search(text)
        if not m:
            return None
        command = (text[:m.start()] + " " + text[m.end():]).strip(" ,.!?-")
        log.info("wake by name: %r -> command %r", text, command)
        return command if len(command.split()) >= 2 else ""

    def _track_noise(self, rms: float) -> None:
        self.noise_floor = 0.98 * self.noise_floor + 0.02 * min(rms, 3000)

    def _reset_segment(self) -> None:
        self._pre = collections.deque(maxlen=6)  # ~0.5 s of audio before speech starts
        self._seg: list[np.ndarray] = []
        self._silent = 0.0

    def _segment(self, chunk: np.ndarray) -> np.ndarray | None:
        """Cut idle audio into utterances; return one when the speaker pauses."""
        rms = _rms(chunk)
        loud = rms > max(self.noise_floor * 2.5, 350)
        if not self._seg:
            if loud:
                self._seg = [*self._pre, chunk]
                self._silent = 0.0
            else:
                self._track_noise(rms)
                self._pre.append(chunk)
            return None
        self._seg.append(chunk)
        self._silent = 0.0 if loud else self._silent + CHUNK / RATE
        duration = len(self._seg) * CHUNK / RATE
        if self._silent >= 0.7 or duration >= 8:
            audio = np.concatenate(self._seg)
            speech = duration - self._silent
            self._reset_segment()
            return audio if speech >= 0.3 else None
        return None

    # ---- recording -------------------------------------------------------
    def record_utterance(self, wait_for_speech: float = 6.0, max_seconds: float = 20.0,
                         silence_end: float = 1.0) -> np.ndarray | None:
        """Record until the speaker pauses. Returns None if nobody spoke."""
        threshold = max(self.noise_floor * 2.5, 400)
        frames, started, silent_for = [], False, 0.0
        t0 = time.monotonic()
        while True:
            chunk = self.read(timeout=0.5)
            if chunk is None:
                continue
            rms = _rms(chunk)
            self.on_level(min(rms / 4000, 1.0))
            frames.append(chunk)
            dt = len(chunk) / RATE
            if rms > threshold:
                started, silent_for = True, 0.0
            elif started:
                silent_for += dt
                if silent_for >= silence_end:
                    break
            elapsed = time.monotonic() - t0
            if not started and elapsed > wait_for_speech:
                self.on_level(0)
                return None
            if elapsed > max_seconds:
                break
        self.on_level(0)
        return np.concatenate(frames)

    def transcribe(self, audio: np.ndarray, log_text: bool = True) -> str:
        pcm = audio.astype(np.float32) / 32768.0
        segments, _ = self.whisper.transcribe(
            pcm, language="en", beam_size=1, vad_filter=True,
            condition_on_previous_text=False,
        )
        text = " ".join(s.text for s in segments if s.no_speech_prob < 0.6).strip()
        if log_text:  # idle room speech is never written to the log
            log.info("heard: %r", text)
        return text


def _name_pattern(name: str) -> re.Pattern:
    """The name, an optional "hey/hi/ok" before it, and common mis-transcriptions
    (Whisper sometimes writes "Hey Mitra" as "Hamitra")."""
    n = re.escape(name.lower())
    variants = {n}
    if name.lower() == "mitra":
        variants |= {"mithra", "meetra", "mittra", "mitraa", "mitrah"}
    alt = "|".join(sorted(variants, key=len, reverse=True))
    return re.compile(rf"(?:\b(?:hey|hi|hello|ok|okay)[\s,]+)?\b\w{{0,3}}(?:{alt})\b[\s,.!?]*", re.I)


def _rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
