"""Which street each edge of a pedestrian network belongs to.

A street in OSM is often several parallel ways: the carriageway of a boulevard
and its side roads, the two halves of a dual carriageway, a
pedestrian street and the arcades along it, a road and its separately mapped
sidewalks. Each is an edge of its own, so a quantity counted per edge (flows,
lighting) is split across them. `street_corridors` assigns each edge the
street it is part of, without changing the network; `label_streets` does it
for a network built by `walkscape.from_osm.sidewalks.pedestrian_network_from_osm_features`,
against the roads that network left out.

Where the sidewalks replace a carriageway its class goes with it: the network of
a ``primary`` boulevard is made of ``residential`` side roads and ``footway``
sidewalks. ``street_class`` gives it back to them.

Needs cityImage (`pip install walkscape[streets]`) for `label_streets` only.
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from .from_osm._osm import (
    WALKWAY_HIGHWAYS,
    _bearing_gap,
    _chord_bearings,
    _ensure_columns,
    _first_token,
    _line_geometries_only,
)
from .from_osm.sidewalks import LINKS

# The links added to the network, by ``kept_by``; not the ends of sidewalks carried on, which are
# sidewalks.
ADDED_LINKS = set(LINKS) - {"sidewalk_link", "sidewalk_fill", "drawn_sidewalk"}

# Road classes from the most to the least important, for telling a carriageway from the side road
# that runs beside it under the same name. ``*_link`` takes its parent's rank.
ROAD_RANKS = {
    "motorway": 0,
    "trunk": 1,
    "primary": 2,
    "secondary": 3,
    "tertiary": 4,
    "unclassified": 5,
    "residential": 5,
    "living_street": 6,
    "service": 7,
}

# Values of the ``street_role`` column written by :func:`street_corridors`.
STREET_ROLES = ("carriageway", "side_road", "pedestrian_street", "sidewalk", "crossing", "path")


def _name_key(value: Any) -> str | None:
    """Return a comparable form of an OSM ``name``: the first name, case and spacing folded."""
    if isinstance(value, (list, tuple)):
        value = value[0] if len(value) else None
    if not isinstance(value, str):
        return None
    key = " ".join(value.split()).casefold()
    return key or None


def _road_rank(highway: Any) -> int:
    token = _first_token(highway) or ""
    return ROAD_RANKS.get(token.removesuffix("_link"), len(ROAD_RANKS))


def _alongside(points: np.ndarray, lines: np.ndarray) -> np.ndarray:
    """True where a point's perpendicular foot falls inside the line, not at one of its ends."""
    along = shapely.line_locate_point(lines, points)
    return (along > 0.5) & (along < shapely.length(lines) - 0.5)


class _Components:
    """Union-find over positions ``0..n-1``; a component's root is its smallest position."""

    def __init__(self, n: int):
        self.parent = np.arange(n)

    def find(self, i: int) -> int:
        root = i
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[i] != root:
            self.parent[i], i = root, self.parent[i]
        return root

    def union(self, i: int, j: int) -> None:
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.parent[max(ri, rj)] = min(ri, rj)


def _class_order(highway: str) -> tuple[int, bool, str]:
    """Sort key from the highest class to the lowest; a ``*_link`` comes after its parent."""
    return _road_rank(highway), highway.endswith("_link"), highway


def _highest_beside(
    points: np.ndarray,
    street: np.ndarray,
    lines: np.ndarray,
    line_street: np.ndarray,
    rank: np.ndarray,
    reach: float,
) -> np.ndarray:
    """For each point of a street, the position of the highest-class line of that street within
    ``reach``, the nearest of them on equal rank; -1 where there is none."""
    best = np.full(len(points), -1)
    if not len(points) or not len(lines):
        return best
    p, c = shapely.STRtree(lines).query(points, predicate="dwithin", distance=reach)
    same = street[p] == line_street[c]
    p, c = p[same], c[same]
    order = np.lexsort((c, shapely.distance(points[p], lines[c]), rank[c], p))
    p, c = p[order], c[order]
    first = np.unique(p, return_index=True)[1]
    best[p[first]] = c[first]
    return best


