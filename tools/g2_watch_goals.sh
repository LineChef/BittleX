#!/usr/bin/env bash
# Goal-end watcher for a hardware session: stays running and prints one line each time a goal session on the Pi ends (the "== END {...}" line of goal_session.log),
# so whoever runs it (the Monitor tool in a Claude session) is woken per end, whoever started the run. The walls goal and the pickup drill are skipped (owner, 2026-12-01).
#   G2_PI=user@host bash tools/g2_watch_goals.sh
# Prints: "goal watcher: armed ..." once the Pi answers (the check that it works), every END line of a goal other than walls and pickup, "WARN: ..." once when a running
# goal has written nothing for G2_WATCH_STALE_S seconds (default 600), and "goal watcher: connection lost ..." before it reconnects (an END during the gap is still printed:
# it resumes from the last line it saw). Read-only: it only reads the log. Stop it with Ctrl-C or by stopping the Monitor.
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
LOG='$HOME/.local/share/g2/goal_session.log'
STALE_S="${G2_WATCH_STALE_S:-600}"
SSH=(ssh -o ConnectTimeout=8 -o BatchMode=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 "$G2_PI")

seen=""
until seen="$("${SSH[@]}" "wc -l < $LOG" 2>/dev/null | tr -d '[:space:]')" && [ -n "$seen" ]; do
  echo "goal watcher: the Pi did not answer, retrying in 15 s"; sleep 15
done
running="$("${SSH[@]}" 'test -e ~/.local/share/g2/goal_running && echo yes || echo no' 2>/dev/null)"
echo "goal watcher: armed at $(date '+%I:%M:%S %p'); log at line $seen; a goal is running: ${running:-unknown}; reports every goal end except walls and pickup"

heartbeat() {
  local warned=0 age
  while sleep 60; do
    age="$("${SSH[@]}" "test -e ~/.local/share/g2/goal_running && echo \$(( \$(date +%s) - \$(stat -c %Y $LOG) ))" 2>/dev/null)"
    if [ -n "$age" ] && [ "$age" -gt "$STALE_S" ]; then
      [ $warned -eq 0 ] && echo "WARN: a goal is running but the session log has been silent for ${age} s" && warned=1
    else
      warned=0
    fi
  done
}
heartbeat &
HB=$!
trap 'kill $HB 2>/dev/null' EXIT

while true; do
  while IFS= read -r line; do
    seen=$((seen + 1))
    case "$line" in
      *"== END"*) case "$line" in *'"goal": "walls"'*|*'"goal": "pickup"'*) ;; *) echo "$line" ;; esac ;;
    esac
  done < <("${SSH[@]}" "tail -n +$((seen + 1)) -F $LOG" 2>/dev/null)
  echo "goal watcher: connection lost, reconnecting in 10 s"
  sleep 10
done
