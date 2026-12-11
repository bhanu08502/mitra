#!/bin/zsh
# Stops Mitra from starting at login and removes the app bundle (keeps ~/.mitra memory).
LABEL="com.mitra.assistant"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
osascript -e 'tell application "Mitra" to quit' 2>/dev/null
pkill -f "mitra.app" 2>/dev/null
rm -rf "$HOME/Applications/Mitra.app"
echo "✓ Mitra will no longer start at login."
