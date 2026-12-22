#!/usr/bin/env bash
# A/B slot for the Pi's code: the previous deployed pi_pipeline/ is kept in ~/bittleX/.ab/prev, so a deploy that does not come up can be undone.
# Runs ON THE PI (tools/g2_deploy_when_online.sh pipes it over ssh: `ssh pi 'bash -s snapshot' < tools/g2_ab_slot.sh`); also runs on the dev machine for the tests.
#   g2_ab_slot.sh snapshot        copy the live pi_pipeline/ to .ab/prev (hard links, so it costs almost no space; rsync replaces files by new ones, never in place)
#                                  (while .ab/incomplete exists, the live code is a deploy that never finished: the version already kept stays)
#   g2_ab_slot.sh begin           a deploy is about to change the live code: set .ab/incomplete
#   g2_ab_slot.sh done            the live code is good again (confirmed deploy): clear it. A successful restore / rollback clears it too.
#   g2_ab_slot.sh restore         put .ab/prev back over the live code, files only (no restart: for a deploy stopped before the voice service restarted)
#   g2_ab_slot.sh rollback        restore, then restart the voice service (skipped while a baseline run is active, as the deploy does)
#   g2_ab_slot.sh confirm [SECS]  watch the voice service for SECS (default 30): exit 0 when it stayed up, 1 when it went down or restarted itself
# Exit: 0 ok; 1 confirm failed; 5 no previous version kept; 6 the previous version's policy file is missing on the Pi (nothing restored).
# Never touched: .venv, memory/data, .env, __pycache__ (the same ones the deploy leaves alone). Files the new version added stay (harmless to the old code).
# Env (tests): G2_AB_HOME (default $HOME), G2_AB_SYSTEMCTL (default systemctl), G2_AB_RESTART (default "sudo -n systemctl").
set -uo pipefail
H="${G2_AB_HOME:-$HOME}"
SC="${G2_AB_SYSTEMCTL:-systemctl}"
RS="${G2_AB_RESTART:-sudo -n systemctl}"
LIVE="$H/bittleX/pi_pipeline"
PREV="$H/bittleX/.ab/prev"
TRAINED="$H/bittleX/rl_training/opencat-gym/trained"
UNFINISHED="$H/bittleX/.ab/incomplete"
EXC=(--exclude .venv --exclude __pycache__ --exclude memory/data --exclude .pytest_cache --exclude .env)

restore() {
  [ -d "$PREV" ] || { echo "no previous version is kept"; return 5; }
  local pol; pol="$(sed -n 's/^DEFAULT_POLICY = "\([^"]*\)".*/\1/p' "$PREV/gait/residual_policy.py" 2>/dev/null | head -1)"
  if [ -n "$pol" ] && [ ! -f "$TRAINED/$pol" ]; then echo "the previous version's policy $pol is missing on the Pi: nothing restored"; return 6; fi
  rsync -a --checksum "${EXC[@]}" "$PREV/" "$LIVE/" || return 1   # by content: a changed file of the same size and second would pass the quick check
  rm -f "$UNFINISHED"
  echo "restored the previous version: $(tr -d '[:space:]' < "$LIVE/.deployed_commit" 2>/dev/null || echo unknown)"
}

case "${1:-}" in
  snapshot)
    if [ -e "$UNFINISHED" ]; then echo "the last deploy did not finish: the version kept before it stays"; exit 0; fi
    [ -d "$LIVE" ] || { echo "no live code yet: no snapshot"; exit 0; }
    mkdir -p "$H/bittleX/.ab" && rm -rf "$PREV.new" && mkdir "$PREV.new" || exit 1
    rsync -a --link-dest="$LIVE" "${EXC[@]}" "$LIVE/" "$PREV.new/" || { rm -rf "$PREV.new"; exit 1; }
    rm -rf "$PREV" && mv "$PREV.new" "$PREV" || exit 1
    echo "kept the previous version: $(tr -d '[:space:]' < "$PREV/.deployed_commit" 2>/dev/null || echo unknown)" ;;
  begin) mkdir -p "$H/bittleX/.ab" && : > "$UNFINISHED" || exit 1 ;;
  done) rm -f "$UNFINISHED" || exit 1 ;;
  restore) restore; exit $? ;;
  rollback)
    restore || exit $?
    if $SC is-active --quiet g2-baseline; then echo "a baseline run is active: the voice service is left alone"
    else $RS restart g2-voice; fi ;;
  confirm)
    secs="${2:-30}"
    [[ "$secs" =~ ^[0-9]+$ ]] || { echo "usage: $0 confirm [SECONDS]"; exit 2; }
    n0="$($SC show g2-voice -p NRestarts --value 2>/dev/null || echo 0)"
    end=$((SECONDS + secs))
    while :; do
      $SC is-active --quiet g2-voice || { echo "FAIL: the voice service is not running"; exit 1; }
      n="$($SC show g2-voice -p NRestarts --value 2>/dev/null || echo 0)"
      [ "$n" -gt "$n0" ] && { echo "FAIL: the voice service restarted itself ($n0 -> $n)"; exit 1; }
      [ "$SECONDS" -ge "$end" ] && break
      sleep 2
    done
    echo "ok: the voice service stayed up for $secs s" ;;
  *) echo "usage: $0 snapshot | begin | done | restore | rollback | confirm [SECONDS]" >&2; exit 2 ;;
esac
