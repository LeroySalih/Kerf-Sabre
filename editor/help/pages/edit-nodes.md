---
title: Edit nodes
group: tools
section: Edit
order: 1
icon: nodes
summary: Change the shape of a line by moving, adding or removing its points.
where: Tool palette (left)
buttons:
  - nodes | Edit nodes | [data-tool="nodes"]
---
![The points of a spline shown by Edit nodes](/docs/img/tool-nodes.png)

## How to use it

1. Pick the tool and click a shape. Its points (nodes) appear as small squares.
2. **Drag** a node to move it.
3. **Double-click** on a line between nodes to add a node there.
4. Click a node and press **Delete** to remove it.

## Tips

- On a [Spline](/docs/spline/) the nodes are the points the curve passes through, so the curve stays smooth as you drag.
- Text must be converted to a path before you can edit its nodes (Edit nodes does this for you when you drag).
- A shape needs at least two nodes (three if it is closed).
