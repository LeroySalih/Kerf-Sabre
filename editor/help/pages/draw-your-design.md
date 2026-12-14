---
title: Draw your design
group: flow
order: 4
summary: Draw shapes, make them the exact size you need, and add text.
---
![A simple design: a rectangle with two holes and some scored text](/docs/img/flow-draw.png)

## Draw shapes

1. Pick a drawing tool from the top of the palette, for example the [Rectangle](/docs/rectangle/) ![](/docs/icons/rect.svg) or [Circle](/docs/circle/) ![](/docs/icons/circle.svg).
2. Drag on the bed to draw it.
3. Pick the [Select](/docs/select/) tool ![](/docs/icons/select.svg) to choose shapes and move them.

Lines **snap** to the corners, middles and centres of other shapes and to the grid, so they meet exactly. Hold **Alt** to stop snapping for a moment, or untick **Snap** in the second bar.

## Make it the exact size

Draw roughly, then type the size. With a shape selected, the **Properties** panel shows:

- **X** and **Y**: where it is, in mm from the bottom-left of the bed.
- **W** and **H**: its width and height in mm.
- **SX %** and **SY %**: its scale.
- **Rot °**: turn it by this many degrees (anticlockwise).
- **Lock ratio**: when ticked, changing W also changes H, so circles stay circles.
- The 3 × 3 dots choose the **anchor**: the point that X and Y refer to, and that stays still when you resize or rotate.

Type a number and press **Enter**.

## Holes and parts

A shape inside another shape becomes a **hole** when it is cut. Cut the inside shapes and the outside shape on the **Cut** layer; the laser cuts the holes first and the outside last, so the part stays still while it is cut.

## Add text

Pick the [Text](/docs/text/) tool ![](/docs/icons/text.svg), click on the bed and type. Put text on the **Score** layer if you want it marked on the surface rather than cut out.

## Make shapes from other shapes

- [Union](/docs/union/), [Intersect](/docs/intersect/) and [Subtract](/docs/subtract/) combine overlapping shapes.
- [Corner radius](/docs/corner-radius/) rounds corners.
- [Offset](/docs/offset/) draws a line a set distance outside or inside a shape.
- [Linear repeat](/docs/linear-repeat/) and [Circular array](/docs/circular-array/) make many copies.

Next: [Cut, Score and Ignore](/docs/cut-score-ignore/).
