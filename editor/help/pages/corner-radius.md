---
title: Corner radius
group: tools
section: Edit
order: 9
icon: radius
summary: Round or cut off a corner by clicking it.
where: Tool palette (left)
buttons:
  - radius | Corner radius | [data-tool="radius"]
---
![Two top corners of a rectangle rounded with a 15 mm radius](/docs/img/tool-radius.png)

## How to use it

1. Pick the tool. Set **Corner size** and **Style** in **Options**.
2. Click near a corner to round it. Click other corners to round them too.

## Options

| Option | What it does |
| --- | --- |
| Corner size | The radius of the curve, or how far back a chamfer starts, in mm. |
| Style | **Round (radius)**: a smooth curve. **Chamfer (straight)**: a straight cut across the corner. |

## Tips

- Only corners where two straight lines meet can be rounded.
- If the size is too big for the edges, Kerf makes it smaller to fit and says so.
- To round every corner at once, use [Round all corners](/docs/round-all-corners/).
