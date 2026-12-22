# =============================================================================
# G2 project shell helpers  --  companion pipeline, camera, vision-model training
# =============================================================================
# Load once:
#     source /Users/markjohnson/Desktop/OneFolder/projects/bittleX/tools/g2_aliases.sh
# Add that line to ~/.zshrc to make it permanent.
#
# Every command below EXCEPT `g2` / `g2rl` runs in a subshell -- it works from
# any directory and leaves you exactly where you were. `g2` / `g2rl` cd on
# purpose (that's their job); `g2back` returns you.
#
# RL/gait helpers (g2train, g2watch) live in ~/.bash_profile, unchanged.
# `g2help` prints this list.  `docs/guides/cheatsheet.md` is the reference.
# =============================================================================

# G2_ROOT: honour an existing value, else the location of this file.
if [ -z "$G2_ROOT" ] || [ ! -d "$G2_ROOT/pi_pipeline" ]; then
  _g2_self="${BASH_SOURCE[0]:-${(%):-%x}}"                 # bash or zsh
  export G2_ROOT="$(cd "$(dirname "$_g2_self")/.." && pwd)"
  unset _g2_self
fi
# Raw capture root. Default is the multi-class library's raw folder; the old
# single-class face flow needs `export G2_CAP_ROOT=~/Desktop/G2Memory/g2_face_capture`.
export G2_CAP_ROOT="${G2_CAP_ROOT:-$HOME/Desktop/G2Memory/g2_capture_raw}"
_G2_PY="$G2_ROOT/pi_pipeline/.venv/bin/python"            # companion-pipeline venv
# The ONE place a one-shot test tool brings the voice service back after its run. G2_KEEP_VOICE_OFF=1 keeps it off for a series of runs (set it for the series, unset it after; the tools rest G2 at the end of every run, so he is never left standing with the service off).
_g2_voice_back() {
  if [ -n "${G2_KEEP_VOICE_OFF:-}" ]; then echo "the voice service stays off (G2_KEEP_VOICE_OFF is set; g2reset brings it back)"; return 0; fi
  ssh "$G2_PI" "sudo systemctl --no-block start g2-voice" && echo "the voice service is starting again"
}

# run a python module/script from the repo, pipeline venv, WITHOUT moving the caller
_g2py() { ( cd "$G2_ROOT" && "$_G2_PY" "$@" ); }

# ---------------------------------------------------------------- environment

g2()     { cd "$G2_ROOT" && source pi_pipeline/.venv/bin/activate; }              # cd repo + pipeline venv
g2rl()   { cd "$G2_ROOT/rl_training/opencat-gym" && source "$G2_ROOT/.venv/bin/activate"; }  # cd RL dir + RL venv
g2back() { cd - >/dev/null && pwd; }                                             # return to the dir before g2/g2rl
g2test() { ( cd "$G2_ROOT" && "$_G2_PY" -m pytest pi_pipeline/tests/ -q ); }     # run the pipeline test suite

# ------------------------------------------------- camera capture + model train
# Walkthrough: docs/guides/train-vision-model.md   Routine + poses: docs/vision/capture-checklist.md

# g2cam <name> [session]  -- start the live capture preview at localhost:8080,
#                            saving to ~/Desktop/G2Memory/g2_face_capture/<name>/session_<n>/
g2cam() {
  local name="${1:?usage: g2cam <name> [session]   e.g. g2cam alex 1}" sess="${2:-1}"
  local out="$G2_CAP_ROOT/$name/session_$sess"
  ( pkill -f "camera_preview.py|face_preview.py" 2>/dev/null; sleep 1
    mkdir -p "$out"
    cd "$G2_ROOT" && G2_CAP_OUT="$out" G2_CAP_LABEL="$name" G2_CAM_RES=1 \
      nohup "$_G2_PY" tools/camera_preview.py > /tmp/g2cam.log 2>&1 & )
  sleep 5; open http://localhost:8080
  cat <<EOF

  capturing -> $out
  preview   -> http://localhost:8080   (click "Start capturing" for each pose)
  stop      -> g2cam-stop     then:  g2auto $name   (curate+dedup+promote+rebuild upload, automatic)

  STANDARD POSE SET  (docs/vision/capture-checklist.md)
   1. Close (~1.5 ft), straight on, neutral -- small head movement   ~8s
   2. Close, talking + a smile                                       ~6s
   3. Mid (~3 ft), straight on, neutral                              ~8s
   4. Mid -- slow head turn: full left -> full right -> back         ~10s
   5. Mid -- chin up (hold), then chin down (hold)                   ~8s
   6. Mid -- look away: left, right, up (not at the lens)            ~6s
   7. Mid -- hand near face / push hair back                         ~6s
   8. Far (~5-6 ft), straight on                                     ~6s
   9. Move to a 2nd spot / different light -- repeat 1 + 3           ~10s
   N. NEGATIVES -- step out of frame / point at a wall, ~12s
  Aim ~150-200 saved.  Vary room/light/hair between the 3 sessions.
EOF
}
g2cam-stop() { pkill -f "camera_preview.py|face_preview.py" && echo "preview stopped" || echo "nothing running"; }   # stop the capture preview   # stop the capture preview
g2cam-info() { _g2py tools/camera_preview.py --info; }   # serial port + which model is on the module

# ---- camera MOUNTED on G2 (plugged into the Pi, not the Mac) ----
# Needs  export G2_PI=<user>@g2pi.local  in your shell profile (kept out of the repo).
# Anything that fails or times out says so on the console with a "[g2]" line -- nothing fails silently.
_g2log() { echo "[g2] $*" >&2; }

# ssh with a 6 s connect timeout; reports it when the Pi can't be reached / the call times out (ssh rc 255)
_g2ssh() {
  local host="$1"; shift
  ssh -o BatchMode=yes -o ConnectTimeout=6 "$host" "$@"; local rc=$?
  [ $rc -eq 255 ] && _g2log "ssh to $host failed or timed out (6 s connect timeout) -- is the Pi on and on the network?"
  return $rc
}

# start the camera preview on the Pi, tunnel it to localhost:8080, open it.  $1 host  $2 remote command  $3 local log
_g2_preview() {
  local host="$1" remote="$2" log="$3" i up=""
  _g2ssh "$host" true || return 1
  g2pcam-stop >/dev/null 2>&1
  _g2ssh "$host" 'mkdir -p ~/bittleX/tools' || return 1
  scp -q -o ConnectTimeout=6 "$G2_ROOT/tools/camera_preview.py" "$host:bittleX/tools/" \
    || { _g2log "copying camera_preview.py to $host failed or timed out"; return 1; }
  ( ssh -o BatchMode=yes -o ConnectTimeout=6 -L 8080:127.0.0.1:8080 "$host" "$remote" > "$log" 2>&1 & )
  for i in $(seq 1 40); do curl -s -m 1 -o /dev/null http://localhost:8080/ && { up=1; break; }; sleep 0.5; done
  if [ -z "$up" ]; then
    _g2log "no camera feed after 20 s (timed out). Is the camera plugged into the Pi's data USB port? Last lines of $log:"
    tail -3 "$log" >&2 2>/dev/null; g2pcam-stop >/dev/null 2>&1; return 1
  fi
  open http://localhost:8080      # must open within ~10s or the preview stops itself
}

# g2pcam <name> [session]  -- run the preview on the Pi, tunnel it to localhost:8080,
#                             open it; captures land on the Pi in ~/g2_cap/<name>/session_<n>/
g2pcam() {
  local name="${1:-self}" sess="${2:-1}" host="${G2_PI:?set G2_PI=<user>@g2pi.local (see docs/guides/cheatsheet.md)}"
  local out="g2_cap/$name/session_$sess"
  _g2_preview "$host" "mkdir -p ~/$out; G2_CAP_OUT=~/$out G2_CAP_LABEL=$name ~/bittleX/pi_pipeline/.venv/bin/python -W ignore ~/bittleX/tools/camera_preview.py" /tmp/g2pcam.log || return 1
  echo "preview -> http://localhost:8080   saving on the Pi to ~/$out"
  echo "closing the tab stops it.  then:  g2pcam-pull $name $sess   (copy to the Mac for g2curate)"
}
# g2see  -- just LOOK: live feed + detection boxes from the camera mounted on G2 (plugged into the Pi) at
#           localhost:8080. No name, nothing saved, no capture folder. Closing the tab stops it. Same
#           G2_PI requirement as g2pcam; stop early with g2pcam-stop.
g2see() {
  local host="${G2_PI:?set G2_PI=<user>@g2pi.local (see docs/guides/cheatsheet.md)}"
  _g2_preview "$host" "G2_CAP_OUT=/tmp/g2_see ~/bittleX/pi_pipeline/.venv/bin/python -W ignore ~/bittleX/tools/camera_preview.py" /tmp/g2see.log || return 1
  echo "live view -> http://localhost:8080   (close the tab to stop; g2pcam-stop kills it early)"
}
# g2pcam-pull <name> [session]  -- copy a Pi capture to $G2_CAP_ROOT/<name>/session_<n>/ (then g2curate/g2auto as usual)
g2pcam-pull() {
  local name="${1:?usage: g2pcam-pull <name> [session]}" sess="${2:-1}" host="${G2_PI:?set G2_PI=<user>@g2pi.local}"
  mkdir -p "$G2_CAP_ROOT/$name/session_$sess" || return 1
  rsync -av -e "ssh -o BatchMode=yes -o ConnectTimeout=6" "$host:g2_cap/$name/session_$sess/" "$G2_CAP_ROOT/$name/session_$sess/" \
    || { _g2log "rsync from $host failed or timed out (is the Pi on, and does ~/g2_cap/$name/session_$sess exist?)"; return 1; }
}
# g2membackup  -- snapshot the Pi's memory DB (conversations + facts) to $G2_BACKUP_DIR (default ~/Desktop/G2Memory/memory-backups); needs G2_PI
g2clean() { ( cd "$G2_ROOT" && "$_G2_PY" tools/g2_cleanup.py "$@" ); }          # dry-run list of scratch files (Mac + Pi); `g2clean --apply` deletes them
g2membackup() { bash "$G2_ROOT/tools/g2_memory_backup.sh"; }
# g2wifi list|status|scan|add <ssid>|remove <ssid>  -- manage the Wi-Fi networks the Pi auto-joins (add a phone hotspot as a backup); needs G2_PI
g2wifi() { bash "$G2_ROOT/tools/g2_wifi.sh" "$@"; }
g2pcam-stop() {   # kill the tunnel + the preview process on the Pi
  pkill -f "ssh .*-L 8080:127.0.0.1:8080" 2>/dev/null
  [ -n "$G2_PI" ] && { _g2ssh "$G2_PI" 'ps -eo pid,comm,args | awk "\$2 ~ /^python/ && /camera_preview/ {print \$1}" | xargs -r kill' \
    || { _g2log "could not stop the preview on the Pi (tunnel closed locally)"; return 1; }; }
  echo "pi preview stopped"
}

# g2curate <name> [session] [rotate]  -- filter a raw capture -> <session>/curated/
#   (score, de-dup, rotate upright, YOLO pre-labels). rotate default 0 (camera
#   mounted upright); use 90/180/270 if the contact sheet comes out rotated.
g2curate() {
  local name="${1:?usage: g2curate <name> [session] [rotate]}" sess="${2:-1}" rot="${3:-0}"
  local d="$G2_CAP_ROOT/$name/session_$sess"
  _g2py tools/curate_captures.py "$d" \
    --positives 100 --negatives 15 --class-id 0 --label-region face --rotate "$rot"
  open "$d/curated/_contact_sheet.png" 2>/dev/null
}

# ---- persistent training library (multi-class) --------------------------------
# docs/vision/capture-progress.md.  Two folders:
#   raw (disposable):  ~/Desktop/G2Memory/g2_capture_raw/<class>/session_<k>/[curated/]
#   library (KEEP):     ~/Desktop/G2Memory/g2_vision_library/<class>/  + _MANIFEST.md
# Capture/curate into the raw root:  export G2_CAP_ROOT=~/Desktop/G2Memory/g2_capture_raw
# then  g2cam <class> <k>  ...  g2curate <class> <k> <rot>   (pass --class-id via
# `_g2py tools/curate_captures.py` directly for a non-zero id / a --target).
export G2_LIB_ROOT="${G2_LIB_ROOT:-$HOME/Desktop/G2Memory/g2_vision_library}"

