#!/usr/bin/env python
"""
Fixation colour-change task + full-field retinal flicker blocks (PsychoPy).

Same fixation-attention task as ../Fixation_task: the participant fixates a cross
in the centre of a polar grid, a coloured dot on the cross changes colour at
random intervals (1-8 s), and the participant presses a button every time the
colour changes.

New: the whole background is a block-design retinal stimulus, locked to the
scanner volumes (triggers):
  flicker block   background alternates 80 % <-> 20 % brightness at 10 Hz
  rest block      background stays at 20 % brightness
Blocks switch every N volumes (default 10 TRs). By default the run starts with
a rest block. The attention task continues unchanged through both conditions.

Run flow
  1. Dialog: participant, run, seed, duration, TR, volumes per block, ...
  2. Instruction screen; the task waits for the first scanner trigger ('=').
  3. Fixation task + flicker blocks (block timing is counted in scanner triggers).
  4. Summary screen (hit rate, mean / median delay) - press any key to close.

Block timing / missing triggers
  Blocks are counted in received triggers, so they stay locked to the scanner
  even if the entered TR is slightly off. If no trigger arrives for 1.5 x TR the
  missing volume is filled in at (previous volume + TR) so the block design
  does not stall; filled-in volumes are flagged in the _volumes.tsv file.

Outputs (data/ folder)
  sub-<id>_run-<n>_<date>_events.tsv     one row per colour change (onset, colour,
                                         RT, hit) - BIDS-style events file
  sub-<id>_run-<n>_<date>_blocks.tsv     one row per flicker/rest block - BIDS-style
                                         events file for the GLM
  sub-<id>_run-<n>_<date>_volumes.tsv    time of every volume (trigger / filled in)
  sub-<id>_run-<n>_<date>_presses.tsv    every button press (time, key, which
                                         change it was assigned to / false alarm)
  sub-<id>_run-<n>_<date>_summary.tsv    hit rate, mean/median RT, false alarms,
                                         volumes, actual flicker rate, dropped frames
  All onsets are in seconds relative to the first scanner trigger.

Keys: scanner trigger '=' ('equal'), responses '1','2','3','4' from the button
box. Press 'escape' at any time to abort (data recorded so far is saved).

Brightness levels are fractions of the maximum pixel value. Projectors are not
linear, so 80 % pixel value is not 80 % luminance - set DISPLAY_GAMMA (e.g. 2.2,
or your measured value) to make the levels fractions of maximum luminance.

The flicker is frame-locked: the 10 Hz cycle is an integer number of frames
(6 frames at 60 Hz: 3 bright + 3 dim). Use a 60 or 120 Hz display; on other
refresh rates the closest achievable rate is used and reported in the summary.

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
TR = 2.0                  # s - only used to detect / fill in missing triggers
VOLUMES_PER_BLOCK = 10    # flicker and rest blocks are each this many volumes long
START_WITH = "rest"       # first block: "rest" or "flicker"
FLICKER_HZ = 10.0         # full bright+dim cycles per second
BRIGHT_LEVEL = 0.80       # flicker: bright phase (fraction of max)
DIM_LEVEL = 0.20          # flicker: dim phase, and the whole rest block
DISPLAY_GAMMA = 1.0       # 1.0: levels are pixel values. e.g. 2.2: levels are luminance
MISSED_TRIGGER_FACTOR = 1.5   # fill in a volume if no trigger for this many TRs

# Colours (RGB 0-255).
GRID_RATIO = 140 / 190    # grid lines are this fraction of the background brightness
                          # (same grid contrast as the original grey 190 / 140 design)
CROSS_COLOUR = (0, 0, 0)
TEXT_COLOUR = "white"     # instruction/summary text, shown on the 20 % background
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
GRID_LINE_WIDTH = 2       # px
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


def block_is_flicker(volume_index, volumes_per_block, start_with=START_WITH):
    """True if 0-based volume_index falls in a flicker block."""
    first_is_flicker = start_with == "flicker"
    return ((volume_index // volumes_per_block) % 2 == 0) == first_is_flicker


def frames_per_cycle(frame_rate, hz):
    """Whole frames per flicker cycle (>= 2) and the flicker rate that gives."""
    n = max(2, int(round(frame_rate / hz)))
    return n, frame_rate / n


def flicker_is_bright(frame_in_block, n_cycle):
    """Bright for the first half of every cycle (the longer half if n_cycle is odd)."""
    return frame_in_block % n_cycle < (n_cycle + 1) // 2


def add_trigger(vol_times, vol_filled, t, tr):
    """
    Register a scanner trigger at time t. If the last volume was filled in
    (missed trigger) and this trigger is within 0.5 TR of it, the trigger is
    that volume arriving late: replace instead of counting a new volume.
    Returns True if a new volume was added.
    """
    if vol_filled and vol_filled[-1] and abs(t - vol_times[-1]) < 0.5 * tr:
        vol_times[-1], vol_filled[-1] = t, False
        return False
    vol_times.append(t)
    vol_filled.append(False)
    return True


def fill_missing_volumes(vol_times, vol_filled, now, tr, factor=MISSED_TRIGGER_FACTOR):
    """Add volumes at previous + TR while no trigger has arrived for factor x TR."""
    n = 0
    while now - vol_times[-1] > factor * tr:
        vol_times.append(vol_times[-1] + tr)
        vol_filled.append(True)
        n += 1
    return n


# ----------------------------------------------------------------------------
# Task
# ----------------------------------------------------------------------------
def run_task():
    from psychopy import core, gui, visual, logging
    from psychopy.hardware import keyboard

    # --- session info ---
    info = {"participant": "", "run": "1", "seed": "42", "duration (s)": str(DURATION),
            "TR (s)": str(TR), "volumes per block": str(VOLUMES_PER_BLOCK),
            "start with": ["rest", "flicker"] if START_WITH == "rest" else ["flicker", "rest"],
            "fullscreen": True}
    dlg = gui.DlgFromDict(info, title="Fixation task + retinal flicker",
                          order=["participant", "run", "seed", "duration (s)", "TR (s)",
                                 "volumes per block", "start with", "fullscreen"])
    if not dlg.OK:
        core.quit()
    duration = float(info["duration (s)"])
    seed = int(info["seed"])
    tr = float(info["TR (s)"])
    vols_per_block = int(info["volumes per block"])
    start_with = info["start with"]
    sched = make_schedule(duration, MIN_INTERVAL, MAX_INTERVAL, DOT_COLOURS, seed)

    os.makedirs("data", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join("data", "sub-{}_run-{}_{}".format(info["participant"] or "test", info["run"], stamp))
    logging.LogFile(base + ".log", level=logging.EXP)

    dim_rgb = level_rgb255(DIM_LEVEL)
    bright_rgb = level_rgb255(BRIGHT_LEVEL)

    # --- window & stimuli ---
    win = visual.Window(fullscr=bool(info["fullscreen"]), size=(1920, 1080), units="height",
                        color=dim_rgb, colorSpace="rgb255", allowGUI=False)
    win.mouseVisible = False
    frame_rate = win.getActualFrameRate() or 60.0
    half_frame = 0.5 / frame_rate
    n_cycle, flicker_hz = frames_per_cycle(frame_rate, FLICKER_HZ)
    if abs(flicker_hz - FLICKER_HZ) > 0.02 * FLICKER_HZ:
        logging.warning("Frame rate {:.2f} Hz: flicker runs at {:.2f} Hz instead of {} Hz".format(
            frame_rate, flicker_hz, FLICKER_HZ))
    win.refreshThreshold = 1.5 / frame_rate
    logging.exp("frame rate {:.2f} Hz, {} frames per flicker cycle -> {:.2f} Hz; "
                "dim {} / bright {} (rgb255)".format(frame_rate, n_cycle, flicker_hz, dim_rgb, bright_rgb))

    def make_background(rgb):
        """Pre-render grid + full-screen fill at one brightness into one image
        (one draw call per frame -> stable frame timing for the flicker)."""
        grid_rgb = tuple(int(round(c * GRID_RATIO)) for c in rgb)
        stims = [visual.Rect(win, width=4.0, height=2.0, fillColor=rgb, lineColor=None,
                             colorSpace="rgb255")]
        for r in GRID_RADII:
            stims.append(visual.Circle(win, radius=r, edges=256, fillColor=None, lineColor=grid_rgb,
                                       colorSpace="rgb255", lineWidth=GRID_LINE_WIDTH))
        R = GRID_RADII[0]
        d = R * 0.70710678
        for start, end in [((-R, 0), (R, 0)), ((0, -R), (0, R)), ((-d, -d), (d, d)), ((-d, d), (d, -d))]:
            stims.append(visual.Line(win, start=start, end=end, lineColor=grid_rgb,
                                     colorSpace="rgb255", lineWidth=GRID_LINE_WIDTH))
        stims.append(visual.Circle(win, radius=CLEAR_RADIUS, edges=128, fillColor=rgb,
                                   lineColor=None, colorSpace="rgb255"))
        for s in stims:
            s.draw()
        img = visual.BufferImageStim(win)
        win.clearBuffer()
        return img

    bg_dim = make_background(dim_rgb)
    bg_bright = make_background(bright_rgb)

    cross = [visual.Rect(win, width=2 * CROSS_ARM, height=CROSS_THICK, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255"),
             visual.Rect(win, width=CROSS_THICK, height=2 * CROSS_ARM, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255")]
    dot = visual.Circle(win, radius=DOT_RADIUS, edges=64, lineColor=CROSS_COLOUR, lineWidth=2,
                        fillColor=DOT_COLOURS[sched[0][2]], colorSpace="rgb255")
    msg = visual.TextStim(win, text="", height=0.035, color=TEXT_COLOUR, wrapWidth=1.2)

    kb = keyboard.Keyboard()

    def draw_fix(bright):
        (bg_bright if bright else bg_dim).draw()
        for c in cross:
            c.draw()
        dot.draw()

    # --- instructions / wait for trigger ---
    msg.text = ("Keep your eyes on the cross in the centre.\n\n"
                "Press a button as fast as you can\nevery time the dot changes colour.\n\n"
                "The background will flicker from time to time -\n"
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
    vol_times, vol_filled = [0.0], [False]
    block_idx = 0
    flicker = block_is_flicker(0, vols_per_block, start_with)
    blocks = []                  # [onset (flip time), trial_type, first volume (0-based)]
    frame_in_block = 0

    def start_block(first_vol):
        blocks.append([None, "flicker" if flicker else "rest", first_vol])
        win.callOnFlip(lambda b=blocks[-1]: b.__setitem__(0, run_clock.getTime()))
        logging.exp("block {} -> {} (volume {})".format(len(blocks), blocks[-1][1], first_vol + 1))

    run_clock = core.Clock()
    start_block(0)
    draw_fix(flicker)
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
                add_trigger(vol_times, vol_filled, k.rt, tr)
            else:
                presses.append((k.rt, k.name))
        if aborted:
            break
        if fill_missing_volumes(vol_times, vol_filled, t, tr):
            logging.warning("missing trigger(s): now {} volumes (filled in at TR = {} s)".format(
                len(vol_times), tr))

        # --- block design: one block every vols_per_block volumes ---
        new_block = (len(vol_times) - 1) // vols_per_block
        while block_idx < new_block:
            block_idx += 1
            flicker = block_is_flicker(block_idx * vols_per_block, vols_per_block, start_with)
            frame_in_block = 0
            start_block(block_idx * vols_per_block)
        bright = flicker and flicker_is_bright(frame_in_block, n_cycle)

        # --- fixation task: time to show the next colour? Switch on the frame closest to the planned onset.
        if idx + 1 < len(sched) and t >= sched[idx + 1][0] - half_frame:
            idx += 1
            dot.fillColor = DOT_COLOURS[sched[idx][2]]
            # timestamp taken right at the screen flip that shows the new colour
            win.callOnFlip(lambda: actual_onsets.append(run_clock.getTime()))
            logging.exp("colour change -> {}".format(sched[idx][2]))
        draw_fix(bright)
        win.flip()

        # Advance the flicker frame counter by the number of refreshes that really
        # passed, so a dropped frame does not shift the 10 Hz phase.
        now = run_clock.getTime()
        frame_in_block += max(1, int(round((now - last_flip) * frame_rate)))
        last_flip = now

    end_time = min(duration, run_clock.getTime())

    # --- score ---
    change_onsets = actual_onsets[1:]                 # first colour at t=0 is not a change
    rts, assignment = score(change_onsets, [p[0] for p in presses])
    summ = summarise(rts, assignment)
    summ.update({"participant": info["participant"], "run": info["run"], "seed": seed,
                 "aborted": aborted, "n_volumes": len(vol_times),
                 "n_filled_volumes": sum(vol_filled), "tr": tr,
                 "volumes_per_block": vols_per_block, "start_with": start_with,
                 "n_flicker_blocks": sum(b[1] == "flicker" for b in blocks),
                 "n_rest_blocks": sum(b[1] == "rest" for b in blocks),
                 "flicker_hz": round(flicker_hz, 3), "dim_rgb255": dim_rgb[0],
                 "bright_rgb255": bright_rgb[0], "frame_rate": round(frame_rate, 2),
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
        w.writerow(["volume", "onset", "source", "condition"])
        for i, (vt, filled) in enumerate(zip(vol_times, vol_filled)):
            w.writerow([i + 1, "{:.4f}".format(vt), "filled_in" if filled else "trigger",
                        "flicker" if block_is_flicker(i, vols_per_block, start_with) else "rest"])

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
    report = ("Run finished{}\n\n"
              "Colour changes: {n_changes}\n"
              "Detected: {n_hits}  ({hr:.0f} %)\n"
              "Missed: {n_misses}\n"
              "False alarms: {n_false_alarms}\n\n"
              "Average delay: {mean}\n"
              "Median delay: {median}\n\n"
              "Volumes: {n_volumes} ({n_filled_volumes} filled in)\n"
              "Blocks: {n_flicker_blocks} flicker / {n_rest_blocks} rest, flicker {flicker_hz:.2f} Hz\n"
              "Dropped frames: {n_dropped_frames}\n\n"
              "Press any key to close.").format(
        " (aborted)" if aborted else "", hr=100 * summ["hit_rate"] if summ["n_changes"] else 0,
        mean=ms(summ["mean_rt"]), median=ms(summ["median_rt"]), **summ)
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
