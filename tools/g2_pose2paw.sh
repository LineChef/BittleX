#!/bin/bash
# Pose2Paw on or off in one step (owner, 2026-12-17: "in the future those things should just happen automatically when we use the pose2paw feature").
#   on      copy any model the Pi has and the Mac lacks (SHA-256 checked), start the Mac's embedding service (tools/g2_mac_embed.sh), then set G2_POSE2PAW=1 and G2_MAC_EMBED=http://<this Mac's Wi-Fi address>:<port> in the Pi's ~/bittleX/.env
#           (an existing line is replaced, a missing one appended; each is confirmed with a count, never printed). The address is read fresh every time, so a new DHCP lease is picked up.
#   off     remove both lines from the Pi's .env and stop the Mac's service: every picture is embedded on the Pi again (pose2paw_switch.py).
#   status  the Mac service, the two lines' counts on the Pi, and the Mac address they name.
# A new process reads the .env when it starts (pi_pipeline/config.py): an exploration or a goal started afterwards uses it at once; the voice service at its next start
# (every g2explore run restarts it at its end; `g2reset` does it now). Needs G2_PI.
set -uo pipefail
: "${G2_PI:?set G2_PI to user@host of the Pi}"
ROOT="${G2_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
PORT="${G2_MAC_EMBED_PORT:-8765}"
ENVF='~/bittleX/.env'

case "${1:-status}" in
  on)
    mkdir -p "$HOME/g2_data/models"                    # the Pi's models the Mac lacks are copied from the Pi (the gallery's model must be the same file on both, or the Mac answers 404), SHA-256 checked
    for m in $(ssh "$G2_PI" 'ls ~/.local/share/g2/models/*.onnx 2>/dev/null' | xargs -n1 basename 2>/dev/null); do
      [ -f "$HOME/g2_data/models/$m" ] && continue
      scp -q "$G2_PI:.local/share/g2/models/$m" "$HOME/g2_data/models/$m.part" || { echo "could not copy $m from the Pi" >&2; continue; }
      want="$(ssh "$G2_PI" "sha256sum ~/.local/share/g2/models/$m" | cut -d' ' -f1)"; got="$(shasum -a 256 "$HOME/g2_data/models/$m.part" | cut -d' ' -f1)"
      if [ -n "$want" ] && [ "$want" = "$got" ]; then mv "$HOME/g2_data/models/$m.part" "$HOME/g2_data/models/$m"; echo "copied $m from the Pi (SHA-256 matches)"; else rm -f "$HOME/g2_data/models/$m.part"; echo "$m: checksum mismatch, not kept" >&2; fi
    done
    bash "$ROOT/tools/g2_mac_embed.sh" start || exit 1
    ip="$(ipconfig getifaddr en0 2>/dev/null)"; [ -n "$ip" ] || { echo "no Wi-Fi address on en0: the Pi cannot reach this Mac" >&2; exit 1; }
    url="http://$ip:$PORT"
    ssh "$G2_PI" "f=$ENVF; touch \$f
      [ -z \"\$(tail -c1 \$f)\" ] || echo >> \$f   # a last line with no newline would get the new one glued onto it
      if grep -q '^G2_POSE2PAW=' \$f; then sed -i 's|^G2_POSE2PAW=.*|G2_POSE2PAW=1|' \$f; else echo 'G2_POSE2PAW=1' >> \$f; fi
      if grep -q '^G2_MAC_EMBED=' \$f; then sed -i 's|^G2_MAC_EMBED=.*|G2_MAC_EMBED=$url|' \$f; else echo 'G2_MAC_EMBED=$url' >> \$f; fi
      a=\$(grep -c '^G2_POSE2PAW=1\$' \$f); b=\$(grep -c '^G2_MAC_EMBED=$url\$' \$f)
      echo \"Pi .env: G2_POSE2PAW lines \$a, G2_MAC_EMBED lines \$b\"; [ \$a -ge 1 ] && [ \$b -ge 1 ]" || { echo "Pose2Paw NOT confirmed on: the Pi did not answer or its .env was not updated" >&2; exit 1; }
    echo "Pose2Paw ON: the Pi asks $url first (new processes now; the voice service at its next start)" ;;
  off)
    ssh "$G2_PI" "f=$ENVF; if [ -f \$f ]; then sed -i '/^G2_POSE2PAW=/d; /^G2_MAC_EMBED=/d' \$f || exit 1; fi; echo \"Pi .env: G2_POSE2PAW lines \$(grep -c '^G2_POSE2PAW=' \$f), G2_MAC_EMBED lines \$(grep -c '^G2_MAC_EMBED=' \$f)\"" || { echo "could not verify: the Pi did not answer or its .env was not changed, Pose2Paw is not confirmed off" >&2; exit 1; }
    bash "$ROOT/tools/g2_mac_embed.sh" stop
    echo "Pose2Paw OFF: every picture is embedded on the Pi (new processes now; the voice service at its next start)" ;;
  status)
    bash "$ROOT/tools/g2_mac_embed.sh" status
    ssh "$G2_PI" "f=$ENVF; echo \"Pi .env: G2_POSE2PAW=1 lines \$(grep -c '^G2_POSE2PAW=1\$' \$f), G2_MAC_EMBED lines \$(grep -c '^G2_MAC_EMBED=' \$f), naming \$(grep '^G2_MAC_EMBED=' \$f | sed 's|^G2_MAC_EMBED=http://||' | cut -d: -f1)\""
    echo "perf log, last 2 h (Pi rows with Pose2Paw on show why the Pi answered and the commit_mismatch share):"
    ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.perf_log summary --hours 2" 2>&1 | tail -8 ;;
  *) echo "usage: g2_pose2paw.sh on|off|status" >&2; exit 2 ;;
esac
