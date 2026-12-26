#!/usr/bin/env bash
# One job for every copy from G2's Pi to this Mac (user, 2026-11-01: "consolidate when all the data transfers from the pi ... to ensure they all happen regularly").
#   g2_sync.sh run [--force TASK|all]    the tasks that are due (each has its own interval); --force runs one task (or all) now, due or not
#   g2_sync.sh status                    each task: when it last worked, how old that copy is, and STALE when it is older than it should be
# The tasks (name, every N minutes, stale after N hours, what it does):
#   goals      30    24   goal journal / state / lessons / turn log / memory log (tools/g2_goal_pull.sh; it curates on the Pi first) -> ~/Desktop/G2Memory/goals
#   pictures   30    48   exploration pictures, then the curated library (tools/g2_curate_auto.sh run); the curation is skipped when no picture, sidecar or person flag changed, and remembers each picture's scores, so only new ones are measured
#   gallery    after pictures  72   promoted pictures the Pi's object gallery has not been offered yet are loaded there (tools/g2_gallery_sync.py; ssh to the Pi's own loader, nothing else written there)
#   walklogs   30    72   automatic walk logs: ingest and the calibration step (tools/g2_cal_auto.sh run)
#   walls      30    72   wall pictures and the wall estimator's log -> ~/Desktop/G2Memory/g2_pictures/wall
#   memorydb   1440  48   a snapshot of the memory DB, conversations and facts (tools/g2_memory_backup.sh; read-only on the Pi); keeps 14 daily and 8 weekly copies
#   logs       1440  72   the command, noise, API call and power logs and the diag sessions (~/g2_logs) -> ~/Desktop/G2Memory/logs
#   groom      never 336  after the copies: tidy the picture galleries (tools/g2_groom.py --session: it only applies what ~/.local/share/g2/groom.json says)
#   charts     never 336  after the copies: redraw the goal charts for the docs site (tools/gen_goal_charts.py -> docs/assets/goals; commit them with the docs)
#   groom and charts are never due in the background loop: they run only when a sync is forced (the review page's "Sync from the Pi" button runs `--force all`), so a hardware session starts with no
#   grooming wait (owner, 2026-11-25). STALE shows when the button has not been pressed for 14 days.
# While a forced or due run goes, ~/Desktop/G2Memory/sync_progress.json says which step it is on, what that step copies and when it started; the review page shows it live.
# Runs from the background loop (tools/g2_bg_jobs.sh, every 30 min), after every deploy and after every `g2goal run`. Skipped when the Pi does not answer, or while an
# exploration, a goal session, a walk or a hardware test is running (the Pi is memory-tight then). One task failing does not stop the others. Nothing is downloaded from
# the internet: everything comes from the Pi on the local network. Status: ~/Desktop/G2Memory/sync_status.json; log: ~/g2_logs/sync.log.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEM="$HOME/Desktop/G2Memory"
STATUS="$MEM/sync_status.json"
LOG="$HOME/g2_logs/sync.log"
mkdir -p "$HOME/g2_logs" "$MEM"
TASKS="goals:30:24 pictures:30:48 gallery:100000000:72 walklogs:30:72 walls:30:72 memorydb:1440:48 logs:1440:72 groom:100000000:336 charts:100000000:336"
PROGRESS="$MEM/sync_progress.json"

LASTFILE="$(dirname "$STATUS")/sync_last.json"
last() {   # what the latest run did, for the review page's Sync button: ok | partial | offline | busy | running | no_pi
  python3 - "$LASTFILE" "$1" "$2" <<'PY'
import json, sys, time
json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "outcome": sys.argv[2], "message": sys.argv[3]}, open(sys.argv[1], "w"))
PY
}
say() { echo "$(date '+%Y-%m-%d %I:%M:%S %p')  $*" >> "$LOG"; echo "$*"; }

