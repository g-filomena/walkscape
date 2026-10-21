"""
Open-area handling for walk2graph (v0.6).

Problem: a medial axis / centerline of a *wide* pedestrian area (piazza, market,
monumental garden, especially with internal obstacles) is a meaningless web of
branches that injects spurious junctions into a routing graph.

General principle (the standard "routing across squares" approach): do NOT
skeletonise the interior of an open area. Instead connect its *access points*
(where the rest of the network reaches it) with the shortest walkable paths
inside the polygon.

This module is deliberately case-study agnostic. The only parameters are
physically meaningful, not dataset-tuned:
  - gap_tol     : max distance a neighbouring network element may sit from the
                  area boundary and still count as an entrance (≈ max street /
                  crossing width).
  - access_min_sep : merge entrances closer than this (avoid duplicate doors).
  - simplify_tol : boundary generalisation before the visibility graph.

Access detection works *across gaps* (neighbouring polygons need not share an
edge), because pedestrian datasets typically separate the area from its
sidewalks by the street/crossing width.
"""
from __future__ import annotations

import itertools

import networkx as nx
from shapely import covers, prepare
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points


# ─────────────────────────────────────────────────────────────────────────────
# Access points
# ─────────────────────────────────────────────────────────────────────────────

def access_points_across_gap(poly, neighbours, gap_tol: float = 7.0,
                             access_min_sep: float = 3.0) -> list[tuple]:
    """
    Access point = the point on `poly`'s boundary closest to each neighbouring
    network element that lies within `gap_tol`. Entrances closer than
    `access_min_sep` are merged.

    `neighbours` is an iterable of shapely geometries (other walkable
    components: corridors, rings, other areas). Returns a list of (x, y).
    """
    raw = []
    for nb in neighbours:
        if nb is None or nb.is_empty:
            continue
        if poly.distance(nb) > gap_tol:
            continue
        p, _ = nearest_points(poly.boundary, nb)
        raw.append((p.x, p.y))

    acc: list[tuple] = []
    for p in raw:
        if all(Point(p).distance(Point(q)) > access_min_sep for q in acc):
            acc.append(p)
    return acc


# ─────────────────────────────────────────────────────────────────────────────
# In-polygon shortest paths between access points (visibility graph)
# ─────────────────────────────────────────────────────────────────────────────

def _boundary_nodes(poly) -> list[tuple]:
    pts = list(poly.exterior.coords)[:-1]
    for r in poly.interiors:
        pts += list(r.coords)[:-1]
    return pts


def connect_open_area(poly, access_pts, simplify_tol: float = 1.0,
                      eps: float = 0.1, sparsify: bool = False) -> list:
    """
    Connect access points with shortest walkable paths inside `poly`.

    Builds a visibility graph over {access points ∪ simplified polygon
    vertices}; an edge exists when the straight segment stays within the
    polygon (so paths go straight where there is line of sight and bend around
    corners / internal obstacles only where necessary). Returns the union of
    LineString segments used by the access-to-access shortest paths.

    sparsify=True connects only "near" access pairs (a relative-neighbourhood
    style reduction) instead of all pairs, giving cleaner geometry on areas
    with many entrances. The router can still combine segments.
    """
    if access_pts is None or len(access_pts) < 2:
        return []

    polys = poly.simplify(simplify_tol).buffer(0)
    if polys.geom_type != "Polygon":
        polys = max(polys.geoms, key=lambda g: g.area)

    test = polys.buffer(eps)
    prepare(test)

    # Snap each access point onto the simplified boundary.
    acc_pts = [polys.exterior.interpolate(polys.exterior.project(Point(p)))
               for p in access_pts]
    coords = [(p.x, p.y) for p in acc_pts] + _boundary_nodes(polys)
    acc_idx = list(range(len(acc_pts)))

    G = nx.Graph()
    n = len(coords)
    for i in range(n):
        for j in range(i + 1, n):
            seg = LineString([coords[i], coords[j]])
            if covers(test, seg):
                G.add_edge(i, j, w=seg.length)

    if sparsify:
        pairs = _relative_neighbourhood_pairs(acc_idx, coords)
    else:
        pairs = itertools.combinations(acc_idx, 2)

    used: set[tuple] = set()
    for a, b in pairs:
        if a in G and b in G and nx.has_path(G, a, b):
            path = nx.shortest_path(G, a, b, weight="w")
            for u, v in zip(path[:-1], path[1:]):
                used.add(tuple(sorted((u, v))))

    return [LineString([coords[u], coords[v]]) for u, v in used]


def _relative_neighbourhood_pairs(acc_idx, coords):
    """Keep an access pair (a,b) only if no third access c is closer to both
    than a and b are to each other (relative neighbourhood graph). Sparse,
    connected, parameter-free."""
    import math

    def d(i, j):
        return math.dist(coords[i], coords[j])

    for a, b in itertools.combinations(acc_idx, 2):
        dab = d(a, b)
        if all(not (d(a, c) < dab and d(b, c) < dab)
               for c in acc_idx if c not in (a, b)):
            yield a, b
