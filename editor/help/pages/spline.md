---
title: Spline
group: tools
section: Draw
order: 3
icon: spline
summary: Draw a smooth curve that passes through the points you click.
where: Tool palette (left)
buttons:
  - spline | Spline | [data-tool="spline"]
---
![Drawing a wave with the Spline tool](/docs/img/tool-spline.png)

## How to use it

1. Click points on the bed. The curve passes smoothly through every point.
2. Finish:
   - click the **first point** again to make a closed curve;
   - press **Enter** or **double-click** to finish an open curve.
3. **Backspace** removes the last point. **Esc** cancels.

## Change it later

Use [Edit nodes](/docs/edit-nodes/): drag a point and the curve re-shapes smoothly through it. The curve never loops or overshoots its points.

> If you change a spline any other way (for example with Trim), or reopen the file later, it becomes an ordinary curve and Edit nodes moves its control points instead.