what_of() {   # what a step copies or does, in words, for the review page's progress line
  case "$1" in
    edits)    echo "sending the edits made on this Mac to the Pi" ;;
    goals)    echo "the goal journal, what he learned and his lessons" ;;
    pictures) echo "exploration pictures and the curated library" ;;
    gallery)  echo "checking that every picture you promoted reached the Pi's object gallery" ;;
    walklogs) echo "the automatic walk logs and the calibration step" ;;
    walls)    echo "wall pictures, the wall estimator's log and the calibration sets (checked against their pins)" ;;
    memorydb) echo "a snapshot of his memory database" ;;
    logs)     echo "the command, noise, API and power logs" ;;
    groom)    echo "tidying the picture galleries (the groom)" ;;
    charts)   echo "redrawing the goal charts for the docs site" ;;
    *)        echo "$1" ;;
  esac
}
progress() {   # progress STEP INDEX TOTAL | progress done : the live line for the review page (a step, which one of how many, what it does, when it started)
  python3 - "$PROGRESS" "$1" "${2:-0}" "${3:-0}" "$(what_of "$1")" <<'PY'
import json, sys, time
p, step, idx, total, what = sys.argv[1:6]
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
now = time.time()
def close_step():   # how long the step that just ended took, in seconds, for the review page's per-step timers
    if d.get("step") and d.get("step_started"):
        d.setdefault("times", {})[d["step"]] = round(now - float(d["step_started"]), 1)
if step == "done":
    close_step()
    d.update({"running": False, "finished": now, "step": "", "what": ""})
else:
    if not d.get("running"):
        d = {"started": now, "done": [], "times": {}}
    elif d.get("step") and d["step"] != step:
        close_step()
        d.setdefault("done", []).append(d["step"])
    d.update({"running": True, "step": step, "what": what, "index": int(idx), "total": int(total), "step_started": now})
json.dump(d, open(p, "w"))
PY
}

if [ -z "${G2_PI:-}" ]; then                     # a background loop has no shell profile: take the one line that sets it (the value is never printed)
  for f in "$HOME/.zshrc" "$HOME/.bash_profile" "$HOME/.zprofile"; do
    [ -f "$f" ] && eval "$(grep -m1 '^export G2_PI=' "$f" 2>/dev/null)" && [ -n "${G2_PI:-}" ] && break
  done
fi

stamp() {   # stamp TASK ok|failed MESSAGE
  python3 - "$STATUS" "$1" "$2" "${3:-}" <<'PY'
import json, sys, time
p, task, result, msg = sys.argv[1:5]
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
t = d.setdefault(task, {})
now = time.strftime("%Y-%m-%d %H:%M:%S")
t["last_try"], t["result"], t["message"] = now, result, msg[:200]
if result == "ok":
    t["last_ok"] = now
json.dump(d, open(p, "w"), indent=1)
PY
}

minutes_since_ok() {   # minutes since TASK last worked (a big number when never)
  python3 - "$STATUS" "$1" <<'PY'
import json, sys, time
try:
    t = json.load(open(sys.argv[1])).get(sys.argv[2], {}).get("last_ok")
    print(int((time.time() - time.mktime(time.strptime(t, "%Y-%m-%d %H:%M:%S"))) / 60) if t else 10 ** 6)
except (OSError, ValueError):
    print(10 ** 6)
PY
}

pi_busy() {   # prints what is running on the Pi when a sync must wait; nothing when it is free
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$G2_PI" '
    for s in g2-explore g2-goal; do [ "$(systemctl is-active $s 2>/dev/null)" = active ] && echo "$s"; done
    [ -n "$(find ~/.local/share/g2/goal_running -mmin -45 2>/dev/null)" ] && echo "goal session in the voice service"
    pgrep -fa "pi_pipeline.(goals run|behavior.ball_chase|behavior.claw_look|behavior.three_point)|run_gait.py|fw_skill_log.py|explore_session" | grep -v pgrep | head -1 | cut -c1-80' 2>/dev/null
}

prune_memorydb() {   # keep the 14 newest daily copies and one copy per week for 8 weeks
  python3 - "$MEM/memory-backups" <<'PY'
import os, re, sys, time
d = sys.argv[1]
files = sorted(f for f in os.listdir(d) if re.match(r"g2_memory-\d{8}-\d{6}\.db$", f)) if os.path.isdir(d) else []
by_day = {}
for f in files:
    by_day[f[10:18]] = f                                           # the newest copy of each day
days = sorted(by_day, reverse=True)
keep = set(by_day[x] for x in days[:14])
weeks = {}
for x in days:
    wk = time.strftime("%G-%V", time.strptime(x, "%Y%m%d"))
    weeks.setdefault(wk, by_day[x])
keep |= set(list(weeks.values())[:8])
for f in files:
    if f not in keep:
        os.remove(os.path.join(d, f))
        print("removed old memory copy", f)
PY
}

