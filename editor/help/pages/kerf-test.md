---
title: Kerf test
group: special
order: 6
summary: Cut a row of slots to measure the kerf, so parts and joints come out the right size.
where: Tools > Kerf test…
---
The **kerf** is the thin strip the laser burns away as it cuts. Kerf allows for it automatically, using the kerf stored with each material. This tool measures it. It is mostly for **teachers and technicians**.

![The Kerf test window](/docs/img/special-kerf-test-dialog.png)

## How to use it

1. Choose the material in the bottom bar.
2. Open **Tools > Kerf test…**, check the thickness and press **Add coupon**.
3. Cut it, and cut a straight strip of the same material.
4. Push the strip into each slot. Find the narrowest slot that grips it.
5. **Kerf = material thickness − width of that slot.** For example 3 mm − 2.85 mm = 0.15 mm.
6. Enter that kerf in the material's settings on the Admin site (Materials).

![The kerf test coupon: slots of different widths, each labelled](/docs/img/special-kerf-test.png)

## Settings

| Setting | What it does |
| --- | --- |
| Material thickness (mm) | The thickness of your sheet. |
| Slots | How many slots (2 to 20). |
| Narrowest slot (mm) | The width of the first slot. |
| Step between slots (mm) | How much wider each next slot is. |
| Slot length (mm) | How long the slots are. |
| Label size (mm) | Height of the scored labels. |
