---
title: Check your design
group: flow
order: 6
summary: Find and fix the problems that spoil a cut before you send it.
---
Kerf checks your design for you when you send it, but it is quicker to check as you go.

## 1. Every part is a closed shape

Press [Check open paths](/docs/check-open-paths/) ![](/docs/icons/openpath.svg). A **big red dot** marks each loose end of a line on the Cut layer: that line cuts a slit, not a part. A small red ring on a Score line is fine.

![Red dots at the open ends of a line on the Cut layer](/docs/img/flow-checks.png)

To fix it, use [Close path](/docs/close-path/) ![](/docs/icons/close-path.svg) or [Join](/docs/join/) ![](/docs/icons/join.svg), or move the line to the Score layer if a line is what you want.

## 2. No lines on top of each other

Press [Check duplicates](/docs/check-duplicates/) ![](/docs/icons/dupes.svg). Lines drawn on top of each other are marked in **pink**. The laser would cut them twice, which burns the edge. Choose **Remove duplicates** to tidy them.

## 3. It fits on the bed

Everything to be cut or scored must be inside the bed. The warning at the top right of the second bar says if something is off the bed.

## 4. The right sizes and the right material

- Select your design and read its width and height in **Properties**, or add a [dimension](/docs/dimension-selection/).
- Check the **Material** at the bottom.
- Check each line is on the right layer (red Cut, blue Score).

Next: [Send it for cutting](/docs/send-for-cutting/).
