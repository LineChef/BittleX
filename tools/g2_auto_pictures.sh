#!/usr/bin/env bash
# Opens every picture of a basket session in the Mac's browser as soon as the session ends (owner, 2026-12-12). Follows the Pi's goal_session.log like tools/g2_watch_goals.sh;
# on each "== END" line of a basket goal it runs tools/g2_run_pictures.py (copies the session's picture folder, builds the page, opens it). Read-only on the Pi.
# A session that took no new pictures opens nothing. Run by the launchd agent (tools/g2_auto_pictures_agent.sh install); run it by hand to test:
#   bash tools/g2_auto_pictures.sh
# --next: wait for the next picture G2 takes (any goal run or drill: they all save under the basket run picture folder), open it with what the
#   finders read on it, and exit; --wait-min N gives up after N minutes (default 15).
#   bash tools/g2_auto_pictures.sh --next
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -z "${G2_PI:-}" ]; then
  G2_PI="$(grep -m1 '^export G2_PI=' "$HOME/.zshrc" 2>/dev/null | cut -d= -f2- | tr -d "\"'")"   # (the shell profile holds it; never printed)
fi
: "${G2_PI:?set G2_PI to user@host of the Pi}"
export G2_PI
LOG='$HOME/.local/share/g2/goal_session.log'
PICS='$HOME/g2_runs/basket_run/pictures'
STATE="$HOME/g2_reports/run_pictures/.last_auto"
SSH=(ssh -o ConnectTimeout=8 -o BatchMode=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 "$G2_PI")
PY="$ROOT/pi_pipeline/.venv/bin/python"; [ -x "$PY" ] || PY=python3
mkdir -p "$(dirname "$STATE")"

if [ "${1:-}" = "--next" ]; then
  limit=15; [ "${2:-}" = "--wait-min" ] && limit="${3:-15}"
  base="$("${SSH[@]}" "cd $PICS 2>/dev/null && ls -t | head -1 | while read d; do echo \"\$d \$(ls \$d/*.jpg 2>/dev/null | wc -l)\"; done" 2>/dev/null)"
  [ -n "$base" ] || base="none 0"
  echo "$(date '+%I:%M:%S %p') next picture: waiting (up to $limit min) for the next picture after ${base% *} (${base#* } pictures)"
  end=$(( $(date +%s) + limit * 60 ))
  while [ "$(date +%s)" -lt "$end" ]; do
    now="$("${SSH[@]}" "cd $PICS 2>/dev/null && ls -t | head -1 | while read d; do echo \"\$d \$(ls \$d/*.jpg 2>/dev/null | wc -l)\"; done" 2>/dev/null)"
    if [ -n "$now" ] && [ "$now" != "$base" ] && [ "${now#* }" != "0" ]; then
      sleep 1                                   # the picture's own log line is written just after the file
      stamp="${now% *}"; out="$HOME/g2_reports/run_pictures/next"; mkdir -p "$out"
      f="$("${SSH[@]}" "ls -t $PICS/$stamp/*.jpg | head -1" 2>/dev/null | tr -d '[:space:]')"
      name="$(basename "$f")"
      scp -q -o ConnectTimeout=8 -o BatchMode=yes "$G2_PI:$f" "$out/${stamp}_$name" || { echo "could not copy $name"; exit 1; }
      "${SSH[@]}" "grep -F '\"$name\"' $PICS/$stamp/pictures.jsonl | tail -1" 2>/dev/null | (cd "$ROOT/tools" && "$PY" -c 'import json, sys; from g2_run_pictures import _caption; line = sys.stdin.read().strip(); print("  " + (_caption(json.loads(line)) if line else "(no log line for it yet)"))' 2>/dev/null)
      open "$out/${stamp}_$name"
      echo "$(date '+%I:%M:%S %p') next picture: opened $stamp/$name"
      exit 0
    fi
    sleep 2
  done
  echo "$(date '+%I:%M:%S %p') next picture: none in $limit min"; exit 2
fi

newest() { "${SSH[@]}" "ls -t $PICS 2>/dev/null | head -1" 2>/dev/null | tr -d '[:space:]'; }
log() { echo "$(date '+%I:%M:%S %p') auto-pictures: $*"; }

seen=""
until seen="$("${SSH[@]}" "wc -l < $LOG" 2>/dev/null | tr -d '[:space:]')" && [ -n "$seen" ]; do
  log "the Pi did not answer, retrying in 30 s"; sleep 30
done
[ -s "$STATE" ] || newest > "$STATE"        # first start: today's old folders are not opened
log "armed at log line $seen; every basket session end opens its pictures"

while true; do
  while IFS= read -r line; do
    seen=$((seen + 1))
    case "$line" in
      *"== END"*'"goal": "basket"'*)
        sleep 6                              # the last pictures are written as the session closes
        stamp="$(newest)"
        if [ -z "$stamp" ]; then log "no picture folder on the Pi"; continue; fi
        if [ "$stamp" = "$(cat "$STATE" 2>/dev/null)" ]; then log "no new pictures since $stamp: nothing to open"; continue; fi
        if (cd "$ROOT" && "$PY" tools/g2_run_pictures.py "$stamp"); then echo "$stamp" > "$STATE"; log "opened $stamp"; else log "could not open $stamp (the Pi or the copy failed)"; fi
        ;;
    esac
  done < <("${SSH[@]}" "tail -n +$((seen + 1)) -F $LOG" 2>/dev/null)
  log "connection lost, reconnecting in 10 s"
  sleep 10
done
