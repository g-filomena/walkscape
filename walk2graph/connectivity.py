"""
Network stitching for walk2graph (v0.6) — the connectivity layer.

After skeletonisation every component yields its own centerline(s), but
neighbouring components meet *across small gaps* (street/crossing width), and
crossings meet sidewalks as T-junctions (an endpoint lands on the middle of
another line). Plain endpoint deduplication can't fix either, so the raw graph
shatters into thousands of tiny disconnected components.

This module stitches the linework into a single connected network:

  1. Endpoint snapping  — cluster line endpoints within `node_snap` and move
     each to the cluster representative, so near-coincident ends become one node.
  2. T-junction bridging — for every still-dangling endpoint, if another line
     passes within `bridge_tol`, add a short connector to its nearest point.
  3. Noding             — unary_union splits all lines at every intersection;
     linemerge re-joins degree-2 runs into clean edges.
  4. Component bridging — steps 1-2 only ever act on line *endpoints*, so a
     component whose closest approach to the network is mid-span (the middle of
     one line running past the middle of another) stays disconnected however
     small the gap. This step links the remaining components nearest-point to
     nearest-point and re-nodes, splitting both lines at the contact.

Parameters are physical (sub-sidewalk-width), so they transfer across cities.
Output is a LineString GeoDataFrame ready for topology.build_node_edge_tables.
"""
from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import linemerge, unary_union


# ── union-find ───────────────────────────────────────────────────────────────
class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _explode(geom):
    if geom is None or geom.is_empty:
        return
    if geom.geom_type == "LineString":
        yield geom
    elif geom.geom_type in ("MultiLineString", "GeometryCollection"):
        for g in geom.geoms:
            yield from _explode(g)


def snap_endpoints(lines: list, node_snap: float) -> list:
    """Cluster endpoints within `node_snap`; rewrite each line's ends to the
    cluster representative (mean position)."""
    if not lines:
        return []

    n = len(lines)
    xy = np.empty((2 * n, 2))
    for i, ln in enumerate(lines):
        c = ln.coords
        xy[i] = c[0]
        xy[i + n] = c[-1]

    pts = shapely.points(xy)
    src, tgt = shapely.STRtree(pts).query(pts, predicate="dwithin",
                                          distance=node_snap)
    uf = _UF(2 * n)
    for a, b in zip(src.tolist(), tgt.tolist()):
        if a < b:
            uf.union(a, b)

    root = np.fromiter((uf.find(i) for i in range(2 * n)),
                       dtype=np.int64, count=2 * n)
    _, cluster = np.unique(root, return_inverse=True)
    cluster = np.asarray(cluster).ravel()
    size = np.bincount(cluster)
    rep = np.column_stack([
        np.bincount(cluster, weights=xy[:, 0]) / size,
        np.bincount(cluster, weights=xy[:, 1]) / size,
    ])

    starts, ends = rep[cluster[:n]], rep[cluster[n:]]
    out = []
    for i, ln in enumerate(lines):
        coords = list(ln.coords)
        coords[0] = (starts[i, 0], starts[i, 1])
        coords[-1] = (ends[i, 0], ends[i, 1])
        ls = LineString(coords)
        if ls.length > 1e-9:
            out.append(ls)
    return out


def bridge_tjunctions(lines: list, bridge_tol: float) -> list:
    """Add a short connector from every dangling endpoint to the nearest point
    on a non-incident line within `bridge_tol` (creates the T contact that
    noding then splits)."""
    if not lines:
        return lines

    from collections import Counter

    # endpoint degree (how many line-ends share this coordinate)
    deg = Counter()
    for ln in lines:
        c = ln.coords
        deg[c[0]] += 1
        deg[c[-1]] += 1

    ends, owner = [], []
    for li, ln in enumerate(lines):
        c = ln.coords
        for end in (c[0], c[-1]):
            if deg[end] == 1:          # still dangling
                ends.append(end)
                owner.append(li)
    if not ends:
        return lines

    arr = np.asarray(lines, dtype=object)
    pts = shapely.points(np.asarray(ends, dtype=float))
    owner = np.asarray(owner)

    # One batched query + one vectorised shortest_line, then the nearest
    # target per endpoint — the per-endpoint Python search over candidates was
    # the slowest part of stitching on a full-city run.
    ei, li = shapely.STRtree(arr).query(pts, predicate="dwithin",
                                        distance=bridge_tol)
    ok = owner[ei] != li
    ei, li = ei[ok], li[ok]
    if ei.size == 0:
        return lines

    seg = shapely.shortest_line(pts[ei], arr[li])
    d = shapely.length(seg)
    ok = d > 1e-9
    ei, seg, d = ei[ok], seg[ok], d[ok]
    if ei.size == 0:
        return lines

    order = np.lexsort((d, ei))
    ei, seg = ei[order], seg[order]
    best = np.flatnonzero(np.diff(ei, prepend=-1))
    return list(lines) + list(seg[best])


