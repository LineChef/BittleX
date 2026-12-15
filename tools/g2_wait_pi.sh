#!/usr/bin/env bash
# Wait for G2's Pi (and optionally the BiBoard) to answer, instead of stopping and asking the owner to say "it's on now, try again" (read-only).
#   g2_wait_pi.sh [--board] [--max SECONDS]
# Checks every 10 s, up to --max seconds (default 600). Prints one line when the Pi answers, and with --board one line when the board sends motion data.
# The board counts as answering when the voice service has been up for 30 s or more, its stand guard sent no `gP` in the last 20 s (it re-sends `gP`
# every 3 s while no IMU frame has ever come: gait/stand_guard.py FIRST_FRAME_RESEND_S) and the journal's last 60 s hold no "no IMU frames" line.
# A clue from the voice service's own guard, not proof; it needs the voice service running.
# Exit: 0 ready, 3 the Pi did not answer in time, 4 the board stayed silent (or the voice service was down) in time. Needs G2_PI. Run it in the background.
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
board=0; max=600
while [ $# -gt 0 ]; do
  case "$1" in
    --board) board=1 ;;
    --max) max="${2:?--max needs seconds}"; shift ;;
    *) echo "usage: $0 [--board] [--max SECONDS]" >&2; exit 2 ;;
  esac; shift
done
[[ "$max" =~ ^[0-9]+$ ]] || { echo "refused: --max is a whole number of seconds" >&2; exit 2; }
start=$SECONDS
r() { ssh -o ConnectTimeout=5 -o BatchMode=yes "$G2_PI" "$1" 2>/dev/null; }

until r true; do
  [ $((SECONDS - start)) -ge "$max" ] && { echo "the Pi did not answer within $max s (could not verify anything on it)"; exit 3; }
  sleep 10
done
echo "the Pi answers ($((SECONDS - start)) s)"
[ $board -eq 1 ] || exit 0

said=0
while :; do
  state=$(r 'if ! systemctl is-active --quiet g2-voice; then echo voice-down; exit; fi
             up=$(( $(cut -d. -f1 /proc/uptime) - $(systemctl show g2-voice -p ActiveEnterTimestampMonotonic --value) / 1000000 ))
             [ "$up" -lt 30 ] && { echo starting; exit; }
             cut20=$(date -d "-20 sec" "+%F %T")
             n=$(tail -n 60 ~/.local/share/g2/command_log.jsonl | grep "gait.stand_guard.tick" | grep -o "\"t\": \"[^\"]*\"" | cut -d\" -f4 | awk -v c="$cut20" "\$0>=c" | wc -l)
             m=$(journalctl -u g2-voice --since "60 seconds ago" --no-pager 2>/dev/null | grep -c "no IMU frames")
             [ "$n" -eq 0 ] && [ "$m" -eq 0 ] && echo ok || echo silent')
  case "$state" in
    ok) echo "the board sends motion data ($((SECONDS - start)) s)"; exit 0 ;;
    silent) [ $said -eq 0 ] && { echo "the board is silent: waiting for it (power switch or the Pi-to-BiBoard plug)"; said=1; } ;;
    voice-down) [ $said -eq 0 ] && { echo "the voice service is not running, so the board cannot be checked yet"; said=1; } ;;
  esac
  [ $((SECONDS - start)) -ge "$max" ] && { echo "the board was still silent after $max s (last state: ${state:-no answer})"; exit 4; }
  sleep 10
done
