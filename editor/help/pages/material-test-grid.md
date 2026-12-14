---
title: Material test grid
group: special
order: 5
summary: Cut a grid of squares at different powers and speeds to find the best settings for a material.
where: Tools > Material test grid…
---
This tool is mostly for **teachers and technicians** setting up a new material.

![The Material test grid window](/docs/img/special-test-grid-dialog.png)

## How to use it

1. Choose the material in the bottom bar (its settings are the starting point).
2. Open **Tools > Material test grid…**, set the ranges and press **Add grid**.
3. Send it for cutting on a scrap of the material.
4. Look at the result: find the cell that cut cleanly with the least burning. Its column gives the **power** and its row the **speed**.
5. Enter those numbers in the material's settings on the Admin site (Materials).

![A test grid: power goes up from left to right, speed from bottom to top](/docs/img/special-test-grid.png)

Each square is cut (or scored) with its own power and speed, and the labels are scored.

## Settings

| Setting | What it does |
| --- | --- |
| Cells | **Cut through** or **Score only**. |
| Cell size (mm) | The size of each square. |
| Power min / max (%), Power steps | The power range, left to right, and how many columns. |
| Speed min / max (mm/s), Speed steps | The speed range, bottom to top, and how many rows. |
| Gap (mm) | Space between squares. |
| Label size (mm) | Height of the scored labels. |
