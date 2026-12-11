# Mitra: a local voice assistant for macOS

Say **"Mitra"**, then talk, or say it all at once: *"Mitra, what's the weather in Hyderabad?"*. Mitra listens, works out what you want with a local
Ollama model, does it on your Mac and answers out loud. Everything runs on your Mac
except the weather lookup (wttr.in).

## Install (starts automatically at login)

```sh
./scripts/install.sh      # sets up the venv, downloads the models, adds the login item
./scripts/uninstall.sh    # removes the login item (keeps your memory in ~/.mitra)
```

The first time it runs, macOS asks for microphone access. It also asks for automation
access the first time Mitra controls Music, Reminders or Notes. You can also run it from the
terminal with `.venv/bin/python run.py`.

## Using it

- **Wake:** say "Mitra" (or "Hey Mitra"), click the reactor, press **Space**, or type in the box.
- **Follow-ups:** after a reply, Mitra keeps listening for 5 seconds, so you can carry on without the wake word.
- **Interrupt:** click the reactor or press **Esc** while it's speaking. Say "never mind" to cancel.
- **Mute:** the MUTE button turns off the wake word.

Things it can do: open or quit apps, open websites, search Google or YouTube, set the volume, play or pause or skip
music (Spotify or Music), report battery/CPU/memory, set timers, add reminders, write notes,
check the weather, take screenshots, sleep the display, remember facts about you, and run
shell commands. **It asks you to say "yes" before it runs any shell command.**

## Configuration

Copy `.env.example` to `.env`. You can change the model (`MITRA_MODEL=qwen3` for better tool use),
the wake word, the Whisper size, the voice (`MITRA_VOICE=Aman` for Indian English) and other settings. Restart Mitra
afterwards (`./scripts/install.sh` does it).

## Adding a skill

Add a function to `mitra/tools.py` with type hints and a Google-style docstring, and add it to `TOOLS`.
Ollama builds the tool schema from the function automatically.

## Layout

| File | Role |
|---|---|
| `mitra/app.py` | window, main loop, wake → listen → think → speak |
| `mitra/ears.py` | microphone, openWakeWord wake word, faster-whisper speech-to-text |
| `mitra/brain.py` | Ollama chat loop with tool calling, rolling memory of the conversation |
| `mitra/tools.py` | the actions |
| `mitra/tts.py` | macOS `say` voice |
| `mitra/ui/index.html` | the HUD |

Logs: `~/.mitra/mitra.log`. Remembered facts: `~/.mitra/memory.json`.
