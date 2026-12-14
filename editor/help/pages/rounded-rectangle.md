---
title: Rounded rectangle
group: tools
section: Draw
order: 5
icon: rrect
summary: Draw a rectangle with rounded corners.
where: Tool palette (left)
buttons:
  - rrect | Rounded rectangle | [data-tool="rrect"]
---
![A rounded rectangle with a 12 mm corner radius set in Options](/docs/img/tool-rrect.png)

## How to use it

1. Pick the tool. Set **Corner radius** (mm) in the **Options** panel.
2. Drag a box on the bed, like the [Rectangle](/docs/rectangle/).

## Options

| Option | What it does |
| --- | --- |
| Corner radius | How round the corners are, in mm. It is limited to half of the shorter side. |

## Tips

- The corners are true arcs, so they cut smoothly.
- To round only some corners, draw a normal rectangle and use [Corner radius](/docs/corner-radius/) on the corners you choose.
