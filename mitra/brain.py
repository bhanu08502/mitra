"""The reasoning loop: a local Ollama model that can call the tools in tools.py."""

import logging
import time
from datetime import datetime

import ollama

from .config import CONFIG
from .tools import TOOLS, call_tool, memory_text

log = logging.getLogger("mitra.brain")

SYSTEM = """You are {name}, a voice assistant running on the user's Mac, in the spirit of JARVIS: \
calm, capable, a little witty, never verbose.{user}

Your replies are spoken aloud, so:
- Answer in one to three short sentences. No lists, markdown, code or URLs unless asked.
- Use a tool whenever the user asks you to do something on the computer; never pretend you did it.
- For plain questions or chit-chat, answer directly without tools.
- After a tool runs, confirm briefly what happened. If it failed, say so plainly.
- Speech recognition sometimes mishears. If the request is garbled, nonsensical or ambiguous, do NOT act: ask the user to repeat.

Facts you remember about the user:
{memory}"""

MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 24          # messages kept in the rolling conversation
RESET_AFTER = 10 * 60     # forget the conversation after 10 idle minutes


class Brain:
    def __init__(self, on_tool=None):
        self.client = ollama.Client(host=CONFIG.ollama_host)
        self.on_tool = on_tool or (lambda name, args: None)
        self.history: list = []
        self.last_turn = 0.0

    def warm_up(self) -> None:
        """Load the model into memory so the first real request is fast."""
        self.client.generate(model=CONFIG.model, prompt="", keep_alive=CONFIG.keep_alive)

    def _system(self) -> dict:
        user = f" The user's name is {CONFIG.user_name}." if CONFIG.user_name else ""
        return {"role": "system",
                "content": SYSTEM.format(name=CONFIG.name, user=user, memory=memory_text())}

    def ask(self, text: str) -> str:
        if time.monotonic() - self.last_turn > RESET_AFTER:
            self.history = []
        self.last_turn = time.monotonic()

        now = datetime.now().strftime("%A %d %B %Y, %I:%M %p")
        self.history.append({"role": "user", "content": f"[{now}] {text}"})

        reply = "Sorry, I got stuck on that one."
        for _ in range(MAX_TOOL_ROUNDS):
            resp = self.client.chat(
                model=CONFIG.model,
                messages=[self._system(), *self.history],
                tools=TOOLS,
                keep_alive=CONFIG.keep_alive,
                options={"num_ctx": 8192, "temperature": 0.4},
            )
            msg = resp.message
            self.history.append(msg)
            if not msg.tool_calls:
                reply = (msg.content or "").strip() or "Done."
                break
            for call in msg.tool_calls:
                name, args = call.function.name, dict(call.function.arguments or {})
                self.on_tool(name, args)
                result = call_tool(name, args)
                log.info("tool %s(%s) -> %s", name, args, result[:200])
                self.history.append({"role": "tool", "tool_name": name, "content": result})

        self._trim()
        return reply

    def _trim(self) -> None:
        if len(self.history) <= MAX_HISTORY:
            return
        h = self.history[-MAX_HISTORY:]
        # Start on a user turn so no tool result is left without its call.
        while h and not (isinstance(h[0], dict) and h[0].get("role") == "user"):
            h.pop(0)
        self.history = h
