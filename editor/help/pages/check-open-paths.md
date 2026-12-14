---
title: Check open paths
group: tools
section: Check
order: 1
icon: openpath
summary: Show the loose ends of lines that will not cut out a part.
where: Tool palette (left)
buttons:
  - openpath | Check open paths | #act-openpaths
---
![A closed square, an open shape on the Cut layer with red dots, and an open Score line with small rings](/docs/img/tool-openpaths.png)

## How to use it

Press **Check open paths**. Press it again to hide the marks.

- A **big red dot** marks each end of an open path on the **Cut** layer. It will cut a line, not a part, so nothing drops out. Fix it with [Close path](/docs/close-path/) or [Join](/docs/join/), or move it to Score if a line is what you want.
- A **small red ring** marks the ends of an open **Score** line. That is normal.
- The Ignore layer is not checked.

The marks follow your changes while the check is on, and the status line says how many open paths there are.

> When you send a design with open paths on the Cut layer, Kerf shows them and asks first. **Go back and check** is the safe answer; **Send anyway** sends it as it is.
