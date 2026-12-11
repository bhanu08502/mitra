"""Actions the assistant can take on this Mac.

Every public function in TOOLS is offered to the model. Ollama builds each tool's
schema from the type hints and the Google-style docstring, so keep both accurate.
"""

import json
import logging
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import psutil

from .config import CONFIG, MEMORY_FILE


log = logging.getLogger("mitra.tools")


class Context:
    """Hooks into the running app, set by app.py."""

    announce = staticmethod(lambda text: None)  # speak something out of turn (timers)
    confirm = staticmethod(lambda question: False)  # ask the user yes/no by voice


ctx = Context()


# ---------------------------------------------------------------- helpers
def _osascript(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "AppleScript failed")
    return r.stdout.strip()


def _q(text: str) -> str:
    """Quote a Python string as an AppleScript string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _open(target: str, app: bool = False) -> None:
    r = subprocess.run(["open", "-a", target] if app else ["open", target],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"could not open {target}")


# ---------------------------------------------------------------- apps & web
def open_app(name: str) -> str:
    """Open (launch or bring to front) a macOS application.

    Args:
        name: The application name, for example Safari, Spotify, Visual Studio Code, Calendar.
    """
    _open(name, app=True)
    return f"Opened {name}."


def quit_app(name: str) -> str:
    """Quit a running macOS application.

    Args:
        name: The application name, for example Safari.
    """
    _osascript(f"tell application {_q(name)} to quit")
    return f"Quit {name}."


def open_website(url: str) -> str:
    """Open a website in the default browser.

    Args:
        url: The address, for example github.com or https://news.ycombinator.com.
    """
    if "://" not in url:
        url = "https://" + url
    _open(url)
    return f"Opened {url}."


def search_web(query: str) -> str:
    """Search Google for something and show the results in the browser.

    Args:
        query: What to search for.
    """
    _open("https://www.google.com/search?q=" + urllib.parse.quote_plus(query))
    return f"Showing search results for {query}."


def play_on_youtube(query: str) -> str:
    """Search YouTube for a video or song and open the results.

    Args:
        query: The video, song or channel to look for.
    """
    _open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query))
    return f"Opened YouTube results for {query}."


# ---------------------------------------------------------------- system
def set_volume(level: int) -> str:
    """Set the Mac's output volume.

    Args:
        level: Volume from 0 (mute) to 100 (max).
    """
    level = max(0, min(100, int(level)))
    _osascript(f"set volume output volume {level}")
    return f"Volume set to {level}%."


def control_music(action: str) -> str:
    """Control music playback in Spotify (if running) or Apple Music.

    Args:
        action: One of play, pause, next, previous.
    """
    action = action.lower().strip()
    command = {"play": "play", "pause": "pause", "stop": "pause", "resume": "play",
               "next": "next track", "skip": "next track", "previous": "previous track"}.get(action)
    if not command:
        return f"Unknown music action {action}."
    player = "Spotify" if _osascript('application "Spotify" is running') == "true" else "Music"
    _osascript(f"tell application {_q(player)} to {command}")
    return f"{player}: {action}."


def get_system_status() -> str:
    """Report battery, CPU, memory and disk usage of this Mac."""
    parts = []
    battery = psutil.sensors_battery()
    if battery:
        plug = "charging" if battery.power_plugged else "on battery"
        parts.append(f"battery {battery.percent:.0f}% ({plug})")
    parts.append(f"CPU {psutil.cpu_percent(interval=0.3):.0f}%")
    parts.append(f"memory {psutil.virtual_memory().percent:.0f}% used")
    parts.append(f"disk {psutil.disk_usage('/').percent:.0f}% used")
    return ", ".join(parts)


def sleep_display() -> str:
    """Turn off the display (locks the screen if a password is required on wake)."""
    subprocess.run(["pmset", "displaysleepnow"])
    return "Display is going to sleep."


def take_screenshot() -> str:
    """Take a screenshot of the whole screen and save it to the Desktop."""
    path = Path.home() / "Desktop" / f"Screenshot {datetime.now():%Y-%m-%d at %H.%M.%S}.png"
    subprocess.run(["screencapture", "-x", str(path)], check=True)
    return f"Saved screenshot to the Desktop as {path.name}."


# ---------------------------------------------------------------- productivity
def set_timer(minutes: float, label: str = "timer") -> str:
    """Start a countdown timer that is announced out loud when it ends.

    Args:
        minutes: Length of the timer in minutes (can be fractional, e.g. 0.5 for 30 seconds).
        label: What the timer is for, for example tea or meeting.
    """
    seconds = float(minutes) * 60
    t = threading.Timer(seconds, lambda: ctx.announce(f"Your {label} timer is done."))
    t.daemon = True
    t.start()
    return f"Timer for {label} set for {float(minutes):g} minutes."


def create_reminder(title: str, due_in_minutes: int = 0) -> str:
    """Add a reminder to the Apple Reminders app.

    Args:
        title: What to be reminded about.
        due_in_minutes: Minutes from now when the reminder should alert; 0 for no alert.
    """
    props = f"name:{_q(title)}"
    if int(due_in_minutes) > 0:
        props += f", remind me date:((current date) + {int(due_in_minutes) * 60})"
    _osascript(f'tell application "Reminders" to make new reminder with properties {{{props}}}')
    return f"Reminder added: {title}."


def create_note(text: str) -> str:
    """Write a new note in the Apple Notes app.

    Args:
        text: The content of the note. The first line becomes its title.
    """
    body = text.replace("\n", "<br>")
    _osascript(f'tell application "Notes" to make new note with properties {{body:{_q(body)}}}')
    return "Note saved."


def get_weather(city: str) -> str:
    """Get the current weather and today's forecast for a city.

    Args:
        city: City name, for example Hyderabad or London.
    """
    url = f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%C,+%t+(feels+%f),+humidity+%h,+wind+%w"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode().strip()


# ---------------------------------------------------------------- memory
def _load_memory() -> list[str]:
    try:
        return json.loads(MEMORY_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def remember(fact: str) -> str:
    """Save a fact about the user for future conversations (preferences, names, routines).

    Args:
        fact: The fact to remember, written as a full sentence.
    """
    facts = _load_memory()
    facts.append(fact)
    MEMORY_FILE.write_text(json.dumps(facts, indent=2))
    return "I'll remember that."


def forget(keyword: str) -> str:
    """Forget remembered facts that contain a keyword.

    Args:
        keyword: Word or phrase; every remembered fact containing it is deleted.
    """
    facts = _load_memory()
    kept = [f for f in facts if keyword.lower() not in f.lower()]
    MEMORY_FILE.write_text(json.dumps(kept, indent=2))
    return f"Forgot {len(facts) - len(kept)} fact(s)."


def memory_text() -> str:
    facts = _load_memory()
    return "\n".join(f"- {f}" for f in facts) if facts else "(nothing yet)"


# ---------------------------------------------------------------- power tool
def run_shell_command(command: str, reason: str) -> str:
    """Run a zsh command on this Mac. Use only when no other tool fits. The user is asked to confirm first.

    Args:
        command: The exact shell command.
        reason: A short plain-English description of what the command does, spoken to the user for approval.
    """
    if not CONFIG.auto_approve_shell and not ctx.confirm(f"I'd like to {reason}. Shall I go ahead?"):
        return "The user declined; the command was not run."
    log.info("shell: %s", command)
    r = subprocess.run(["/bin/zsh", "-lc", command], capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).strip()
    return f"exit code {r.returncode}\n{out[-1500:]}" if out else f"exit code {r.returncode}"


TOOLS = [
    open_app, quit_app, open_website, search_web, play_on_youtube,
    set_volume, control_music, get_system_status, sleep_display, take_screenshot,
    set_timer, create_reminder, create_note, get_weather,
    remember, forget, run_shell_command,
]
TOOL_MAP = {f.__name__: f for f in TOOLS}


def call_tool(name: str, args: dict) -> str:
    fn = TOOL_MAP.get(name)
    if fn is None:
        return f"Error: there is no tool named {name}."
    try:
        return str(fn(**(args or {})))
    except Exception as e:  # report failures back to the model instead of crashing
        log.exception("tool %s failed", name)
        return f"Error: {e}"
