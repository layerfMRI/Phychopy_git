#!/usr/bin/env python
"""
Fixation colour-change task + full-field reversing-checkerboard blocks (PsychoPy).

Same fixation-attention task as ../Fixation_task: the participant fixates a cross
in the centre of a polar grid, a coloured dot on the cross changes colour at
random intervals (1-8 s), and the participant presses a button every time the
colour changes.

New: the whole background is a block-design retinal stimulus, locked to the
scanner volumes (triggers):
  checkerboard block  full-field radial (dartboard) checkerboard, 100 % contrast,
                      contrast-reversing at ~8 Hz (8 reversals / s)
  rest block          uniform grey at the checkerboard's mean luminance
Checks scale logarithmically with eccentricity (each ring is exp(2*pi/N_WEDGES)
times wider than the one inside it, so checks are equally "square" at every
eccentricity, roughly matching cortical magnification). The checkerboard fills
the whole screen, corners included.
Blocks switch every N volumes (default 10 TRs). By default the run starts with
a rest block. The attention task continues unchanged through both conditions.
The polar fixation grid is drawn on top as black lines inside a mean-grey band,
so it stays visible on black checks, white checks and the grey rest screen.

Run flow
  1. Dialog: participant, run, seed, duration, volumes per block, ...
  2. Instruction screen; the task waits for the first scanner trigger ('=').
  3. Fixation task + checkerboard blocks (block timing is counted in scanner triggers).
  4. Summary screen (hit rate, mean / median delay, trigger intervals) - press
     any key to close.

Block timing
  Blocks are counted purely in received triggers - no TR is assumed, so TRs
  may vary in duration. Every trigger must arrive: a missed trigger shifts all
  later blocks by one volume. The intervals between consecutive triggers
  (mean, SD, min, max) are shown on the summary screen as a check.

Outputs (data/ folder)
  sub-<id>_run-<n>_<date>_events.tsv     one row per colour change (onset, colour,
                                         RT, hit) - BIDS-style events file
  sub-<id>_run-<n>_<date>_blocks.tsv     one row per checkerboard/rest block - BIDS-style
                                         events file for the GLM
  sub-<id>_run-<n>_<date>_volumes.tsv    time of every trigger and the interval to
                                         the previous one
  sub-<id>_run-<n>_<date>_presses.tsv    every button press (time, key, which
                                         change it was assigned to / false alarm)
  sub-<id>_run-<n>_<date>_summary.tsv    hit rate, mean/median RT, false alarms,
                                         volumes, trigger intervals, actual reversal
                                         rate, dropped frames
  All onsets are in seconds relative to the first scanner trigger.

Keys: scanner trigger '=' ('equal'), responses '1','2','3','4' from the button
box. Press 'escape' at any time to abort (data recorded so far is saved).

Rest grey: the mean of black and white checks is 50 % *luminance*. With
DISPLAY_GAMMA = 1.0 the rest screen is 50 % pixel value (128), which on a real
projector is darker than the checkerboard's mean. Set DISPLAY_GAMMA to the
projector's gamma (e.g. 2.2, or measured) for a truly luminance-matched rest.

Reversals are frame-locked: every pattern is shown for a whole number of frames
(60 Hz: 8 frames -> 7.5 reversals/s; 120 Hz: 15 frames -> 8.0 reversals/s). The
actual rate is reported in the summary.

Tested against the PsychoPy 2022.1 API (Python 3.8). Run from the PsychoPy
Coder (open the file, press Run) or: python fixation_flicker_task_psychopy.py
"""
import csv
import os
import random
import statistics
from datetime import datetime

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
TRIGGER_KEY = "equal"
RESPONSE_KEYS = ["1", "2", "3", "4"]
QUIT_KEY = "escape"

DURATION = 600.0          # s
MIN_INTERVAL = 1.0        # s between colour changes
MAX_INTERVAL = 8.0
RT_MIN = 0.15             # presses faster than this after a change are anticipations
RT_MAX = 2.0              # presses later than this (or after the next change) don't count

