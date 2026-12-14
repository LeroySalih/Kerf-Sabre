---
title: Cut, Score and Ignore
group: flow
order: 5
summary: Every line is on a layer that tells the laser what to do with it.
where: The Cut, Score and Ignore buttons at the bottom left
---
![The Cut, Score and Ignore buttons and the material](/docs/img/flow-layers.png)

| Layer | Colour | What the laser does |
| --- | --- | --- |
| **Cut** | Red | Cuts all the way through the material. Use it for the outside of a part and for holes. |
| **Score** | Blue | Marks a line on the surface without cutting through. Use it for decoration, text, and fold lines in card. |
| **Ignore** | Dark grey | Nothing. The line is saved with your file but never cut, scored or exported. Use it for notes, guide lines and measurements you want to keep. |

## Choose a layer

- **Before you draw**: click **Cut**, **Score** or **Ignore**. New shapes go on that layer.
- **After you draw**: select the shapes, then click the layer. They move onto it.

The **Cuts / Layers** panel on the right shows each layer's speed, power, passes and air assist (set by the material), and how many shapes are on it.

## In what order the laser works

The laser scores first, then cuts the holes, then cuts the outside of each part, so a part never drops out before its holes are cut. The server also allows for the [kerf](/docs/kerf-test/) by itself: cut parts come out the size you drew them.

## Tips

- Only a **closed** shape on the Cut layer drops out as a part. An open line on the Cut layer cuts a slit. See [Check open paths](/docs/check-open-paths/).
- Score lines do not need to be closed.
- Ignore shapes may sit off the bed; they never stop you sending.

Next: [Check your design](/docs/check-your-design/).
