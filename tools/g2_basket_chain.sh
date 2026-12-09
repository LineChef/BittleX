#!/usr/bin/env bash
# Basket goal sessions back to back, with no reset by hand between them (docs/goals/basket.md, "Sessions back to back").
#   g2_basket_chain.sh [--max N] [--first-chained]
# The first session starts as usual (the owner set the course up: G2 at rest, the puck at the claw tip); every later one
# starts with `g2goal run basket --chained`: the hold check, then a drop, a back-up and a new pick-up when the puck is in the
# claw, else the search round the tub. It stops, and says why, when: a session ended "made" (the puck is in the basket:
# the owner resets the course), a self-righting did not roll him or did not run after a fall (he may lie flipped: a new
# session would start with a stand-up), the board went silent, a session was stopped or refused (the pack gate) or did not
# run, the Pi stops answering, or N sessions ran (default 8). One line per start, end and stop on stdout. Needs G2_PI.
set -u
: "${G2_PI:?set G2_PI to user@host of the Pi}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MAX=8
FIRST=normal
while [ $# -gt 0 ]; do
  case "$1" in
    --max) MAX="$2"; shift 2 ;;
    --first-chained) FIRST=chained; shift ;;
    *) echo "usage: g2_basket_chain.sh [--max N] [--first-chained]"; exit 2 ;;
  esac
done
OUT="${G2_CHAIN_DIR:-$HOME/g2_logs/basket_chain/$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$OUT"
SSH=(ssh -o ConnectTimeout=10 -o BatchMode=yes "$G2_PI")
say() { echo "$(date '+%I:%M:%S %p') $*"; }
say "CHAIN START: up to $MAX sessions, the first one $FIRST; output in $OUT"
for n in $(seq 1 "$MAX"); do
  state=$("${SSH[@]}" 'systemctl is-active g2-voice; test -e ~/.local/share/g2/goal_running && echo GOAL; true' 2>/dev/null | tr '\n' ' ')
  [ -z "$state" ] && { say "CHAIN STOP: the Pi does not answer"; exit 3; }
  case "$state" in *GOAL*) say "CHAIN STOP: a goal is already running"; exit 2;; esac
  case "$state" in active*) ;; *) say "CHAIN STOP: the voice service is not running ($state)"; exit 2;; esac
  mode=chained
  [ "$n" -eq 1 ] && mode=$FIRST
  opt=""
  [ "$mode" = chained ] && opt=" --chained"
  since=$("${SSH[@]}" 'date "+%Y-%m-%d %H:%M:%S"')
  say "RUN $n START ($mode start; Pi clock $since)"
  python3 "$ROOT/tools/g2_goal_edits.py" apply >/dev/null 2>&1
  "${SSH[@]}" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.goals run basket$opt" > "$OUT/run_$n.out" 2>&1 < /dev/null
  rc=$?
  sleep 15
  why=$(grep "session ended:" "$OUT/run_$n.out" | tail -1 | sed 's/^session ended: //')
  bash "$ROOT/tools/g2_wait_goal_end.sh" --max-min 40 > "$OUT/wait_$n.out" 2>&1
  wrc=$?
  [ $wrc -eq 3 ] && { say "CHAIN STOP: the Pi does not answer (run $n)"; exit 3; }
  [ $wrc -ne 0 ] && { say "CHAIN STOP: run $n did not end within 40 minutes"; exit 4; }
  j=$("${SSH[@]}" "journalctl -u g2-voice --since '$since' --no-pager" 2>/dev/null)
  falls=$(grep -c "fall recorded" <<<"$j")
  righted=$(grep -c "self-righting: rolled onto his belly" <<<"$j")
  failed=$(grep -cE "self-righting: [0-9]+ tries did not roll him|self-righting failed with an error" <<<"$j")
  notrun=$(grep -c "self-righting: not run" <<<"$j")
  silent=$(grep -c "the board is not answering" <<<"$j")
  say "RUN $n END (why: ${why:-none, rc $rc}; falls $falls, righted $righted, self-righting failed $failed, not run $notrun, board silent $silent)"
  [ "$notrun" -gt 0 ] && { say "CHAIN STOP: a fall the self-righting did not take (not on a side: he may lie on his back or belly)"; exit 5; }
  [ "$failed" -gt 0 ] && { say "CHAIN STOP: the self-righting did not roll him (he may lie on his side)"; exit 5; }
  [ "$silent" -gt 0 ] && { say "CHAIN STOP: the board went silent in run $n"; exit 5; }
  [ "$why" = "made" ] && { say "CHAIN STOP: G2 scored a make, so the puck should be in the basket: reset the course"; exit 0; }
  if [ -z "$why" ] || grep -qiE "pack|battery|refus|not start|stop" <<<"$why"; then
    say "CHAIN STOP: run $n was stopped, refused or did not run: $(tail -2 "$OUT/run_$n.out" | tr '\n' ' ')"; exit 6
  fi
  sleep 30
done
say "CHAIN DONE: $MAX sessions"
