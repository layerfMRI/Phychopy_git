# Fixation task + retinal flicker blocks

Copy of `../Fixation_task` (fixation colour-change attention task, unchanged)
with a full-field retinal stimulus added in the background:

| block   | background                                  | length               |
|---------|---------------------------------------------|----------------------|
| flicker | 80 % ↔ 20 % brightness, 10 Hz (frame-locked) | N volumes (default 10) |
| rest    | constant 20 % brightness                    | N volumes (default 10) |

- Blocks are counted in scanner triggers (`=` key), so they stay locked to the
  volumes. The run starts with a rest block (change in the dialog).
- Responses: button box keys `1 2 3 4`. `escape` aborts and saves.
- No TR is assumed (TRs may vary): blocks switch purely by counting triggers,
  so every trigger must arrive. The summary screen shows the interval between
  consecutive triggers (mean, SD, min, max) as a check.
- Use a 60 or 120 Hz display (60 Hz: 3 bright + 3 dim frames per cycle). The
  actual flicker rate and the number of dropped frames are in the summary.
- Levels are pixel values. Set `DISPLAY_GAMMA` in the script (e.g. 2.2, or the
  measured projector gamma) to make 80 % / 20 % refer to luminance.

Run `fixation_flicker_task_psychopy.py` from the PsychoPy Coder. Outputs go to
`data/`: `_events.tsv` (colour changes), `_blocks.tsv` (flicker/rest blocks for
the GLM), `_volumes.tsv`, `_presses.tsv`, `_summary.tsv`, `.log`.
