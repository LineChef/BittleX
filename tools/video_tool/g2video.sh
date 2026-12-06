#!/bin/bash
# g2video sheet FILE [--from S] [--to S] [--step S] | g2video audio FILE [--from S] [--to S] [--min PEAK]
# g2video flip FILE [--kick S] [--slow N] [--trace TSV] [--step S] [--span S] [--min PEAK]
# Reads a clip on the Mac with macOS's own video framework (swift, AVFoundation): nothing is downloaded or sent anywhere. The frames are written to a NEW temp folder (the pictures show the home:
# delete the folder when done, never commit them); the contact sheet's path is printed.
# flip: a claw-flip try lined up with its IMU trace (flipsheet.py). --kick is the clip time (seconds) where the kick starts; without it, the first loud
# moment of the clip's sound (the servos) is used, and the time used is printed: check it on the sheet and give --kick when it is wrong. --slow is how many
# times slower than real time the clip plays (1 for an ordinary clip; a slow-motion clip from a phone: try 8, and check that the roll on the sheet ends when
# the trace's roll does). --step and --span are in real seconds (default 0.05 and 1.6). --trace defaults to the newest try copied by g2flip.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$HERE/../../pi_pipeline/.venv/bin/python"
cmd="${1:-}"; file="${2:-}"
[ -n "$cmd" ] && [ -f "$file" ] || { echo "usage: g2video sheet|audio|flip FILE [--from S] [--to S] [--step S] [--min PEAK] [--kick S] [--slow N] [--trace TSV] [--span S]"; exit 2; }
shift 2
from=0; to=9999; step=""; minpeak=1500; kick=""; slow=1; trace=""; span=1.6
while [ $# -gt 0 ]; do
  case "$1" in
    --from) from="$2"; shift 2 ;; --to) to="$2"; shift 2 ;; --step) step="$2"; shift 2 ;; --min) minpeak="$2"; shift 2 ;;
    --kick) kick="$2"; shift 2 ;; --slow) slow="$2"; shift 2 ;; --trace) trace="$2"; shift 2 ;; --span) span="$2"; shift 2 ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
done
case "$cmd" in
  sheet)
    step="${step:-0.5}"
    dir="$(mktemp -d "${TMPDIR:-/tmp}/g2video.XXXXXX")" || exit 1
    swift "$HERE/frames.swift" "$file" "$dir" "$step" "$from" "$to" 2>/dev/null | grep -E "^(fps|frames)"
    "$PY" "$HERE/sheet.py" "$dir" "$dir/sheet.png" "$from" "$step" || { echo "no frames were written"; exit 1; }
    echo "contact sheet: $dir/sheet.png   (delete the folder $dir when done: it shows the home)"
    ;;
  audio) swift "$HERE/audio.swift" "$file" "$from" "$to" "$minpeak" 2>/dev/null ;;
  flip)
    step="${step:-0.05}"
    if [ -z "$trace" ]; then
      trace="$(ls -t "$HOME"/g2_data/self_righting/claw_flip/2*.tsv 2>/dev/null | head -1)"
      [ -n "$trace" ] || { echo "no trace found: run g2flip pull, or give --trace (the sheet is drawn without the IMU with --trace -)"; exit 2; }
    fi
    [ "$trace" = "-" ] || [ -f "$trace" ] || { echo "no such trace: $trace"; exit 2; }
    if [ -z "$kick" ]; then
      kick="$(swift "$HERE/audio.swift" "$file" "$from" "$to" "$minpeak" 2>/dev/null | awk 'NF == 2 {print $1; exit}')"
      [ -n "$kick" ] || { echo "no loud moment found to place the kick: give --kick S (the clip time where the legs start to move)"; exit 2; }
      echo "kick placed at the clip's first loud moment: ${kick} s (check it on the sheet; give --kick S when it is wrong)"
    fi
    read -r c_from c_to c_step rel0 < <(awk -v k="$kick" -v s="$slow" -v st="$step" -v sp="$span" \
      'BEGIN { f = k - 0.1 * s; if (f < 0) f = 0; printf "%.4f %.4f %.4f %.4f\n", f, k + sp * s, st * s, (f - k) / s }')
    dir="$(mktemp -d "${TMPDIR:-/tmp}/g2video.XXXXXX")" || exit 1
    swift "$HERE/frames.swift" "$file" "$dir" "$c_step" "$c_from" "$c_to" 2>/dev/null | grep -E "^(fps|frames)"
    echo "trace: $trace   kick at clip ${kick} s, clip plays ${slow}x slower than real time"
    "$PY" "$HERE/flipsheet.py" "$dir" "$dir/sheet.png" "$rel0" "$step" "$trace" || { echo "no frames were written"; exit 1; }
    echo "contact sheet: $dir/sheet.png   (delete the folder $dir when done: it shows the home)"
    ;;
  *) echo "usage: g2video sheet|audio|flip FILE ..."; exit 2 ;;
esac
