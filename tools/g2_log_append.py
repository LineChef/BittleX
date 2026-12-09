#!/usr/bin/env python3
"""Keep a Mac copy of a Pi log that the Pi trims: add the lines of a fresh copy that the Mac copy does not have yet, instead of copying it over.

The Pi keeps `~/.local/share/g2/wall_dryrun.jsonl` for RETENTION_DAYS (`pi_pipeline/util/log_retention.py`), so a sync that copied it over the Mac's
copy lost every wall look older than that. The sync (`tools/g2_sync.sh`) and the review page (`tools/g2_review.py`) copy the Pi's file to a side file,
then call this; the Mac copy grows and keeps the history.

    python3 tools/g2_log_append.py FRESH_COPY MAC_COPY      # prints how many lines were added; the fresh copy is left as it is
"""
from __future__ import annotations

import os
import sys


def append_new(fresh: str, keep: str) -> int:
    """Append to `keep` each line of `fresh` that `keep` does not already hold (each new line once, in its order). Returns how many lines were added."""
    if not os.path.exists(fresh):
        return 0
    have = set()
    if os.path.exists(keep):
        with open(keep, encoding="utf-8", errors="replace") as f:
            have = {ln.rstrip("\n") for ln in f}
    new = []
    with open(fresh, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.rstrip("\n")
            if ln.strip() and ln not in have:
                have.add(ln)
                new.append(ln)
    if new:
        os.makedirs(os.path.dirname(os.path.abspath(keep)), exist_ok=True)
        lead = ""
        if os.path.exists(keep) and os.path.getsize(keep):
            with open(keep, "rb") as f:
                f.seek(-1, os.SEEK_END)
                lead = "" if f.read(1) == b"\n" else "\n"          # a copy that ends mid-line: start the new lines on their own
        with open(keep, "a", encoding="utf-8") as f:
            f.write(lead)
            f.write("".join(ln + "\n" for ln in new))
    return len(new)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__.strip().splitlines()[-1].strip())
    print(append_new(sys.argv[1], sys.argv[2]))
