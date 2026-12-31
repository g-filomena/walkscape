[![Actions Status](https://github.com/g-filomena/walkscape/actions/workflows/tests.yml/badge.svg)](https://github.com/g-filomena/walkscape/actions)
[![PyPI version](https://img.shields.io/pypi/v/walkscape.svg)](https://pypi.org/project/walkscape/)
[![Documentation Status](https://img.shields.io/readthedocs/walkscape/latest?label=docs)](https://walkscape.readthedocs.io/en/latest/?badge=latest)
[![License: GPL v3+](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](https://github.com/g-filomena/walkscape/blob/main/LICENSE)

# walkscape

**A tool for deriving pedestrian networks from OpenStreetMap, based on sidewalks rather than on road centrelines**

<img src="https://raw.githubusercontent.com/g-filomena/walkscape/main/docs/before_after.png" alt="Left: all the walkable lines of OpenStreetMap, with a road centreline between each pair of sidewalks. Right: the walkscape network, without those centrelines." width="100%">

*Part of Kraków. Left: all the walkable lines of OpenStreetMap. Right: the network obtained with
walkscape. Nearly all of the 3.2 km of sidewalks, crossings and paths are kept, whereas the road
centrelines decrease from 2.3 to 1.0 km; most of the remaining ones are streets where no sidewalk is
mapped.*

**walkscape** is a Python package that supports the extraction of pedestrian networks from
OpenStreetMap data, either provided by the user as GeoPandas GeoDataFrames or directly downloaded
through OSMnx.

In OpenStreetMap, a street can be represented by several parallel lines, namely a carriageway, its
side roads and the sidewalks on each side. When all the walkable lines are employed, the same street is
included two or three times in the network; when only the roads are employed, the sidewalks that have
been mapped are neglected. walkscape identifies, for each street, the lines that represent where people
walk.

For full documentation and examples, see the
[walkscape documentation](https://walkscape.readthedocs.io/en/latest/).

## What walkscape does

The functions implemented in walkscape enable:

- **Pedestrian networks**: the extraction of a network of sidewalks, crossings, paths and streets. Where
  the sidewalks of a street are mapped, they replace the road centreline; where they are not, the
  centreline is kept.
- **Streets**: the identification of the street to which each edge belongs, and of its class. The
  carriageways, the side roads and the sidewalks of a boulevard share the same identifier.
- **Openness**: the computation of isovists along each street, that is, of the area visible from a set of
  points and of the corners that obstruct the view.

Each line of the original data is associated with the rule that removed it, or with the reason why it
was kept. The thresholds that vary across cities, such as the width of a street or the distance between
a sidewalk and its road, are derived from the data of the city under analysis; the rules can therefore
be applied to any city.

## What it leaves to other libraries

- GeoPandas and Shapely: geometries, CRS, spatial joins and file IO;
- OSMnx: OpenStreetMap downloads;
- cityImage: the construction of nodes and edges from lines, and the cleaning of the network;
- NetworkX: graphs and their algorithms.

## Installation

```bash
pip install "walkscape[streets]"
```

The extra `streets` includes [cityImage](https://github.com/g-filomena/cityImage), which is necessary to
download the data and to build the network. The core install (`pip install walkscape`) only supports the
functions `street_corridors` and `street_isovists`, and the application of the rules to lines already
provided by the user.

For development:

```bash
pip install -e ".[streets,test,docs,dev]"
```

## Main API areas

- `walkscape.from_osm`: download of the OpenStreetMap data, extraction of the pedestrian network, and
  report of the rules applied to each line. *(extra: streets)*
- `walkscape.streets`: association of the edges with streets and street classes.
- `walkscape.isovists`: isovist measures along the streets.

## Minimal example

```python
from walkscape.from_osm import pedestrian_network_from_osm

nodes, edges = pedestrian_network_from_osm(
    (50.0656, 19.9556), "distance_from_point", distance=700)

edges.to_file("network.gpkg", layer="edges")
nodes.to_file("network.gpkg", layer="nodes")
```

The function returns two GeoDataFrames, projected to the local UTM zone unless a `crs` is passed. The
edges keep their OpenStreetMap tags. The user can also pass the name of a city
(`pedestrian_network_from_osm("Kraków, Poland")`), an address or a polygon. The
[Quickstart](https://walkscape.readthedocs.io/en/latest/quickstart.html) presents the options and the
other modules; the [manual](https://walkscape.readthedocs.io/en/latest/osm_manual.html) describes all
the rules.

## Limitations

- The network depends on the completeness of OpenStreetMap. Where the sidewalks of a city are not
  mapped, its network mainly consists of roads; where crossings are missing, routes may be longer than
  they actually are.
- The network includes a small number of links that are not in OpenStreetMap, for example around
  roundabouts or between the end of a sidewalk and the closest line. These are identified by the column
  `kept_by`.
- The package is at an alpha stage: rules and column names may change across versions.

## Development checks

```bash
ruff check walkscape tests
ruff format --check walkscape tests
pytest
python -m build
twine check dist/*
```

## Citation

Filomena, G. (2026). *walkscape: pedestrian networks from OpenStreetMap* (version 0.7.0) [Computer
software]. https://github.com/g-filomena/walkscape

## Changelog

See [CHANGELOG.md](https://github.com/g-filomena/walkscape/blob/main/CHANGELOG.md).

## License

walkscape is distributed under the GNU General Public License v3.0 or later. The networks are derived
from OpenStreetMap data, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
available under the Open Database License.