do_task() {
  case "$1" in
    goals)    G2_PI="$G2_PI" bash "$ROOT/tools/g2_goal_pull.sh" ;;
    pictures) G2_PI="$G2_PI" bash "$ROOT/tools/g2_curate_auto.sh" run ;;
    gallery)  G2_PI="$G2_PI" python3 "$ROOT/tools/g2_gallery_sync.py" ;;
    walklogs) G2_PI="$G2_PI" bash "$ROOT/tools/g2_cal_auto.sh" run ;;
    walls)
      mkdir -p "$MEM/g2_pictures/wall/ring"
      rsync -a --no-links --include=/labels.json --include='/shot_*' --exclude='/*.*' "$G2_PI:g2_wall_pics/" "$MEM/g2_pictures/wall/" 2>/dev/null
      rsync -a --no-links "$G2_PI:.local/share/g2/wall_pics/" "$MEM/g2_pictures/wall/ring/" 2>/dev/null
      # the Pi keeps its wall look log 7 days: copy it aside and add only its new lines, so the Mac copy keeps the history (2026-12-09: a copy over it had left none)
      rsync -a --no-links "$G2_PI:.local/share/g2/wall_dryrun.jsonl" "$MEM/g2_pictures/wall/.wall_dryrun.pi.jsonl" 2>/dev/null \
        && python3 "$ROOT/tools/g2_log_append.py" "$MEM/g2_pictures/wall/.wall_dryrun.pi.jsonl" "$MEM/g2_pictures/wall/wall_dryrun.jsonl" > /dev/null
      rm -f "$MEM/g2_pictures/wall/.wall_dryrun.pi.jsonl"
      mkdir -p "$MEM/g2_pictures/wall_calibration"            # the calibration sets: their own folder, copied without --delete, pinned and locked read-only (tools/g2_cal_verify.py)
      rsync -a --no-links "$G2_PI:g2_wall_calibration/" "$MEM/g2_pictures/wall_calibration/" 2>/dev/null
      python3 "$ROOT/tools/g2_cal_verify.py" --quiet || say "WALL CALIBRATION SET DIFFERS from its pinned copy: run python3 tools/g2_cal_verify.py"
      python3 "$ROOT/tools/g2_cal_verify.py" --quiet --root "$MEM/g2_pictures/recognition_sets" || say "A RECOGNITION SET DIFFERS from its pinned copy: run python3 tools/g2_cal_verify.py --root ~/Desktop/G2Memory/g2_pictures/recognition_sets"
      true ;;
    memorydb) G2_PI="$G2_PI" bash "$ROOT/tools/g2_memory_backup.sh" && prune_memorydb ;;
    groom)    local py="$ROOT/pi_pipeline/.venv/bin/python"; [ -x "$py" ] || py=python3       # it needs numpy and Pillow, which the Mac's own python3 may not have
              "$py" "$ROOT/tools/g2_groom.py" --session ;;
    charts)   python3 "$ROOT/tools/gen_goal_charts.py" ;;
    logs)
      mkdir -p "$MEM/logs/diag"
      for f in command_log.jsonl noise.jsonl api_calls.jsonl power_log.jsonl; do
        rsync -a --no-links "$G2_PI:.local/share/g2/$f" "$MEM/logs/$f" 2>/dev/null
      done
      out="$(rsync -a --no-links "$G2_PI:g2_logs/" "$MEM/logs/diag/" 2>&1)"; rc=$?
      # 2026-11-17: 43 old diagnostic session folders on the Pi are owned by root (made by sudo runs before 2026-11-12) and are 700, so the login user cannot read them: rsync exits 23. That alone is
      # not a failure of the copy: everything readable was copied, so it is reported as a note and the unreadable folders are skipped. Any other rsync message is still a failure.
      if [ "$rc" -eq 23 ] && ! printf '%s\n' "$out" | grep -vE 'Permission denied \(13\)|^rsync error: some files/attrs were not transferred|^$' | grep -q .; then
        echo "note: $(printf '%s\n' "$out" | grep -c 'Permission denied (13)') Pi log folder(s) are root-owned and unreadable: skipped"; true
      else
        [ -n "$out" ] && printf '%s\n' "$out"; [ "$rc" -eq 0 ] ;
      fi ;;
    *) echo "unknown task $1"; return 2 ;;
  esac
}

