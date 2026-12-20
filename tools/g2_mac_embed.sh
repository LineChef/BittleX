#!/bin/bash
# The Mac's picture-embedding service (tools/mac_embed_service.py): start | stop | restart | restart-if-running | status | bench.
#   start/stop/restart: runs it in the background from this checkout (pid in ~/.local/share/g2/mac_embed.pid, output in ~/.local/share/g2/mac_embed.out).
#   restart-if-running: what the deploy script calls BEFORE it restarts the Pi (so the Pi finds the service up), so a running service always has the checkout's code (nothing happens when it is off).
#   bench: the gate test from the Pi's side (needs the Pi to have the deployed code and the service running): times embeds on the Pi itself and through this Mac, then prints median and p95.
#   speechbench: the same gate for speech recognition (voice/mac_speech.py): time per 0.25 s audio block on the Pi's own Vosk and through the Mac.
# The Pi uses the Mac only when its G2_MAC_EMBED is set to this service's URL; unset, nothing changes.
ROOT="${G2_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
D="$HOME/.local/share/g2"; PIDF="$D/mac_embed.pid"; HOSTF="$D/mac_embed.host"; OUT="$D/mac_embed.out"; PORT="${G2_MAC_EMBED_PORT:-8765}"
bound() { cat "$HOSTF" 2>/dev/null || echo 127.0.0.1; }
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
start() {
  if running; then      # already running: only when it is still bound to this Mac's current Wi-Fi address (it changes with the router's lease); otherwise started again
    [ "$(bound)" = "$(ipconfig getifaddr en0 2>/dev/null)" ] && { echo "already running (pid $(cat "$PIDF"), on $(bound))"; return 0; }
    stop >/dev/null; sleep 1
  fi
  mkdir -p "$D"
  # Bound to this Mac's Wi-Fi address only (not every interface), and only the Pi's address may call it (owner, 2026-12-19). Either one unknown: it does not start.
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local ip pi_ip
  ip="$(ipconfig getifaddr en0 2>/dev/null)"; [ -n "$ip" ] || { echo "no Wi-Fi address on en0: not started" >&2; return 1; }
  pi_ip="$(python3 -c 'import socket,sys; print(socket.gethostbyname(sys.argv[1].split("@")[-1]))' "$G2_PI" 2>/dev/null)"; [ -n "$pi_ip" ] || { echo "cannot resolve the Pi's address ($G2_PI): not started" >&2; return 1; }
  nohup "$ROOT/pi_pipeline/.venv/bin/python" "$ROOT/tools/mac_embed_service.py" --host "$ip" --allow "$pi_ip" --port "$PORT" >"$OUT" 2>&1 &
  echo $! >"$PIDF"; echo "$ip" >"$HOSTF"; sleep 2
  running && echo "started (pid $(cat "$PIDF")): $(head -1 "$OUT")" || { echo "did not start: see $OUT" >&2; rm -f "$PIDF" "$HOSTF"; return 1; }
}
stop() { running && { kill "$(cat "$PIDF")"; echo "stopped"; } || echo "not running"; rm -f "$PIDF" "$HOSTF"; }
case "${1:-status}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  restart-if-running) if running; then stop; start; fi ;;
  status) if running; then echo "running (pid $(cat "$PIDF")), $(curl -s -m 2 "http://$(bound):$PORT/health" | cut -c1-8) is its commit"; else echo "not running"; fi ;;
  bench)
    : "${G2_PI:?set G2_PI to user@host of the Pi}"
    running || { echo "start the service first: g2macembed start" >&2; exit 1; }
    ip="$(ipconfig getifaddr en0 2>/dev/null)"; [ -n "$ip" ] || { echo "no Wi-Fi address on en0" >&2; exit 1; }
    ssh "$G2_PI" "cd ~/bittleX && G2_POSE2PAW=1 G2_MAC_EMBED=http://$ip:$PORT G2_MAC_EMBED_LOG=off PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.vision.mac_embedder bench ${2:+-n $2}" ;;
  speechbench)
    : "${G2_PI:?set G2_PI to user@host of the Pi}"
    running || { echo "start the service first: g2macembed start" >&2; exit 1; }
    ip="$(ipconfig getifaddr en0 2>/dev/null)"; [ -n "$ip" ] || { echo "no Wi-Fi address on en0" >&2; exit 1; }
    ssh "$G2_PI" "cd ~/bittleX && G2_POSE2PAW=1 G2_MAC_SPEECH=1 G2_MAC_EMBED=http://$ip:$PORT G2_PERF_LOG=off PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.voice.mac_speech bench" ;;
  *) echo "usage: g2_mac_embed.sh start|stop|restart|restart-if-running|status|bench [N]|speechbench" >&2; exit 2 ;;
esac