# g2promote <class> [session]  -- copy a reviewed curated session into the library
g2promote() {
  local cls="${1:?usage: g2promote <class> [session]}" sess="${2:-1}"
  _g2py tools/promote_to_library.py \
    "$G2_CAP_ROOT/$cls/session_$sess/curated" --library "$G2_LIB_ROOT" --class "$cls"
}
# g2neg [session] [rotate] [min-sharpness]  -- curate an empty-room sweep as pure
#   negatives + add to the library. min-sharpness defaults to 25 (drops the
#   motion-blur from walking; a flat room scene still passes).
g2neg() {
  local sess="${1:-1}" rot="${2:-0}" sharp="${3:-25}"
  local d="$G2_CAP_ROOT/negatives/session_$sess"      # its own line: in one `local` the session number was not set yet
  _g2py tools/curate_captures.py "$d" "$d/curated" --all-negatives --rotate "$rot" \
    --min-sharpness "$sharp"
  open "$d/curated/_contact_sheet.png" 2>/dev/null
  _g2py tools/promote_to_library.py "$d/curated" --library "$G2_LIB_ROOT"
}
# Class-id ORDER for the library. Set it in your shell / .env (the real names
# are personal, so they're not committed):  export G2_VISION_CLASSES="a,b,dog,cat,ledge"
: "${G2_VISION_CLASSES:=}"

g2libstatus() { cat "$G2_LIB_ROOT/_MANIFEST.md" 2>/dev/null || echo "no library yet at $G2_LIB_ROOT"; }   # print the vision library manifest (images per class)

# g2auto [classes] [--dry-run]  -- the FULL automated pipeline: for every
#   pending raw session (curate -> dedup-against-library -> promote), then
#   rebuild the 150/class optimized upload set. Capture (g2cam) is the only
#   manual step; run this after and it produces $G2_LIB_ROOT/upload_optimized/upload/,
#   ready to import into SenseCraft. Idempotent -- safe to re-run any time,
#   already-promoted sessions are skipped automatically.
g2auto() {
  local cls=""
  if [ -n "${1:-}" ] && [ "${1:-}" != "--dry-run" ]; then cls="--classes $1"; shift; fi
  _g2py tools/auto_process_captures.py --library "$G2_LIB_ROOT" --raw-root "$G2_CAP_ROOT" $cls "$@"
}

# ------------------------------------------------------------- vision runtime

# g2vision [labels]  -- run the detection pipeline over serial, print live detections
#   no arg  -> uses VISION_LABELS / VISION_MIN_SCORE from .env (the deployed model)
#   with arg -> overrides the label(s) for this run, e.g. g2vision person
g2vision() {
  local port; port="$(ls /dev/cu.usbmodem* 2>/dev/null | head -1)"
  ( cd "$G2_ROOT"
    [ -n "$1" ] && export VISION_LABELS="$1"
    "$_G2_PY" -m pi_pipeline.vision serial "${port:-/dev/cu.usbmodem58FA1045341}" )
}
g2vision-demo() { _g2py -m pi_pipeline.vision demo; }    # mock feed, no hardware

# g2visioneval [label] [secs]  -- timed measurement: detection rate / confidence /
#   floor / flicker for the dataset-size threshold test. Stand in frame at
#   close/mid/far. Add a 3rd arg 'empty' + point at a clear scene for the
#   false-fire check.  e.g.  g2visioneval <label> 30   |   g2visioneval <label> 30 empty
g2visioneval() {
  local port; port="$(ls /dev/cu.usbmodem* 2>/dev/null | head -1)"
  local extra=""; [ "$3" = "empty" ] && extra="--expect-empty"
  ( cd "$G2_ROOT" && "$_G2_PY" -m pi_pipeline.vision eval \
      "${port:-/dev/cu.usbmodem58FA1045341}" --label "${1:-}" --secs "${2:-30}" $extra )
}


# g2simtrain [status|log|report|apply|revert DIR|stop]  -- the sim training of the ball-chase settings (tools/sim_train, 2026-11-02): status = stage, progress, best scores, finish estimate (default); log = follow the log live; report = open the HTML report when done; apply = send the recommended values to G2 now (it also happens by itself once training is done and the Pi is on and idle; a backup is made first); revert DIR = put the backup back; stop = stop it for good. A plain Python simulation, nothing to watch in a window (g2watchrun is the PyBullet gait training).
g2simtrain() { local r; r="$(cat "$HOME/g2_sim_train/CURRENT_RUN" 2>/dev/null)"; case "${1:-status}" in
  status) "$G2_ROOT/.venv/bin/python" "$G2_ROOT/tools/sim_train/status.py" "$r" ;;
  log) tail -n 20 -f "$r/progress.log" ;;
  report) open "$r/report.html" ;;
  apply) "$G2_ROOT/.venv/bin/python" "$G2_ROOT/tools/sim_train/apply.py" "$r" ;;
  revert) "$G2_ROOT/.venv/bin/python" "$G2_ROOT/tools/sim_train/apply.py" --revert "${2:?backup dir (printed by apply)}" ;;
  stop) pkill -f "tools/sim_train/run.sh"; pkill -f "sim_train/train.py"; echo "sim training stopped (rerun tools/sim_train/run.sh $r to resume it)" ;;
  *) echo "usage: g2simtrain [status|log|report|apply|revert DIR|stop]" ;; esac; }
# g2watchrun [--fast]  -- watch the training run that is going on RIGHT NOW: the actual episodes it is simulating, streamed from the run itself (no simulation of
#   its own, not an approximation; it joins wherever the run is). Default = each episode at real speed, then the newest; --fast = follow live at training speed
#   (about 4-5x real time). Drag or scroll to change the view: it is kept. Needs a run started after 2026-10-09 (older runs have no stream) and your own terminal for the window. Costs the run nothing when closed.
g2watchrun() {
  ( cd "$G2_ROOT/rl_training/opencat-gym" && "$G2_ROOT/.venv/bin/python" watch_live.py "$@" )
}

# g2watchsim [TAG] [watch_trained args]  -- (the old g2watchrun) a FRESH simulation of a run's newest checkpoint in the PyBullet GUI (a fresh simulation with the run's environment, not a recording), by default WITH the training course: surface steps, snag obstacles, ledges.  --calm = the flat scoring world instead.
#   g2watchsim            the run that wrote the newest checkpoint (the one in progress)
#   g2watchsim v3_20m     a given run;   g2watchsim v3_20m --dr-push 0.35   adds random shoves
#   g2watchsim list       the runs with their newest checkpoint and how long ago it was written;   g2watchsim which   prints the tag it would watch
# Runs in a subshell (leaves you where you are); needs your own terminal for the GUI window; it slows the training a little while open. (`g2watch` / `g2watch-checkpoint` in ~/.bash_profile replay in the default world.)
g2watchsim() {
  local d="$G2_ROOT/rl_training/opencat-gym" ck="$G2_ROOT/rl_training/opencat-gym/trained/checkpoints"
  _g2run_tag() { ls -t "$ck"/*_steps.zip 2>/dev/null | head -1 | sed -E 's#.*/##; s/_[0-9]+_steps\.zip$//'; }
  case "${1:-}" in
    list)
      ls -t "$ck"/*_steps.zip 2>/dev/null | while read -r f; do
        b="${f##*/}"; t="${b%_*_steps.zip}"; n="${b#${t}_}"; n="${n%_steps.zip}"
        echo "$t $n $(( ( $(date +%s) - $(stat -f %m "$f") ) / 60 ))"
      done | awk '!seen[$1]++ {printf "%-34s newest checkpoint %9d steps, written %d min ago\n", $1, $2, $3}' | head -15
      return 0 ;;
    which) _g2run_tag; return 0 ;;
  esac
  local tag
  if [ -z "${1:-}" ] || [[ "${1:-}" == --* ]]; then tag="$(_g2run_tag)"; else tag="$1"; shift; fi
  [ -n "$tag" ] || { echo "no checkpoints in $ck: is a run in progress?"; return 1; }
  local newest; newest="$(ls -t "$ck/${tag}"_*_steps.zip 2>/dev/null | head -1)"
  [ -n "$newest" ] && echo "watching $tag from ${newest##*/} ($(( ( $(date +%s) - $(stat -f %m "$newest") ) / 60 )) min old)" || echo "no checkpoint for $tag yet: using its final policy if there is one"
  ( cd "$d" && ./watch_v3.sh "$tag" "$@" )
}

# --------------------------------------------------------- voice / conversation

g2chat()  { _g2py -m pi_pipeline.voice --mode text; }    # type to Claude, replies via `say` (needs ANTHROPIC_API_KEY)
g2voice() { _g2py -m pi_pipeline.voice --mode voice; }   # wake word + mic + Piper TTS (needs audio deps + models)
g2audio() { _g2py -m pi_pipeline.voice.check_audio "${1:-devices}"; }   # devices | wake | stt | tts

# ------------------------------------------------------------------- memory

# g2memory [facts | log N | search <q> | recall <q> | export [--scrub] | wipe --yes]  -- inspect and edit G2's memory on this machine (the Mac's copy; `g2pimem` reads the real one on the Pi). (Named g2mem until 2026-11-17: a second g2mem, the Pi's RAM log, hid it. `g2mem` is the RAM log.)
g2memory() { _g2py -m pi_pipeline.memory "${@:-facts}"; }
# g2pimem  -- G2's real memory on the Pi, in the review page (facts, conversations, what he noticed, pictures; an X on every record goes to a Trash with Undo,
# "Empty trash" is the only permanent delete). It runs in the background: the first call starts it, later calls just open the browser. `g2pimem stop` ends it.
# g2pimem <facts | log N | search <q> | usage | sightings N | ...>  prints text instead (the same CLI against the Pi; g2memory reads the Mac's copy).
g2pimem() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-ui}" in
    ui) python3 "$G2_ROOT/tools/g2_review.py" --tab facts ;;
    stop) python3 "$G2_ROOT/tools/g2_review.py" --stop ;;
    *) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.memory $*" ;;
  esac
}
# g2pics  -- the pictures G2 saved while exploring (survey stops, objects you named), as thumbnails in the same review page (X on each, Trash with Undo). Tick the box on several pictures (Shift-click for a range, Select all or Select by G2's guess in a group header) and, in the bar at the bottom, set a room, a name, or both at once with Apply, or accept G2's suggested label for each. The Name and Room buttons on a ticked picture act on every ticked one. The Looks and Walls tabs have the same boxes (Walls: one label for all). Every tab remembers which sections and groups you left open or closed.
# g2pics status = text summary from the Pi; g2pics pull = copy them to ~/Desktop/G2Memory/g2_pictures/explore; g2pics stop = end the page.
# g2places  -- feed G2's places memory from the room tags you set on pictures (counts only, no pictures or times go to the Pi), then copy his places memory back for the Rooms tab of g2pics.
# g2embedder  -- move the object gallery to the DINOv2 embedder: push-model | bench | switch | revert, each its own step (tools/g2_switch_embedder.sh); the labelled pictures are never touched.
g2embedder() { bash "$G2_ROOT/tools/g2_switch_embedder.sh" "$@"; }
# g2macembed start|stop|restart|status|bench [N]  -- the Mac's picture-embedding service (the Pose2Paw offload, tools/mac_embed_service.py): the Pi asks it first when G2_POSE2PAW=1 and G2_MAC_EMBED are set (`bench` sets G2_POSE2PAW=1 for its own Pi call), and embeds the picture itself on any failure. A deploy restarts it if it is running; `bench` times Pi against Mac from the Pi's side.
g2macembed() { bash "$G2_ROOT/tools/g2_mac_embed.sh" "$@"; }
# g2pose2paw on|off|status  -- Pose2Paw in one step (owner, 2026-12-17: it happens automatically when we use the feature): `on` starts the Mac service and sets G2_POSE2PAW=1 and G2_MAC_EMBED (this Mac's address, read fresh) in the Pi's .env; `off` removes both and stops the service.
g2pose2paw() { bash "$G2_ROOT/tools/g2_pose2paw.sh" "$@"; }
g2places() { python3 "$G2_ROOT/tools/g2_places_sync.py" "$@"; }
g2pics() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-ui}" in
    ui|open) python3 "$G2_ROOT/tools/g2_review.py" --tab pictures ;;
    stop) python3 "$G2_ROOT/tools/g2_review.py" --stop ;;
    status) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.exploration_pictures" ;;
    pull)
      ssh "$G2_PI" 'test -d ~/.local/share/g2/explore_pictures' || { echo "no exploration pictures on the Pi yet"; return 0; }
      mkdir -p "$HOME/Desktop/G2Memory/g2_pictures/explore" && rsync -a "$G2_PI:.local/share/g2/explore_pictures/" "$HOME/Desktop/G2Memory/g2_pictures/explore/" \
        && echo "pictures copied to $HOME/Desktop/G2Memory/g2_pictures/explore ($(find "$HOME/Desktop/G2Memory/g2_pictures/explore" -name '*.jpg' | wc -l | tr -d ' ') jpg)" ;;
    *) echo "usage: g2pics [open|status|pull|stop]"; return 2 ;;
  esac
}

