#!/usr/bin/env bash
# Read-only questions to G2's Pi with FIXED subcommands: nothing else can be run through this script, so one narrow permission rule can cover it (2026-11-17).
#   pi_read.sh status                      what is running (voice, exploration, punt, baseline, a goal), the deployed commit, the Pi's clock and whether it is NTP-synced
#   pi_read.sh battery                     the last pack readings (volts, newest last) and the percent for the newest
#   pi_read.sh journal [PATTERN [SINCE [WIDTH]]]   the voice service log lines matching PATTERN (default g2.goal) since SINCE (default "10 minutes ago"), last 40, each cut at WIDTH characters (default 200, up to 3000)
#   pi_read.sh falls [NAME]                the three newest fall records (file names), or the contents of one (NAME like 20261205_093301 or 20261205_093301.json)
#   pi_read.sh goal-log [N]                the last N (default 20) lines of the goal session log
#   pi_read.sh goal-running                prints RUNNING or IDLE (a goal session holds ~/.local/share/g2/goal_running)
#   pi_read.sh data NAME [N]               the last N (default 40) lines of one named data log: stand_episodes, sag_events, liedown_events, leg_check, motion_events, command_log (or "list" for what exists, with sizes)
#   pi_read.sh snag [KIND [N]]             the last N (default 400, up to 5000) lines of one kind in the snag log (segment, event, outcome, flag, run, result), each cut at 900 characters (the frames of an event are cut off)
#   pi_read.sh pics [STAMP]                the basket run's picture folders (newest 10), or the file names in one (STAMP like 20261205_092000)
#   pi_read.sh pics-pull STAMP [DEST]      copy one picture folder from the Pi to DEST on this Mac (default $TMPDIR/g2_pics/STAMP) and print the path; reads the Pi only
#   pi_read.sh goal-journal [N]            the last N (default 5, up to 200) goal journal records (JSON lines, each cut at 2000 characters)
#   pi_read.sh diag-list                   the newest 10 diag sessions (id, events, warnings, length)
#   pi_read.sh diag [SESSION|KIND]         the diag report for the newest session, one session id (like 20261213T024501_1a74) or the newest of a kind (explore, voice, ...)
#   pi_read.sh cmds [HOURS [board]]        what the Pi sent the BiBoard and what the board did on its own, over HOURS (default 1, up to 72); "board" = only the board's own lines; last 200 lines
#   pi_read.sh health                      low-power and heat flags (now and since boot, decoded), temperature, memory and swap, disk, clock sync, uptime
#   pi_read.sh memlog [HOURS]              the memory log summary over HOURS (default 2, up to 72): lowest available memory, swap, pressure, OOM kills
#   pi_read.sh runs [SUBPATH]              the newest 20 entries of ~/g2_runs or a folder in it (like basket_run or auto/20261213), newest first, with sizes and times
#   pi_read.sh run-file SUBPATH [N]        the last N (default 40, up to 400) lines of one file under ~/g2_runs, each cut at 2000 characters
#   pi_read.sh logs-pull [DEST]            copy the goal journal, the memory log and what the session dashboard reads from the Pi to DEST on this Mac (default $TMPDIR/g2_logs_pull) and print the path; reads the Pi only
# journal's SINCE may also be the word "boot": this boot only (a time window can mix in lines from before a power-off).
# Needs G2_PI. PATTERN is a plain extended regex of letters, digits, space, | : _ . - only; SINCE likewise; anything else is refused.
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
sub="${1:-status}"; shift || true
r() { ssh -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -o BatchMode=yes "$G2_PI" "$1"; }
safe() { [[ "$1" =~ ^[A-Za-z0-9_.:\ \|\-]+$ ]] || { echo "refused: only letters, digits, space and | : _ . - are allowed" >&2; exit 2; }; }
case "$sub" in
  status) r 'echo "services: $(systemctl is-active g2-voice g2-explore g2-punt g2-baseline | tr "\n" " ")"; if [ -e ~/.local/share/g2/goal_running ]; then echo "goal: RUNNING"; else echo "goal: idle"; fi; echo "deployed: $(cat ~/bittleX/pi_pipeline/.deployed_commit 2>/dev/null)"; echo "clock: $(date) ntp-synced: $(timedatectl show -p NTPSynchronized --value)"; echo "up: $(uptime -p)"' ;;
  battery) r 'tail -n 3 ~/.local/share/g2/battery_voltage.csv; line=$(tail -n 1 ~/.local/share/g2/battery_voltage.csv); v=$(echo "$line" | cut -d, -f2); t=$(echo "$line" | cut -d, -f1); cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -c "from pi_pipeline.power import battery; print(\"newest: %d percent (logged $t; the log is only as fresh as that time: the run gate reads the pack again)\" % battery.pack_percent(float(\"$v\")))" 2>/dev/null' ;;
  journal) pat="${1:-g2.goal}"; since="${2:-10 minutes ago}"; width="${3:-200}"; safe "$pat"; safe "$since"; [[ "$width" =~ ^[0-9]+$ ]] && [ "$width" -le 3000 ] || { echo "refused: WIDTH is a number up to 3000" >&2; exit 2; }
           if [ "$since" = "boot" ]; then win="-b"; else win="--since '$since'"; fi
           r "journalctl -u g2-voice $win --no-pager | grep -E '$pat' | sed 's/g2pi python\[[0-9]*\]: //' | cut -c1-$width | tail -n 40" ;;
  falls) name="${1:-}"
         if [ -z "$name" ]; then r 'ls -t ~/.local/share/g2/falls/*.json 2>/dev/null | head -3'
         else name="${name%.json}"; [[ "$name" =~ ^[0-9_]+$ ]] || { echo "refused: NAME is digits and _ only (a fall file name)" >&2; exit 2; }; r "cat ~/.local/share/g2/falls/$name.json"; fi ;;
  goal-log) n="${1:-20}"; [[ "$n" =~ ^[0-9]+$ ]] || { echo "refused: N must be a number" >&2; exit 2; }
            r "tail -n $n ~/.local/share/g2/goal_session.log | cut -c1-200" ;;
  goal-running) r 'test -e ~/.local/share/g2/goal_running && echo RUNNING || echo IDLE' ;;
  data) name="${1:-list}"; n="${2:-40}"; [[ "$n" =~ ^[0-9]+$ ]] || { echo "refused: N must be a number" >&2; exit 2; }
        case "$name" in
          list) r 'cd ~/.local/share/g2 && for f in stand_episodes sag_events liedown_events leg_check motion_events command_log snag_log wall_turns wall_line decisions; do if [ -e $f.jsonl ]; then echo "$f.jsonl $(wc -l < $f.jsonl) lines, newest $(stat -c %y $f.jsonl | cut -c1-19)"; else echo "$f.jsonl MISSING"; fi; done' ;;
          stand_episodes|sag_events|liedown_events|leg_check|motion_events|command_log|snag_log|wall_turns|wall_line|decisions) r "tail -n $n ~/.local/share/g2/$name.jsonl 2>&1 | cut -c1-1500" ;;
          *) echo "refused: NAME must be list, stand_episodes, sag_events, liedown_events, leg_check, motion_events, command_log, snag_log, wall_turns, wall_line or decisions" >&2; exit 2 ;;
        esac ;;
  snag) kind="${1:-segment}"; n="${2:-400}"; [[ "$kind" =~ ^(segment|event|outcome|flag|run|result)$ ]] || { echo "refused: KIND is segment, event, outcome, flag, run or result" >&2; exit 2; }
        [[ "$n" =~ ^[0-9]+$ ]] && [ "$n" -ge 1 ] && [ "$n" -le 5000 ] || { echo "refused: N is a number from 1 to 5000" >&2; exit 2; }
        r "grep -h '\"type\": \"$kind\"' ~/.local/share/g2/snag_log.jsonl | tail -n $n | cut -c1-900" ;;
  pics) stamp="${1:-}"
        if [ -z "$stamp" ]; then r 'ls -t ~/g2_runs/basket_run/pictures | head -10'
        else [[ "$stamp" =~ ^[0-9_]+$ ]] || { echo "refused: STAMP is digits and _ only" >&2; exit 2; }; r "ls ~/g2_runs/basket_run/pictures/$stamp"; fi ;;
  pics-pull) stamp="${1:?usage: pics-pull STAMP [DEST]}"; [[ "$stamp" =~ ^[0-9_]+$ ]] || { echo "refused: STAMP is digits and _ only" >&2; exit 2; }
             dest="${2:-${TMPDIR:-/tmp}/g2_pics/$stamp}"; mkdir -p "$dest"
             scp -q -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -o BatchMode=yes -r "$G2_PI:g2_runs/basket_run/pictures/$stamp/." "$dest/" && echo "$dest" ;;
  goal-journal) n="${1:-5}"; [[ "$n" =~ ^[0-9]+$ ]] && [ "$n" -ge 1 ] && [ "$n" -le 200 ] || { echo "refused: N is a number from 1 to 200" >&2; exit 2; }
                r "tail -n $n ~/.local/share/g2/goal_journal.jsonl | cut -c1-2000" ;;
  diag-list) r 'cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.diag list 2>&1 | tail -n 10' ;;
  diag) what="${1:-}"
        if [ -z "$what" ]; then opt=""
        elif [[ "$what" =~ ^[0-9]{8}T[0-9]{6}_[0-9a-f]+$ ]]; then opt="$what"
        elif [[ "$what" =~ ^[a-z]+$ ]]; then opt="--kind $what"
        else echo "refused: SESSION is an id like 20261213T024501_1a74, KIND is lowercase letters" >&2; exit 2; fi
        r "cd ~/bittleX && PYTHONPATH=. timeout 60 pi_pipeline/.venv/bin/python -m pi_pipeline.diag report $opt 2>&1 | cut -c1-1000 | tail -n 300" ;;
  cmds) hours="${1:-1}"; flag="${2:-}"
        [[ "$hours" =~ ^[0-9]+(\.[0-9]+)?$ ]] && awk -v h="$hours" 'BEGIN{exit !(h>0 && h<=72)}' || { echo "refused: HOURS is a number above 0 and up to 72" >&2; exit 2; }
        case "$flag" in "") opt="" ;; board) opt="--board" ;; *) echo "refused: the second argument is only 'board'" >&2; exit 2 ;; esac
        r "cd ~/bittleX && PYTHONPATH=. timeout 60 pi_pipeline/.venv/bin/python -m pi_pipeline.link.command_log --hours $hours $opt 2>&1 | cut -c1-500 | tail -n 200" ;;
  health) r 't=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2); echo "power/heat flags: ${t:-unreadable}"
            if [ -n "$t" ]; then v=$((t)); [ $v -eq 0 ] && echo "  none now or since boot"
              for b in "0:low power NOW" "1:CPU speed capped NOW" "2:throttled NOW" "3:soft heat limit NOW" "16:low power since boot" "17:CPU speed capped since boot" "18:throttled since boot" "19:soft heat limit since boot"; do
                [ $(( (v >> ${b%%:*}) & 1 )) -eq 1 ] && echo "  ${b#*:}"; done; fi
            echo "temperature: $(vcgencmd measure_temp 2>/dev/null | cut -d= -f2)"
            free -m | awk "NR==2{print \"memory: \"\$7\" MB available of \"\$2\" MB\"} NR==3{print \"swap: \"\$3\" MB used of \"\$2\" MB\"}"
            df -h / | awk "NR==2{print \"disk: \"\$4\" free of \"\$2\" (\"\$5\" used)\"}"
            echo "clock: $(date) ntp-synced: $(timedatectl show -p NTPSynchronized --value)"; echo "up: $(uptime -p)"' ;;
  memlog) hours="${1:-2}"; [[ "$hours" =~ ^[0-9]+(\.[0-9]+)?$ ]] && awk -v h="$hours" 'BEGIN{exit !(h>0 && h<=72)}' || { echo "refused: HOURS is a number above 0 and up to 72" >&2; exit 2; }
          r "cd ~/bittleX && PYTHONPATH=. timeout 60 pi_pipeline/.venv/bin/python -m pi_pipeline.diag memlog --hours $hours 2>&1 | cut -c1-500 | tail -n 80" ;;
  runs|run-file) sub2="${1:-}"
        if [ -n "$sub2" ]; then [[ "$sub2" =~ ^[A-Za-z0-9_][A-Za-z0-9_./-]*$ && "$sub2" != *..* ]] || { echo "refused: SUBPATH is letters, digits and _ . - / under ~/g2_runs, no .." >&2; exit 2; }; fi
        if [ "$sub" = runs ]; then r "cd ~/g2_runs/${sub2} && ls -lt --time-style=+'%Y-%m-%d %H:%M' | sed 1d | head -n 20 | awk '{print \$6, \$7, \$5, \$8}'"
        else [ -n "$sub2" ] || { echo "usage: $0 run-file SUBPATH [N]" >&2; exit 2; }
             n="${2:-40}"; [[ "$n" =~ ^[0-9]+$ ]] && [ "$n" -ge 1 ] && [ "$n" -le 400 ] || { echo "refused: N is a number from 1 to 400" >&2; exit 2; }
             r "test -f ~/g2_runs/$sub2 && tail -n $n ~/g2_runs/$sub2 | cut -c1-2000 || echo 'no such file: ~/g2_runs/$sub2'"; fi ;;
  logs-pull) dest="${1:-${TMPDIR:-/tmp}/g2_logs_pull}"; mkdir -p "$dest"
             scp -q -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -o BatchMode=yes "$G2_PI:.local/share/g2/goal_journal.jsonl" "$G2_PI:.local/share/g2/memory_log.jsonl" "$dest/" && echo "$dest" || exit 1
             # the session dashboard also reads the battery log, the Mac-or-Pi performance log, the motion events (self-righting results) and the fall records (read-only copies; a missing one is skipped)
             for f in battery_voltage.csv perf_log.jsonl motion_events.jsonl; do scp -q -o ConnectTimeout=8 -o BatchMode=yes "$G2_PI:.local/share/g2/$f" "$dest/" 2>/dev/null || true; done
             scp -q -r -o ConnectTimeout=8 -o BatchMode=yes "$G2_PI:.local/share/g2/falls" "$dest/" 2>/dev/null || true ;;
  *) echo "usage: $0 status|battery|journal [PATTERN [SINCE|boot]]|falls [NAME]|goal-log [N]|goal-running|data NAME [N]|pics [STAMP]|pics-pull STAMP [DEST]|goal-journal [N]|diag-list|diag [SESSION|KIND]|cmds [HOURS [board]]|health|memlog [HOURS]|runs [SUBPATH]|run-file SUBPATH [N]|logs-pull [DEST]" >&2; exit 2 ;;
esac
