#!/usr/bin/env python
"""
Scanner trigger debugger (PsychoPy).

Counts scanner triggers (default key '=' / 'equal') and shows live statistics
on screen, so the trigger chain can be checked at the scanner before an
experiment:

  - number of triggers counted, time since the first / last trigger (live)
  - interval between consecutive triggers (last one, and the last 15 listed)
  - mean, SD, median, min, max of all intervals
  - odd vs even intervals: interval 1 = trigger 1 -> 2, interval 2 = 2 -> 3, ...
    Odd intervals (1->2, 3->4, ...) and even intervals (2->3, 4->5, ...) are
    summarised separately and compared with a Welch t-test. A difference shows
    alternating TRs (e.g. VASO nulled / BOLD pairs, or a trigger every other
    slice group) or a trigger box that delays every second pulse.
  - long gaps (> 1.5 x median: missed trigger?) and short gaps
    (< 0.5 x median: double trigger / key bounce?)
  - bar plot of the last 80 intervals, odd and even in different colours:
    each bar is the interval's deviation from the median (left axis, ms), the
    right axis gives the absolute interval, the 0 line is the median

Keys: trigger '=' (change in the dialog, e.g. '5' or 't'), 'r' resets the
statistics (e.g. between two scans), 'escape' stops counting and keeps the
final values on screen as a summary slide; 'escape' again quits.

Outputs (data/ folder)
  <label>_<date>_triggers.tsv   one row per trigger (written as it arrives, so
                                nothing is lost if PsychoPy crashes): segment,
                                trigger number, time, interval, odd/even
  <label>_<date>_summary.tsv    one row per segment (a segment ends with 'r' or
                                the first 'escape'; written at the first 'escape')
                                with all statistics shown on screen

Timing: trigger times are the keyboard timestamps of PsychoPy's
psychopy.hardware.keyboard (Psychtoolbox backend: sub-ms, independent of the
screen refresh). With another keyboard backend they are only frame-accurate.

Tested against the PsychoPy 2022.1 API (Python 3.8). Run from the PsychoPy
Coder (open the file, press Run) or: python trigger_debug_psychopy.py
"""
import csv
import math
import os
import statistics
from datetime import datetime

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
TRIGGER_KEY = "equal"
RESET_KEY = "r"
QUIT_KEY = "escape"

N_LIST = 15               # last N intervals listed as text
N_BARS = 80               # last N intervals in the bar plot
LONG_GAP = 1.5            # interval > LONG_GAP x median  -> "long gap" (missed trigger?)
SHORT_GAP = 0.5           # interval < SHORT_GAP x median -> "short gap" (double trigger?)
ALPHA = 0.05              # significance level for the odd/even test

TEXT_HEIGHT = 0.022       # 'height' units (screen height = 1) - small, so everything fits
FONT = "Courier New"      # monospace, so the columns line up
BG_COLOUR = (40, 40, 40)
TEXT_COLOUR = (230, 230, 230)
ODD_COLOUR = (255, 150, 40)    # orange
EVEN_COLOUR = (60, 160, 255)   # blue
WARN_COLOUR = (255, 80, 80)
STOP_COLOUR = (255, 220, 80)   # summary-slide banner
GRID_COLOUR = (110, 110, 110)


# ----------------------------------------------------------------------------
# Pure helpers (no PsychoPy needed - can be unit-tested)
# ----------------------------------------------------------------------------
def intervals(times):
    """Intervals (s) between consecutive trigger times."""
    return [b - a for a, b in zip(times, times[1:])]


def odd_even(iv):
    """Split intervals into odd (1->2, 3->4, ...) and even (2->3, 4->5, ...) ones."""
    return iv[0::2], iv[1::2]


def describe(x):
    """n, mean, SD, median, min, max of a list (nan where undefined)."""
    nan = float("nan")
    return {
        "n": len(x),
        "mean": statistics.mean(x) if x else nan,
        "sd": statistics.stdev(x) if len(x) > 1 else nan,
        "median": statistics.median(x) if x else nan,
        "min": min(x) if x else nan,
        "max": max(x) if x else nan,
    }


def t_sf(t, df):
    """One-sided p-value P(T > t) of Student's t distribution."""
    try:
        from scipy import stats
        return float(stats.t.sf(t, df))
    except ImportError:                       # normal approximation (fine for df > ~30)
        return 0.5 * math.erfc(t / math.sqrt(2))


