#!/usr/bin/env python3
"""
Fixation task stimulus for fMRI.

Shows the polar-grid background (background.png) with a fixation cross in the
centre and a coloured dot on the cross. The dot changes colour at random
intervals drawn uniformly from 1-8 s. Total duration: 180 s.

Outputs
  fixation_task.gif          - the animation (one GIF frame per colour epoch,
                               so the file is tiny and timing is exact to 10 ms)
  fixation_task_events.tsv   - BIDS-style events file with onset/duration/colour
                               of every colour change (for modelling / scoring)

Usage: python3 make_fixation_gif.py [--seed N] [--duration 180]
Requires: Pillow, numpy
"""
import argparse
import csv

import numpy as np
from PIL import Image, ImageDraw

p = argparse.ArgumentParser()
p.add_argument("--background", default="background.png")
p.add_argument("--out", default="fixation_task.gif")
p.add_argument("--events", default="fixation_task_events.tsv")
p.add_argument("--duration", type=float, default=180.0, help="total seconds")
p.add_argument("--min-int", type=float, default=1.0)
p.add_argument("--max-int", type=float, default=8.0)
p.add_argument("--seed", type=int, default=42)
p.add_argument("--width", type=int, default=1920, help="screen width (px)")
p.add_argument("--height", type=int, default=1080, help="screen height (px)")
p.add_argument("--grid-opacity", type=float, default=0.5,
               help="grid line opacity, 0 (invisible) - 1 (black like the cross)")
args = p.parse_args()

# Distinct, saturated colours; consecutive colours are never identical.
COLOURS = {
    "red": (230, 25, 25),
    "green": (20, 180, 40),
    "blue": (30, 80, 230),
    "yellow": (245, 200, 0),
    "magenta": (220, 30, 200),
    "cyan": (0, 190, 210),
    "orange": (255, 130, 0),
}

rng = np.random.default_rng(args.seed)

# Background: flatten RGBA grid onto white, then fade it so the grid is
# lighter (more transparent) than the fixation cross.
grid_rgba = Image.open(args.background).convert("RGBA")
grid = Image.new("RGB", grid_rgba.size, (255, 255, 255))
grid.paste(grid_rgba, mask=grid_rgba.split()[3])
g = np.asarray(grid, dtype=float)
g = 255 - args.grid_opacity * (255 - g)          # blend toward white
grid = Image.fromarray(g.round().astype(np.uint8))

# Place the grid (scaled to screen height) centred on a white screen canvas.
W, H = args.width, args.height
gs = min(W, H)
grid = grid.resize((gs, gs), Image.LANCZOS)
bg = Image.new("RGB", (W, H), (255, 255, 255))
bg.paste(grid, ((W - gs) // 2, (H - gs) // 2))
cx, cy = W // 2, H // 2

# Fixation cross geometry (pixels, relative to a 1080 px tall screen).
s = gs / 1080
arm = int(40 * s)       # half-length of each arm
thick = int(10 * s)     # line thickness
dot_r = int(14 * s)     # radius of the coloured dot

# Build the schedule of colour epochs (durations in 10 ms GIF ticks).
total_cs = int(round(args.duration * 100))
epochs = []  # (onset_s, duration_s, colour_name)
t = 0
prev = None
while t < total_cs:
    dur = int(round(rng.uniform(args.min_int, args.max_int) * 100))
    dur = min(dur, total_cs - t)          # truncate last epoch to fit exactly
    name = rng.choice([c for c in COLOURS if c != prev])
    epochs.append((t / 100, dur / 100, name))
    prev = name
    t += dur


def frame(colour):
    im = bg.copy()
    d = ImageDraw.Draw(im)
    # White disc behind the cross so it stands out from the grid lines.
    r = arm + int(6 * s)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="white")
    # Black cross
    d.rectangle([cx - arm, cy - thick // 2, cx + arm, cy + thick // 2], fill="black")
    d.rectangle([cx - thick // 2, cy - arm, cx + thick // 2, cy + arm], fill="black")
    # Coloured dot with thin black outline
    d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=colour, outline="black", width=max(1, int(2 * s)))
    return im


cache = {n: frame(c) for n, c in COLOURS.items()}
frames = [cache[n] for _, _, n in epochs]
durations_ms = [int(round(d * 1000)) for _, d, _ in epochs]

frames[0].save(
    args.out,
    save_all=True,
    append_images=frames[1:],
    duration=durations_ms,
    # no "loop" key -> GIF plays once; add loop=0 to loop forever
    optimize=False,
    disposal=1,
)

with open(args.events, "w", newline="") as f:
    w = csv.writer(f, delimiter="\t")
    w.writerow(["onset", "duration", "trial_type", "colour"])
    for on, du, n in epochs:
        w.writerow([f"{on:.2f}", f"{du:.2f}", "dot_colour", n])

print(f"{len(epochs)} colour epochs, total {sum(durations_ms)/1000:.2f} s -> {args.out}, {args.events}")
