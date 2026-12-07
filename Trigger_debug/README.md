# Trigger debug

Counts scanner triggers (`=` by default) and shows live timing statistics, to
check the trigger chain at the scanner before an experiment.

![screen with simulated triggers](trigger_debug_preview.png)

*(Summary slide after `escape`, with simulated triggers that alternate
1500 / 1502 ms.)*

On screen (updated with every trigger):

- number of triggers, time since the first and last trigger (turns red when the
  next trigger is more than 1.5 × the median interval late)
- interval between consecutive triggers: last one, last 15 listed, mean, SD,
  median, min, max
- **odd vs even intervals**: odd = 1→2, 3→4, …; even = 2→3, 4→5, … Mean and SD
  of each, their difference, and a Welch t-test (p < 0.05 → "DIFFER"). This
  shows alternating TRs (e.g. VASO nulled/BOLD pairs) or a trigger box that
  delays every second pulse
- long gaps (> 1.5 × median: missed trigger?) and short gaps (< 0.5 × median:
  double trigger / key bounce?)
- bar plot of the last 80 intervals, odd orange, even blue. Left axis:
  deviation from the median (ms); right axis: absolute interval (ms); the
  white 0 line is the median (its value is labelled in yellow); x axis: interval
  number (interval n = trigger n → n+1)

Keys: trigger key (set in the dialog, e.g. `equal`, `5`, `t`), `r` resets the
statistics (starts a new segment, e.g. for the next scan). `escape` stops
counting: the final values stay on screen as a summary slide (later triggers are
ignored) and the summary file is written. `escape` a second time quits.

A single missed trigger swaps odd and even for every later interval, which
washes out the odd/even test. If "long gaps" is not 0, press `r` and measure again.

Outputs go to `data/`: `_triggers.tsv` (one row per trigger, written
immediately), `_summary.tsv` (one row per segment, written at the first `escape`), `.log`.

Timing uses PsychoPy's `psychopy.hardware.keyboard` timestamps (Psychtoolbox
backend: sub-ms, independent of the screen refresh). Run
`trigger_debug_psychopy.py` from the PsychoPy Coder (tested with 2022.1).