# g2walls  -- the wall pictures (the labelled recognition shots and the near-wall pictures kept in roams) as thumbnails on the Walls tab of the review page.
g2walls() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  python3 "$G2_ROOT/tools/g2_review.py" --tab walls
}
# g2wallstats [DAYS]  -- statistics from the wall and detection logs on the Pi: looks per state, the nearest wall in inches, the turns, the times he stayed near a wall.
g2wallstats() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_stats ${1:+--days $1}"; }
# g2wallreplay [DIR]  -- what an exploring G2 would do with each saved wall picture (runs on the Pi; default ~/g2_wall_pics); nothing moves.
g2wallreplay() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_replay ${1:-~/g2_wall_pics}"; }
# g2wallpic LABEL INCHES [ANGLE]  -- take one labelled wall picture on the Pi (stop the voice service first: bash tools/g2_safe_stop.sh voice); distance in inches from the lens to the base of the wall.
g2wallpic() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ $# -ge 2 ] || { echo "usage: g2wallpic LABEL INCHES [ANGLE_DEG]   e.g. g2wallpic wall_straight 16"; return 2; }
  ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures shot --label '$1' --inches '$2' ${3:+--angle $3}"
}
# g2look [LABEL] [INCHES] [ANGLE]  -- take one picture with the claw camera right now, G2 STAYING WHERE HE IS (standing; you set him up between pictures), exposure balancing on, saved on the Pi with its label.
# No arguments: it asks for the label, the distance and the angle (Enter skips; Enter at the label = look). LABEL says what it is (wall_straight, door, box ...); INCHES = distance from the lens to the thing's base when it matters (the wall calibration uses wall_straight pictures with a distance); ANGLE = degrees off square (left negative).
# e.g. `g2look door`, `g2look`. (NOT for wall CALIBRATION pictures: those go in their own protected set with `g2calpic`.) The pictures go in the set $G2_LOOKSET (default looks). Stops the voice service first if it is running: `g2look done` starts it again; `g2look list` shows the latest ones.
g2look() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-}" in
    done) _g2_voice_back; return ;;
    list) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures list | tail -${2:-12}"; return ;;
    -*) echo "usage: g2look [LABEL] [INCHES] [ANGLE] | g2look list [N] | g2look done"; return 2 ;;
  esac
  if [ -z "${1:-}" ] && [ -t 0 ]; then       # no label given (2026-11-01: pictures kept coming back saved as "look" with no label): ask before taking it
    local _l _i _a
    printf "Label for this picture (e.g. wall_straight, door, box; Enter = look): "; read -r _l
    if [ -n "$_l" ]; then
      printf "Distance from the lens to its base in inches (Enter = unknown): "; read -r _i
      printf "Angle off square in degrees, left negative (Enter = 0): "; read -r _a
      set -- "$_l" "$_i" "$_a"
    fi
  fi
  ssh "$G2_PI" "systemctl is-active --quiet g2-voice && sudo systemctl stop g2-voice && sleep 3; cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures shot --label '${1:-look}' ${2:+--inches '$2'} --angle '${3:-0}' --set '${G2_LOOKSET:-looks}' --stay 2>&1 | grep -v 'g2.link\\|g2.snapshot exposure unchanged'"
}
# g2calpic SET INCHES [ANGLE]  -- take one wall CALIBRATION picture (the claw camera, G2 STAYING WHERE HE IS, standing; you measure the distance from the lens to the base of a flat wall with a ruler and set him up between pictures) into the protected calibration set SET
#   (~/g2_wall_calibration/SET on the Pi, copied to ~/Desktop/G2Memory/g2_pictures/wall_calibration/SET by the sync): never mixed with the roam pictures or the ordinary looks, hashed and read-only, never trashed or groomed. For example `g2calpic claw-walk-2026-11-19 8`, then 12, 16, 24, 40.
#   `g2calpic verify SET` re-hashes a set on the Pi; `python3 tools/g2_cal_verify.py` checks the Mac copy against its pinned copy. Stops the voice service first (`g2look done` starts it again).
g2calpic() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-}" in
    verify) ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures verify '${2:?usage: g2calpic verify SET}'"; return ;;
    ""|-*) echo "usage: g2calpic SET INCHES [ANGLE] | g2calpic verify SET"; return 2 ;;
  esac
  : "${2:?usage: g2calpic SET INCHES [ANGLE]: INCHES is the measured distance from the lens to the base of the wall}"
  ssh "$G2_PI" "systemctl is-active --quiet g2-voice && sudo systemctl stop g2-voice && sleep 3; cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures shot --calibration '$1' --label wall_straight --object wall --pose claw-standing --inches '$2' --angle '${3:-0}' --stay 2>&1 | grep -v 'g2.snapshot exposure unchanged\\|dark frame'"
}
# g2claw calibrate|pictures|test|hold  -- the claw look hardware checks on the Pi (behavior/claw_look.py), from any folder; stops the voice service first (g2look done / g2goal start it again). G2 standing or lying with his hands-near rule.
#   calibrate: the ball about 12 in straight ahead; measures which way a positive arm pan turns the camera and saves it.   pictures: three pictures (straight, pan +, pan -), copied to ~/Desktop/G2Memory/g2_pictures/claw/<time> and opened.
#   test: one look around with the current settings, says where the ball was.   hold: stand and watch 20 s whether the legs hold.   He stays standing after pictures (no rest command); the others rest him.
# g2turn3 [left|right]  -- hardware test of the 3-point turn (back up while turning one way, then forward turning the other way): G2 on his feet, a clear foot behind, hands near; reports the heading change of each half. Stops the voice service first.
g2turn3() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  ssh "$G2_PI" "systemctl is-active --quiet g2-voice && sudo systemctl stop g2-voice && sleep 3; cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.three_point --test --side ${1:-left} 2>&1 | grep -v 'g2.snapshot exposure unchanged\\|dark frame'"
}
# g2cmds [--board] [--hours N] [--last N]  -- what the Pi sent to the BiBoard and what the board did on its own. A move the board started itself (its voice module: you, said without "G2", or a TV in the room) shows as BOARD (NOT FROM THE PI) (the `not_from_pi` flag); BOARD (on its own) is timing only and misses moves while the Pi is busy.
g2cmds() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.link.command_log $*"; }
# g2live [PATTERN]  -- follow the Pi's voice-service log live on this Mac (read-only; Ctrl-C stops it). PATTERN is an extended regex that keeps only matching lines; the model-loader noise is always dropped.
g2live() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local pat="${1:-.}"
  [[ "$pat" =~ ^[A-Za-z0-9\ \|:_.-]+$ ]] || { echo "pattern: letters, digits, space | : _ . - only" >&2; return 2; }
  ssh -tt "$G2_PI" "journalctl -u g2-voice -f -n 0 -o cat --no-pager" | grep --line-buffered -v 'VoskAPI' | grep --line-buffered -E "$pat" | cut -c1-220
}
# g2perf [--hours N]  -- monitor the pipelines that run on the Mac (embeddings, speech recognition, voice): calls, medians, slowest one in twenty, how often the Mac answered and why the Pi did instead (default the last 24 hours; read-only).
g2perf() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.perf_log report $*"; }
# g2snag test SETUP [--distance IN] [--seconds S] | result RUN_ID snagged|clear [note] | flag [SECONDS_AGO] [note] | report [--hours H]  -- the snag watch (log only, every mode).
#   `test rug_edge --distance 8`: one snag test run (voice service off; G2 on his feet facing the set-up, hands near): eased stand-up, the roam's walk into it, rest; every frame carries the run's
#   label. `result` records your verdict on a run; `flag` (or `flag 10` for 10 s ago) saves the frames around a snag seen in any other mode; `report` shows the runs and flags beside normal moves.
g2snag() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; if [ "${1:-}" = "test" ]; then shift; ssh -t "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.snag_test --setup $*"; else ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.gait.snag_watch ${*:-report}"; fi; }
# g2nav label rug|tile|hardwood | report [--hours H]  -- the navigation looks of an exploration (floor reader, under-furniture check, boredom): `label rug` while he faces a rug saves the next walking
#   looks' floor patches as rug examples; `report` shows the floor readings, the dark-top readings and the boredom turns.
g2nav() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.nav_look ${*:-report}"; }
# g2sync [status|run|now TASK]  -- every copy from the Pi to this Mac in one job (goal data, pictures, walk logs, wall pictures, the memory DB, the logs), each on its own schedule.
#   status: when each last worked and STALE if too old. run: the ones that are due. now TASK (or now all): that one now. The background loop (g2_bg_jobs.sh) runs it every 30 min.
g2sync() {
  case "${1:-status}" in
    status) bash "$G2_ROOT/tools/g2_sync.sh" status ;;
    run) bash "$G2_ROOT/tools/g2_sync.sh" run ;;
    now) bash "$G2_ROOT/tools/g2_sync.sh" run --force "${2:-all}" ;;
    *) echo "usage: g2sync [status|run|now TASK|now all]"; return 2 ;;
  esac
}
# g2mic [status|on|off [MINUTES]]  -- G2's wake word ("G2"): `off` turns it off for MINUTES (default 10, at most 120; only the stop words are heard meanwhile),
#   `on` turns it back on now (he cannot hear "mic on" while it is off), `status` says which and how long is left. "G2, mic off [for N minutes]" does `off` by voice. g2micon = g2mic on.
g2mic() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.voice.wake_pause ${*:-status}"; }
g2micon() { g2mic on; }
# g2send CMD [CMD...]  -- send raw BiBoard commands from any folder, one argument per command, 5 s apart (e.g. `g2send kbalance klaunch`; quote joint commands: `g2send "i0 30 1 15"`).
#   Stops the voice service, refuses below a 30% pack or a silent board, sends `gb` after the last skill (never after a gait), prints each reply (they lag one command behind),
#   then starts the voice service again. Hands near: it moves G2.
g2send() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ $# -gt 0 ] || { echo 'usage: g2send CMD [CMD...]   e.g. g2send kbalance klaunch   |   g2send "i0 30 1 15"'; return 2; }
  ssh "$G2_PI" "sudo systemctl stop g2-voice; cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python - $(printf '%q ' "$@")" <<'PYEOF'
import sys, time
from pi_pipeline.link import check_serial as c
from pi_pipeline.power import battery as b
cmds = sys.argv[1:]
l = c._link()
v = b.read_voltage(l)
pct = b.pack_percent(v) if v else None
print('pack', v, pct)
if not v or pct < 30:
    print('NOT SENT: the board is silent or the pack is under 30%')
    sys.exit(0)
skill = False
for x in cmds:
    print('send', x, '->', repr(l.send(x, read_reply=True)))
    skill = x.startswith('k') and not x.startswith(('kwk', 'kbk', 'ktr', 'kcr', 'kvt'))
    time.sleep(5)
