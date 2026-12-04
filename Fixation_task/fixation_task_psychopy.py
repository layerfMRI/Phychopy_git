#!/usr/bin/env python
"""
Fixation colour-change task for fMRI (PsychoPy).

Participant fixates a cross in the centre of a polar grid. A coloured dot on
the cross changes colour at random intervals (1-8 s). The participant presses
a button on the button box every time the colour changes. At the end of the
run the average response delay (reaction time) is computed and shown.

Run flow
  1. Dialog: participant, run, seed, duration.
  2. Instruction screen; the task waits for the scanner trigger (default '5').
  3. 180 s fixation task (timing is locked to the trigger).
  4. Summary screen (hit rate, mean / median delay) - press any key to close.

Outputs (data/ folder)
  sub-<id>_run-<n>_<date>_events.tsv     one row per colour change (onset, colour,
                                         RT, hit) - BIDS-style events file
  sub-<id>_run-<n>_<date>_presses.tsv    every button press (time, key, which
                                         change it was assigned to / false alarm)
  sub-<id>_run-<n>_<date>_summary.tsv    hit rate, mean/median RT, false alarms

Button boxes: most fMRI button boxes (Current Designs fORP, Cedrus, NordicNeuroLab)
send keyboard keys. Defaults: responses '1','2','3','4' (and 'b','y','g','r'),
scanner trigger '5'. Change RESPONSE_KEYS / TRIGGER_KEY below if yours differs.
Press 'escape' at any time to abort (data recorded so far is saved).

Tested against the PsychoPy 2022.1 API (Python 3.8). Run from the PsychoPy
Coder (open the file, press Run) or: python fixation_task_psychopy.py
"""
import csv
import os
import random
import statistics
from datetime import datetime

# ----------------------------------------------------------------------------
# Settings11
# ----------------------------------------------------------------------------
TRIGGER_KEY = "equal"
RESPONSE_KEYS = ["1", "2", "3", "4", "b", "y", "g", "r"]
QUIT_KEY = "escape"

DURATION = 600.0          # s
MIN_INTERVAL = 1.0        # s between colour changes
MAX_INTERVAL = 8.0
RT_MIN = 0.15             # presses faster than this after a change are anticipations
RT_MAX = 2.0              # presses later than this (or after the next change) don't count

# Colours (RGB 0-255). Background is light grey - easier on the eyes than white.
BG_COLOUR = (190, 190, 190)
GRID_COLOUR = (140, 140, 140)       # grid lines: lighter / lower contrast than cross
CROSS_COLOUR = (0, 0, 0)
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