def welch(a, b):
    """
    Welch's two-sample t-test (unequal variances).
    Returns (difference of means a - b, t, df, two-sided p); nan if either
    group has fewer than 2 values.
    """
    nan = float("nan")
    if len(a) < 2 or len(b) < 2:
        return nan, nan, nan, nan
    ma, mb = statistics.mean(a), statistics.mean(b)
    va, vb = statistics.variance(a) / len(a), statistics.variance(b) / len(b)
    diff = ma - mb
    if va + vb == 0:                          # no jitter at all (e.g. simulated triggers)
        return diff, (0.0 if diff == 0 else math.copysign(math.inf, diff)), nan, (1.0 if diff == 0 else 0.0)
    t = diff / math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    return diff, t, df, min(1.0, 2 * t_sf(abs(t), df))


def gaps(iv, median, long_gap=LONG_GAP, short_gap=SHORT_GAP):
    """Number of intervals that are suspiciously long / short relative to the median."""
    if not iv or median != median:
        return 0, 0
    return (sum(x > long_gap * median for x in iv),
            sum(x < short_gap * median for x in iv))


def nice_ticks(max_dev, min_range=0.001):
    """
    Symmetric y axis for deviations from the median: (limit, step), both in s.
    step is 1, 2 or 5 x 10^k with 2-4 ticks above zero; limit is a multiple of
    step >= max_dev (and >= min_range, so pure jitter-free data still plots).
    """
    max_dev = max(max_dev, min_range)
    raw = max_dev / 3
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw * (1 - 1e-9))
    return math.ceil(max_dev / step - 1e-9) * step, step


def stats_summary(times):
    """All statistics shown on screen, as a flat dict (times: trigger times in s)."""
    iv = intervals(times)
    odd, even = odd_even(iv)
    s = {"n_triggers": len(times)}
    for name, x in (("all", iv), ("odd", odd), ("even", even)):
        s.update({"{}_{}".format(name, k): v for k, v in describe(x).items()})
    s["odd_minus_even"], s["welch_t"], s["welch_df"], s["welch_p"] = welch(odd, even)
    s["n_long_gaps"], s["n_short_gaps"] = gaps(iv, s["all_median"])
    return s


def format_stats(s, key_name):
    """Text for the statistics panel."""
    def ms(x, signed=False):
        if x != x:
            return "     n/a"
        return ("{:+9.2f} ms" if signed else "{:9.2f} ms").format(x * 1000)

    def row(label, d):
        return "{:<26}n={:<5} mean{}  SD{}".format(label, s[d + "_n"],
                                                  ms(s[d + "_mean"]), ms(s[d + "_sd"]))

    p = s["welch_p"]
    if p != p:
        verdict = "need >= 2 odd and 2 even intervals"
    elif p < ALPHA:
        verdict = "ODD and EVEN intervals DIFFER (p < {})".format(ALPHA)
    else:
        verdict = "no significant odd/even difference (p >= {})".format(ALPHA)
    df = "n/a" if s["welch_df"] != s["welch_df"] else "{:.1f}".format(s["welch_df"])
    lines = [
        "TRIGGER DEBUG   trigger key: '{}'   [{}] reset   [{}] stop, 2x quit".format(
            key_name, RESET_KEY, QUIT_KEY),
        "",
        "Triggers counted:  {}".format(s["n_triggers"]),
        "",
        "ALL INTERVALS (consecutive triggers)",
        row("  all", "all"),
        "  median{}   min{}   max{}".format(ms(s["all_median"]), ms(s["all_min"]), ms(s["all_max"])),
        "",
        "ODD vs EVEN PAIRS",
        row("  odd  (1->2, 3->4, ...)", "odd"),
        row("  even (2->3, 4->5, ...)", "even"),
        "  odd - even:{}   Welch t = {:.2f}   df = {}   p = {}".format(
            ms(s["odd_minus_even"], signed=True), s["welch_t"], df,
            "n/a" if p != p else "{:.4f}".format(p)),
        "  -> " + verdict,
        "",
        "SUSPICIOUS INTERVALS",
        "  long  (> {} x median, missed trigger?):  {}".format(LONG_GAP, s["n_long_gaps"]),
        "  short (< {} x median, double trigger?):  {}".format(SHORT_GAP, s["n_short_gaps"]),
    ]
    return "\n".join(lines)


