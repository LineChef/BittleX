#!/usr/bin/env bash
# Read-only preflight before a hardware session (the hw-session skill's fast start). Moves nothing, changes nothing.
#   bash tools/g2_preflight.sh
# One compact screen: whether the Pi answers (checked once, so an off Pi costs ~5 s, not a timeout per question), what runs on it,
# whether the deployed commit needs a deploy (code changed) or not (docs only), the Pi's clock and NTP state, the last logged pack
# reading with its percent (a heads-up: the run's own gate reads the pack again), the floor label, the focus lock, and only the
# PROBLEMS from the data sync and the pinned calibration sets. The Pi reads run in parallel. Needs G2_PI.
# Exit: 0 ready, 3 the Pi does not answer (nothing on it could be verified).
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SSH=(ssh -o ConnectTimeout=5 -o BatchMode=yes "$G2_PI")
T="$(mktemp -d "${TMPDIR:-/tmp}/g2_preflight.XXXXXX")"; trap 'rm -rf "$T"' EXIT
head_short="$(git -C "$ROOT" rev-parse --short HEAD)"

local_checks() {
  stale="$(bash "$ROOT/tools/g2_sync.sh" status 2>&1 | grep -i 'STALE')"
  [ -n "$stale" ] && echo "data sync (mention only; runs from g2pics' Sync button, never at session start): $stale" | head -3
  for root in "" "--root $HOME/Desktop/G2Memory/g2_pictures/recognition_sets"; do
    # shellcheck disable=SC2086
    python3 "$ROOT/tools/g2_cal_verify.py" $root 2>&1 | grep -iE 'DIFFERS|missing \[[^]]|error|not found' | sed 's/^/calibration: /'
  done
}

if ! "${SSH[@]}" true 2>"$T/conn"; then
  echo "the Pi: NOT REACHABLE, nothing on it could be verified ($(tail -n 1 "$T/conn"))"
  echo "  power the Pi on (or, from the Mac, check the Local Network permission for the terminal app), then run this again"
  local_checks
  exit 3
fi

# Three reads in parallel, each one ssh round trip.
"${SSH[@]}" 'echo "services (voice explore punt baseline): $(systemctl is-active g2-voice g2-explore g2-punt g2-baseline | tr "\n" " ")"
  if [ -e ~/.local/share/g2/goal_running ]; then echo "goal: RUNNING (never start or deploy while it runs)"; else echo "goal: idle"; fi
  echo "DEPLOYED=$(cat ~/bittleX/pi_pipeline/.deployed_commit 2>/dev/null)"
  echo "clock: $(date "+%a %b %-d %-I:%M %p %Z"), ntp-synced: $(timedatectl show -p NTPSynchronized --value), up $(uptime -p | sed "s/^up //")"
  line=$(tail -n 1 ~/.local/share/g2/battery_voltage.csv 2>/dev/null); v=$(echo "$line" | cut -d, -f2); t=$(echo "$line" | cut -d, -f1)
  cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -c "from pi_pipeline.power import battery; print(\"pack: %d percent (%s V, logged $t; the run gate reads it again)\" % (battery.pack_percent(float(\"$v\")), \"$v\"))" 2>/dev/null || echo "pack: could not verify (no readable log line)"' >"$T/status" 2>&1 &
"${SSH[@]}" 'cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.telemetry surface' >"$T/floor" 2>&1 &
"${SSH[@]}" 'cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.focus status' >"$T/focus" 2>&1 &
local_checks >"$T/local" 2>&1 &
wait

echo "== the Pi"
grep -v '^DEPLOYED=' "$T/status"
dep="$(grep '^DEPLOYED=' "$T/status" | cut -d= -f2 | tr -d '[:space:]')"
if [ -z "$dep" ]; then
  echo "deploy: could not verify (no .deployed_commit on the Pi): deploy before testing new code"
elif [[ "$(git -C "$ROOT" rev-parse HEAD)" == "$dep"* ]]; then
  echo "deploy: up to date ($head_short)"
elif ! git -C "$ROOT" cat-file -e "${dep}^{commit}" 2>/dev/null; then
  echo "deploy: NEEDED (deployed ${dep:0:8} is not in this repo's history; HEAD $head_short)"
else
  changed="$(git -C "$ROOT" diff --name-only "$dep" HEAD -- pi_pipeline rl_training/opencat-gym/trained 2>/dev/null | grep -vE '/tests/|\.md$' | wc -l | tr -d ' ')"
  if [ "$changed" = "0" ]; then echo "deploy: not needed (deployed ${dep:0:8}, HEAD $head_short: docs, tests or tools only since)"
  else echo "deploy: NEEDED ($changed robot file(s) changed between deployed ${dep:0:8} and HEAD $head_short)"; fi
fi
echo "floor label: $(tail -n 1 "$T/floor") (assumed hardwood unless the owner names another floor)"
echo "focus: $(tr '\n' ' ' <"$T/focus" | cut -c1-200)"
if [ -s "$T/local" ]; then echo "== on the Mac"; cat "$T/local"; fi
echo "== the owner's go is still needed before anything moves G2"