if skill:
    print('send gb ->', repr(l.send('gb', read_reply=True)))
print('voltage', b.read_voltage(l))
PYEOF
  _g2_voice_back
}
# g2attend [MINUTES [TARGET [live [stream]]]]  -- (SWITCHED OFF 2026-11-15: refuses unless G2_ATTENTIVE_BOUT=1) one supervised attentive bout (default 2 min): G2 holds the attention pose with the claw up and turns the camera toward what the camera model detects (largest first; with TARGET, a named object from the object gallery as well), looks around now and then, then puts the claw down and stands up the standard way. Runs ONLY on your go, G2 on the floor, hands near: it rests him and stops the voice service first (g2stop voice) and starts it again after. g2attendstop ends a bout at once.
g2attend() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.attentive_bout --minutes ${1:-2} ${2:+--target $2} ${3:+--live} ${4:+--stream} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \([^ ]*\).*/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/bout/$(basename "$dir")"; mkdir -p "$dest"
    scp -q "$G2_PI:$dir/*.json" "$dest/" 2>/dev/null; scp -q "$G2_PI:$dir/*.jpg" "$dest/" 2>/dev/null; echo "bout files copied to $dest"
  fi
  _g2_voice_back
}
# g2attendstop  -- end an attentive bout now (the claw goes down and he stands up the standard way).
# g2seen [TARGET] [PICTURES]  -- camera only, G2 does not move: takes pictures (default 5) and prints what the camera's detector and the object gallery each see (TARGET: only gallery names containing it, e.g. a toy's name). It rests G2 and stops the voice service first (g2stop voice) and starts it again after; the pictures are copied to the Mac.
g2seen() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.gallery_target --pictures ${2:-5} ${1:+--target $1} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \([^ ]*\).*/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/seen/$(basename "$dir")"; mkdir -p "$dest"
    scp -q "$G2_PI:$dir/*.jpg" "$dest/" && echo "pictures copied to $dest"
  fi
  _g2_voice_back
}
# g2stream [SECONDS [--compare | --sensor-opt N | --lock-ae]]  -- (options added 2026-11-16: --compare runs every picture size and prints the rates; --lock-ae freezes the sensor's auto exposure after 2 s and compares the brightness before and after) camera only, G2 does not move: asks the camera module for a continuous stream of pictures (AT+INVOKE=-1,0,0) and prints how many pictures a second arrive and how far apart (default 6 s). Rests G2 and stops the voice service first (g2stop voice) and starts it again after; the first frames are copied to the Mac.
g2stream() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.vision.stream_probe --seconds ${1:-6} ${@:2} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \(.*\)$/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/stream/$(basename "$dir")"; mkdir -p "$dest"
    scp -q "$G2_PI:$dir/*.jpg" "$dest/" 2>/dev/null && echo "frames copied to $dest"
  fi
  _g2_voice_back
}
# g2liftcal [up]  -- lift calibration (`up`: from the home position up to 120 in 15 deg steps): with a ball fixed in view and the pan at 0, steps the claw lift down from 120 (120, 105, 90, 75, 60), takes pictures and reads the body tilt at each, stops at the first 6 deg of tilt or a lost ball, then puts the claw down and stands him up. Runs ONLY on your go, G2 on the floor, hands near: it rests him and stops the voice service first (g2stop voice) and starts it again after.
g2liftcal() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.lift_cal ${1:+--up} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \(.*\)$/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/liftcal/$(basename "$dir")"; mkdir -p "$dest"
    scp -q "$G2_PI:$dir/*.jpg" "$dest/" 2>/dev/null && echo "pictures copied to $dest"
  fi
  _g2_voice_back
}
# g2stepcal [small|long|all] [REPEATS]  -- step calibration (default all, 3 repeats): with a ball about 30 in straight ahead, G2 takes timed small steps (0.4, 0.6, 0.9, 1.2 s) and long walks (1.5, 2.0, 3.0 s), the camera measures the forward inches each one covered (backing up when the ball gets close), and the summary gives inches per second, the start delay and the spread, with suggested constants. Numbers only, except that up to 6 pictures where the ball was NOT found are kept and copied to ~/Desktop/G2Memory/g2_pictures/stepcal. Stops the voice service first (`g2stop voice`), brings it back after; `g2stepcalstop` ends it early.
g2stepcal() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.step_cal --kinds ${1:-all} --repeats ${2:-3} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \(.*\)$/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/stepcal/$(basename "$dir")"; mkdir -p "$dest"
    scp "$G2_PI:$dir/*.jpg" "$dest/" 2>&1 | tail -2; echo "pictures where the ball was missed: $dest ($(ls "$dest" | wc -l | tr -d " ") files)"
  fi
  _g2_voice_back
}
# g2stepcalstop  -- end a step calibration after the current step (he is laid in rest).
g2stepcalstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "touch ~/.local/share/g2/stepcal_stop" && echo "stop sent: the calibration ends after the current step"; }
# g2followcal [STEPS [REPEATS [--lock-ae]]]  -- follow calibration (default STEPS 10,20,30 and 2 repeats; `--lock-ae` freezes the sensor's auto exposure for the run, undone at the end, to compare the brightness spread under the same pans): with a fixed ball about 14 to 24 in straight ahead, the arm goes to 120 and the claw takes pan steps left and right while the camera streams; it measures the delay from a pan command to the picture showing the move and the pan speed, as numbers (no pictures), so the active look's gain, lead and coast can be tuned from them. Stops the voice service first (`g2stop voice`), brings it back after; `g2followcalstop` ends it early. Hands near.
g2followcal() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.follow_cal --steps ${1:-10,20,30} --repeats ${2:-2} ${@:3} 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2followcalstop  -- end a follow calibration after the current step (he is laid in rest).
g2followcalstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "touch ~/.local/share/g2/followcal_stop" && echo "stop sent: the calibration ends after the current step"; }
# g2turncal [ASKS [REPEATS [--token wk|vt|cr|tr] [--sides both|right|left] [--ball] [--cap SECONDS]]]  -- (`--sides right` turns every time the same way, so `g2turncal 90 2 --sides right --cap 5` is a half circle by the gyro: the start to the end by a ruler is the circle's diameter) (`--token vt` turns with kvtL/kvtR, a candidate pivot; `--cap S` lets one turn run up to S seconds (default: the ball goal's 1.5 s), `--ball` = a ball fixed 14 to 20 in straight ahead, the camera measures how far each turn moves him forward) turn calibration (default ASKS 6,10,20 degrees and 2 repeats): the ball goal's gyro-stopped small turns, right then left, with NO ball and NO camera, logging the asked against the counted yaw, what ended each turn and the body's roll and pitch swing (two of three falls on 2026-11-17 began at the start of one). Runs ONLY on your go, G2 standing level on the floor, hands near; it stops the voice service first (g2stop voice) and starts it again after. Ends on a fall, a tilt, or `g2turncalstop`; he is laid in rest.
g2turncal() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.turn_cal --asks ${1:-6,10,20} --repeats ${2:-2} ${@:3} 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2pose [--suspended|--at-rest] [--poses kbalance,kcalib]  -- read G2's joint angles over USB with the BiBoard plugged into the Mac (Pi off) and compare left and right per leg pair (tools/g2_pose_read.py). Refuses unless you say where he is (--suspended or --at-rest) and refuses when another program holds the port (the Petoi calibrator, a serial monitor). Reads what the board last COMMANDED (all zeros before any pose); with --poses it commands each pose, reads, and ends with rest.
g2pose() { (cd "$G2_ROOT" && PYTHONPATH=. pi_pipeline/.venv/bin/python tools/g2_pose_read.py "$@"); }
# g2wallrecal SET [--current PATH]  -- rebuild the wall calibration from a protected calibration set (`g2calpic`) with the arm attachment and score it against the one now in use on the roam pictures you labelled `nothing` (tools/g2_wall_recal.py). Mac only; saves the candidate to ~/g2_wall_cal_candidates/SET.json and never touches the Pi: putting it on the Pi is a separate step the owner approves.
g2wallrecal() { (cd "$G2_ROOT" && PYTHONPATH=. pi_pipeline/.venv/bin/python tools/g2_wall_recal.py "$@"); }
# g2fall [--window SECONDS]  -- one printout after a fall (tools/g2_fall_report.py, read-only, needs the Pi): the newest fall record, the lie-down and sag events around it (the tilt 1 s and 3 s after every `krest`, the pack voltage), the board's own moves, and a first class for the fall. The fall-analysis skill's first step.
g2fall() { (cd "$G2_ROOT" && python3 tools/g2_fall_report.py "$@"); }
# g2case [--session ID]  -- the whole case file for a fall (tools/g2_fall_case.py, read-only, needs the Pi): g2fall plus the goal session, the day's throws with their attempt index and verdict, when a bad throw's roll left 10 degrees, falls with no record, and whether the learner blamed a setting. The fall-analysis skill's first step.
g2case() { (cd "$G2_ROOT" && python3 tools/g2_fall_case.py "$@"); }
# g2falls [update [--days N] | show [--day YYYY-MM-DD] [--all]]  -- the fall log (tools/g2_fall_log.py): one line per fall of ANY kind (stand-up, transition, walk, throw, pick-up), merged from the stand guard's records, the journal and the goal journal, with the class, the attempt index in its session, the pack percent and whether it has a record; `update` reads the Pi (read-only), `show` prints the table and the counts. Default: show today.
g2falls() { (cd "$G2_ROOT" && python3 tools/g2_fall_log.py "${@:-show}"); }
# g2skillaudit [--since YYYY-MM-DD]  -- how the project skills are really used, from the Claude Code transcripts (tools/g2_skill_audit.py, local, read-only): skills invoked and never invoked, the steps a skill names that were never run, and command shapes typed by hand over and over that no skill covers (script candidates).
g2skillaudit() { (cd "$G2_ROOT" && python3 tools/g2_skill_audit.py "$@"); }
# g2turncalstop  -- end a turn calibration after the current turn (he is laid in rest).
g2turncalstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "touch ~/.local/share/g2/turncal_stop" && echo "stop sent: the calibration ends after the current turn"; }
# g2groom [run|apply|on|off|status]  -- (`run` first sends the queued edits and pulls EVERYTHING new from the Pi, due or not (tools/g2_sync.sh run --force all: goal data, pictures and their curation, walk logs, walls, the memory snapshot, logs), so the last session's data is grooming material, then grooms; `on`/`off` switch the start-of-session grooming between applying and only reporting) groom the picture galleries (tools/g2_groom.py): a report of the extras (the auto-saved named classes over the cap of 250, near-twins in the behaviour picture folders), calibration and hand-named pictures never touched; it runs at the start of every hardware session (hw-session). Only applies when ~/.local/share/g2/groom.json says {"apply": true} (or `g2groom apply` once); an apply moves the extras aside on the Mac and queues the same removal for the Pi's trash.
g2groom() {
  local cfg="$HOME/.local/share/g2/groom.json"
  case "${1:-run}" in
    apply) python3 "$G2_ROOT/tools/g2_groom.py" --apply ;;
    on)  mkdir -p "$(dirname "$cfg")" && echo '{"apply": true}' > "$cfg" && echo "grooming now APPLIES at the start of every hardware session (extras moved aside for 14 days, the Pi trash queued)" ;;
    off) mkdir -p "$(dirname "$cfg")" && echo '{"apply": false}' > "$cfg" && echo "grooming now only REPORTS" ;;
    status) cat "$cfg" 2>/dev/null || echo "no config: report only"; cat "$HOME/.local/share/g2/groom_last" 2>/dev/null && echo ;;
    *) bash "$G2_ROOT/tools/g2_sync.sh" run --force all 2>&1 | tail -8; python3 "$G2_ROOT/tools/g2_groom.py" --session ;;
  esac
}
# g2punttest [dry]  -- the active look (the post-punt watch): stands G2 up from rest, punts the ball (it must be in punt range), follows it rolling with the claw until it stops, takes a picture, says "target acquired" and goes on with the chase (turn, walk, dial in, one more punt), or, when the ball is lost, turns toward the side it was last seen on and does the normal claw look. `dry` = no punt and no chase: you roll the ball by hand and he only watches. Runs ONLY on your go, G2 on the floor, hands near: it rests him and stops the voice service first (g2stop voice) and starts it again after. g2puntstop ends it.
g2punttest() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out
  out="$(ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.punt_watch_test ${1:+--no-punt} 2>&1 | grep -v 'g2.snapshot exposure unchanged'")"
  printf '%s\n' "$out"
  local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \(.*\)$/\1/p' | tail -1)"
  if [ -n "$dir" ]; then
    local dest="$HOME/Desktop/G2Memory/g2_pictures/watch/$(basename "$dir")"; mkdir -p "$dest"
    scp -q "$G2_PI:$dir/*.json" "$dest/" 2>/dev/null; scp -q "$G2_PI:$dir/*.jpg" "$dest/" 2>/dev/null; echo "watch log copied to $dest"
  fi
  _g2_voice_back
}
g2attendstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "touch ~/.local/share/g2/attentive_stop" && echo "stop sent: the bout ends within a second"; }
# g2armskill SKILL [OPTIONS]  -- play ONE arm skill (launch, toss, tossF, tossL, tossR, hunt, showOff, pickF, pickD; clap needs `g2armskill clap --allow-clap`; options: --object NAME --object-oz N --object-in N --floor LABEL --pictures N --no-prompt) with the body watched: stands him up, sends it, watches the IMU 6 s, sends gb, rests him, and prints ok / lean / tipped / fell (log: ~/g2_runs/arm_skills/). Runs ONLY on your go, G2 on the floor on his feet, hands near: it rests him and stops the voice service first (g2stop voice) and starts it again after. Test order and why: docs/hardware/arm-skills.md.
g2armskill() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2armskill launch|toss|tossF|tossL|tossR|hunt|showOff"; return 2; }
  local skill="$1"; shift; local rest; rest="$(printf ' %q' "$@")"      # every option after the skill passes through (--object, --object-oz, --floor, --pictures N, --no-prompt, --allow-clap)
  g2stop voice || return 1
  local envp=""; [ -n "${G2_REST_RELAX_SETTLE_S:-}" ] && envp="G2_REST_RELAX_SETTLE_S=$G2_REST_RELAX_SETTLE_S "      # a run-only override of the wait before the servos are relaxed at the end (seconds)
  ssh "$G2_PI" "cd ~/bittleX && ${envp}PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.arm_skill_test --skill $skill$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2armspeed --series lift|jaw --speed N [OPTIONS]  -- ONE step of the arm speed series: the lift (or the jaw) moves at speed byte N (steps 4 6 8 12 16 24 32 48 64 96 127; 4 is about the claw look's pace), played by the board as one data skill with the legs held, the body watched, then you type what the arm did (followed / lagged / stalled / hit / unsafe). One step at a time: a step more than one above the last run, or above a stalled / hit / unsafe run, is refused. The jaw series needs --jaw-open and --jaw-closed (measured, no defaults). `--dry-run` prints the plan and touches nothing. Runs ONLY on your go, G2 on the floor on his feet, hands near: it stops the voice service first (g2stop voice) and starts it again after. `--report` prints the runs so far and the next step (read-only); `--session --series lift` runs several steps in one process, G2 in rest between them, offering the next speed before each (Enter = your go). Log: ~/g2_runs/arm_speed/. Why and how: docs/hardware/arm-skills.md.