def _unnamed_road_beside(
    sidewalks: np.ndarray,
    roads: np.ndarray,
    road_class: np.ndarray,
    max_offset: float,
    max_angle: float,
) -> list[str | None]:
    """The class of the unnamed road each sidewalk runs alongside, or None: parallel to one and
    within ``max_offset`` of it at one of the three points at which a sidewalk is tested against
    a street. The class is the one nearest at most of the points: the pieces an unnamed road is
    cut into count together."""
    found: list[str | None] = [None] * len(sidewalks)
    if not len(sidewalks) or not len(roads):
        return found
    tree = shapely.STRtree(roads)
    bearing, road_bearing = _chord_bearings(sidewalks), _chord_bearings(roads)
    votes: dict[int, dict[str, list[float]]] = {}
    for fraction in (0.25, 0.5, 0.75):
        points = shapely.line_interpolate_point(sidewalks, fraction, normalized=True)
        p, c = tree.query(points, predicate="dwithin", distance=max_offset)
        ok = (_bearing_gap(bearing[p], road_bearing[c]) <= max_angle) & _alongside(
            points[p], roads[c]
        )
        p, c = p[ok], c[ok]
        d = shapely.distance(points[p], roads[c])
        order = np.lexsort((c, d, p))
        p, c, d = p[order], c[order], d[order]
        for k in np.unique(p, return_index=True)[1]:
            votes.setdefault(int(p[k]), {}).setdefault(road_class[c[k]], []).append(float(d[k]))
    for i, by_class in votes.items():
        found[i] = min(by_class, key=lambda h: (-len(by_class[h]), np.mean(by_class[h]), h))
    return found


