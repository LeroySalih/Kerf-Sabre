---
title: Select
group: tools
section: Draw
order: 1
icon: select
summary: Choose shapes so you can move, resize, delete or change them.
where: Tool palette (left)
buttons:
  - select | Select | [data-tool="select"]
---
![Dragging a box from left to right selects the square inside it](/docs/img/tool-select.png)

## How to use it

- **Click** a shape to select it. Selected shapes have dashed lines.
- **Shift+click** adds a shape to the selection, or takes it out.
- **Drag a box** on an empty part of the bed:
  - from **left to right** selects only shapes that are completely inside the box;
  - from **right to left** also selects shapes that the box just touches.
- **Drag** a selected shape to move it.
- Click an empty part of the bed to select nothing.
- Press **Delete** to delete the selection.

## Tips

- Shapes in a [group](/docs/group/) are selected together.
- Type exact positions and sizes in the **Properties** panel (X, Y, W, H).
- The status line at the bottom shows how many shapes are selected and their total width and height.
- Dimensions can be selected too: click one and press Delete to remove it.