g2armspeed() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2armspeed --series lift|jaw --speed N [--dry-run] [--report] [--session] [--jaw-open A --jaw-closed B] [--object NAME] [--floor LABEL]"; return 2; }
  local rest ro=0; rest="$(printf ' %q' "$@")"
  case " $* " in *" --dry-run "*|*" --report "*) ro=1 ;; esac
  [ "$ro" = 1 ] || g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.arm_speed_test$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  [ "$ro" = 1 ] || { _g2_voice_back; }
}
# g2catapult --stage bow|swing|throw [--amount 0.3] [--lift-top 60] [--speed 16] [--jaw-delta 15] [--pick] [--dry-run]  -- ONE run of the backward catapult (the object in the claw thrown over his back): a data skill the board plays itself, stage by stage (bow, swing, throw; each refused until the one before ran ok), scaled by --amount; --pick plays pickF first. Runs ONLY on your go, hands near, soft surface behind him; --dry-run prints the frames and touches nothing. Details: docs/hardware/arm-skills.md.
g2catapult() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2catapult --stage bow|swing|throw [--amount N] [--lift-top DEG] [--speed N] [--jaw-delta DEG] [--pick] [--dry-run]"; return 2; }
  local rest ro=0; rest="$(printf ' %q' "$@")"
  case " $* " in *" --dry-run "*) ro=1 ;; esac
  [ "$ro" = 1 ] || g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.catapult$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  [ "$ro" = 1 ] || { _g2_voice_back; }
}
# g2poseedit start|set|show|save|load|list|end  -- the pose editor for authoring a scripted movement: `g2poseedit start [--attention]` stops the voice service and stands him up, `g2poseedit set fkn=-15 rsh+=10` eases him into the changed pose (joints: pan lift jaw fls frs brs bls flk frk brk blk; groups fsh rsh fkn rkn sh kn legs arm), `g2poseedit save NAME` keeps the pose, `g2poseedit end` lays him in rest and starts the voice service again. Hands near, short poses (the legs can sag). Details: docs/hardware/arm-skills.md.
g2poseedit() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2poseedit start|set|show|save|load|list|end [ARGS]"; return 2; }
  local rest; rest="$(printf ' %q' "$@")"
  [ "$1" = start ] && { g2stop voice || return 1; }
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.pose_edit$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  [ "$1" = end ] && { _g2_voice_back; }
  return 0
}
# g2script NAME [--amount 0.3] [--attention] [--dry-run]  -- play a scripted movement (pi_pipeline/behavior/scripts/NAME.json, keyframes from g2pose) as one data skill the board plays itself, scaled by --amount, the body watched, then rest. Runs ONLY on your go, hands near; --dry-run prints the frames and touches nothing. Details: docs/hardware/arm-skills.md.
g2script() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2script NAME [--amount N] [--attention] [--dry-run]"; return 2; }
  local rest ro=0; rest="$(printf ' %q' "$@")"
  case " $* " in *" --dry-run "*) ro=1 ;; esac
  [ "$ro" = 1 ] || g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.scripted_skill$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  [ "$ro" = 1 ] || { _g2_voice_back; }
}
# g2lob [--dry-run] [--grip-look]  -- THE LOB: G2 stands up, picks the object up from the floor in front of him, lobs it forward and rests, as one fluid motion (pi_pipeline/behavior/lob.py: the lob_soft script after Petoi's pickF, a 0.5 s pause between them, the gyro balance off). Runs ONLY on your go, G2 at rest on his feet, the object in front of the claw, a soft clear floor ahead, hands near; it stops the voice service first (g2stop voice) and starts it again after. `--dry-run` prints the frames and touches nothing; `--grip-look` takes one claw-camera picture right after the pick-up and logs whether the cylinder looks held (log only; the throw always goes ahead; see `g2lastrun`). The voice command is "G2, lob".
g2lob() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local rest ro=0; rest="$(printf ' %q' "$@")"
  case " $* " in *" --dry-run "*) ro=1 ;; esac
  [ "$ro" = 1 ] || g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.lob$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  [ "$ro" = 1 ] || { _g2_voice_back; }
}
# g2basket  -- START THE BASKET GOAL inside the voice service (the same as `g2goal run basket` and "G2, basket goal"): G2 at rest, the puck touching the claw tip, the basket centre 16 inches from the claw tip. Up to 10 attempts or 20 minutes; a make ends the session for your reset; a miss is searched for, picked up, lined up again and thrown again. What he learns is judged per setting (`g2goal show basket`); every attempt (with the look's picture timing) is logged on the Pi in ~/g2_runs/basket_run/. Stop with `g2goal stop`.
g2basket() { g2goal run basket; }
# g2basketchain [--max N] [--first-chained]  -- BASKET SESSIONS BACK TO BACK with no reset by hand between them, for sessions run without the owner at each reset (tools/g2_basket_chain.sh; docs/goals/basket.md "Sessions back to back"). The first session starts as usual (G2 at rest, the puck at the claw tip; `--first-chained` starts it chained too); every later one is `g2goal run basket --chained`: the hold check, then a drop, a 4-inch back-up and a new pick-up when the puck is in the claw, else the search round the tub. It stops and says why after a make (reset the course), a self-righting that did not roll him or did not run, a silent board, a stopped or refused session, or N sessions (default 8). Run it in the background and watch its lines.
g2basketchain() { bash "$G2_ROOT/tools/g2_basket_chain.sh" "$@"; }
# g2chainstop  -- ASK THE RUNNING BASKET CHAIN TO STOP NOW: the session in progress ends after the attempt it is in (every attempt counted, unlike `g2goal stop`, which cuts the attempt and leaves it uncounted), and the chain ends with "stopped by the owner". It writes "owner:g2chainstop HH:MM:SS" into ~/.local/share/g2/chain_stop on the Pi; the chain removes it when it stops.
g2chainstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" 'echo "owner:g2chainstop $(date +%H:%M:%S)" > ~/.local/share/g2/chain_stop' && echo "chain stop requested: the session ends after the current attempt, then the chain stops"; }
# g2basketrun [--standoff IN] [--one-throw] [--look-only] [--confirm-only [--claw-up]] [--circle-only] [--circle-test [--minutes N] [--laps N] [--peek-every N | --no-peek]] [--step-cal [--repeats N] [--turns-only | --back-only [--back-variants F,L,R,F+L,F+R]]] [--pick-test --placed IN [--side IN]] [--max-attempts N]  -- the basket sequence as its own test process (UNPROVEN tool; the goal is `g2basket`): stops the voice service first, runs `basket_run` on the Pi, brings the service back. `--step-cal` measures the basket run's forward steps, back-ups and small turns against the puck placed about 12 in straight ahead (G2 at rest, a clear foot behind him; log ~/g2_runs/basket_run/*_step_cal.json). `--pick-test --placed 2 --side 0` is one pick-up reach trial: the puck placed by hand that many inches past the floor line (and to the right; negative is left), stand, one picture, pickF, a picture of the jaw, lie down; take the puck out of the claw and give your verdict with g2verdict (g2ledger lists them). `--standoff 16 --one-throw` is one shot of the shot-distance series: the line-up aims for that tub reading (15.0 reads where the tub centre is 16 in from the claw tip), he throws once, takes the look and lies down for your g2verdict. `--look-only` takes one claw look and prints what each picture read; `--confirm-only` walks up to about 8 inches of the tub, takes the confirm picture (the walk-up's last quick picture; `--claw-up` uses the attention-pose look instead) and prints what the finders read (no throw; the puck placed by hand); `--circle-only` circles the tub looking for the puck (no throw); `--circle-test` circles it over and over with no puck (default 4 minutes, passes at 3 clean laps in a row, a peek every arc), logs every arc and picture to ~/g2_runs/basket_run/ and prints a lap table. The pictures are kept on the Pi under ~/g2_runs/basket_run/pictures/.
g2basketrun() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local rest; rest="$(printf ' %q' "$@")"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.basket_run$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2verdict held|beside|pushed|whiffed|make|miss [--note TEXT] | g2verdict --list  -- your verdict on what G2 just did in a basket run or pick-up drill, saved on the Pi with the time (~/.local/share/g2/basket_verdicts.jsonl): held = the puck is in the claw, beside = the pick missed and it lies beside him, pushed = the walk or pick pushed it away, whiffed = the claw closed on nothing with the puck still in front, make / miss = a throw. Joined to the pick-up or throw it follows (within 3 minutes) by g2ledger. A make or miss is the truth for the basket goal's learner: it replaces the finders' score of that throw (given during the attempt, it is learned as given; given later, the next goal session takes the old score out of his records and learns yours), and every goal report shows your version; a fall or a stopped attempt keeps its own outcome. Moves nothing.
g2verdict() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local rest; rest="$(printf ' %q' "$@")"
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.basket_verdicts$rest"
}
# g2ledger [--since "YYYY-MM-DD HH:MM"]  -- the basket run's ledgers on the Pi, read-only: every move (forward, back-up, turn) with what it really did by the puck or the tub in the pictures before and after it, grouped by kind and ask, and every pick-up with the close reading before it, the body tilt, the outcome and your verdict (g2verdict), then the make/miss agreement: each of your make or miss verdicts joined to the throw it follows (the latest one sent in the 5 minutes before it, from the goal or a standalone g2basketrun), agree/disagree counts against G2's own call for your makes and your misses, every disagreement (attempt, throw time, G2's call, yours) and the verdicts that never joined. Files: ~/g2_runs/basket_run/move_effects.jsonl, picks.jsonl and the run logs (*_basket_run.json, *_basket_goal.json).
g2ledger() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local rest; rest="$(printf ' %q' "$@")"
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.basket_ledger$rest"
}
# g2runpics [STAMP]  -- every picture one basket session took, on one page in the Mac's browser: copies the session's folder from the Pi (read-only, newest by default) to ~/g2_reports/run_pictures/ and captions each picture with its time and the tub and puck readings
g2runpics() { (cd "$G2_ROOT" && "$_G2_PY" tools/g2_run_pictures.py "$@"); }
# g2autopics [--next]  -- stays running and opens every picture of a basket session in the browser as each session ends (tools/g2_auto_pictures.sh); --next instead waits for the next picture G2 takes (a goal run or a drill), opens it with what the finders read and exits; Ctrl-C stops it. Runs in a terminal or as a background task: a login agent needs Full Disk Access for /bin/bash because the repo is under Desktop (tools/g2_auto_pictures_agent.sh install)
g2autopics() { bash "$G2_ROOT/tools/g2_auto_pictures.sh" "$@"; }
# g2throws add SCRIPT INCHES [--side IN] [--grip TEXT] [--grab good|marginal|bad] [--note TEXT] | g2throws summary  -- the throw tally on the Mac (~/.local/share/g2/throw_distances.csv, outside the repo): one row per throw with the distance and the sideways offset (inches right of the aim line, negative = left) you measure, and a summary per script and grip. Reads nothing from G2.
g2throws() { (cd "$G2_ROOT" && "$_G2_PY" -m pi_pipeline.behavior.throw_tally "$@"); }
# g2lastrun [N]  -- what the newest N (default 1) scripted, arm-skill or catapult runs on the Pi did, in one read-only look: the verdict, tilt, pack, and for a script whether the board took it (the K echo) or not; then what the Pi sent and the board did on its own (the quiet lines left out). Use it after any run, also one you started yourself.
g2lastrun() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.diag.last_run ${1:-1}" 2>&1
  echo "--- what the Pi sent and the board did (newest run):"
  g2cmds 2>&1 | grep -v -E " BOARD [igGj=]$" | tail -25
}
# g2video sheet FILE [--from S] [--to S] [--step S] | g2video audio FILE [--from S] [--to S] | g2video flip FILE [--kick S] [--slow N] [--trace TSV]  -- a slow-motion or ordinary clip on the Mac, read with macOS's own video framework (no download): `sheet` writes a contact sheet of frames at the times asked (default the whole clip every 0.5 s) and prints its path; `audio` prints the loud moments (peak per 40 ms); `flip` lines a claw-flip try's clip up with its IMU trace (default the newest copied by g2flip): every 0.05 real seconds from just before the kick, each frame labelled with its time since the kick and the pitch and roll then, the frame where the claw command went out framed in red (--kick: the clip time the legs start, else the first loud moment, printed; --slow: how many times slower than real time the clip plays). The pictures are written to a new temp folder (they show the home: delete the folder when done, never commit them).
g2video() { "$G2_ROOT/tools/video_tool/g2video.sh" "$@"; }
# g2flip run [left|right] | g2flip tally | g2flip note TEXT | g2flip last | g2flip pull  -- the claw-flip self-righting tries (tools/g2_flip.py, docs/hardware/self-righting.md): `run` plays one try of the fall recovery skill (pi_pipeline/behavior/fall_recovery.py, the move a fall in service plays) on the Pi with G2 lying on his right or left side, hands near; a side named must be the side he lies on, else nothing moves (refuses while the voice service or a goal runs: stop the service with g2stop voice while he is still on his feet, before he is laid on his side), then copies the result to the Mac; `tally` lists every try (ROLLED or STAYED) with your notes, then the hand tries' rate and, on their own lines, the service's self-righting after real falls (righted N of M falls; rolled N of M tries by side and by start arm; tries aborted late are not counted); `note` adds what you saw to the newest try; `last` gives the newest IMU trace on the Mac (for g2video flip); `pull` copies them all to ~/g2_data/self_righting/claw_flip/.
g2flip() { (cd "$G2_ROOT" && "$_G2_PY" tools/g2_flip.py "$@"); }
# g2fall_recovery_left  -- THE FALL RECOVERY from his LEFT side, the skill every mode calls when he falls on his left side (pi_pipeline/behavior/fall_recovery.py; the same as `g2flip run left`): one claw flip onto his belly, then the rest pose once he lies flat. Moves nothing unless the IMU reads him lying on his left side. Refuses while the voice service or a goal runs: stop the service with g2stop voice while he is on his feet or belly, BEFORE he is laid on his side (a rest while he lies flipped makes the board stand him up by itself).
g2fall_recovery_left() { g2flip run left; }
# g2fall_recovery_right  -- THE FALL RECOVERY from his RIGHT side, the skill every mode calls when he falls on his right side (pi_pipeline/behavior/fall_recovery.py; the same as `g2flip run right`): one claw flip onto his belly, then the rest pose once he lies flat. Moves nothing unless the IMU reads him lying on his right side. Refuses while the voice service or a goal runs: stop the service with g2stop voice while he is on his feet or belly, BEFORE he is laid on his side.
g2fall_recovery_right() { g2flip run right; }
# g2poses  -- copy the poses saved with g2poseedit on the Pi (~/g2_runs/pose_edit/poses/) into pi_pipeline/behavior/scripts/poses/ in the repo, so a script that names them deploys; then lists them. Reads the Pi, writes only those repo files (commit them by exact path).
g2poses() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  rsync -a "$G2_PI:g2_runs/pose_edit/poses/" "$G2_ROOT/pi_pipeline/behavior/scripts/poses/" && ls "$G2_ROOT/pi_pipeline/behavior/scripts/poses/"
}
# g2pickbisect --variant plain|gb|gP|j|link  -- only if g2armskill pickF still does not play in full: stands him up, writes kpickF straight to the port (like a hand-typed printf), then at most ONE extra command 100 ms later (gb, gP or j; `link` uses the link's own send), nothing else for 10 s, and you type what the claw did (log: ~/g2_runs/pick_bisect/). Run `plain` first. Runs ONLY on your go, G2 on his feet, hands near; stops the voice service first and starts it again after. Why: docs/hardware/arm-skills.md.
g2pickbisect() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2pickbisect --variant plain|gb|gP|j|link [--object NAME] [--floor LABEL]"; return 2; }
  local rest; rest="$(printf ' %q' "$@")"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.pick_bisect$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2drop [--no-pick]  -- the drop move: stands him up, picks the puck up from in front of the claw (pickF), raises the arm, opens then closes the claw so the puck falls, lowers the arm and rests him. Hands near; --no-pick when the puck is already in the claw. Voice service stopped and restored.