# Retinal stimulation (block design, locked to scanner volumes)
VOLUMES_PER_BLOCK = 10    # checkerboard and rest blocks are each this many volumes long
START_WITH = "rest"       # first block: "rest" or "checkerboard"
REVERSAL_HZ = 8.0         # contrast reversals per second (= 4 full black/white cycles)
CHECK_CONTRAST = 1.0      # Michelson contrast of the checks (1.0 = black / white)
MEAN_LEVEL = 0.5          # mean luminance of checkerboard = rest grey (fraction of max)
N_WEDGES = 24             # checks around the circle (multiple of 8: grid spokes fall on check edges)
DISPLAY_GAMMA = 1.0       # 1.0: levels are pixel values. e.g. 2.2: levels are luminance

# Colours (RGB 0-255).
GRID_CORE_COLOUR = 0      # fixation grid: black core inside a band of mean grey ->
                          # stands out from black checks, white checks and the rest screen
CROSS_COLOUR = (0, 0, 0)
TEXT_COLOUR = "black"     # instruction/summary text, shown on the grey rest background
DOT_COLOURS = {
    "red": (230, 25, 25),
    "green": (20, 180, 40),
    "blue": (30, 80, 230),
    "yellow": (245, 200, 0),
    "magenta": (220, 30, 200),
    "cyan": (0, 190, 210),
    "orange": (255, 130, 0),
}

# Geometry in 'height' units (1.0 = screen height). Matches the background image:
# grid fills the screen height, ring radii taken from the 1080 px original.
GRID_RADII = [0.5, 0.248, 0.120, 0.055]
GRID_BAND_WIDTH = 12      # px (at 1080 px screen height) - mean-grey band around each line
GRID_CORE_WIDTH = 4       # px - black centre of the line
CROSS_ARM = 0.037         # half-length of each cross arm
CROSS_THICK = 0.0093
DOT_RADIUS = 0.013
CLEAR_RADIUS = 0.043      # background-coloured disc behind the cross


# ----------------------------------------------------------------------------
# Pure helpers (no PsychoPy needed - can be unit-tested)
# ----------------------------------------------------------------------------
def make_schedule(duration, min_int, max_int, colours, seed):
    """List of (onset_s, duration_s, colour_name). First colour starts at 0."""
    rng = random.Random(seed)
    names = list(colours)
    sched, t, prev = [], 0.0, None
    while t < duration - 1e-9:
        dur = min(round(rng.uniform(min_int, max_int), 2), round(duration - t, 2))
        name = rng.choice([n for n in names if n != prev])
        sched.append((round(t, 2), dur, name))
        prev = name
        t = round(t + dur, 2)
    return sched


def score(change_onsets, presses, rt_min=RT_MIN, rt_max=RT_MAX):
    """
    Match button presses to colour changes.

    change_onsets: actual onset times (s) of colour *changes* (the first colour
                   at t=0 is not a change and should not be included).
    presses:       times (s) of button presses.
    Returns (rts, assignment) where rts[i] is the RT for change i or None
    (miss), and assignment[j] is the change index of press j, or 'FA'
    (false alarm) / 'extra' (2nd press to the same change).
    The response window of a change ends at rt_max or at the next change,
    whichever comes first.
    """
    rts = [None] * len(change_onsets)
    assignment = []
    for p in presses:
        label = "FA"
        for i, on in enumerate(change_onsets):
            nxt = change_onsets[i + 1] if i + 1 < len(change_onsets) else float("inf")
            if on + rt_min <= p <= min(on + rt_max, nxt):
                if rts[i] is None:
                    rts[i] = p - on
                    label = i
                else:
                    label = "extra"
                break
        assignment.append(label)
    return rts, assignment


def summarise(rts, assignment):
    hits = [r for r in rts if r is not None]
    n = len(rts)
    return {
        "n_changes": n,
        "n_hits": len(hits),
        "n_misses": n - len(hits),
        "hit_rate": len(hits) / n if n else float("nan"),
        "mean_rt": statistics.mean(hits) if hits else float("nan"),
        "median_rt": statistics.median(hits) if hits else float("nan"),
        "sd_rt": statistics.stdev(hits) if len(hits) > 1 else float("nan"),
        "n_false_alarms": sum(a == "FA" for a in assignment),
        "n_extra_presses": sum(a == "extra" for a in assignment),
    }