case "${1:-status}" in
  run)
    LOCK="$HOME/g2_logs/sync.lock"                                                   # one sync at a time (the background loop, a deploy, the page's Sync now button)
    if ! mkdir "$LOCK" 2>/dev/null; then
      if kill -0 "$(cat "$LOCK/pid" 2>/dev/null)" 2>/dev/null; then say "another sync is running: skipped"; last running "another sync is already running"; exit 0; fi
      rm -rf "$LOCK"; mkdir "$LOCK" 2>/dev/null || { say "could not take the sync lock: skipped"; exit 0; }
    fi
    echo $$ > "$LOCK/pid"; trap 'rm -rf "$LOCK"' EXIT
    force=""
    [ "${2:-}" = "--force" ] && force="${3:-all}"
    [ -n "${G2_PI:-}" ] || { say "G2_PI is not set: nothing to sync"; last no_pi "G2_PI is not set, so there is nothing to sync from"; exit 0; }
    ssh -o ConnectTimeout=8 -o BatchMode=yes "$G2_PI" true 2>/dev/null || { say "the Pi does not answer: nothing synced"; last offline "the Pi does not answer (it is off, or not reachable from this Mac): nothing was copied; edits you made stay queued"; exit 0; }
    busy="$(pi_busy)"
    if [ -n "$busy" ]; then say "the Pi is busy ($busy): nothing synced, the next run tries again"; last busy "the Pi is busy ($busy): try again when it is done"; exit 0; fi
    todo=""
    for spec in $TASKS; do
      name="${spec%%:*}"; rest="${spec#*:}"; every="${rest%%:*}"
      if [ -n "$force" ]; then { [ "$force" = all ] || [ "$force" = "$name" ]; } || continue      # --force TASK: only that task
      else [ "$(minutes_since_ok "$name")" -lt "$((every - 2))" ] && continue; fi                  # not due yet
      todo="$todo $name"
      [ "$name" = pictures ] && { [ -z "$force" ] || [ "$force" = pictures ]; } && todo="$todo gallery"                 # the gallery check has no timer of its own: it follows every picture copy
    done
    total=$(( $(echo $todo | wc -w | tr -d ' ') + 1 )); step=1
    trap 'rm -rf "$LOCK"; progress done' EXIT
    progress edits "$step" "$total"
    python3 "$ROOT/tools/g2_review_queue.py" apply 2>&1 | sed 's/^/review edits: /' >> "$LOG"         # edits made in the review page wait on this Mac: they go to the Pi before anything is copied down
    python3 "$ROOT/tools/g2_goal_edits.py" apply 2>&1 | sed 's/^/goal edits: /' >> "$LOG"
    nfail=0; ndone=0
    for name in $todo; do
      step=$((step + 1)); progress "$name" "$step" "$total"
      out="$(do_task "$name" 2>&1)"; rc=$?
      echo "$out" >> "$LOG"
      if [ $rc = 0 ]; then stamp "$name" ok "$(printf '%s' "$out" | tail -1)"; say "$name: ok"; ndone=$((ndone + 1))
      else stamp "$name" failed "$(printf '%s' "$out" | tail -1)"; say "$name: FAILED ($(printf '%s' "$out" | tail -1 | cut -c1-120))"; nfail=$((nfail + 1)); fi
    done
    if [ "$nfail" = 0 ]; then last ok "copied $ndone item$([ "$ndone" = 1 ] || echo s) from the Pi"; else last partial "$nfail of $((ndone + nfail)) copies failed (the red items on the line above say which)"; fi ;;
  status)
    for spec in $TASKS; do
      name="${spec%%:*}"; rest="${spec#*:}"; every="${rest%%:*}"; stale_h="${rest#*:}"
      python3 - "$STATUS" "$name" "$every" "$stale_h" <<'PY'
import json, sys, time
p, name, every, stale_h = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
try:
    t = json.load(open(p)).get(name, {})
except (OSError, ValueError):
    t = {}
ok = t.get("last_ok")
if ok:
    age_h = (time.time() - time.mktime(time.strptime(ok, "%Y-%m-%d %H:%M:%S"))) / 3600
    when = time.strftime("%b %-d %-I:%M %p", time.strptime(ok, "%Y-%m-%d %H:%M:%S"))
    age = f"{age_h * 60:.0f} min" if age_h < 1 else f"{age_h:.1f} h" if age_h < 48 else f"{age_h / 24:.1f} days"
    flag = "  STALE" if age_h > stale_h else ""
    print(f"{name:9s} last copy {when} ({age} ago){flag}" + ("" if t.get("result") == "ok" else f"  (last try failed: {t.get('message', '')[:80]})"))
else:
    print(f"{name:9s} never copied yet  STALE")
PY
    done ;;
  *) echo "usage: $0 run [--force TASK|all] | status"; exit 2 ;;
esac
