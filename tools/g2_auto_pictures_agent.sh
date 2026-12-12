#!/usr/bin/env bash
# Installs, removes or reports the Mac login agent that runs tools/g2_auto_pictures.sh (every basket session end opens its pictures page).
#   bash tools/g2_auto_pictures_agent.sh install | remove | status
# The agent file lives in ~/Library/LaunchAgents (outside the repo); its log is ~/g2_reports/run_pictures/auto.log.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="local.g2.autopictures"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOGF="$HOME/g2_reports/run_pictures/auto.log"
case "${1:-status}" in
  install)
    mkdir -p "$HOME/g2_reports/run_pictures" "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$ROOT/tools/g2_auto_pictures.sh</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>$LOGF</string><key>StandardErrorPath</key><string>$LOGF</string>
</dict></plist>
PL
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null
    launchctl bootstrap "gui/$(id -u)" "$PLIST" && echo "installed and running: $LABEL" ;;
  remove)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null; rm -f "$PLIST"; echo "removed: $LABEL" ;;
  status)
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state =|pid =" || echo "not loaded"; tail -5 "$LOGF" 2>/dev/null ;;
esac
