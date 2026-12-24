# walkscape

`walkscape` builds **pedestrian networks from OpenStreetMap**, and measures along them.

| module | what it does |
|---|---|
| `walkscape.from_osm` | the network, with the drawn sidewalks instead of the road centrelines |
| `walkscape.streets` | the street each edge of a network belongs to, and its class |
| `walkscape.isovists` | how open each street is |

The rules work for any city: distances are in metres, and the width of a street is read from
the city's own data.

## Install

```bash
git clone https://github.com/g-filomena/walkscape.git
cd walkscape
python -m pip install -e ".[streets]"
```

Requires `geopandas`, `shapely>=2.0`, `networkx`, `numpy` and `pandas`. The extra `streets` adds
`cityImage` (≥ 3.0), which downloads the data and joins the lines into a network; without it only
`street_corridors` and the rules on lines already downloaded work.

## Modules

- **`walkscape.from_osm`** builds a pedestrian network from OSM.
  `pedestrian_network_from_osm(place)` downloads every `highway=*` of the area
  with all its tags, and its buildings (two roads with a building between them
  are not one street), and then:
  1. cuts the ways at junctions;
  2. groups **every** road, walkable or not, into streets and removes the
     centrelines that duplicate drawn sidewalks;
  3. keeps what the pedestrian filter says is walkable.

  The rules run before the filter, but only a walkway the filter keeps can
  stand for a road's sidewalk. When in doubt the most walkable representation
  stays: a road with nothing drawn beside it is kept, and so is an
  `unclassified` road with no tags (`ped="noEvidence"`).
  `sidewalk_policy="centrelines"` gives one line per street instead.
  `pedestrian_osm_status` returns every line with what each stage made of it,
  and the edges carry a report (`edges.attrs["sidewalk_report"]`).

  **How every line is decided, and in which order, is in the manual:
  [`docs/osm_manual.md`](https://github.com/g-filomena/walkscape/blob/main/docs/osm_manual.md).**
- **`walkscape.streets`** assigns each edge the street it belongs to:
  `street_corridors(edges)` adds `street_id`, `street_name`, `street_role` and
  `street_class`. A corso, its controviali and their sidewalks are one street; a
  crossing joins none. `label_streets(edges, highways, buildings)` does it for a
  network from `pedestrian_network_from_osm_features(highways, buildings)`,
  against the roads that network left out.

  `street_class` is the class of the street at each edge, an OSM `highway`
  value. Where the sidewalks replace the carriageway of a `primary` corso, the
  network has only its `residential` controviali and `footway` sidewalks:
  `highway` still says so, and `street_class` is `primary` on all of them.
  Crossings and links that are not in OSM keep their `highway`, so
  `edges[edges.street_class.isin(["primary", "secondary", "tertiary"])]` is the
  main streets, broken at the junctions.
- **`walkscape.isovists`**: `street_isovists(edges, buildings)` measures how
  open each street is, and how many corners along it hide what is beyond them.
  It takes isovists at points along the street (`cityImage.isovist_measures`
  on each).

```python
from walkscape.from_osm import (
    buildings_from_osm, highways_from_osm, pedestrian_network_from_osm_features)
from walkscape.isovists import street_isovists
from walkscape.streets import label_streets

highways = highways_from_osm("Torino, Italy", crs="EPSG:3003")
buildings = buildings_from_osm("Torino, Italy", crs="EPSG:3003")
nodes, edges = pedestrian_network_from_osm_features(highways, buildings)
print(edges.attrs["sidewalk_report"]["removed_by"])
edges = label_streets(edges, highways, buildings)
edges = edges.join(street_isovists(edges, buildings, num_workers=8))
```

## Tests

```bash
python -m pytest tests/
```

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