def format_last(times, n=N_LIST):
    """Text listing the last n intervals (newest first)."""
    iv = intervals(times)
    lines = ["LAST {} INTERVALS".format(n), "   #  pair      odd/even    interval"]
    for i in range(len(iv) - 1, max(-1, len(iv) - 1 - n), -1):
        lines.append("{:4d}  {:>4d}->{:<4d} {:<6}{:10.2f} ms".format(
            i + 1, i + 1, i + 2, "odd" if i % 2 == 0 else "even", iv[i] * 1000))
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Task
# ----------------------------------------------------------------------------
def run():
    from psychopy import core, gui, visual, logging
    from psychopy.hardware import keyboard

    # --- session info ---
    info = {"label": "triggertest", "trigger key": TRIGGER_KEY, "fullscreen": True}
    dlg = gui.DlgFromDict(info, title="Trigger debug", order=["label", "trigger key", "fullscreen"])
    if not dlg.OK:
        core.quit()
    trig = info["trigger key"].strip() or TRIGGER_KEY

    os.makedirs("data", exist_ok=True)
    base = os.path.join("data", "{}_{}".format(info["label"] or "triggertest",
                                               datetime.now().strftime("%Y%m%d-%H%M%S")))
    logging.LogFile(base + ".log", level=logging.EXP)
    trig_file = open(base + "_triggers.tsv", "w", newline="")
    trig_tsv = csv.writer(trig_file, delimiter="\t")
    trig_tsv.writerow(["segment", "trigger", "time", "interval", "parity", "wall_clock"])
    summaries = []

    # --- window & stimuli ---
    win = visual.Window(fullscr=bool(info["fullscreen"]), size=(1600, 900), units="height",
                        color=BG_COLOUR, colorSpace="rgb255", allowGUI=True)
    half_w = win.size[0] / win.size[1] / 2          # screen half-width in 'height' units
    left = -half_w + 0.03

    def text(pos, colour=TEXT_COLOUR, height=TEXT_HEIGHT):
        return visual.TextStim(win, text="", pos=pos, height=height, font=FONT, color=colour,
                               colorSpace="rgb255", anchorHoriz="left", anchorVert="top",
                               alignText="left", wrapWidth=2 * half_w)
    stats_txt = text((left, 0.47))
    last_txt = text((0.12, 0.47))
    live_txt = text((left, 0.03), height=1.3 * TEXT_HEIGHT)

    # Bar plot of the last N_BARS intervals (bottom of the screen): each bar is the
    # interval's deviation from the median, so ms-level odd/even differences are visible.
    # Left axis: deviation (ms); right axis: absolute interval (ms); 0 line = median.
    small = 0.9 * TEXT_HEIGHT
    plot_left, plot_right = left + 0.16, half_w - 0.23
    plot_bottom, plot_top = -0.42, -0.15
    plot_mid = (plot_top + plot_bottom) / 2
    bar_w = (plot_right - plot_left) / N_BARS
    bars = [visual.Rect(win, width=0.8 * bar_w, height=0.01, lineColor=None, colorSpace="rgb255",
                        fillColor=ODD_COLOUR) for _ in range(N_BARS)]
    frame = visual.Rect(win, width=plot_right - plot_left, height=plot_top - plot_bottom,
                        pos=((plot_left + plot_right) / 2, plot_mid), fillColor=None,
                        lineColor=TEXT_COLOUR, colorSpace="rgb255", opacity=0.4)
    median_line = visual.Line(win, start=(plot_left, plot_mid), end=(plot_right, plot_mid),
                              lineColor=TEXT_COLOUR, colorSpace="rgb255", lineWidth=2)
    plot_title = text((plot_left, plot_top + 0.035))
    odd_key = text((plot_right - 0.44, plot_top + 0.035), colour=ODD_COLOUR)
    even_key = text((plot_right - 0.17, plot_top + 0.035), colour=EVEN_COLOUR)
    odd_key.text, even_key.text = "odd (1->2, 3->4, ...)", "even (2->3, 4->5, ...)"

    def axis_text(anchor_h, colour=TEXT_COLOUR, ori=0):
        return visual.TextStim(win, text="", height=small, font=FONT, color=colour,
                               colorSpace="rgb255", anchorHoriz=anchor_h, anchorVert="center",
                               alignText=anchor_h, ori=ori)
    MAX_TICKS = 9                                   # nice_ticks gives at most 4 per side + 0
    grid = [visual.Line(win, start=(plot_left, 0), end=(plot_right, 0), lineColor=GRID_COLOUR,
                        colorSpace="rgb255") for _ in range(MAX_TICKS)]
    y_dev = [axis_text("right") for _ in range(MAX_TICKS)]       # left: deviation from median
    y_abs = [axis_text("left") for _ in range(MAX_TICKS)]        # right: absolute interval
    x_lab = [axis_text("center") for _ in range(N_BARS // 10 + 2)]
    y_title = axis_text("center", ori=-90)
    y_title.pos, y_title.text = (left + 0.015, plot_mid), "deviation from median [ms]"
    y2_title = axis_text("center", ori=90)
    y2_title.pos, y2_title.text = (half_w - 0.02, plot_mid), "interval [ms]"
    x_title = axis_text("center")
    x_title.pos = ((plot_left + plot_right) / 2, plot_bottom - 0.055)
    x_title.text = "interval #  (interval n = trigger n -> n+1)"

    kb = keyboard.Keyboard()

    # --- state ---
    times = []             # trigger times (s, keyboard clock) of the current segment
    segment = 1
    shown = {"bars": 0, "median": float("nan"), "ticks": 0, "xlabels": 0}

    def update_display():
        s = stats_summary(times)
        stats_txt.text = format_stats(s, trig)
        last_txt.text = format_last(times)
        iv = intervals(times)[-N_BARS:]
        first = max(0, len(intervals(times)) - N_BARS)          # 0-based number of first bar shown
        med = s["all_median"]
        lim, step = nice_ticks(max([abs(x - med) for x in iv] + [0.0]))
        scale = (plot_top - plot_mid) / lim
        for j, b in enumerate(bars[:len(iv)]):
            h = (iv[j] - med) * scale
            b.size = (0.8 * bar_w, max(abs(h), 0.002))
            b.pos = (plot_left + (j + 0.5) * bar_w, plot_mid + h / 2)
            b.fillColor = ODD_COLOUR if (first + j) % 2 == 0 else EVEN_COLOUR
        shown["bars"] = len(iv)
        shown["median"] = med

        # y ticks: deviation on the left, absolute interval on the right (0 = median)
        n_side = int(round(lim / step))
        ticks = [k * step for k in range(-n_side, n_side + 1)] if iv else []
        dec = max(0, -int(math.floor(math.log10(step * 1000)))) if iv else 0   # decimals for step
        for k, v in enumerate(ticks):
            y = plot_mid + v * scale
            grid[k].start, grid[k].end = (plot_left, y), (plot_right, y)
            y_dev[k].pos = (plot_left - 0.008, y)
            y_dev[k].text = "{:+.{d}f}".format(v * 1000, d=dec) if abs(v) > 1e-12 else "0"
            y_abs[k].pos = (plot_right + 0.008, y)
            y_abs[k].text = "{:.{d}f}".format((med + v) * 1000, d=dec + 1)
            is_med = abs(v) < 1e-12
            y_abs[k].color = STOP_COLOUR if is_med else TEXT_COLOUR
            if is_med:
                y_abs[k].text = "median " + "{:.2f}".format(med * 1000)
        shown["ticks"] = len(ticks)

        # x ticks: interval number under every 10th bar (and the first one)
        labelled = [j for j in range(len(iv)) if j == 0 or (first + j + 1) % 10 == 0]
        labelled = labelled[:len(x_lab)]
        for lab, j in zip(x_lab, labelled):
            lab.pos = (plot_left + (j + 0.5) * bar_w, plot_bottom - 0.02)
            lab.text = str(first + j + 1)
        shown["xlabels"] = len(labelled)

        plot_title.text = ("Last {} intervals: deviation from the median ({:.2f} ms)".format(
            len(iv), med * 1000)) if iv else "Waiting for triggers..."
        return s

    def save_summary():
        if not summaries:
            return
        with open(base + "_summary.tsv", "w", newline="") as f:
            w = csv.writer(f, delimiter="\t")
            first_cols = ["label", "segment", "trigger_key", "duration"]
            cols = first_cols + [c for c in summaries[0] if c not in first_cols]
            w.writerow(cols)
            for s in summaries:
                w.writerow([("{:.6f}".format(s[c]) if isinstance(s[c], float) else s[c]) for c in cols])

    def end_segment():
        if times:
            s = stats_summary(times)
            s.update({"segment": segment, "label": info["label"], "trigger_key": trig,
                      "duration": times[-1] - times[0]})
            summaries.append(s)
            logging.exp("segment {} ended: {} triggers".format(segment, len(times)))

    update_display()
    kb.clock.reset()
    kb.clearEvents()
    last_live = -1.0
    frozen = False         # after the first 'escape': summary slide, no more counting
    while True:
        quit_now = False
        new_trigger = False
        keys = kb.getKeys(keyList=[QUIT_KEY] if frozen else [trig, RESET_KEY, QUIT_KEY],
                          waitRelease=False)
        for k in keys:
            if k.name == QUIT_KEY and frozen:
                quit_now = True
            elif k.name == QUIT_KEY:
                # stop counting, save, and keep the final values on screen
                frozen = True
                end_segment()
                save_summary()
                logging.exp("stopped - summary slide")
                live_txt.color = STOP_COLOUR
                dur = times[-1] - times[0] if times else 0.0
                live_txt.text = ("STOPPED - final summary ({} triggers, first -> last {:.3f} s).\n"
                                 "Triggers are no longer counted. Press '{}' again to quit.").format(
                    len(times), dur, QUIT_KEY)
                break
            elif k.name == RESET_KEY:
                end_segment()
                segment += 1
                times = []
                new_trigger = True                       # redraw the (now empty) statistics
            elif k.name == trig:
                times.append(k.rt)
                iv = times[-1] - times[-2] if len(times) > 1 else None
                trig_tsv.writerow([segment, len(times), "{:.5f}".format(k.rt),
                                   "n/a" if iv is None else "{:.5f}".format(iv),
                                   "n/a" if iv is None else ("odd" if len(times) % 2 == 0 else "even"),
                                   datetime.now().strftime("%H:%M:%S.%f")[:-3]])
                trig_file.flush()
                logging.exp("trigger {} at {:.5f}".format(len(times), k.rt))
                new_trigger = True
        if quit_now:
            break
        if new_trigger:
            update_display()

        # live line (text re-rendering is slow -> update at ~10 Hz only)
        now = kb.clock.getTime()
        if not frozen and (new_trigger or now - last_live > 0.1):
            last_live = now
            if times:
                since = now - times[-1]
                med = shown["median"]
                late = med == med and since > LONG_GAP * med
                live_txt.color = WARN_COLOUR if late else TEXT_COLOUR
                last_iv = (times[-1] - times[-2]) * 1000 if len(times) > 1 else float("nan")
                live_txt.text = ("Time since first trigger: {:9.3f} s     since last: {:7.3f} s{}\n"
                                 "Last interval: {}").format(
                    now - times[0], since, "   <- LATE (> {} x median)".format(LONG_GAP) if late else "",
                    "n/a" if last_iv != last_iv else "{:.2f} ms".format(last_iv))
            else:
                live_txt.color = TEXT_COLOUR
                live_txt.text = "Segment {}: waiting for first trigger ('{}') ...".format(segment, trig)

        stats_txt.draw()
        last_txt.draw()
        live_txt.draw()
        plot_title.draw()
        odd_key.draw()
        even_key.draw()
        frame.draw()
        for g in grid[:shown["ticks"]]:
            g.draw()
        for b in bars[:shown["bars"]]:
            b.draw()
        if shown["bars"]:
            median_line.draw()
        for t in y_dev[:shown["ticks"]] + y_abs[:shown["ticks"]] + x_lab[:shown["xlabels"]]:
            t.draw()
        y_title.draw()
        y2_title.draw()
        x_title.draw()
        win.flip()

    trig_file.close()
    if summaries:
        for s in summaries:
            print("segment {}:".format(s["segment"]))
            print(format_stats(s, trig))
    win.close()
    core.quit()


if __name__ == "__main__":
    run()