# Two lines can pass within a fraction of a nanometre of each other without
# intersecting: at Gauss-Boaga magnitudes (x ~ 1.4e6 m) one double-precision ulp
# is ~2.3e-10 m, so `shortest_line` reports a gap that no connector could
# represent -- a LineString that short does not survive `unary_union`. Below this
# threshold we weld the two lines onto a shared coordinate instead of bridging
# them. 1 mm is far below `snap_precision`, so the weld moves nothing physical.
_WELD_EPS = 1e-3


def _weld(line: LineString, xy: tuple) -> LineString:
    """Return `line` with `xy` present exactly as one of its coordinates.

    Noding joins two lines only where they genuinely share a point, so for a
    sub-millimetre near-miss the fix is to give both lines the *same* coordinate
    rather than to bridge them with a degenerate connector.
    """
    coords = list(line.coords)
    d = line.project(shapely.Point(xy))
    if d <= 0.0:
        coords[0] = xy
    elif d >= line.length:
        coords[-1] = xy
    else:
        run = 0.0
        for i in range(len(coords) - 1):
            seg = math.dist(coords[i], coords[i + 1])
            if run + seg >= d:
                coords.insert(i + 1, xy)
                break
            run += seg
        else:                       # pragma: no cover - `d < length` guarantees a hit
            coords[-1] = xy
    out = [coords[0]]
    for c in coords[1:]:
        if c != out[-1]:            # the insertion can duplicate a vertex
            out.append(c)
    return LineString(out) if len(out) > 1 else line


def _component_labels(lines: list, node_precision: float) -> np.ndarray:
    """Label the connected components of `lines`, using the same definition of
    "connected" as topology.build_node_edge_tables: two lines are adjacent when
    they share an endpoint snapped to `node_precision`."""
    uf = _UF(len(lines))
    first_at: dict[tuple, int] = {}
    s = 1.0 / node_precision
    for i, ln in enumerate(lines):
        c = ln.coords
        for xy in (c[0], c[-1]):
            key = (round(xy[0] * s) / s, round(xy[1] * s) / s)
            if key in first_at:
                uf.union(i, first_at[key])
            else:
                first_at[key] = i
    return np.array([uf.find(i) for i in range(len(lines))])


def _bridge_components(lines: list, max_gap: float,
                       node_precision: float = 0.05) -> tuple[list, int]:
    """Link the still-disconnected components with their shortest connector.

    Endpoint snapping and T-junction bridging both fire from a line *end*, so
    they cannot join two lines that run past each other mid-span — the dominant
    remaining failure mode (in Turin, a 2.4 km component sitting 1.2 m from the
    network, its nearest own node 96 m away). This pass works nearest-point to
    nearest-point, so neither side needs an endpoint there; the subsequent
    re-noding splits both lines at the contact.

    A connector is added only when it *merges two different components*
    (a Kruskal minimum spanning forest over components, shortest gaps first).
    That is what makes `max_gap` safe to set at street width: a link is never
    added between two parts of the network that are already connected, so this
    cannot create the false shortcuts between parallel sidewalks that simply
    raising `node_snap` / `bridge_tol` would. At most (#components - 1) links
    are added, each the shortest available for the component it joins.
    """
    if max_gap <= 0 or len(lines) < 2:
        return lines, 0

    labels = _component_labels(lines, node_precision)
    uniq, counts = np.unique(labels, return_counts=True)
    if len(uniq) < 2:
        return lines, 0

    arr = np.asarray(lines, dtype=object)
    tree = shapely.STRtree(arr)

    # Only lines outside the largest component can *start* a merge, which keeps
    # the candidate set small in dense networks (the main component is most of
    # the network, and main-to-main pairs are same-component anyway).
    main_label = uniq[np.argmax(counts)]
    src = np.flatnonzero(labels != main_label)
    if src.size == 0:
        return lines, 0

    si, ti = tree.query(arr[src], predicate="dwithin", distance=max_gap)
    si = src[si]
    keep = labels[si] != labels[ti]
    si, ti = si[keep], ti[keep]
    if si.size == 0:
        return lines, 0

    connectors = shapely.shortest_line(arr[si], arr[ti])
    gaps = shapely.length(connectors)

    # Kruskal: shortest gaps first, keep a link only if it merges components.
    uf = _UF(len(lines))
    first_at: dict[int, int] = {}
    for i, lab in enumerate(labels):
        lab = int(lab)
        if lab in first_at:
            uf.union(i, first_at[lab])
        else:
            first_at[lab] = i

    out = list(lines)
    added = []
    merges = 0
    for k in np.argsort(gaps, kind="stable"):
        i, j = int(si[k]), int(ti[k])
        if uf.find(i) == uf.find(j):
            continue
        uf.union(i, j)
        merges += 1
        if gaps[k] >= _WELD_EPS:
            added.append(connectors[k])
        elif not shapely.intersects(out[i], out[j]):
            # A near-miss too small to bridge: a connector this short would not
            # survive `unary_union`, and the gap being ~0 does *not* imply the
            # lines touch, so re-noding alone would never join them. Weld both
            # onto one shared coordinate (the same `pt` for each, otherwise they
            # still differ by the original gap) so that noding can see them.
            pt = tuple(connectors[k].coords[0])
            out[i] = _weld(out[i], pt)
            out[j] = _weld(out[j], pt)
        # else: the lines genuinely intersect; `unary_union` will node them.

    return out + added, merges