# ── public ────────────────────────────────────────────────────────────────────
def street_corridors(
    edges_gdf: gpd.GeoDataFrame,
    max_width: float = 40.0,
    max_gap: float = 250.0,
    max_offset: float = 25.0,
    max_angle: float = 20.0,
    reference_roads: gpd.GeoDataFrame | None = None,
) -> pd.DataFrame:
    """Group the edges of a network into the streets they belong to.

    - Named edges are one street when they share the name and come within ``max_gap`` of each
      other, which joins consecutive pieces, parallel ways, and the pieces either side of a
      square the street crosses. Two streets with one name in different places stay distinct.
    - An unnamed walkway joins the street it runs alongside: parallel (within ``max_angle``) to a
      member of that street and within ``max_offset`` of it, at two of the three points at a
      quarter, half and three quarters of its length; one suffices when it is tagged
      ``footway=sidewalk``. A crossing (``footway=crossing``) joins no street.
    - Unnamed roads, and walkways that join no street, have no street.

    ``street_class`` is the class of the street at each edge, an OSM ``highway`` value:

    - a sidewalk and a side road take the highest class (:data:`ROAD_RANKS`) among the roads of
      their street within ``max_width`` of the edge's midpoint, reference roads included; the
      nearest one on equal rank. Not the nearest of all, which on a boulevard is the side road,
      nor the highest of the whole street, whose class can change on the way. A side road of a
      higher class than those keeps its own;
    - a walkway of no street tagged ``footway=sidewalk`` that runs alongside an unnamed road, by
      the same test that joins one to a street, takes the class of that road (and still has no
      street);
    - every other edge has its own ``highway``: a crossing, a path, and a link that is not in OSM
      (:data:`ADDED_LINKS`), even where it runs beside a road.

    Nothing is removed: every edge keeps its row, and the network is left as it is.

    Parameters
    ----------
    edges_gdf
        Network edges in a projected CRS, with ``highway`` and, where present, ``name``,
        ``footway`` and ``kept_by`` columns.
    max_width
        Largest distance (CRS units), centreline to centreline, at which a road runs beside a
        higher-class road of its street as its side road; and from an edge's midpoint to the
        roads that give it its ``street_class``.
    max_gap
        Largest distance between two pieces of one street.
    max_offset
        Largest distance from an unnamed walkway to the street it runs alongside.
    max_angle
        Largest difference in bearing, in degrees, between two edges taken as parallel.
    reference_roads
        Roads that are not in the network, with ``highway`` and ``name``: typically those
        a pedestrian network leaves out, such as a carriageway tagged ``foot=no`` or one whose
        sidewalks replaced it. They take part in the streets as roads do, and get no row: the
        side roads of a boulevard whose central carriageway is not walkable are still its side
        roads, and the sidewalks of a removed carriageway still its sidewalks. An unnamed one
        is in no street, and only gives its ``street_class`` to the sidewalks beside it. Roads
        also in the network may be included. Reprojected to the CRS of ``edges_gdf``.

    Returns
    -------
    pandas.DataFrame
        Indexed like ``edges_gdf``, with ``street_id`` (nullable integer, numbered in the order
        streets first appear), ``street_name`` (the street's name, also on the unnamed walkways
        that joined it), ``street_role``, one of :data:`STREET_ROLES`: ``carriageway`` (a
        road), ``side_road`` (a road running beside a higher-class road of its street),
        ``pedestrian_street`` (a walkway of a street with no road), ``sidewalk`` (a walkway of a
        street with a road), ``crossing``, or ``path`` (a walkway in no street); and
        ``street_class``, the OSM ``highway`` value of the street at that edge.
    """
    if not isinstance(edges_gdf, gpd.GeoDataFrame):
        raise TypeError("edges_gdf must be a GeoDataFrame")
    if edges_gdf.crs is not None and edges_gdf.crs.is_geographic:
        raise ValueError("edges_gdf must be in a projected CRS: distances are in its units")

    gdf = _ensure_columns(edges_gdf, ["highway", "name", "footway", "kept_by"])
    n = len(gdf)
    names_column = list(gdf["name"])
    highways = list(gdf["highway"])
    geometries = np.asarray(gdf.geometry.values)
    footway = [_first_token(v) for v in gdf["footway"]]
    unnamed_lines, unnamed_highways = np.empty(0, dtype=object), []
    if reference_roads is not None and not reference_roads.empty:
        reference = _ensure_columns(reference_roads, ["highway", "name"])
        if edges_gdf.crs is not None:
            reference = reference.to_crs(edges_gdf.crs)
        reference = _line_geometries_only(reference[reference.geometry.notna()])
        has_name = np.array([_name_key(v) is not None for v in reference["name"]], dtype=bool)
        unnamed_lines = np.asarray(reference.geometry.values)[~has_name]
        unnamed_highways = list(reference["highway"][~has_name])
        reference = reference[has_name]
        names_column += list(reference["name"])
        highways += list(reference["highway"])
        geometries = np.concatenate([geometries, np.asarray(reference.geometry.values)])
        footway += [None] * len(reference)
    # Positions 0..n-1 are the edges, the rest reference roads.
    in_network = np.arange(len(geometries)) < n
    keys = np.array([_name_key(v) for v in names_column], dtype=object)
    named = np.array([k is not None for k in keys], dtype=bool)
    walkway = np.array([(_first_token(h) or "") in WALKWAY_HIGHWAYS for h in highways])
    crossing = walkway & np.array([f == "crossing" for f in footway], dtype=bool)
    tagged_sidewalk = np.array([f == "sidewalk" for f in footway], dtype=bool)
    rank = np.array([_road_rank(h) for h in highways])
    bearing = _chord_bearings(geometries)
    middle = shapely.line_interpolate_point(geometries, 0.5, normalized=True)
    tree = shapely.STRtree(geometries)

    member = named & ~crossing

    # Named ways: link the pieces of one name that come within max_gap of each other.
    components = _Components(len(geometries))
    by_name: dict[str, list[int]] = {}
    for i in np.flatnonzero(member):
        by_name.setdefault(keys[i], []).append(int(i))
    for positions in by_name.values():
        if len(positions) < 2:
            continue
        positions = np.asarray(positions)
        a, b = shapely.STRtree(geometries[positions]).query(
            geometries[positions], predicate="dwithin", distance=max_gap
        )
        for i, j in zip(positions[a[a < b]], positions[b[a < b]], strict=True):
            components.union(int(i), int(j))

    # A road running parallel to a higher-class road of its own name is a side road.
    road = member & ~walkway
    a, b = tree.query(geometries[:n], predicate="dwithin", distance=max_width)
    keep = road[a] & road[b] & (rank[b] < rank[a])
    a, b = a[keep], b[keep]
    same = keys[a] == keys[b]
    a, b = a[same], b[same]
    parallel = (_bearing_gap(bearing[a], bearing[b]) <= max_angle) & (
        _alongside(middle[a], geometries[b]) | _alongside(middle[b], geometries[a])
    )
    beside_higher = np.zeros(n, dtype=bool)
    beside_higher[a[parallel]] = True

    street = np.full(len(geometries), -1)
    for i in np.flatnonzero(member):
        street[i] = components.find(int(i))

    # Unnamed walkways: join the street they run alongside.
    loose = np.flatnonzero(in_network & walkway & ~named & ~crossing)
    votes: dict[int, dict[int, list[float]]] = {}
    for fraction in (0.25, 0.5, 0.75):
        points = shapely.line_interpolate_point(geometries[loose], fraction, normalized=True)
        p, c = tree.query(points, predicate="dwithin", distance=max_offset)
        on_street = member[c]
        p, c = p[on_street], c[on_street]
        ok = (_bearing_gap(bearing[loose[p]], bearing[c]) <= max_angle) & _alongside(
            points[p], geometries[c]
        )
        p, c = p[ok], c[ok]
        # The nearest street at this point, for each walkway.
        nearest: dict[int, tuple[float, int]] = {}
        for pi, ci, d in zip(p, c, shapely.distance(points[p], geometries[c]), strict=True):
            if pi not in nearest or d < nearest[pi][0]:
                nearest[int(pi)] = (float(d), int(street[ci]))
        for pi, (d, s) in nearest.items():
            votes.setdefault(pi, {}).setdefault(s, []).append(d)
    for pi, by_street in votes.items():
        i = loose[pi]
        s, dists = min(by_street.items(), key=lambda kv: (-len(kv[1]), np.mean(kv[1]), kv[0]))
        if len(dists) >= (1 if tagged_sidewalk[i] else 2):
            street[i] = s

    # Number the streets in order of first appearance among the edges, and name each after its
    # named members, edges before reference roads.
    ids: dict[int, int] = {}
    names: dict[int, Any] = {}
    has_road: set[int] = set()
    for i in np.flatnonzero(street[:n] >= 0):
        ids.setdefault(int(street[i]), len(ids))
    for i in np.flatnonzero(street >= 0):
        s = int(street[i])
        if s not in ids:
            continue
        if named[i]:
            names.setdefault(s, names_column[i])
        if not walkway[i]:
            has_road.add(s)

    whole_street, street = street, street[:n]
    roles = []
    for i in range(n):
        s = int(street[i])
        if crossing[i]:
            roles.append("crossing")
        elif not walkway[i]:
            roles.append("side_road" if beside_higher[i] else "carriageway")
        elif s < 0:
            roles.append("path")
        else:
            roles.append("sidewalk" if s in has_road else "pedestrian_street")

    # The class of the street at each edge: its own ``highway``, unless it is a sidewalk or a side
    # road and one of these gives it. A link that is not in OSM keeps its own.
    own = [_first_token(h) for h in highways]
    classes = own[:n]
    ranked = ~walkway & (rank < len(ROAD_RANKS))
    in_osm = np.array([_first_token(v) not in ADDED_LINKS for v in gdf["kept_by"]], dtype=bool)
    of_street = np.array([r in ("sidewalk", "side_road") for r in roles], dtype=bool)
    takes = np.flatnonzero(of_street & in_osm)
    giving = np.flatnonzero(ranked & (whole_street >= 0))
    best = _highest_beside(
        middle[takes],
        street[takes],
        geometries[giving],
        whole_street[giving],
        rank[giving],
        max_width,
    )
    for i, k in zip(takes[best >= 0], giving[best[best >= 0]], strict=True):
        classes[i] = own[k]

    in_no_street = np.array([r == "path" for r in roles], dtype=bool)
    alone = np.flatnonzero(in_no_street & tagged_sidewalk[:n] & in_osm)
    here = np.flatnonzero(ranked[:n] & ~named[:n])
    lines = np.concatenate([geometries[here], unnamed_lines])
    line_class = np.array(
        [own[i] for i in here] + [_first_token(h) for h in unnamed_highways], dtype=object
    )
    road_there = np.array([_road_rank(h) < len(ROAD_RANKS) for h in line_class], dtype=bool)
    beside = _unnamed_road_beside(
        geometries[alone], lines[road_there], line_class[road_there], max_offset, max_angle
    )
    for i, value in zip(alone, beside, strict=True):
        classes[i] = value or classes[i]

    return pd.DataFrame(
        {
            "street_id": pd.array(
                [ids[int(s)] if s >= 0 else pd.NA for s in street], dtype="Int64"
            ),
            "street_name": [names.get(int(s)) if s >= 0 else None for s in street],
            "street_role": roles,
            "street_class": classes,
        },
        index=gdf.index,
    )


