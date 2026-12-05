#!/usr/bin/env bash
# Read-only questions to G2's Pi with FIXED subcommands: nothing else can be run through this script, so one narrow permission rule can cover it (2026-11-17).
#   pi_read.sh status                      what is running (voice, exploration, punt, baseline, a goal), the deployed commit, the Pi's clock and whether it is NTP-synced
#   pi_read.sh battery                     the last pack readings (volts, newest last) and the percent for the newest
#   pi_read.sh journal [PATTERN [SINCE [WIDTH]]]   the voice service log lines matching PATTERN (default g2.goal) since SINCE (default "10 minutes ago"), last 40, each cut at WIDTH characters (default 200, up to 3000)
#   pi_read.sh falls [NAME]                the three newest fall records (file names), or the contents of one (NAME like 20261205_093301 or 20261205_093301.json)
#   pi_read.sh goal-log [N]                the last N (default 20) lines of the goal session log
#   pi_read.sh goal-running                prints RUNNING or IDLE (a goal session holds ~/.local/share/g2/goal_running)
#   pi_read.sh data NAME [N]               the last N (default 40) lines of one named data log: stand_episodes, sag_events, liedown_events, leg_check, motion_events, command_log (or "list" for what exists, with sizes)
#   pi_read.sh pics [STAMP]                the basket run's picture folders (newest 10), or the file names in one (STAMP like 20261205_092000)
#   pi_read.sh pics-pull STAMP [DEST]      copy one picture folder from the Pi to DEST on this Mac (default $TMPDIR/g2_pics/STAMP) and print the path; reads the Pi only
# Needs G2_PI. PATTERN is a plain extended regex of letters, digits, space, | : _ . - only; SINCE likewise; anything else is refused.
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
sub="${1:-status}"; shift || true
r() { ssh -o ConnectTimeout=8 -o BatchMode=yes "$G2_PI" "$1"; }
safe() { [[ "$1" =~ ^[A-Za-z0-9_.:\ \|\-]+$ ]] || { echo "refused: only letters, digits, space and | : _ . - are allowed" >&2; exit 2; }; }
case "$sub" in
  status) r 'echo "services: $(systemctl is-active g2-voice g2-explore g2-punt g2-baseline | tr "\n" " ")"; if [ -e ~/.local/share/g2/goal_running ]; then echo "goal: RUNNING"; else echo "goal: idle"; fi; echo "deployed: $(cat ~/bittleX/pi_pipeline/.deployed_commit 2>/dev/null)"; echo "clock: $(date) ntp-synced: $(timedatectl show -p NTPSynchronized --value)"; echo "up: $(uptime -p)"' ;;
  battery) r 'tail -n 3 ~/.local/share/g2/battery_voltage.csv; line=$(tail -n 1 ~/.local/share/g2/battery_voltage.csv); v=$(echo "$line" | cut -d, -f2); t=$(echo "$line" | cut -d, -f1); cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -c "from pi_pipeline.power import battery; print(\"newest: %d percent (logged $t; the log is only as fresh as that time: the run gate reads the pack again)\" % battery.pack_percent(float(\"$v\")))" 2>/dev/null' ;;
  journal) pat="${1:-g2.goal}"; since="${2:-10 minutes ago}"; width="${3:-200}"; safe "$pat"; safe "$since"; [[ "$width" =~ ^[0-9]+$ ]] && [ "$width" -le 3000 ] || { echo "refused: WIDTH is a number up to 3000" >&2; exit 2; }
           r "journalctl -u g2-voice --since '$since' --no-pager | grep -E '$pat' | sed 's/g2pi python\[[0-9]*\]: //' | cut -c1-$width | tail -n 40" ;;
  falls) name="${1:-}"
         if [ -z "$name" ]; then r 'ls -t ~/.local/share/g2/falls/*.json 2>/dev/null | head -3'
         else name="${name%.json}"; [[ "$name" =~ ^[0-9_]+$ ]] || { echo "refused: NAME is digits and _ only (a fall file name)" >&2; exit 2; }; r "cat ~/.local/share/g2/falls/$name.json"; fi ;;
  goal-log) n="${1:-20}"; [[ "$n" =~ ^[0-9]+$ ]] || { echo "refused: N must be a number" >&2; exit 2; }
            r "tail -n $n ~/.local/share/g2/goal_session.log | cut -c1-200" ;;
  goal-running) r 'test -e ~/.local/share/g2/goal_running && echo RUNNING || echo IDLE' ;;
  data) name="${1:-list}"; n="${2:-40}"; [[ "$n" =~ ^[0-9]+$ ]] || { echo "refused: N must be a number" >&2; exit 2; }
        case "$name" in
          list) r 'cd ~/.local/share/g2 && for f in stand_episodes sag_events liedown_events leg_check motion_events command_log; do if [ -e $f.jsonl ]; then echo "$f.jsonl $(wc -l < $f.jsonl) lines, newest $(stat -c %y $f.jsonl | cut -c1-19)"; else echo "$f.jsonl MISSING"; fi; done' ;;
          stand_episodes|sag_events|liedown_events|leg_check|motion_events|command_log) r "tail -n $n ~/.local/share/g2/$name.jsonl 2>&1 | cut -c1-1500" ;;
          *) echo "refused: NAME must be list, stand_episodes, sag_events, liedown_events, leg_check, motion_events or command_log" >&2; exit 2 ;;
        esac ;;
  pics) stamp="${1:-}"
        if [ -z "$stamp" ]; then r 'ls -t ~/g2_runs/basket_run/pictures | head -10'
        else [[ "$stamp" =~ ^[0-9_]+$ ]] || { echo "refused: STAMP is digits and _ only" >&2; exit 2; }; r "ls ~/g2_runs/basket_run/pictures/$stamp"; fi ;;
  pics-pull) stamp="${1:?usage: pics-pull STAMP [DEST]}"; [[ "$stamp" =~ ^[0-9_]+$ ]] || { echo "refused: STAMP is digits and _ only" >&2; exit 2; }
             dest="${2:-${TMPDIR:-/tmp}/g2_pics/$stamp}"; mkdir -p "$dest"
             scp -q -o ConnectTimeout=8 -o BatchMode=yes -r "$G2_PI:g2_runs/basket_run/pictures/$stamp/." "$dest/" && echo "$dest" ;;
  *) echo "usage: $0 status|battery|journal [PATTERN [SINCE]]|falls [NAME]|goal-log [N]|goal-running|data NAME [N]|pics [STAMP]|pics-pull STAMP [DEST]" >&2; exit 2 ;;
esac
