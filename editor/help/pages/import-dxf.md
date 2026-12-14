---
title: Import a DXF
group: special
order: 4
summary: Bring in a drawing from Onshape or other CAD software as a DXF file.
where: Files > Import DXF…
---
![A plate with three holes imported from a DXF file](/docs/img/special-import-dxf.png)

## How to use it

1. In your CAD program, export the face or drawing as a **DXF** file. In Onshape: right-click the face or sketch, **Export as DXF/DWG**.
2. In Kerf, open **Files > Import DXF…** and choose the file.
3. The drawing is added at the bottom-left of the bed and selected. Move it where you want.

## What Kerf does with it

- Lines, arcs, circles, polylines and splines are brought in. Text, hatching and some other things are not, and Kerf says how many it left out.
- Lines that touch are joined into shapes for you.
- Sizes are read in the file's units. A file that does not say its units is read as **centimetres** (what Onshape uses).
- A layer whose name contains "ignore" goes on the **Ignore** layer.

## Check the size

If the drawing comes out **smaller than 10 mm or bigger than 400 mm**, Kerf asks you to check: keep it as it is, make it 10 times smaller (mm → cm) or 10 times bigger (cm → mm). The choice that looks right is marked. Press Cancel to import nothing.

## After importing

- Press [Check duplicates](/docs/check-duplicates/): CAD exports often have lines on top of each other.
- Press [Check open paths](/docs/check-open-paths/) to make sure each part is closed.
- Put fold lines or decoration on the **Score** layer.