def label_streets(
    edges_gdf: gpd.GeoDataFrame,
    highways_gdf: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    sidewalk_policy: str = "sidewalks",
    **kwargs: Any,
) -> gpd.GeoDataFrame:
    """Add to the edges of a pedestrian network the street each belongs to, and its class.

    The roads the network left out (a carriageway tagged ``foot=no``, one whose sidewalks replaced
    it) are passed to :func:`street_corridors` as ``reference_roads``. So the side roads of a
    boulevard whose central carriageway is not walkable are still side roads, the sidewalks of a
    removed carriageway still its sidewalks, and both have its class.

    Parameters
    ----------
    edges_gdf
        Edges from :func:`~walkscape.from_osm.pedestrian_network_from_osm_features`, or from
        :func:`~walkscape.from_osm.pedestrian_network_from_osm`.
    highways_gdf, buildings
        The OSM lines and buildings the network was made from.
    sidewalk_policy
        The policy the network was made with.
    **kwargs
        Options of :func:`street_corridors`.

    Returns
    -------
    geopandas.GeoDataFrame
        ``edges_gdf`` with ``street_id``, ``street_name``, ``street_role`` and ``street_class``.
    """
    from .from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(highways_gdf, buildings, sidewalk_policy)
    excluded = status.loc[~status["in_network"].to_numpy(), list(highways_gdf.columns)]
    excluded = _line_geometries_only(excluded[excluded.geometry.notna()])
    return edges_gdf.join(street_corridors(edges_gdf, reference_roads=excluded, **kwargs))
