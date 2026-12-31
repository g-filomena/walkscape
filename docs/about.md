# About *walkscape*

**walkscape** is developed by [Gabriele Filomena, Geographic Data Science Lab, University of Liverpool](https://www.liverpool.ac.uk/environmental-sciences/staff/gabriele-filomena/).

## Purpose

`walkscape` derives pedestrian networks from OpenStreetMap, by identifying the lines that represent where people walk in each street: the mapped sidewalks, where these are available, or the road centreline. It also associates the edges of the network with streets and street classes, and measures the openness of the streets.

It builds on GeoPandas, Shapely, OSMnx and cityImage. The download of the data, the spatial operations and the construction of nodes and edges are based on these libraries, whereas the rules, the links added to the network and the report of the rules applied to each line are implemented in walkscape.

## Citation

Filomena, G. (2026). *walkscape: pedestrian networks from OpenStreetMap* (version 0.7.0) [Computer software]. https://github.com/g-filomena/walkscape

## Terms and conditions

walkscape is distributed under the GNU General Public License v3.0 or later. The networks are derived from OpenStreetMap data, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License.