g2drop() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local rest; rest="$(printf ' %q' "$@")"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.drop$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
# g2jawrange --to ANGLE [--step N]  -- find the jaw angles for the speed series by eye: stands him up, raises the arm like the claw look (the claw is clear of the floor), steps the jaw from where it is toward ANGLE in small steps (within 60 degrees of the start, at most 12 steps) printing each commanded angle, brings it back, lowers the arm and rests him; then you type which angle looked fully open, fully closed and where it stopped, and it prints the g2armspeed jaw command. Start with a small --to. Runs ONLY on your go, G2 on his feet, hands near; stops the voice service first and starts it again after. Log: ~/g2_runs/jaw_range/.
g2jawrange() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  [ -n "${1:-}" ] || { echo "usage: g2jawrange --to ANGLE [--step N]"; return 2; }
  local rest; rest="$(printf ' %q' "$@")"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.jaw_range$rest 2>&1 | grep -v 'g2.snapshot exposure unchanged'"
  _g2_voice_back
}
g2claw() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local mode="${1:-}"; case "$mode" in calibrate|pictures|test|hold) ;; *) echo "usage: g2claw calibrate|pictures|test|hold"; return 2 ;; esac
  local out
  out="$(ssh "$G2_PI" "systemctl is-active --quiet g2-voice && sudo systemctl stop g2-voice && sleep 3; cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.claw_look --$mode 2>&1 | grep -v 'g2.snapshot exposure unchanged\\|dark frame'" | tee /dev/tty)"
  if [ "$mode" = pictures ]; then
    local dir; dir="$(printf '%s\n' "$out" | sed -n 's/^PICTURES: \([^ ]*\).*/\1/p' | tail -1)"
    if [ -n "$dir" ]; then
      local dest="$HOME/Desktop/G2Memory/g2_pictures/claw/$(basename "$dir")"; mkdir -p "$dest"
      scp -q "$G2_PI:$dir/*.jpg" "$dest/" && echo "pictures copied to $dest (straight, pan_plus, pan_minus)" && open "$dest" 2>/dev/null
    fi
  fi
}
# g2imu [rest|stand] [SECONDS]  -- record the raw IMU stream on the Pi (stop the voice service first: bash tools/g2_safe_stop.sh voice) and print its frame rate, accel bias and noise.
g2imu() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.gait.imu_capture --pose ${1:-rest} --seconds ${2:-60}"; }
# g2picscurate [IN_DIR] [OUT_DIR]  -- curate the pulled exploration pictures (default ~/Desktop/G2Memory/g2_pictures/explore -> training_data/exploration/<date_time>): scores lighting and
# sharpness, sets aside pictures with people, removes near-duplicates, writes keep/ rejects/ contact sheets, manifest.json and summary.txt. Run `g2pics pull` first.
g2picscurate() { "$_G2_PY" "$G2_ROOT/tools/curate_exploration.py" "$@"; }

# g2cal [build|status|show [ID]|harm-check ID POLICY...|approve ID|revert|auto]  -- the real-data calibration builder (docs/rl/real-data-pipeline.md, Phase 3): fits what G2's run logs
#   support, writes numbered snapshots, scores policies in the old and new world (idle Mac only), and applies the approval rules. The background loop (`g2bg status`) runs `auto` every 30 min.
g2cal() { "$G2_ROOT/.venv/bin/python" "$G2_ROOT/tools/g2_calibrate.py" "$@"; }
g2calauto() { bash "$G2_ROOT/tools/g2_cal_auto.sh" "$@"; }   # run the real-data calibration step now (pull the Pi logs, ingest, calibrate); `g2calauto status` lists snapshots
# g2bg [start [MIN]|stop|status|once]  -- the Mac-side background loop (every 30 min): re-curates the exploration pictures and runs the calibration step. It ends at a restart/logout: `g2bg start` again.
g2bg() { bash "$G2_ROOT/tools/g2_bg_jobs.sh" "$@"; }

# g2data [sync|ingest|status]  -- G2's automatic run logs on the Mac (docs/rl/real-data-pipeline.md). With no argument: sync, then ingest, then status.
#   sync = copy the Pi's run logs and detection logs to ~/g2_data (the Pi keeps its copy); ingest = measure every run, apply the quality gates, store it compressed (nothing deleted; a run that fails a gate is quarantined with its reasons);
#   status = how many runs are usable, by hardware epoch, floor and pack voltage, and why the others are not.
g2data() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  _sync() { mkdir -p "$HOME/g2_data/raw_auto" "$HOME/g2_data/detections" && rsync -a "$G2_PI:g2_runs/auto/" "$HOME/g2_data/raw_auto/" && { rsync -a "$G2_PI:g2_runs/detections/" "$HOME/g2_data/detections/" 2>/dev/null; true; } && echo "synced: $(ls "$HOME"/g2_data/raw_auto/*/*.csv 2>/dev/null | wc -l | tr -d ' ') run logs in ~/g2_data/raw_auto"; }
  case "${1:-all}" in
    sync) _sync ;;
    ingest|status) "$_G2_PY" "$G2_ROOT/tools/g2_ingest.py" ;;
    all) _sync && "$_G2_PY" "$G2_ROOT/tools/g2_ingest.py" ;;
    *) echo "usage: g2data [sync|ingest|status]"; return 2 ;;
  esac
}