# ----------------------------------------------------------------------------
# Task
# ----------------------------------------------------------------------------
def run_task():
    from psychopy import core, gui, visual, logging
    from psychopy.hardware import keyboard

    # --- session info ---
    info = {"participant": "", "run": "1", "seed": "42", "duration (s)": str(DURATION),
            "fullscreen": True}
    dlg = gui.DlgFromDict(info, title="Fixation colour-change task",
                          order=["participant", "run", "seed", "duration (s)", "fullscreen"])
    if not dlg.OK:
        core.quit()
    duration = float(info["duration (s)"])
    seed = int(info["seed"])
    sched = make_schedule(duration, MIN_INTERVAL, MAX_INTERVAL, DOT_COLOURS, seed)

    os.makedirs("data", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join("data", "sub-{}_run-{}_{}".format(info["participant"] or "test", info["run"], stamp))
    logging.LogFile(base + ".log", level=logging.EXP)

    # --- window & stimuli ---
    win = visual.Window(fullscr=bool(info["fullscreen"]), size=(1920, 1080), units="height",
                        color=BG_COLOUR, colorSpace="rgb255", allowGUI=False)
    win.mouseVisible = False
    frame_rate = win.getActualFrameRate() or 60.0
    half_frame = 0.5 / frame_rate

    grid = []
    for r in GRID_RADII:
        grid.append(visual.Circle(win, radius=r, edges=256, fillColor=None, lineColor=GRID_COLOUR,
                                  colorSpace="rgb255", lineWidth=GRID_LINE_WIDTH))
    R = GRID_RADII[0]
    d = R * 0.70710678
    for start, end in [((-R, 0), (R, 0)), ((0, -R), (0, R)), ((-d, -d), (d, d)), ((-d, d), (d, -d))]:
        grid.append(visual.Line(win, start=start, end=end, lineColor=GRID_COLOUR,
                                colorSpace="rgb255", lineWidth=GRID_LINE_WIDTH))
    clear_disc = visual.Circle(win, radius=CLEAR_RADIUS, edges=128, fillColor=BG_COLOUR,
                               lineColor=None, colorSpace="rgb255")
    # Pre-render the static grid into one image for fast, stable frame timing.
    for s in grid + [clear_disc]:
        s.draw()
    background = visual.BufferImageStim(win)
    win.clearBuffer()

    cross = [visual.Rect(win, width=2 * CROSS_ARM, height=CROSS_THICK, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255"),
             visual.Rect(win, width=CROSS_THICK, height=2 * CROSS_ARM, fillColor=CROSS_COLOUR,
                         lineColor=None, colorSpace="rgb255")]
    dot = visual.Circle(win, radius=DOT_RADIUS, edges=64, lineColor=CROSS_COLOUR, lineWidth=2,
                        fillColor=DOT_COLOURS[sched[0][2]], colorSpace="rgb255")
    msg = visual.TextStim(win, text="", height=0.035, color="black", wrapWidth=1.2)

    kb = keyboard.Keyboard()

    def draw_fix():
        background.draw()
        for c in cross:
            c.draw()
        dot.draw()

    # --- instructions / wait for trigger ---
    msg.text = ("Keep your eyes on the cross in the centre.\n\n"
                "Press a button as fast as you can\nevery time the dot changes colour.\n\n"
                "Waiting for scanner...")
    msg.draw()
    win.flip()
    kb.clearEvents()
    keys = kb.waitKeys(keyList=[TRIGGER_KEY, QUIT_KEY])
    if keys[0].name == QUIT_KEY:
        win.close()
        core.quit()

    # --- run ---
    # The clock is reset on the flip that shows the first fixation frame.
    run_clock = core.Clock()
    draw_fix()
    win.callOnFlip(run_clock.reset)
    win.callOnFlip(kb.clock.reset)
    win.callOnFlip(kb.clearEvents)
    win.flip()

    actual_onsets = [0.0]        # measured flip time of each colour epoch
    presses = []                 # (time, key)
    triggers = []                # further scanner triggers (TR log)
    aborted = False
    idx = 0
    while True:
        t = run_clock.getTime()
        if t >= duration - half_frame:
            break
        # Time to show the next colour? Switch on the frame closest to the planned onset.
        if idx + 1 < len(sched) and t >= sched[idx + 1][0] - half_frame:
            idx += 1
            dot.fillColor = DOT_COLOURS[sched[idx][2]]
            draw_fix()
            # timestamp taken right at the screen flip that shows the new colour
            win.callOnFlip(lambda: actual_onsets.append(run_clock.getTime()))
            win.flip()
            logging.exp("colour change -> {}".format(sched[idx][2]))
        else:
            draw_fix()
            win.flip()

        for k in kb.getKeys(keyList=RESPONSE_KEYS + [TRIGGER_KEY, QUIT_KEY], waitRelease=False):
            if k.name == QUIT_KEY:
                aborted = True
            elif k.name == TRIGGER_KEY:
                triggers.append(k.rt)
            else:
                presses.append((k.rt, k.name))
        if aborted:
            break

    # --- score ---
    change_onsets = actual_onsets[1:]                 # first colour at t=0 is not a change
    rts, assignment = score(change_onsets, [p[0] for p in presses])
    summ = summarise(rts, assignment)
    summ.update({"participant": info["participant"], "run": info["run"], "seed": seed,
                 "aborted": aborted, "n_triggers": len(triggers) + 1,
                 "frame_rate": round(frame_rate, 2)})

    with open(base + "_events.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["onset", "duration", "trial_type", "colour", "planned_onset", "response_time", "hit"])
        for i, on in enumerate(actual_onsets):
            planned_on, planned_dur, colour = sched[i]
            nxt = actual_onsets[i + 1] if i + 1 < len(actual_onsets) else min(duration, run_clock.getTime())
            if i == 0:
                rt, hit, ttype = "n/a", "n/a", "first_colour"
            else:
                r = rts[i - 1]
                rt, hit, ttype = ("{:.4f}".format(r) if r is not None else "n/a"), int(r is not None), "colour_change"
            w.writerow(["{:.4f}".format(on), "{:.4f}".format(nxt - on), ttype, colour,
                        "{:.2f}".format(planned_on), rt, hit])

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
