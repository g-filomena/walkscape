"""Pedestrian network from OpenStreetMap: sidewalks and crossings where they are drawn, the road
where they are not. `pedestrian_network_from_osm` downloads and builds it; the rules are in
`walkscape.from_osm.sidewalks`, the tags and the pedestrian filter in `walkscape.from_osm._osm`.

Needs cityImage (`pip install walkscape[streets]`) for the download and the network."""

from ._osm import (
    buildings_from_osm,
    crossings_from_osm,
    highways_from_osm,
    pedestrian_status,
)
from .sidewalks import (
    pedestrian_network_from_osm,
    pedestrian_network_from_osm_features,
    pedestrian_osm_features,
    pedestrian_osm_status,
    split_at_junctions,
)

__all__ = [
    "buildings_from_osm",
    "crossings_from_osm",
    "highways_from_osm",
    "pedestrian_network_from_osm",
    "pedestrian_network_from_osm_features",
    "pedestrian_osm_features",
    "pedestrian_osm_status",
    "pedestrian_status",
    "split_at_junctions",
]