# g2reset [status|logs]  -- restart G2's voice loop on the Pi (prints "restarting voice loop..." then "voice loop restarted"; G2 also says "I am online." out loud when he is back) (use it when G2 does not answer voice commands; works even when he cannot hear you). If an exploration session is running it is ended first.
# It waits until the service says it is listening (about 30 s). g2reset status = what is running, since when, and the last thing G2 heard; g2reset logs = the last lines of the voice service log.
g2reset() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-restart}" in
    status) ssh "$G2_PI" 'systemctl is-active g2-voice g2-explore g2-baseline | paste -sd" " ; systemctl show g2-voice -p ActiveEnterTimestamp --value; journalctl -u g2-voice --no-pager | grep -i "heard" | tail -2 | cut -c1-140' ;;
    logs) ssh "$G2_PI" 'journalctl -u g2-voice -n 40 --no-pager | grep -v VoskAPI | cut -c1-190' ;;
    restart)
      echo "restarting voice loop..."
      ssh "$G2_PI" 'if systemctl is-active --quiet g2-baseline; then echo "a baseline run is active: not restarting (g2_baseline.sh stop first)"; exit 3; fi
        systemctl is-active --quiet g2-explore && sudo systemctl stop g2-explore
        t=$(date +%H:%M:%S); sudo systemctl restart g2-voice; n=0
        until journalctl -u g2-voice --since "$t" --no-pager | grep -q "voice loop ready"; do n=$((n+1)); [ $n -ge 45 ] && { echo "not ready after 90 s: g2reset logs"; exit 1; }; sleep 2; done
        echo "voice loop restarted: G2 is listening"' ;;
    *) echo "usage: g2reset [status|logs]"; return 2 ;;
  esac
}

# g2attach [status|list|none|head|arm|save ATTACHMENT POLICY [--trim T] [--payload P]]  -- which attachment G2 wears on the neck, and the gait saved for each (docs/planned/attachments.md).
# g2attach head = set it on the Pi, print the hardware checklist, restart the voice loop (g2reset) so the matching gait and firmware check apply. save = make POLICY that
# attachment's current gait in pi_pipeline/attachments/gait_profiles.json here on the Mac (then commit and deploy). Swap the hardware with G2 powered off.
g2attach() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-status}" in
    status|list) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.attachments $1" ;;
    none|head|arm) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.attachments use $1" && g2reset ;;
    save) shift; _g2py -m pi_pipeline.attachments save "$@" ;;
    *) echo "usage: g2attach [status|list|none|head|arm|save ATTACHMENT POLICY [--trim T] [--payload P]]"; return 2 ;;
  esac
}

# g2floor [LABEL]  -- show or set the floor G2 is on (hardwood, tile, carpet, ...); every automatic run log records it, and fits are per floor. g2floor status = the automatic run logs.
# g2focus [on [MINUTES] [REASON...] | off | status]  -- hold G2's own initiative back (no "Can I go exploring?" ask, no settling to rest or sleep, no look-around bouts) while you test; `on` lasts 30 min unless you say MINUTES (the most is 4 h) and frees itself; a goal or an exploration holds it by itself for its whole length. Voice commands, stop and the safety guards always work.
g2focus() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.focus ${*:-status}"
}
g2floor() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-show}" in
    status) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.telemetry status" ;;
    epochs) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.telemetry epochs" ;;
    show) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.telemetry surface" ;;
    *) ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.telemetry surface '$*'" ;;
  esac
}

# --------------------------------------------------------- config introspection

g2feat()   { _g2py -m pi_pipeline "${@:---profiles}"; }         # resolve G2_FEATURES; `g2feat --profiles` lists bring-up stages
g2traits() { _g2py -m pi_pipeline.personality "$@"; }           # resolve G2_TRAITS -> prompt / behaviour / bonds
g2diag()   { _g2py -m pi_pipeline.diag "${@:-list}"; }          # list | summarize [sid] | tail [sid] | replay <sid>

# ------------------------------------------------------- robot serial link (HW)

g2serial() { _g2py -m pi_pipeline.link.check_serial "${@:-ports}"; }   # ports | ping | send <cmd> | skills | rest
g2power()  { _g2py -m pi_pipeline.power "${@:-status}"; }             # status | headless | interactive | governor <n>

# ----------------------------------------------------------- operate G2 (Mac -> Pi)
# These need G2_PI (user@host of the Pi) in your environment. They are the everyday controls; the workflows are in docs/guides/cheatsheet.md.

# g2ssh  -- open a shell on the Pi.
g2ssh() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "$@"; }
# g2punt  -- one punt attempt without the voice command (the same as saying "G2, punt"): stops the voice service on the Pi, runs `behavior.ball_chase --punts 1` (stand from rest, find the ball, walk to it, punch it once, rest), then starts the voice service again. Extra words go to the chase, e.g. g2punt --punt-max 3.5. G2 in rest, the ball in front of him; see docs/guides/punt.md.
g2punt() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  ssh "$G2_PI" "sudo systemctl stop g2-voice; cd ~/bittleX && rm -f ~/.local/share/g2/ball_chase_stop && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.ball_chase --punts 1 $*; pi_pipeline/.venv/bin/python -m pi_pipeline.link.check_serial send krest >/dev/null 2>&1; sleep 2; sudo systemctl --no-block start g2-voice"
}
# g2puntstop  -- end a punt attempt now (he rests, the voice service comes back).
g2puntstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "echo \"owner:g2puntstop \$(date +%H:%M:%S)\" > ~/.local/share/g2/ball_chase_stop; sudo systemctl stop g2-punt 2>/dev/null; true"; }
# g2puntset [NAME VALUE | init]  -- show the punt settings a run would use now (the file ~/.local/share/g2/punt_settings.json on the Pi), change one (g2puntset punt_max_in 3.5), or write the file with every default (init). Read at the start of every run: no deploy.
g2puntset() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  case "${1:-show}" in
    show) ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.punt_settings" ;;
    init) ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.punt_settings --init" ;;
    *) [ -n "${2:-}" ] || { echo "usage: g2puntset [show | init | NAME VALUE]"; return 2; }
       ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.punt_settings --set '$1' '$2'" ;;
  esac
}
# g2goal [list|show GOAL|set GOAL ...|run GOAL|stop|status|history GOAL|suggestions|confirm|cancel GOAL KNOB|verdict GOAL N right|wrong|pin|limit|undo|forget GOAL KNOB ...|overrides GOAL|reset GOAL --yes|pull|report [GOAL]]  -- goals G2 works toward and what he learned (docs/guides/goals.md).
#   run = one session without the voice command (the same as saying "G2, ball goal"): it runs inside the running voice service, which is not stopped (the port stays open); stop = end it (he rests).
#   apply = send the edits queued in the review page's Goals tab to the Pi (also done by pull and run);
#   pull = copy the journal and the learned state to ~/Desktop/G2Memory/goals; report [GOAL] = pull, build the report page there and open it.
g2goal() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  local d="$HOME/Desktop/G2Memory/goals"
  case "${1:-status}" in
    apply) python3 "$G2_ROOT/tools/g2_goal_edits.py" apply ;;                           # apply the edits made in the review page's Goals tab (they wait on this Mac until the Pi is free)
    run) [ -n "${2:-}" ] || { echo "usage: g2goal run GOAL"; return 2; }
         python3 "$G2_ROOT/tools/g2_goal_edits.py" apply                                  # edits queued in the Goals tab go in before the session starts
         ssh -t "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.goals run '$2' ${3:-}"; bash "$G2_ROOT/tools/g2_sync.sh" run --force goals ;;      # the session runs INSIDE the running voice service (nothing is stopped); `g2goal run GOAL --standalone` (or G2_GOAL_INPROCESS=0) is the old way: the Pi stops and restarts the service itself
    stop) ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.goals stop; sudo systemctl stop g2-goal 2>/dev/null; true" ;;
    pull) G2_GOALS_DIR="$d" bash "$G2_ROOT/tools/g2_goal_pull.sh" ;;                # also runs after every deploy and every `g2goal run`; G2 off: says when the last copy was taken
    report) g2goal pull >/dev/null; local g="${2:-ball_punt}"
            (cd "$G2_ROOT" && G2_GOAL_JOURNAL="$d/goal_journal.jsonl" G2_GOAL_STATE="$d/goal_state.json" G2_GOALS="$d/goals.json" pi_pipeline/.venv/bin/python -m pi_pipeline.goals report "$g" --html "$d/$g.html") && open "$d/$g.html" ;;
    *) ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.goals $(printf '%q ' "$@")" ;;      # quoted: a --scope like attachment=arm|floor=tile is not a pipe
  esac
}
# g2mem [HOURS]  -- the Pi's memory log (default the last 24 hours): lowest available memory, G2's biggest total, swap, memory pressure, OOM kills, overall and between notes (voice service start, goal attempts, explorations). G2 off: from the copy `g2goal pull` last made.
g2mem() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  if ssh -o BatchMode=yes -o ConnectTimeout=6 "$G2_PI" true 2>/dev/null; then
    ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.diag memlog --hours ${1:-24}"
  else
    echo "G2 is offline: from the copy made at $(cat "$HOME/Desktop/G2Memory/goals/pulled_at.txt" 2>/dev/null || echo never)"
    (cd "$G2_ROOT" && pi_pipeline/.venv/bin/python -m pi_pipeline.diag memlog --hours "${1:-24}" --file "$HOME/Desktop/G2Memory/goals/memory_log.jsonl")
  fi
}
# g2ball  -- start the ball goal yourself (the same as saying "G2, ball goal"): up to 10 punt attempts; stops the voice service on the Pi, stands G2 up from rest, rests him at the end, starts the voice service and copies the goal data to the Mac. G2 in rest on the floor, the ball in front of him, your hands near.
# g2ballstop  -- stop it (writes "owner:g2ballstop HH:MM:SS" into both stop files, so the run's log line says who stopped it): the attempt ends at its next step (a second or two), G2 rests, the voice service comes back. If it is still moving after that, say "emergency stop" or run app --halt.
g2ball() { g2goal run ball_punt; }
g2ballstop() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "echo \"owner:g2ballstop \$(date +%H:%M:%S)\" | tee ~/.local/share/g2/goal_stop > ~/.local/share/g2/ball_chase_stop; sudo systemctl stop g2-goal 2>/dev/null; true" && echo "stop sent: the attempt ends at its next step"; }
# g2deploy [--once|--cancel|--rollback|--max-hours N|--replace]  -- push pi_pipeline/ and the deployed policy to the Pi and restart the voice service. With no flag it WAITS for the Pi (up to 24 h) and deploys once;
#   --once deploys now if the Pi answers. It refuses while an exploration or a walk is running. Never deploy while testing. Each deploy keeps the Pi's previous code (A/B slot) and rolls back by itself if the voice service does not stay up 30 s after the restart (exit 4; exit 6: a failed deploy could not put it back); --rollback puts the previous version back by hand.
g2deploy() { bash "$G2_ROOT/tools/g2_deploy_when_online.sh" "$@"; }
# g2explore [start [ROAM_S]|stationary|arm|disarm|halt|release|stop|status|logs|heard|report [html]]  -- run and supervise an exploration session on the Pi; with no argument it starts a roam (the voice service is stopped for it and always comes back). `halt` freezes it, `release` clears the freeze.
g2explore() { bash "$G2_ROOT/tools/g2_explore.sh" "$@"; }
# g2stop [voice|explore]  -- the SAFE stop: rest G2 first, then stop what controls him. Use this, never a plain service stop mid-stride.
g2stop() { bash "$G2_ROOT/tools/g2_safe_stop.sh" "$@"; }
# g2shutdown [--dry-run]  -- the wrap-up's last step: deploy what is waiting, rest G2, stop the voice service the safe way, then shut the Pi down (sudo shutdown -h now). Stops at the first step that fails; --dry-run sends nothing.
g2shutdown() { bash "$G2_ROOT/tools/g2_session_shutdown.sh" "$@"; }
# g2rest  -- send rest (`d`) to G2 right now. For when he is moving and nothing is in control; if the voice service holds the port, run g2stop voice first.
g2rest() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.rest_now"; }

