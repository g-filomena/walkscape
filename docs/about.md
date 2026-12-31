# About *walkscape*

**walkscape** is developed by [Gabriele Filomena, Geographic Data Science Lab, University of Liverpool](https://www.liverpool.ac.uk/environmental-sciences/staff/gabriele-filomena/).

## Purpose

`walkscape` decides, street by street, which lines of OpenStreetMap describe where people walk: the drawn sidewalks where there are any, the road where there are none. It then measures along the network it has made: which street each edge belongs to, and how open that street is.

It builds on cityImage, OSMnx, GeoPandas and Shapely rather than replacing them. Downloads, spatial operations and the joining of lines into a network are theirs; the rules, the links they add and the report of every decision are walkscape's.

## Citing

If you use `walkscape` in your research, please cite it:

> Filomena, G. (2026). *walkscape: pedestrian networks from OpenStreetMap* (version 0.7.0) [Computer software]. https://github.com/g-filomena/walkscape

## Terms and conditions

The code is under [GPL-3.0-or-later](https://github.com/g-filomena/walkscape/blob/main/LICENSE). The networks are made from OpenStreetMap data, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License.
