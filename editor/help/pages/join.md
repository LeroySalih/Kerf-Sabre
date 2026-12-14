---
title: Join
group: tools
section: Edit
order: 2
icon: join
summary: Join lines whose ends meet into one path, so they can make a closed shape.
where: Tool palette (left)
buttons:
  - join | Join | #act-join
---
Three separate lines that meet at their ends. [Check open paths](/docs/check-open-paths/) shows red dots at the loose ends:

![Three separate lines, with open ends marked](/docs/img/tool-join-before.png)

After **Join** they are one closed triangle, and the red dots are gone:

![One closed triangle after Join](/docs/img/tool-join.png)

## How to use it

1. Select two or more open lines (drag a box around them with [Select](/docs/select/)).
2. Press **Join**.

## Options

| Option | What it does |
| --- | --- |
| Join tolerance | Ends closer together than this (mm) are joined. 0.05 mm normally. Set it in **Options**. |

## Tips

- A path that joins back to its start becomes a closed shape.
- Drawings brought in with [Import DXF](/docs/import-dxf/) are joined for you.
- If ends are far apart, move them together first (snap helps), or use [Close path](/docs/close-path/).
