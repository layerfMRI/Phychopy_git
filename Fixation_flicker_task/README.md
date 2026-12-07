# Fixation task + reversing-checkerboard blocks

Copy of `../Fixation_task` (fixation colour-change attention task, unchanged)
with a full-field retinal stimulus added in the background:

| block        | background                                                    | length                 |
|--------------|---------------------------------------------------------------|------------------------|
| checkerboard | full-field radial checkerboard, 100 % contrast, ~8 reversals/s | N volumes (default 10) |
| rest         | uniform grey at the checkerboard's mean luminance             | N volumes (default 10) |

![rest, pattern A, pattern B](checkerboard_preview.png)

- Checkerboard: 24 wedges × log-spaced rings (each ring exp(2π/24) ≈ 1.30×
  wider than the one inside), so check size grows with eccentricity. It fills
  the whole screen, corners included. `N_WEDGES`, `CHECK_CONTRAST`,
  `REVERSAL_HZ` are at the top of the script.
- Reversals are frame-locked: 60 Hz → 8 frames per pattern = 7.5 reversals/s;
  120 Hz → 15 frames = 8.0 reversals/s. The actual rate is in the summary.
- The polar fixation grid is drawn as black lines inside a mean-grey band, so it
  stays visible on black checks, white checks and the grey rest screen.
- Blocks are counted in scanner triggers (`=` key), so they stay locked to the
  volumes. The run starts with a rest block (change in the dialog).
- Responses: button box keys `1 2 3 4`. `escape` aborts and saves.
- No TR is assumed (TRs may vary): blocks switch purely by counting triggers,
  so every trigger must arrive. The summary screen shows the interval between
  consecutive triggers (mean, SD, min, max) as a check.
- Rest grey is 50 % pixel value. On a real projector that is darker than the
  checkerboard's mean luminance - set `DISPLAY_GAMMA` (e.g. 2.2, or the
  measured projector gamma) for a luminance-matched rest screen.

Run `fixation_flicker_task_psychopy.py` from the PsychoPy Coder. Outputs go to
`data/`: `_events.tsv` (colour changes), `_blocks.tsv` (checkerboard/rest blocks
for the GLM), `_volumes.tsv`, `_presses.tsv`, `_summary.tsv`, `.log`.
