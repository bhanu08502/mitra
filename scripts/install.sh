#!/bin/zsh
# Sets up Mitra and makes it start automatically when you log in.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/Mitra.app"
LABEL="com.mitra.assistant"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="${PYTHON:-$(command -v python3.13 || command -v python3)}"

echo "→ Python environment"
[[ -d "$ROOT/.venv" ]] || "$PY" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install -q --upgrade pip
"$ROOT/.venv/bin/pip" install -q -r "$ROOT/requirements.txt"

echo "→ Speech models"
"$ROOT/.venv/bin/python" - <<PYEOF
import os, sys
sys.path.insert(0, "$ROOT")
from mitra.config import CONFIG
from openwakeword.utils import download_models
if not CONFIG.wake_word.endswith(".onnx"):
    download_models(model_names=[CONFIG.wake_word])
from faster_whisper import WhisperModel
WhisperModel(CONFIG.whisper_model, device="cpu", compute_type="int8")
PYEOF

echo "→ Ollama model"
MODEL="$( (grep -E '^MITRA_MODEL=' "$ROOT/.env" 2>/dev/null || true) | cut -d= -f2 | awk '{print $1}')"
ollama pull "${MODEL:-llama3.1}"

echo "→ App bundle at $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/Mitra" <<SH
#!/bin/zsh
cd "$ROOT"
exec "$ROOT/.venv/bin/python" -m mitra.app >> "\$HOME/.mitra/stdout.log" 2>&1
SH
chmod +x "$APP/Contents/MacOS/Mitra"
cat > "$APP/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Mitra</string>
  <key>CFBundleDisplayName</key><string>Mitra</string>
  <key>CFBundleIdentifier</key><string>$LABEL</string>
  <key>CFBundleExecutable</key><string>Mitra</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Mitra listens for its wake word and your voice commands.</string>
  <key>NSAppleEventsUsageDescription</key><string>Mitra controls apps such as Music, Reminders and Notes when you ask it to.</string>
</dict></plist>
PL
mkdir -p "$HOME/.mitra"

echo "→ Start at login ($PLIST)"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/open</string><string>-a</string><string>$APP</string>
  </array>
  <key>RunAtLoad</key><true/>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

echo "✓ Installed. Mitra is starting now and will start on every login."
echo "  Allow microphone access when macOS asks. Logs: ~/.mitra/mitra.log"
