[![Actions Status](https://github.com/g-filomena/walkscape/actions/workflows/tests.yml/badge.svg)](https://github.com/g-filomena/walkscape/actions)
[![PyPI version](https://img.shields.io/pypi/v/walkscape.svg)](https://pypi.org/project/walkscape/)
[![Documentation Status](https://img.shields.io/readthedocs/walkscape/latest?label=docs)](https://walkscape.readthedocs.io/en/latest/?badge=latest)
[![Status: in development](https://img.shields.io/badge/status-in%20development-orange.svg)](https://github.com/g-filomena/walkscape/blob/main/CHANGELOG.md)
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

**walkscape is in development**: the rules, the thresholds and the names of the columns may change
across versions. It is therefore recommended to indicate the version employed in any analysis.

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

## Selection of the lines

The extraction consists of the following steps:

1. The OpenStreetMap ways are split where they intersect, and all the roads, walkable or not, are grouped
   into streets, on the basis of their name, direction, distance and of the buildings between them.
2. The roads that are replaced by mapped lines are removed.
3. When a part of the network is disconnected as a result, the shortest lines that reconnect it are
   reinstated.
4. The lines where walking is not allowed are excluded.
5. The carriageways of roundabouts, the roads in the middle of junctions and short dead ends are removed.
6. The lines that were left without a connection are linked to the closest line in front of them, at a
   mapped crossing when one is available.

In step 2, each road is tested in the following order. The first rule whose conditions are met is applied,
and its name is stored in the column `removed_by`; when none is met, the road is kept.

| Rule | `removed_by` | The road is removed when |
|---|---|---|
| Tunnel | `tunnel` | it is in a tunnel and has no sidewalk tag of its own; tunnels up to 60 m are kept when they connect roads of the network |
| Confirmed tag | `tagged` | its tags indicate on which sides there is a sidewalk, and a walkway is mapped along at least half of each of them |
| Middle of the street | `main_carriageway` | it runs between other roads of the same street |
| Outer road | `side_road` | its street has a road in the middle, and a walkway is mapped along at least half of its outer side |
| Dual carriageway | `dual_carriageway` | its street has no road in the middle, and a walkway is mapped along at least half of its outer side |
| Any other road | `sides` | a sidewalk is mapped along at least 80 % of each side, or of one side when the other is tagged as having none |
| Walked on both sides | `walked_sides` | it can be followed on foot on both sides, along mapped walkways of any type |

For instance, in the following cross-sections `F` is a sidewalk, `C` a road in the middle of its street, `S`
an outer road, `R` a road in no street, and `x` indicates the lines that are removed:

```
Boulevard, sidewalks on both sides       F  -  S  -  C  -  C  -  S  -  F
                                               x     x     x     x

Boulevard, sidewalk on one side          F  -  S  -  C  -  C  -  S
                                               x     x     x

Ordinary street, sidewalks on both       F  -  R  -  F
sides                                          x

Ordinary street, sidewalk on one side    F  -  R
```

In the last case the road is kept, since it represents where people walk on the side without a sidewalk. The
[manual](https://walkscape.readthedocs.io/en/latest/osm_manual.html) describes all the rules, their
thresholds and the order in which they are applied.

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

The function returns two GeoDataFrames, projected to the local UTM zone unless a `crs` is passed. The user
can also pass the name of a city (`pedestrian_network_from_osm("Kraków, Poland")`), an address or a
polygon. The edges keep their OpenStreetMap tags and contain the following columns:

| Column | Description |
|---|---|
| `u`, `v`, `length` | the nodes connected by the edge, and its length in metres |
| `ped` | `yes` when the tags indicate that walking is allowed; `noEvidence` when they do not indicate the opposite |
| `removed_by`, `kept_by` | for a line that a rule removed or would exclude, the rule and the reason why it is in the network; for a link, how it was added |

The [Quickstart](https://walkscape.readthedocs.io/en/latest/quickstart.html) presents the options and the
other modules.

## Limitations

- The network depends on the completeness of OpenStreetMap. Where the sidewalks of a city are not
  mapped, its network mainly consists of roads; where crossings are missing, routes may be longer than
  they actually are.
- The network includes a small number of links that are not in OpenStreetMap, for example around
  roundabouts or between the end of a sidewalk and the closest line. These are identified by the column
  `kept_by`.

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
