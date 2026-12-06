"""A claw-flip contact sheet (tools/video_tool/g2video.sh flip): the clip's frames from just before the kick, each labelled with
its real time since the kick, the IMU's pitch and roll at that moment from the try's trace (g2flip, ~/g2_data/self_righting/
claw_flip/<time>.tsv; the trace's t=0 is the board's echo of the gait, which is the kick's start), and a red frame on the tile
where the claw command was sent. The IMU prints about 5 times a second, so the angles between its rows are interpolated.
usage: flipsheet.py FRAMES_DIR OUT REL0 DREL TRACE|-     (REL0: real seconds since the kick of the first frame; DREL: between frames)
Needs Pillow (the pi_pipeline venv has it)."""
import glob
import re
import sys

from PIL import Image, ImageDraw


def read_trace(path: str) -> tuple[float | None, list[tuple[float, float, float]]]:
    """The claw time from the header and the (t, pitch, roll) rows."""
    claw_at, rows = None, []
    with open(path) as f:
        for ln in f:
            if ln.startswith("#"):
                m = re.search(r"claw_at ([-\d.]+)", ln)
                claw_at = float(m.group(1)) if m else None
                continue
            v = ln.split("\t")
            try:
                rows.append((float(v[0]), float(v[5]), float(v[6])))
            except (ValueError, IndexError):
                pass
    return claw_at, rows


def at(rows: list, t: float) -> tuple[float, float] | None:
    """Pitch and roll at time t, interpolated between the IMU rows; None outside them."""
    for (t0, p0, r0), (t1, p1, r1) in zip(rows, rows[1:]):
        if t0 <= t <= t1 and t1 > t0:
            k = (t - t0) / (t1 - t0)
            # pitch can wrap at +-180 (G2 on his side reads about +-180): interpolate the short way round
            dp = (p1 - p0 + 180) % 360 - 180
            return ((p0 + k * dp + 180) % 360 - 180, r0 + k * (r1 - r0))
    return None


def make_sheet(frames_dir: str, out: str, rel0: float, drel: float, trace: str, cols: int = 5, tile: tuple = (384, 216)) -> int:
    files = sorted(glob.glob(frames_dir + "/f*.png"))
    if not files:
        return 0
    claw_at, rows = read_trace(trace) if trace != "-" else (None, [])
    claw_i = round((claw_at - rel0) / drel) if claw_at is not None else None
    w, h = tile
    nrows = (len(files) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, nrows * h))
    for i, f in enumerate(files):
        im = Image.open(f).convert("RGB").resize((w, h))
        d = ImageDraw.Draw(im)
        t = rel0 + i * drel
        label = f"{t:+.2f}s"
        pr = at(rows, t) if rows else None
        if pr:
            label += f"  pitch {pr[0]:+.0f} roll {pr[1]:+.0f}"
        d.rectangle((0, 0, w, 16), fill=(0, 0, 0))
        d.text((4, 3), label, fill=(255, 255, 0))
        if i == claw_i:
            d.rectangle((0, 0, w - 1, h - 1), outline=(255, 0, 0), width=4)
            d.text((4, h - 16), "claw command sent", fill=(255, 0, 0))
        sheet.paste(im, ((i % cols) * w, (i // cols) * h))
    sheet.save(out)
    return len(files)


if __name__ == "__main__":
    n = make_sheet(sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
    print(f"{n} frames in {sys.argv[2]}")
    sys.exit(0 if n else 1)
