---
title: Trim
group: tools
section: Edit
order: 8
icon: trim
summary: Click a piece of a line to cut it away up to where other lines cross it.
where: Tool palette (left)
buttons:
  - trim | Trim | [data-tool="trim"]
---
![Hovering with Trim: the orange part of the circle is what will be removed](/docs/img/tool-trim.png)

## How to use it

1. Pick the tool.
2. Move over a line or curve. The piece between the nearest crossing lines turns **orange**: that is what will go.
3. Click to remove it. Click more pieces to keep trimming.

## Tips

- Trimming leaves open paths. Use [Join](/docs/join/) to make the pieces left into one closed shape.
- To merge two overlapping shapes in one go, [Union](/docs/union/) is quicker.
- Undo (Ctrl+Z) puts a piece back.
