"""Mitra: wires the window, the microphone, the brain and the voice together."""

import fcntl
import json
import logging
import queue
import re
import subprocess
import sys
import threading
import time

import ollama
import psutil
import webview

from .brain import Brain
from .config import CONFIG, DATA_DIR, LOG_FILE, ROOT
from .tools import ctx
from .tts import Voice, chime

log = logging.getLogger("mitra")

STOP_PHRASES = re.compile(r"^\W*(never ?mind|cancel|stop|that'?s all|nothing|go to sleep|thanks?,? that'?s it)\W*$", re.I)
YES = re.compile(r"\b(yes|yeah|yep|yup|sure|go ahead|do it|okay|ok|confirm|please do|affirmative)\b", re.I)
NO = re.compile(r"\b(no|nope|don'?t|cancel|stop|wait)\b", re.I)


class Assistant:
    def __init__(self, window: webview.Window):
        self.window = window
        self.cmds: queue.Queue = queue.Queue()
        self.voice = Voice()
        self.ears = None
        self.brain = None
        self.state = "booting"
        self.muted = False
        self.busy = False

    # ------------------------------------------------------------ UI bridge
    def emit(self, kind: str, **data) -> None:
        try:
            self.window.evaluate_js(f"window.mitra && mitra.on({json.dumps({'type': kind, **data})})")
        except Exception:
            pass  # window closing

    def set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.emit("state", state=state, detail=detail)

    # ------------------------------------------------------------ JS API (called from the page)
    def activate(self):
        """Orb clicked / mic button: interrupt speech, or start listening."""
        if self.state == "speaking":
            self.voice.stop()
        elif not self.busy:
            self.cmds.put(("listen", None))

    def submit(self, text: str):
        if text and text.strip():
            self.cmds.put(("text", text.strip()))

    def toggle_mute(self):
        self.muted = not self.muted
        self.set_state("muted" if self.muted else "idle")
        return self.muted

    # ------------------------------------------------------------ startup
    def boot(self) -> None:
        self.window.events.loaded.wait()
        threading.Thread(target=self._stats_loop, daemon=True).start()
        try:
            self.set_state("booting", "Connecting to Ollama…")
            self._ensure_ollama()
            self.brain = Brain(on_tool=lambda n, a: self.emit("tool", name=n, args=a))
            self.set_state("booting", f"Loading {CONFIG.model}…")
            self.brain.warm_up()

            self.set_state("booting", "Calibrating microphone…")
            from .ears import Ears  # heavy imports; keep the window responsive first
            self.ears = Ears(on_level=lambda lv: self.emit("level", value=round(lv, 3)))
        except Exception as e:
            log.exception("boot failed")
            self.set_state("error", str(e))
            chime("error")
            return

        ctx.announce = lambda text: self.cmds.put(("announce", text))
        ctx.confirm = self.confirm
        wake = CONFIG.name if self.ears.name_mode else CONFIG.wake_word.replace("_", " ").title()
        self.emit("ready", name=CONFIG.name, wake=wake,
                  model=CONFIG.model)
        self.say(_greeting())
        self.loop()

    def _ensure_ollama(self) -> None:
        client = ollama.Client(host=CONFIG.ollama_host)
        for attempt in range(30):
            try:
                names = [m.model for m in client.list().models]
                break
            except Exception:
                if attempt == 0:
                    subprocess.Popen(["open", "-g", "-a", "Ollama"])  # start the Ollama app
                time.sleep(2)
        else:
            raise RuntimeError("Ollama isn't running. Start it with `ollama serve`.")
        if not any(n.split(":")[0] == CONFIG.model.split(":")[0] for n in names):
            self.set_state("booting", f"Downloading {CONFIG.model} (first run)…")
            client.pull(CONFIG.model)

    # ------------------------------------------------------------ main loop
    def loop(self) -> None:
        self.set_state("idle")
        while True:
            try:
                kind, payload = self.cmds.get_nowait()
            except queue.Empty:
                kind = None

            if kind == "listen":
                self.converse()
            elif kind == "text":
                self.converse(payload, follow_up=False)
            elif kind == "announce":
                chime("done")
                self.emit("transcript", role="assistant", text=payload)
                self.say(payload)
                self.set_state("muted" if self.muted else "idle")

            chunk = self.ears.read(timeout=0.08)
            if chunk is None or self.muted:
                continue
            woke = self.ears.check_wake(chunk)
            if woke is not None:
                log.info("woken")
                self.converse(woke or None)

    def converse(self, first_text: str | None = None, follow_up: bool = True) -> None:
        """One exchange, then keep listening briefly for a follow-up without the wake word."""
        self.busy = True
        text, first = first_text, True
        try:
            while True:
                if text is None:
                    text = self.listen(wait=6.0 if first else CONFIG.follow_up_seconds, sound=first)
                    if not text:
                        break
                if STOP_PHRASES.match(text):
                    self.emit("transcript", role="user", text=text)
                    break

                self.emit("transcript", role="user", text=text)
                self.set_state("thinking")
                try:
                    reply = self.brain.ask(text)
                except Exception as e:
                    log.exception("brain failed")
                    reply = f"I hit a problem talking to the model: {e}"
                self.emit("transcript", role="assistant", text=reply)
                self.say(reply)

                text, first = None, False
                if not follow_up or CONFIG.follow_up_seconds <= 0:
                    break
        finally:
            self.busy = False
            self.ears.flush()
            self.set_state("muted" if self.muted else "idle")

    def listen(self, wait: float, sound: bool = True) -> str:
        if sound:
            chime("wake")
        self.ears.flush()
        self.set_state("listening")
        audio = self.ears.record_utterance(wait_for_speech=wait)
        if audio is None:
            return ""
        self.set_state("thinking", "Transcribing…")
        return self.ears.transcribe(audio)

    def say(self, text: str) -> None:
        self.set_state("speaking")
        self.voice.speak(text)
        self.ears.flush()  # don't hear ourselves

    def confirm(self, question: str) -> bool:
        self.emit("transcript", role="assistant", text=question)
        self.say(question)
        answer = self.listen(wait=6.0)
        self.emit("transcript", role="user", text=answer or "(no answer)")
        self.set_state("thinking")
        return bool(answer) and bool(YES.search(answer)) and not NO.search(answer)

    # ------------------------------------------------------------ HUD stats
    def _stats_loop(self) -> None:
        while True:
            b = psutil.sensors_battery()
            self.emit("stats",
                      cpu=psutil.cpu_percent(interval=None),
                      mem=psutil.virtual_memory().percent,
                      disk=psutil.disk_usage("/").percent,
                      battery=round(b.percent) if b else None,
                      charging=bool(b and b.power_plugged))
            time.sleep(2)


def _greeting() -> str:
    h = time.localtime().tm_hour
    part = "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"
    who = f", {CONFIG.user_name}" if CONFIG.user_name else ""
    return f"{part}{who}. {CONFIG.name} is online."


def _single_instance():
    lock = open(DATA_DIR / "mitra.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("Mitra is already running.")
        sys.exit(0)
    return lock


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()],
    )
    _lock = _single_instance()  # noqa: F841 (held for the life of the process)

    # Open at ~80% of the screen, centred; the page reflows for any size you drag it to.
    try:
        screen = webview.screens[0]
        width, height = int(screen.width * 0.8), int(screen.height * 0.82)
    except Exception:
        width, height = 1180, 760
    window = webview.create_window(
        CONFIG.name, str(ROOT / "mitra" / "ui" / "index.html"),
        width=width, height=height, min_size=(480, 420), background_color="#02070d",
    )
    assistant = Assistant(window)
    window.expose(assistant.activate, assistant.submit, assistant.toggle_mute)
    webview.start(assistant.boot)


if __name__ == "__main__":
    main()
