---
title: Check duplicates
group: tools
section: Check
order: 2
icon: dupes
summary: Find lines drawn on top of each other, which the laser would cut twice.
where: Tool palette (left)
buttons:
  - dupes | Check duplicates | #act-dupes
---
![Duplicate lines marked in pink, with the offer to remove them](/docs/img/tool-dupes.png)

## How to use it

1. Press **Check duplicates**. Lines on top of other lines are marked in **pink**.
2. Choose **Remove duplicates** to tidy them (one Undo puts them back), or **Leave them**.
3. Press the button again to hide the marks.

## Why it matters

A line cut twice makes a wider cut, burns the edge, and takes longer. Duplicates often come from copying and pasting in the same place, or from imported drawings.

## What counts

- A closed shape that is an exact copy of another is removed (a Cut copy is kept over a Score copy).
- A line, or part of a line, lying on another line is cut back.
- Two shapes that only **touch** along an edge are left alone.
- The Ignore layer is not checked.

Kerf also checks for duplicates when you export or send.