def level_rgb255(level, gamma=DISPLAY_GAMMA):
    """Grey (r, g, b) 0-255 for a brightness level 0-1 (gamma-corrected if gamma != 1)."""
    v = int(round(255 * max(0.0, min(1.0, level)) ** (1.0 / gamma)))
    return (v, v, v)


def block_is_checker(volume_index, volumes_per_block, start_with=START_WITH):
    """True if 0-based volume_index falls in a checkerboard block."""
    first_is_checker = start_with == "checkerboard"
    return ((volume_index // volumes_per_block) % 2 == 0) == first_is_checker


def frames_per_reversal(frame_rate, hz):
    """Whole frames each pattern is shown (>= 1), and the reversal rate that gives.
    Based on the nominal refresh rate (59.94 -> 60) so ties round the same way."""
    n = max(1, int(round(frame_rate) / hz + 0.5))
    return n, frame_rate / n


def checker_phase(frame_in_block, n_rev):
    """0 or 1: which of the two contrast-reversed patterns to show on this frame."""
    return (frame_in_block // n_rev) % 2


def background_image(width_px, height_px, mode):
    """
    Full-screen background as a greyscale array (rows = y, -1 black .. +1 white,
    PsychoPy 'rgb' space). mode: 'rest' (uniform mean grey), 0 or 1 (the two
    contrast-reversed checkerboard patterns). The polar fixation grid is baked in.
    Geometry in 'height' units (screen height = 1) centred on the screen.
    """
    import math
    import numpy as np
    x = (np.arange(width_px) + 0.5 - width_px / 2) / height_px
    y = (np.arange(height_px) + 0.5 - height_px / 2) / height_px
    X, Y = np.meshgrid(x, y)
    r = np.hypot(X, Y)
    mean_px = level_rgb255(MEAN_LEVEL)[0]
    img = np.full(r.shape, mean_px, dtype=np.float32)

    if mode != "rest":
        # Dartboard: N_WEDGES angular sectors x log-spaced rings starting at the
        # fixation disc. Ring k spans CLEAR_RADIUS * q**k .. q**(k+1), with
        # q = exp(2*pi/N) so every check spans the same distance in log-polar space.
        q = math.exp(2 * math.pi / N_WEDGES)
        ring = np.floor(np.log(np.maximum(r, 1e-9) / CLEAR_RADIUS) / math.log(q))
        wedge = np.floor((np.arctan2(Y, X) % (2 * math.pi)) / (2 * math.pi / N_WEDGES))
        light = level_rgb255(MEAN_LEVEL * (1 + CHECK_CONTRAST))[0]
        dark = level_rgb255(MEAN_LEVEL * (1 - CHECK_CONTRAST))[0]
        img = np.where((ring + wedge + mode) % 2 == 0, light, dark).astype(np.float32)
        img[r < CLEAR_RADIUS] = mean_px

    # Fixation grid: distance (px) of every pixel to the nearest ring / spoke.
    dist = np.full(r.shape, np.inf)
    for R in GRID_RADII:
        dist = np.minimum(dist, np.abs(r - R))
    R = GRID_RADII[0]
    for a in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4):
        along = X * math.cos(a) + Y * math.sin(a)
        across = np.abs(-X * math.sin(a) + Y * math.cos(a))
        dist = np.minimum(dist, np.where(np.abs(along) <= R, across, np.inf))
    dist *= height_px
    px = height_px / 1080.0
    outside_disc = r >= CLEAR_RADIUS             # spokes stop at the fixation disc, as before
    img[(dist <= GRID_BAND_WIDTH * px / 2) & outside_disc] = mean_px
    img[(dist <= GRID_CORE_WIDTH * px / 2) & outside_disc] = GRID_CORE_COLOUR
    return img / 127.5 - 1.0


def trigger_intervals(vol_times):
    """
    Intervals (s) between consecutive triggers, and their summary.
    The first trigger (volume 1) is only known to within one frame - it ends the
    wait screen and defines t = 0 - so intervals start from volume 2 -> 3.
    """
    iv = [b - a for a, b in zip(vol_times[1:], vol_times[2:])]
    return iv, {
        "n_intervals": len(iv),
        "tr_mean": statistics.mean(iv) if iv else float("nan"),
        "tr_sd": statistics.stdev(iv) if len(iv) > 1 else float("nan"),
        "tr_min": min(iv) if iv else float("nan"),
        "tr_max": max(iv) if iv else float("nan"),
    }


# ----------------------------------------------------------------------------
# Task
# ----------------------------------------------------------------------------
def run_task():
    from psychopy import core, gui, visual, logging
    from psychopy.hardware import keyboard

    # --- session info ---
    info = {"participant": "", "run": "1", "seed": "42", "duration (s)": str(DURATION),
            "volumes per block": str(VOLUMES_PER_BLOCK),
            "start with": ["rest", "checkerboard"] if START_WITH == "rest" else ["checkerboard", "rest"],
            "fullscreen": True}
    dlg = gui.DlgFromDict(info, title="Fixation task + checkerboard",
                          order=["participant", "run", "seed", "duration (s)",
                                 "volumes per block", "start with", "fullscreen"])
    if not dlg.OK:
        core.quit()
    duration = float(info["duration (s)"])
    seed = int(info["seed"])
    vols_per_block = int(info["volumes per block"])
    start_with = info["start with"]
    sched = make_schedule(duration, MIN_INTERVAL, MAX_INTERVAL, DOT_COLOURS, seed)

    os.makedirs("data", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join("data", "sub-{}_run-{}_{}".format(info["participant"] or "test", info["run"], stamp))
    logging.LogFile(base + ".log", level=logging.EXP)

    mean_rgb = level_rgb255(MEAN_LEVEL)

    # --- window & stimuli ---
    win = visual.Window(fullscr=bool(info["fullscreen"]), size=(1920, 1080), units="height",
                        color=mean_rgb, colorSpace="rgb255", allowGUI=False)
    win.mouseVisible = False
    frame_rate = win.getActualFrameRate() or 60.0
    half_frame = 0.5 / frame_rate
    n_rev, reversal_hz = frames_per_reversal(frame_rate, REVERSAL_HZ)
    win.refreshThreshold = 1.5 / frame_rate
    logging.exp("frame rate {:.2f} Hz, {} frames per pattern -> {:.2f} reversals/s; "
                "rest grey {} (rgb255)".format(frame_rate, n_rev, reversal_hz, mean_rgb))

    # Pre-render the three backgrounds (rest, pattern 0, pattern 1) at screen
    # resolution, grid included -> one texture draw per frame, stable timing.
    w_px, h_px = int(win.size[0]), int(win.size[1])
    backgrounds = {mode: visual.ImageStim(win, image=background_image(w_px, h_px, mode),
                                          size=(w_px / h_px, 1.0), units="height",
                                          interpolate=False)
                   for mode in ("rest", 0, 1)}

    cross = [visual.Rect(win, width=2 * CROSS_ARM, height=CROSS_THICK, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255"),
             visual.Rect(win, width=CROSS_THICK, height=2 * CROSS_ARM, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255")]
    dot = visual.Circle(win, radius=DOT_RADIUS, edges=64, lineColor=CROSS_COLOUR, lineWidth=2,
                        fillColor=DOT_COLOURS[sched[0][2]], colorSpace="rgb255")
    msg = visual.TextStim(win, text="", height=0.035, color=TEXT_COLOUR, wrapWidth=1.2)

    kb = keyboard.Keyboard()

    def draw_fix(mode):
        backgrounds[mode].draw()
        for c in cross:
            c.draw()
        dot.draw()

    # --- instructions / wait for trigger ---
    msg.text = ("Keep your eyes on the cross in the centre.\n\n"
                "Press a button as fast as you can\nevery time the dot changes colour.\n\n"
                "A flickering checkerboard will appear from time to time -\n"
                "just keep looking at the cross.\n\n"
                "Waiting for scanner...")
    msg.draw()
    win.flip()
    kb.clearEvents()
    keys = kb.waitKeys(keyList=[TRIGGER_KEY, QUIT_KEY])
    if keys[0].name == QUIT_KEY:
        win.close()
        core.quit()

    # --- run ---
    # The first trigger is volume 1 at t = 0. The clock is reset on the flip that
    # shows the first frame (within one frame of the trigger).
    vol_times = [0.0]
    block_idx = 0
    checker = block_is_checker(0, vols_per_block, start_with)
    blocks = []                  # [onset (flip time), trial_type, first volume (0-based)]
    frame_in_block = 0

    def start_block(first_vol):
        blocks.append([None, "checkerboard" if checker else "rest", first_vol])
        win.callOnFlip(lambda b=blocks[-1]: b.__setitem__(0, run_clock.getTime()))
        logging.exp("block {} -> {} (volume {})".format(len(blocks), blocks[-1][1], first_vol + 1))

    run_clock = core.Clock()
    start_block(0)
    draw_fix(0 if checker else "rest")
    win.callOnFlip(run_clock.reset)
    win.callOnFlip(kb.clock.reset)
    win.callOnFlip(kb.clearEvents)
    win.flip()
    win.recordFrameIntervals = True      # count dropped frames from here on
    blocks[0][0] = 0.0
    last_flip = 0.0
    frame_in_block = 1                   # frame 0 of the first block is now on screen

    actual_onsets = [0.0]        # measured flip time of each colour epoch
    presses = []                 # (time, key)
    aborted = False
    idx = 0
    while True:
        t = run_clock.getTime()
        if t >= duration - half_frame:
            break

        # --- keys (polled before drawing so a trigger switches block on the next frame) ---
        for k in kb.getKeys(keyList=RESPONSE_KEYS + [TRIGGER_KEY, QUIT_KEY], waitRelease=False):
            if k.name == QUIT_KEY:
                aborted = True
            elif k.name == TRIGGER_KEY:
                vol_times.append(k.rt)
                logging.exp("trigger {}".format(len(vol_times)))
            else:
                presses.append((k.rt, k.name))
        if aborted:
            break

        # --- block design: one block every vols_per_block volumes ---
        new_block = (len(vol_times) - 1) // vols_per_block
        while block_idx < new_block:
            block_idx += 1
            checker = block_is_checker(block_idx * vols_per_block, vols_per_block, start_with)
            frame_in_block = 0
            start_block(block_idx * vols_per_block)
        mode = checker_phase(frame_in_block, n_rev) if checker else "rest"

        # --- fixation task: time to show the next colour? Switch on the frame closest to the planned onset.
        if idx + 1 < len(sched) and t >= sched[idx + 1][0] - half_frame:
            idx += 1
            dot.fillColor = DOT_COLOURS[sched[idx][2]]
            # timestamp taken right at the screen flip that shows the new colour
            win.callOnFlip(lambda: actual_onsets.append(run_clock.getTime()))
            logging.exp("colour change -> {}".format(sched[idx][2]))
        draw_fix(mode)
        win.flip()

        # Advance the frame counter by the number of refreshes that really passed,
        # so a dropped frame does not shift the reversal phase.
        now = run_clock.getTime()
        frame_in_block += max(1, int(round((now - last_flip) * frame_rate)))
        last_flip = now

    end_time = min(duration, run_clock.getTime())

    # --- score ---
    change_onsets = actual_onsets[1:]                 # first colour at t=0 is not a change
    rts, assignment = score(change_onsets, [p[0] for p in presses])
    summ = summarise(rts, assignment)
    intervals, tr_summ = trigger_intervals(vol_times)
    summ.update({"participant": info["participant"], "run": info["run"], "seed": seed,
                 "aborted": aborted, "n_volumes": len(vol_times)})
    summ.update(tr_summ)
    summ.update({"volumes_per_block": vols_per_block, "start_with": start_with,
                 "n_checker_blocks": sum(b[1] == "checkerboard" for b in blocks),
                 "n_rest_blocks": sum(b[1] == "rest" for b in blocks),
                 "reversal_hz": round(reversal_hz, 3), "frames_per_reversal": n_rev,
                 "n_wedges": N_WEDGES, "check_contrast": CHECK_CONTRAST,
                 "rest_rgb255": mean_rgb[0], "frame_rate": round(frame_rate, 2),
                 "n_dropped_frames": win.nDroppedFrames})

    with open(base + "_events.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["onset", "duration", "trial_type", "colour", "planned_onset", "response_time", "hit"])
        for i, on in enumerate(actual_onsets):
            planned_on, planned_dur, colour = sched[i]
            nxt = actual_onsets[i + 1] if i + 1 < len(actual_onsets) else end_time
            if i == 0:
                rt, hit, ttype = "n/a", "n/a", "first_colour"
            else:
                r = rts[i - 1]
                rt, hit, ttype = ("{:.4f}".format(r) if r is not None else "n/a"), int(r is not None), "colour_change"
            w.writerow(["{:.4f}".format(on), "{:.4f}".format(nxt - on), ttype, colour,
                        "{:.2f}".format(planned_on), rt, hit])

    with open(base + "_blocks.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["onset", "duration", "trial_type", "first_volume", "n_volumes"])
        blocks = [b for b in blocks if b[0] is not None]          # drop a block that never reached the screen
        for i, (on, ttype, v0) in enumerate(blocks):
            nxt = blocks[i + 1][0] if i + 1 < len(blocks) else end_time
            n_vol = (blocks[i + 1][2] if i + 1 < len(blocks) else len(vol_times)) - v0
            w.writerow(["{:.4f}".format(on), "{:.4f}".format(nxt - on), ttype, v0 + 1, n_vol])

    with open(base + "_volumes.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["volume", "onset", "interval", "condition"])
        for i, vt in enumerate(vol_times):
            iv = "{:.4f}".format(vt - vol_times[i - 1]) if i >= 2 else "n/a"   # see trigger_intervals()
            w.writerow([i + 1, "{:.4f}".format(vt), iv,
                        "checkerboard" if block_is_checker(i, vols_per_block, start_with) else "rest"])

    with open(base + "_presses.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["onset", "key", "assigned_to"])
        for (pt, key), a in zip(presses, assignment):
            w.writerow(["{:.4f}".format(pt), key, "change_{}".format(a + 1) if isinstance(a, int) else a])

    with open(base + "_summary.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(list(summ))
        w.writerow([("{:.4f}".format(v) if isinstance(v, float) else v) for v in summ.values()])

    # --- feedback screen ---
    def ms(x):
        return "n/a" if x != x else "{:.0f} ms".format(x * 1000)

    def sec(x):
        return "n/a" if x != x else "{:.4f} s".format(x)
    report = ("Run finished{}\n\n"
              "Colour changes: {n_changes}\n"
              "Detected: {n_hits}  ({hr:.0f} %)\n"
              "Missed: {n_misses}\n"
              "False alarms: {n_false_alarms}\n\n"
              "Average delay: {mean}\n"
              "Median delay: {median}\n\n"
              "Volumes (triggers): {n_volumes}\n"
              "Trigger interval: mean {tr_mean_s}, SD {tr_sd_s}\n"
              "    (min {tr_min_s}, max {tr_max_s}, n = {n_intervals})\n"
              "Blocks: {n_checker_blocks} checkerboard / {n_rest_blocks} rest\n"
              "Checkerboard: {reversal_hz:.2f} reversals/s ({frames_per_reversal} frames each)\n"
              "Dropped frames: {n_dropped_frames}\n\n"
              "Press any key to close.").format(
        " (aborted)" if aborted else "", hr=100 * summ["hit_rate"] if summ["n_changes"] else 0,
        mean=ms(summ["mean_rt"]), median=ms(summ["median_rt"]),
        **{k + "_s": sec(summ[k]) for k in ("tr_mean", "tr_sd", "tr_min", "tr_max")}, **summ)
    print(report)
    msg.text = report
    msg.draw()
    win.flip()
    kb.clearEvents()
    kb.waitKeys()
    win.close()
    core.quit()


if __name__ == "__main__":
    run_task()