def bridge_components(lines: list, max_gap: float,
                      node_precision: float = 0.05) -> list:
    """Public wrapper: see _bridge_components. Returns the linework only."""
    return _bridge_components(lines, max_gap, node_precision)[0]


def stitch_network(
    linework: gpd.GeoDataFrame,
    node_snap: float = 1.0,
    bridge_tol: float = 2.0,
    component_gap: float = 0.0,
    node_precision: float = 0.05,
) -> gpd.GeoDataFrame:
    """Full stitch: snap endpoints, bridge T-junctions, node and merge, then
    link any components that remain within `component_gap` of each other
    (0 disables that final pass).
    Returns a clean LineString GeoDataFrame."""
    crs = getattr(linework, "crs", None)
    lines = [g for g in linework.geometry
             if g is not None and not g.is_empty and g.geom_type == "LineString"]
    if not lines:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs=crs)

    lines = snap_endpoints(lines, node_snap)
    lines = bridge_tjunctions(lines, bridge_tol)

    noded = unary_union(lines)        # splits at every intersection
    merged = linemerge(noded)         # re-join degree-2 runs
    parts = list(_explode(merged))

    if component_gap > 0:
        bridged, merges = _bridge_components(parts, component_gap, node_precision)
        if merges:
            # Re-node so each connector splits the two lines it lands on.
            parts = list(_explode(linemerge(unary_union(bridged))))

    return gpd.GeoDataFrame(
        {"geometry": parts}, geometry="geometry", crs=crs
    ).reset_index(drop=True)


def repair_connectivity(
    linework: gpd.GeoDataFrame,
    max_gap: float,
    node_precision: float = 0.05,
    max_passes: int = 3,
) -> gpd.GeoDataFrame:
    """Repeatedly link remaining components, re-noding after each pass.

    Runs on the *cleaned* linework, where the final topology is known. One pass
    is not enough: re-noding a connector, splitting a closed ring and pruning a
    spur all change which components exist, so a pass can expose pairs the
    previous one could not see. Stops as soon as a pass adds nothing.
    """
    crs = getattr(linework, "crs", None)
    if linework is None or linework.empty or max_gap <= 0:
        return linework

    parts = [g for g in linework.geometry
             if g is not None and not g.is_empty and g.geom_type == "LineString"]
    if not parts:
        return linework

    n_comp = len(np.unique(_component_labels(parts, node_precision)))
    for _ in range(max_passes):
        bridged, merges = _bridge_components(parts, max_gap, node_precision)
        if not merges:
            break
        parts = list(_explode(linemerge(unary_union(bridged))))
        # Stop on *achieved* progress, not on intended merges. `merges` counts
        # the pairs the spanning forest chose, but a pair it cannot physically
        # join would be chosen again on every pass, so trusting it turns the
        # loop into a livelock that burns `max_passes` and reports success.
        after = len(np.unique(_component_labels(parts, node_precision)))
        if after >= n_comp:
            break
        n_comp = after

    return gpd.GeoDataFrame(
        {"geometry": parts}, geometry="geometry", crs=crs
    ).reset_index(drop=True)