# g2english  -- set the BiBoard's onboard voice module back to English (it falls back to Chinese after some power cycles): sends XAc (enable), XAb, XAa (English), 1.2 s apart,
# the documented recovery (same as saying "G2, switch to English"). Never sends Xa or XAd (they silently break its voice commands).
g2english() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  # the voice service holds the port and reads the board's answers, so it is stopped first and started again after (2026-11-01: run beside it, every reply was a left-over "g" and nothing was confirmed)
  _g2ssh "$G2_PI" 'sudo systemctl stop g2-voice; sleep 4; cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.link.voice_module english 2>&1 | grep -v "g2.link\|g2.noise"; sudo systemctl --no-block start g2-voice'
}
# g2baseline [start [RUNS] [LABEL]|stop|status|logs|fetch]  -- logged walks on the Pi (the voice service is stopped for them and restarted after). `fetch` copies the logs to the Mac.
g2baseline() { bash "$G2_ROOT/tools/g2_baseline.sh" "$@"; }
# g2walk [RUNS] [LABEL]  -- RUNS (default 1) logged 12.5 s walks at 0.10 m/s with the deployed policy, on the Pi. The voice service is stopped for them and restarted after; G2 speaks before each run so you can set him at the start of the lane. Logs: ~/g2_runs/<LABEL>_*.csv on the Pi; `g2baseline fetch` copies them here.
g2walk() { bash "$G2_ROOT/tools/g2_baseline.sh" start "${1:-1}" "${2:-walk}"; }
# g2turns [start [RUNS]|stop|status|logs|fetch]  -- logged firmware turn runs (kwkL and kwkR alternating) on the Pi, to measure the real turn rate.
g2turns() { bash "$G2_ROOT/tools/g2_turns.sh" "$@"; }
# g2walklog LOG.csv [LOG.csv ...]  -- summarize walk logs: roll, pitch and yaw, the first fall, battery voltage.
g2walklog() { _g2py tools/walk_log_summary.py "$@"; }
# g2policy TAG NAME [--dry-run]  -- promote a trained checkpoint to G2's default: export it with its sidecar as Release_Candidate<NAME>, set DEFAULT_POLICY, run the tests, commit, then arm the deploy. The user's call only.
g2policy() { bash "$G2_ROOT/tools/g2_promote_policy.sh" "$@"; }
# g2api [HOURS]  -- Claude API calls, tokens and approximate cost on the Pi over the last HOURS (default 24), by source. Use it to watch cost.
g2api() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.voice.api_log --hours ${1:-24}"; }
# g2crash [N]  -- why did the voice service or an exploration session crash? The last N (default 5) unclean ends, with the stage and the resources at the time.
g2crash() { : "${G2_PI:?set G2_PI to user@host of the Pi}"; ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.diag.crashwatch ${1:-5}"; }

# ---------------------------------------------------------- bring-up and checks
# g2doctor [--serial]  -- the bring-up readiness checklist: .env, API key, models, dependencies, serial port, audio, disk. --serial also pings the board.
g2doctor() { _g2py -m pi_pipeline.doctor "$@"; }
# g2bringup [--list|--restart|--from ID]  -- the guided, resumable hardware bring-up sequence.
g2bringup() { _g2py -m pi_pipeline.bringup "$@"; }
# g2app [--serial|--bench|--trace FILE]  -- the whole robot as one program (voice loop + behavior runtime). Mock by default; --serial talks to the BiBoard; --bench blocks autonomous movement.
g2app() { _g2py -m pi_pipeline.app "$@"; }
# g2check  -- the docs checks: broken links, facts in the wrong page, orphan pages, stale generated pages (the pre-commit hook runs it).
g2check() { _g2py tools/check_docs.py "$@"; }
# g2bundle [--out DIR] [--base /docs]  -- build the docs bundle (every page as site-ready Markdown, a navigation manifest and a search index) into build/docs-bundle for the website. CI builds and publishes it on every push; this is the local preview. Format: docs/guides/docs-bundle.md.
g2bundle() { _g2py tools/build_docs_bundle.py "$@"; }
# g2docsgen  -- regenerate the generated docs: the backlog, the shell-helpers page and the cheat sheet's A to Z index. Run it after changing an item heading or an alias comment.
g2docsgen() { ( cd "$G2_ROOT" && python3 tools/gen_backlog.py && python3 tools/gen_helpers_doc.py && python3 tools/gen_cheatsheet_index.py ); }

# ------------------------------------------------------- simulation and training
# These run from rl_training/opencat-gym with the RL venv; they work from any directory.

# g2train TAG [--steps N] [--force]  -- start a training run with the full pre-run checklist (start_run.sh): a new tag, no run already going, no leftover viewers. Never start a 20M unasked.
g2train() { "$G2_ROOT/rl_training/opencat-gym/start_run.sh" "$@"; }
# g2eta plan --steps 3e6 --tail stage | now --target 20e6 --tail final20m | check  -- timing estimates read from the trainer's logs. Quote them (with a completion clock) whenever you launch anything.
g2eta() { _g2py tools/eta.py "$@"; }
# g2preflight  -- must print ALL PASS before a 20M run is offered: the RL tests, audits, a smoke run, benchmark scoring and replay checks.
g2preflight() { ( cd "$G2_ROOT/rl_training/opencat-gym" && "$G2_ROOT/.venv/bin/python" preflight.py "$@" ); }
# g2rltest  -- run the RL test files (the pipeline's own suite is g2test).
g2rltest() { ( cd "$G2_ROOT/rl_training/opencat-gym" && "$G2_ROOT/.venv/bin/python" -m pytest -q test_*.py ); }
# g2watch [trained/TAG_ppo]  -- replay the newest finished policy (or the one named) in the PyBullet GUI. Needs your own terminal for the window.
g2watch() {
  ( cd "$G2_ROOT/rl_training/opencat-gym" || exit 1
    ckpt="${1:-$(ls -t trained/*_ppo.zip | head -1 | sed 's/\.zip$//')}"
    echo "watching $ckpt"; "$G2_ROOT/.venv/bin/python" watch_trained.py "$ckpt" )
}
# g2tb [stop]  -- open TensorBoard for the training runs at localhost:6006 (starts it if needed); `g2tb stop` ends it.
g2tb() {
  if [ "$1" = stop ]; then pkill -f "tensorboard.*tensorboard_logs" && echo "tensorboard stopped" || echo "not running"; return; fi
  pgrep -f "tensorboard.*tensorboard_logs" >/dev/null || ( cd "$G2_ROOT/rl_training/opencat-gym" && nohup "$G2_ROOT/.venv/bin/python" -m tensorboard.main --logdir trained/tensorboard_logs/ --port 6006 >/dev/null 2>&1 & )
  sleep 2; open http://localhost:6006/
}

# --------------------------------------------------------------------- docs

# g2docs  -- print the list of key docs (the full index is docs/README.md)
g2docs() {
  cat <<'EOF'
Key docs (in docs/):
  guides/cheatsheet.md                 the commands, grouped by what you are doing
  guides/operating-g2.md               safety, stopping G2, power on and off
  guides/train-vision-model.md              full camera-model walkthrough
  vision/capture-checklist.md   the capture routine + standard pose set
  vision/person-recognition.md       recognition design + "G2, meet X" enrollment
  vision/detection-layer.md          one-model-slot / multi-model architecture
  vision/detector-bench.md    measured module behaviour + AE-lift + orientation
  guides/feature-flags.md                     staged bring-up (g2feat --profiles)
EOF
}

# g2standup [N]  -- N (default 1) eased K stand-ups from rest (`g2stop voice` first: rests him and stops the voice service; hands near), swing and pack printed, then G2 is laid in rest again. Uses the Pi's deployed code and motion_feel numbers. `g2reset` starts the voice service again.
g2standup() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.transition_drill --variant baseline --stand-only --cycles ${1:-1}"
}

# g2standcheck [N] [--label TEXT]  -- the calibration stand check: `g2stop voice` (rests him; the voice service stays off for the session), then N (default 4) eased stand-ups from rest, each watched 10 s and laid down at two tilt readings in a row over 12 deg; prints held or sagged (when, which way) per stand and keeps the summary with the label in ~/g2_reports/stand_checks.jsonl. Hands near.
g2standcheck() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  local out; out="$(mktemp)"
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.stand_check $*" 2>&1 | grep --line-buffered -vE 'g2\.(link|noise)' | tee "$out"
  mkdir -p "$HOME/g2_reports" && grep '^SUMMARY ' "$out" | sed 's/^SUMMARY //' >> "$HOME/g2_reports/stand_checks.jsonl"
  rm -f "$out"
}

# g2funnel [--last N | --since "YYYY-MM-DD HH:MM"] [--split COMMIT|TIME]  -- how far the basket goal's circle searches get (circle, turn, arc, puck found, picked up, tub read again, lined up, threw, made), the median seconds to each stage and why the ones that stopped stopped; --split shows before and after a deploy. Read-only (tools/g2_goal_funnel.py).
g2funnel() { (cd "$G2_ROOT" && python3 tools/g2_goal_funnel.py "$@"); }

# g2backtry [--variant F|L|R|F+L|F+R] [--share S] [--seconds N] [--times N | --sequence F+L:0.3,F+L:0.5,... [--sizes 0.6,1.2,2.4]]  -- try a back-up BY EYE (G2 at rest, hands near, a clear two feet behind him): `g2stop voice` first, one eased stand-up, N back-ups (default 3 of 1.0 s) with the variant (F = the plain back-up, which turns him left by 3 to 20 degrees; L / R the firmware's turning back gaits; F+L / F+R the plain back-up then S of the time on the turning gait, default 0.3), the board's yaw printed for each, then rest. `--sequence` runs several tries one after another, each its own stand-up, a back-up at every `--sizes` length (small, medium, long) and rest with a 10 s pause, so they can be told apart; the variant S is the straightening mix every back-up now plays (G2_BACK_STRAIGHT=0 turns that off). You say how straight it went and the next try changes the share. The voice service starts again at the end.
g2backtry() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  g2stop voice || return 1
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.back_try $*"
  _g2_voice_back
}

# g2help  -- print the bare list of helpers with their one-line comments.
g2help() { grep -E '^g2[a-z-]*\(\)' "$G2_ROOT/tools/g2_aliases.sh" | grep -v '^g2help' | sed 's/() *{.*# */\t/; s/() *{.*//'; }

# g2oddleg [note]  -- flag an odd leg the moment you see one after a stand-up (a different leg ~2% of the time): writes the time, your note and the last leg checks (angles the board held, pack volts, tilt) to ~/.local/share/g2/odd_leg.jsonl on the Pi, so the logs can be lined up with what you saw. Sends nothing to G2.
g2oddleg() {
  : "${G2_PI:?set G2_PI to user@host of the Pi}"
  ssh "$G2_PI" "cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.diag.odd_leg $*"
}

# g2datagroom [--mac|--pi] [--apply]  -- groom the stale data on the Mac and the Pi (tools/g2_data_groom.py): basket-run pictures from before the blue tub or older than 45 days, diag logs over 30 days, old reports, the Pi's old auto walk logs, the legacy quick/ folder and a large pip cache; the Pi side deletes only what the Mac already holds and only with the Pi idle. A dry run unless --apply; calibration and people pictures are never touched.
g2datagroom() { python3 "$G2_ROOT/tools/g2_data_groom.py" "$@"; }
