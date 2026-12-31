# walkscape

[![Actions Status](https://github.com/g-filomena/walkscape/actions/workflows/tests.yml/badge.svg)](https://github.com/g-filomena/walkscape/actions)
[![PyPI](https://img.shields.io/pypi/v/walkscape.svg)](https://pypi.org/project/walkscape/)
[![Documentation Status](https://img.shields.io/readthedocs/walkscape/latest?label=docs)](https://walkscape.readthedocs.io/en/latest/?badge=latest)
[![License: GPL v3+](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](https://github.com/g-filomena/walkscape/blob/main/LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

**Pedestrian networks from OpenStreetMap that follow the sidewalks, not the roads.**

![The same streets twice: on the left every walkable line of OpenStreetMap, with a road centreline between each pair of sidewalks; on the right the walkscape network, where those centrelines are gone.](https://raw.githubusercontent.com/g-filomena/walkscape/main/docs/before_after.png)

*A part of Kraków. Nearly all of the 3.2 km of sidewalks, crossings and paths stay, and some that stopped
short are joined up; the road centrelines go from 2.3 to 1.0 km. Most of those left are streets where no
sidewalk is drawn.*

## Why

In OpenStreetMap a street can be one line, or many: a carriageway, its side roads, a sidewalk on each
side. Take every walkable line, and the same street is there two or three times. Take the roads only, and
the sidewalks somebody has mapped are lost.

`walkscape` decides street by street:

- **where the sidewalks are drawn**, they are the network, and the road they belong to goes;
- **where they are not**, the road stays, because it is the best description there is of where people walk;
- **every decision leaves a trace**: each line says which rule removed it, or why it was kept.

The rules hold for any city. Distances are in metres, and the ones that change from place to place, such as
how wide a street is, are read from the city's own data.

For the full documentation, see the [walkscape documentation](https://walkscape.readthedocs.io/en/latest/).

## Install

```bash
python -m pip install "walkscape[streets]"
```

Python 3.10 or later. The extra `streets` brings [`cityImage`](https://github.com/g-filomena/cityImage),
which downloads the data and joins the lines into a network. Leave it out only if you want
`street_corridors` or the isovists alone, or the rules on lines you already have.

## Quick start

```python
from walkscape.from_osm import pedestrian_network_from_osm

nodes, edges = pedestrian_network_from_osm(
    (50.0656, 19.9556), "distance_from_point", distance=700)

edges.to_file("network.gpkg", layer="edges")
nodes.to_file("network.gpkg", layer="nodes")
```

For a whole city, give its name: `pedestrian_network_from_osm("Kraków, Poland")`. An address
(`"distance_from_address"`) or a polygon (`"polygon"`) work too. The result is in the local UTM zone, in
metres, unless you pass a `crs`.

`nodes` and `edges` are GeoDataFrames. Every edge keeps its OpenStreetMap tags, and has:

| column | meaning |
|---|---|
| `u`, `v`, `length` | the nodes it joins, and its length in metres |
| `id`, `highway`, `footway`, `name`, … | the OpenStreetMap way it comes from, and its tags |
| `ped` | `yes`, the tags say people may walk there; `noEvidence`, nothing says they may not |
| `kept_by` | why the line is there although a rule or the filter would leave it out, or how it was added |

To find routes, make a graph of it. Use a `MultiGraph`: the two sidewalks of a street often join the same
two corners.

```python
import networkx as nx

graph = nx.from_pandas_edgelist(
    edges, "u", "v", edge_attr=["length", "highway"], create_using=nx.MultiGraph)
```

The network is not simplified. To drop pseudo-nodes and dead ends, use `clean_network` of `cityImage`.

## How it decides

1. Ways are cut where they meet, and **all** the roads, walkable or not, are grouped into streets.
2. A road goes when something drawn replaces it: its sidewalks, or the outer roads of its street.
3. If a part of the network is cut off, the shortest lines that join it again go back.
4. The lines where people may not walk are left out.
5. Roundabouts are walked round, and what is left in the middle of a junction goes, with the short dead
   ends.
6. Sidewalks and streets that now end in nothing are joined to the line in front, at a crossing if there
   is one on the map.

When in doubt, the road stays. The full hierarchy, with every rule, distance and example, is in the
**[manual](https://walkscape.readthedocs.io/en/latest/osm_manual.html)**.

### Asking why

`pedestrian_osm_status` returns every line, in the network or not, with what each step made of it:

```python
from walkscape.from_osm import (
    buildings_from_osm, crossings_from_osm, highways_from_osm, pedestrian_osm_status)

place = (50.0656, 19.9556)
highways = highways_from_osm(place, "distance_from_point", distance=700)
buildings = buildings_from_osm(place, "distance_from_point", distance=700)
crossings = crossings_from_osm(place, "distance_from_point", distance=700)

status = pedestrian_osm_status(highways, buildings, crossings=crossings)
status[["name", "highway", "in_network", "removed_by", "kept_by"]]
```

The same count, in pieces and kilometres for each rule, is in `edges.attrs["sidewalk_report"]`.

### Options

| option | default | what it does |
|---|---|---|
| `sidewalk_policy="centrelines"` | `"sidewalks"` | the opposite choice: one line per street, without the drawn sidewalks |
| `fill_sidewalks=True` | `False` | carries on the sidewalks that stop before the corner, only along residential roads tagged as having one on that side; the lines added are marked `kept_by="sidewalk_fill"` |
| `draw_sidewalks=True` | `False` | draws both sidewalks, and the crossings, of the residential streets that have them only in the tags (`sidewalk=both`), in the place of the road; the lines are deduced, and marked `kept_by="drawn_sidewalk"` and `"drawn_crossing"` |

The [others](https://walkscape.readthedocs.io/en/latest/osm_manual.html#11-parameters) are in the
manual.

## Streets and openness

Two modules work on the finished network.

**`walkscape.streets`** puts the pieces of a street back together. A boulevard, its side roads and their
sidewalks get one `street_id`, and a `street_class`: where the sidewalks have replaced a `primary` road,
`highway` says `footway` and `street_class` still says `primary`.

**`walkscape.isovists`** measures how open each street is, from what can be seen at points along it, and how
many corners hide what is beyond them.

```python
from walkscape.from_osm import pedestrian_network_from_osm_features
from walkscape.isovists import street_isovists
from walkscape.streets import label_streets

nodes, edges = pedestrian_network_from_osm_features(highways, buildings, crossings=crossings)
edges = label_streets(edges, highways, buildings)
edges = edges.join(street_isovists(edges, buildings))

main_streets = edges[edges["street_class"].isin(["primary", "secondary", "tertiary"])]
```

| from | columns |
|---|---|
| `label_streets` | `street_id`, `street_name`, `street_role`, `street_class` |
| `street_isovists` | `iso_points`, `iso_area_mean`, `iso_area_min`, `iso_compactness_mean`, `iso_occlusions_mean`, `iso_occlusivity_mean` |

## What to expect

- **The network is as good as the map.** Where a city has no sidewalks in OpenStreetMap, its network is made
  of roads. Where crossings are missing, routes are longer than on the ground.
- **Almost every line is in OpenStreetMap.** The few that are not are short links: round a roundabout, from
  the end of a sidewalk to the line in front, at a crossing marked only as a point. All are marked in
  `kept_by`.
- **It is an alpha.** Rules and column names can still change; the
  [changelog](https://github.com/g-filomena/walkscape/blob/main/CHANGELOG.md) says how.

## Contributing

Issues and suggestions are welcome, best of all with the `id` of the OpenStreetMap way that went wrong. See
[CONTRIBUTING](https://github.com/g-filomena/walkscape/blob/main/CONTRIBUTING.md). To run the tests:

```bash
git clone https://github.com/g-filomena/walkscape.git
cd walkscape
python -m pip install -e ".[streets,test]"
pytest
```

## Citing

If you use `walkscape` in your research, please cite it:

> Filomena, G. (2026). *walkscape: pedestrian networks from OpenStreetMap* (version 0.7.0) [Computer
> software]. https://github.com/g-filomena/walkscape

## License

The code is under [GPL-3.0-or-later](https://github.com/g-filomena/walkscape/blob/main/LICENSE). The networks
are made from OpenStreetMap data, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
available under the Open Database License: say so when you publish them.
