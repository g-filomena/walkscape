# Quickstart

This guide covers the main functions of `walkscape`: the extraction of a pedestrian network from
OpenStreetMap, the inspection of the rules applied to each line, and the computation of measures along
the network.

## Installation

```bash
pip install "walkscape[streets]"
```

`streets` adds cityImage, which is necessary to download the data and to build the network.

## Extracting a pedestrian network

```python
from walkscape.from_osm import pedestrian_network_from_osm

nodes, edges = pedestrian_network_from_osm(
    (50.0656, 19.9556), "distance_from_point", distance=700)

edges.to_file("network.gpkg", layer="edges")
nodes.to_file("network.gpkg", layer="nodes")
```

`pedestrian_network_from_osm` downloads the streets, the buildings and the crossings of the area and
returns two GeoDataFrames. The area can be indicated with a place name (e.g.
`pedestrian_network_from_osm("Kraków, Poland")`), an address (`"distance_from_address"`), a point
(`"distance_from_point"`) or a polygon (`"polygon"`). The network is projected to the local UTM zone,
unless a `crs` is passed.

The edges keep their OpenStreetMap tags and contain the following columns:

| Column | Description |
|---|---|
| `u`, `v`, `length` | the nodes connected by the edge, and its length in metres |
| `id`, `highway`, `footway`, `name`, … | the OpenStreetMap way from which the edge derives, and its tags |
| `ped` | `yes` when the tags indicate that walking is allowed; `noEvidence` when they do not indicate the opposite |
| `kept_by` | the reason why the line is in the network although a rule or the filter would exclude it, or how it was added |

The network can be converted into a NetworkX graph. One should use a `MultiGraph`, since the two
sidewalks of a street often connect the same pair of nodes.

```python
import networkx as nx

graph = nx.from_pandas_edgelist(
    edges, "u", "v", edge_attr=["length", "highway"], create_using=nx.MultiGraph)
```

The network is not simplified. Pseudo-nodes and dead ends can be removed with the function
`clean_network` of cityImage.

## Steps of the extraction

1. The OpenStreetMap ways are split where they intersect, and all the roads, walkable or not, are
   grouped into streets.
2. The roads that are replaced by mapped sidewalks, or by the outer roads of their street, are removed.
3. When a part of the network is disconnected as a result, the shortest lines that reconnect it are
   reinstated.
4. The lines where walking is not allowed are excluded.
5. The carriageways of roundabouts, the roads left in the middle of junctions and short dead ends are
   removed.
6. The sidewalks and the streets that were left without a connection are linked to the closest line in
   front of them, at a mapped crossing when one is available.

When neither the tags nor the geometries provide sufficient information, the road is kept. The rules,
the distances and the order in which they are applied are described in the [manual](osm_manual.md).

## Inspecting the rules applied

`pedestrian_osm_status` returns all the lines, whether they are included in the network or not, along
with the outcome of each step:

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

A summary, with the number of lines and the kilometres associated with each rule, is available in
`edges.attrs["sidewalk_report"]`.

## Options

| Option | Default | Description |
|---|---|---|
| `sidewalk_policy="centrelines"` | `"sidewalks"` | each street is represented by its centreline only, without the mapped sidewalks |
| `fill_sidewalks=True` | `False` | extends the sidewalks that end before a corner, along residential roads whose tags indicate a sidewalk on that side; the lines added are identified by `kept_by="sidewalk_fill"` |
| `draw_sidewalks=True` | `False` | replaces the residential streets whose sidewalks are only indicated by the tags (`sidewalk=both`) with a line on each side, and adds the crossings; these lines are deduced, and identified by `kept_by="drawn_sidewalk"` and `"drawn_crossing"` |

The other options are described in the [manual](osm_manual.md#11-parameters).

## Streets and openness

Two modules can be applied to the resulting network:

- `walkscape.streets` associates each edge with a street. The carriageways, the side roads and the
  sidewalks of a boulevard share the same `street_id`. The column `street_class` indicates the class of
  the street: when a `primary` road is replaced by its sidewalks, `highway` is `footway`, whereas
  `street_class` is still `primary`.
- `walkscape.isovists` measures the openness of each street, on the basis of the area that is visible
  from a set of points along it, and the number of corners that obstruct the view.

```python
from walkscape.from_osm import pedestrian_network_from_osm_features
from walkscape.isovists import street_isovists
from walkscape.streets import label_streets

nodes, edges = pedestrian_network_from_osm_features(highways, buildings, crossings=crossings)
edges = label_streets(edges, highways, buildings)
edges = edges.join(street_isovists(edges, buildings))

main_streets = edges[edges["street_class"].isin(["primary", "secondary", "tertiary"])]
```

| Function | Columns |
|---|---|
| `label_streets` | `street_id`, `street_name`, `street_role`, `street_class` |
| `street_isovists` | `iso_points`, `iso_area_mean`, `iso_area_min`, `iso_compactness_mean`, `iso_occlusions_mean`, `iso_occlusivity_mean` |

## Downloading from OpenStreetMap

The data are downloaded through OSMnx from the public Overpass servers, which are run by volunteers.
The user should run one download at a time and avoid repeating a query when the server is busy. For
more details, refer to the page
[Downloading from OpenStreetMap](https://cityimage.readthedocs.io/en/latest/osm_downloads.html) of the
cityImage documentation.
