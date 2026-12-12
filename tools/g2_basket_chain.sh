#!/usr/bin/env bash
# Basket goal sessions back to back, with no reset by hand between them (docs/goals/basket.md, "Sessions back to back").
#   g2_basket_chain.sh [--max N] [--first-chained]
# The first session starts as usual (the owner set the course up: G2 at rest, the puck at the claw tip); every later one
# starts with `g2goal run basket --chained`: the hold check, then a drop, a back-up and a new pick-up when the puck is in the
# claw, else the search round the tub. A chained session first checks how he lies: on a side, the claw flip up to twice;
# not on his belly or feet after that, the session ends "not_righted" (owner, 2026-12-09). The chain stops, and says why,
# when: a session ended "made" or "owner_make" (the owner's make verdict ended it) (the puck is in the basket: the owner resets the course) or "not_righted", the board went
# silent, a session was stopped or refused (the pack gate) or did not run, the Pi stops answering, or N sessions ran
# (default 8), or `g2chainstop` asked for it (the session in progress ends after its current attempt, every attempt counted). One line per start, end and stop on stdout. Needs G2_PI.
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
"${SSH[@]}" 'rm -f ~/.local/share/g2/chain_stop' >/dev/null 2>&1       # a stop asked for before this chain started does not count
stop_asked() { "${SSH[@]}" 'test -e ~/.local/share/g2/chain_stop && echo YES; true' 2>/dev/null | grep -q YES; }   # `g2chainstop`
for n in $(seq 1 "$MAX"); do
  stop_asked && { "${SSH[@]}" 'rm -f ~/.local/share/g2/chain_stop' >/dev/null 2>&1; say "CHAIN STOP: stopped by the owner (g2chainstop) before run $n"; exit 0; }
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
  [ "$silent" -gt 0 ] && { say "CHAIN STOP: the board went silent in run $n"; exit 5; }
  stop_asked && { "${SSH[@]}" 'rm -f ~/.local/share/g2/chain_stop' >/dev/null 2>&1; say "CHAIN STOP: stopped by the owner (g2chainstop) after run $n"; exit 0; }
  [ "$why" = "made" ] && { say "CHAIN STOP: G2 scored a make, so the puck should be in the basket: reset the course"; exit 0; }
  [ "$why" = "owner_make" ] && { say "CHAIN STOP: the owner said the last throw went in (G2 had not confirmed it): the puck is in the basket, reset the course"; exit 0; }
  [ "$why" = "not_righted" ] && { say "CHAIN STOP: he was not on his belly or feet and two flips did not right him: reset the course"; exit 5; }
  if [ -z "$why" ] || grep -qiE "pack|battery|refus|not start|stop" <<<"$why"; then
    say "CHAIN STOP: run $n was stopped, refused or did not run: $(tail -2 "$OUT/run_$n.out" | tr '\n' ' ')"; exit 6
  fi
  sleep 30
done
say "CHAIN DONE: $MAX sessions"
