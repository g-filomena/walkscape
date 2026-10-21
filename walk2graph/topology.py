"""
Build node/edge tables and NetworkX graph from linework.
Graph cleaning: spur removal and small component removal.
"""
from __future__ import annotations

import geopandas as gpd
import networkx as nx
import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import linemerge, substring


# ─────────────────────────────────────────────────────────────────────────────
# Node / edge tables
# ─────────────────────────────────────────────────────────────────────────────

class _UF:
    """Union-find over raw node indices (collapsing sub-threshold edges)."""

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


def _snap(xy: tuple, precision: float) -> tuple:
    s = 1.0 / precision
    return (round(xy[0] * s) / s, round(xy[1] * s) / s)


def _line_parts(geom):
    """Yield LineString parts from a (Multi)LineString / GeometryCollection."""
    if geom is None or geom.is_empty:
        return
    t = geom.geom_type
    if t == "LineString":
        yield geom
    elif t in ("MultiLineString", "GeometryCollection"):
        for g in geom.geoms:
            yield from _line_parts(g)


def build_node_edge_tables(
    linework: gpd.GeoDataFrame,
    node_precision: float = 0.05,
    min_edge_length: float = 0.5,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """
    Convert LineString GeoDataFrame → (nodes GDF, edges GDF).

    Endpoints are snapped to `node_precision` and deduplicated.

    Two rules here are load-bearing for connectivity:

    * Edges shorter than `min_edge_length` are **collapsed, not deleted** —
      their endpoints merge into one node (union-find, so a chain of slivers
      collapses to a single node). Deleting them instead tears the graph apart:
      noding a dense network leaves sub-metre fragments that *carry* real
      connections, and every stitch connector below the threshold was being
      discarded immediately after being added.
    * A closed ring is **split in half**, not discarded. It has one endpoint, so
      the `u == v` test would drop the whole loop and anything hanging off it.

    Vectorised over the geometry array: this is called repeatedly (every
    spur-pruning iteration), so a per-row Python loop dominated the runtime.
    """
    crs = getattr(linework, "crs", None)
    _empty_nodes = gpd.GeoDataFrame(
        columns=["node_id", "geometry"], geometry="geometry", crs=crs
    )
    _empty_edges = gpd.GeoDataFrame(
        columns=["edge_id", "u", "v", "length_m", "geometry"],
        geometry="geometry", crs=crs,
    )

    if linework is None or linework.empty:
        return _empty_nodes, _empty_edges

    geoms = np.asarray(linework.geometry.values, dtype=object)
    usable = (shapely.get_type_id(geoms) == 1) & ~shapely.is_empty(geoms)
    src = np.flatnonzero(usable)
    if src.size == 0:
        return _empty_nodes, _empty_edges
    geoms = geoms[src]

    grid = 1.0 / node_precision

    def _snap_arr(a):
        return np.round(a * grid) / grid

    def _ends(arr):
        p0, p1 = shapely.get_point(arr, 0), shapely.get_point(arr, -1)
        return (_snap_arr(shapely.get_x(p0)), _snap_arr(shapely.get_y(p0)),
                _snap_arr(shapely.get_x(p1)), _snap_arr(shapely.get_y(p1)))

    # ── closed rings: halve them so they become two ordinary edges ───────────
    x0, y0, x1, y1 = _ends(geoms)
    lengths = shapely.length(geoms)
    ring = (x0 == x1) & (y0 == y1)
    if ring.any():
        keep_open = ~ring
        parts, part_src = list(geoms[keep_open]), list(src[keep_open])
        for g, i, L in zip(geoms[ring], src[ring], lengths[ring]):
            if L >= 2 * min_edge_length:
                half = L / 2.0
                parts += [substring(g, 0.0, half), substring(g, half, L)]
                part_src += [i, i]
        if not parts:
            return _empty_nodes, _empty_edges
        geoms = np.asarray(parts, dtype=object)
        src = np.asarray(part_src, dtype=np.int64)
        x0, y0, x1, y1 = _ends(geoms)
        lengths = shapely.length(geoms)

    # ── raw nodes = unique snapped endpoints ─────────────────────────────────
    m = len(geoms)
    coords = np.vstack([np.column_stack([x0, y0]), np.column_stack([x1, y1])])
    uniq, inv = np.unique(coords, axis=0, return_inverse=True)
    inv = np.asarray(inv).ravel()
    u_raw, v_raw = inv[:m], inv[m:]

    # ── collapse sub-threshold edges into single nodes ───────────────────────
    short = lengths < min_edge_length
    uf = _UF(len(uniq))
    for a, b in zip(u_raw[short], v_raw[short]):
        uf.union(int(a), int(b))
    roots = np.fromiter((uf.find(i) for i in range(len(uniq))),
                        dtype=np.int64, count=len(uniq))
    _, cluster = np.unique(roots, return_inverse=True)
    cluster = np.asarray(cluster).ravel()

    size = np.bincount(cluster)
    cx = np.bincount(cluster, weights=uniq[:, 0]) / size
    cy = np.bincount(cluster, weights=uniq[:, 1]) / size

    u_cl, v_cl = cluster[u_raw], cluster[v_raw]
    keep = (~short) & (u_cl != v_cl)
    if not keep.any():
        return _empty_nodes, _empty_edges

    # ── renumber the nodes the surviving edges actually use ──────────────────
    u_cl, v_cl, geoms, lengths, src = (u_cl[keep], v_cl[keep], geoms[keep],
                                       lengths[keep], src[keep])
    used = np.unique(np.concatenate([u_cl, v_cl]))
    remap = np.full(len(size), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    u_f, v_f = remap[u_cl], remap[v_cl]

    # Pull every endpoint onto its node. The snapping has to be geometric as
    # well as topological: merge_degree2_edges — and anything else that
    # re-derives topology from coordinates — reads the geometry alone, so two
    # edges the node table calls incident but whose coordinates still differ
    # get torn apart again at the next rebuild. Rebuilt from the coordinate
    # array in one shot rather than per row.
    counts = shapely.get_num_coordinates(geoms)
    xy = shapely.get_coordinates(geoms)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]])
    last = np.cumsum(counts) - 1
    xy[first, 0], xy[first, 1] = cx[u_cl], cy[u_cl]
    xy[last, 0], xy[last, 1] = cx[v_cl], cy[v_cl]
    geoms = shapely.linestrings(xy, indices=np.repeat(np.arange(len(geoms)), counts))
    lengths = shapely.length(geoms)

    nodes = gpd.GeoDataFrame(
        {"node_id": np.arange(len(used), dtype=np.int64),
         "geometry": shapely.points(cx[used], cy[used])},
        geometry="geometry", crs=crs,
    )
    data = {
        "edge_id": np.arange(len(geoms), dtype=np.int64),
        "u": u_f, "v": v_f,
        "length_m": lengths.astype(float),
    }
    for col in ("_layer_key", "shape_type", "skeleton_method"):
        if col in linework.columns:
            data[col] = linework[col].to_numpy()[src]
    data["geometry"] = geoms
    edges = gpd.GeoDataFrame(data, geometry="geometry", crs=crs)
    return nodes, edges


# ─────────────────────────────────────────────────────────────────────────────
# NetworkX graph
# ─────────────────────────────────────────────────────────────────────────────

def to_networkx(nodes: gpd.GeoDataFrame, edges: gpd.GeoDataFrame) -> nx.Graph:
    G: nx.Graph = nx.Graph()
    if nodes is not None and not nodes.empty:
        pts = nodes.geometry.values
        G.add_nodes_from(
            (int(n), {"x": float(x), "y": float(y)})
            for n, x, y in zip(nodes["node_id"].to_numpy(),
                               shapely.get_x(pts), shapely.get_y(pts))
        )
    if edges is not None and not edges.empty:
        G.add_edges_from(
            (int(u), int(v), {"edge_id": int(e), "length": float(L)})
            for u, v, e, L in zip(edges["u"].to_numpy(), edges["v"].to_numpy(),
                                  edges["edge_id"].to_numpy(),
                                  edges["length_m"].to_numpy())
        )
    return G


# ─────────────────────────────────────────────────────────────────────────────
# Graph cleaning
# ─────────────────────────────────────────────────────────────────────────────

def prune_short_spurs(
    edges: gpd.GeoDataFrame,
    spur_length: float,
    node_precision: float = 0.05,
    min_edge_length: float = 0.5,
) -> gpd.GeoDataFrame:
    """
    Iteratively remove dead-end edges (degree-1 node) shorter than spur_length.
    Stops when no more spurs are found.
    """
    if edges is None or edges.empty:
        return edges

    for _ in range(30):
        nodes, current = build_node_edge_tables(edges, node_precision, min_edge_length)
        if current.empty:
            break
        u = current["u"].to_numpy()
        v = current["v"].to_numpy()
        deg = np.bincount(np.concatenate([u, v]), minlength=len(nodes))
        spur = ((current["length_m"].to_numpy() < spur_length)
                & ((deg[u] == 1) | (deg[v] == 1)))
        if not spur.any():
            break
        edges = current.loc[~spur].copy()

    return edges


def consolidate_junctions(
    edges: gpd.GeoDataFrame,
    merge_dist: float,
    node_precision: float = 0.05,
    min_edge_length: float = 0.5,
) -> gpd.GeoDataFrame:
    """Collapse the knot of nodes a medial axis leaves at a junction.

    A kerb corner is a rounded bulge, and the medial axis of a bulge is not a
    point but a little delta: three or four branches meeting in two or three
    nodes a metre or so apart, plus wherever a crossing lands on the footway.
    Topologically that is one junction, and every consumer -- routing,
    centrality, any node count -- should see one node.

    An edge is contracted only when it is shorter than `merge_dist` **and both
    of its endpoints are already junctions** (degree >= 3). That is what makes
    the tolerance safe at kerb-corner scale: contraction can only ever merge
    two nodes that an edge already joins, so it cannot invent a link between
    two sidewalks running past each other, which is what merging every pair of
    nodes within a radius would do. A short edge hanging off a junction into a
    dead end is a spur, not a junction, and is left to `prune_short_spurs`; a
    short edge between two degree-2 nodes is a corridor and is left to
    `merge_degree2_edges`.

    The endpoints are moved onto the merged position, not just relabelled, for
    the same reason the sub-threshold collapse in `build_node_edge_tables` is
    geometric: the next rebuild re-derives topology from coordinates.

    Returns linework; the caller rebuilds the tables.
    """
    if edges is None or edges.empty or merge_dist <= 0:
        return edges

    nodes, cur = build_node_edge_tables(edges, node_precision, min_edge_length)
    if cur.empty:
        return edges

    u = cur["u"].to_numpy()
    v = cur["v"].to_numpy()
    deg = np.bincount(np.concatenate([u, v]), minlength=len(nodes))
    short = cur["length_m"].to_numpy() < merge_dist
    mergeable = short & (deg[u] >= 3) & (deg[v] >= 3)
    if not mergeable.any():
        return cur

    uf = _UF(len(nodes))
    for a, b in zip(u[mergeable], v[mergeable]):
        uf.union(int(a), int(b))
    root = np.fromiter((uf.find(i) for i in range(len(nodes))),
                       dtype=np.int64, count=len(nodes))
    _, cluster = np.unique(root, return_inverse=True)
    cluster = np.asarray(cluster).ravel()

    xy = shapely.get_coordinates(np.asarray(nodes.geometry.values, dtype=object))
    size = np.bincount(cluster)
    cx = np.bincount(cluster, weights=xy[:, 0]) / size
    cy = np.bincount(cluster, weights=xy[:, 1]) / size

    u_cl, v_cl = cluster[u], cluster[v]
    keep = u_cl != v_cl                      # inside a cluster: contracted away
    geoms = np.asarray(cur.geometry.values, dtype=object)[keep]
    u_cl, v_cl = u_cl[keep], v_cl[keep]
    if not len(geoms):
        return cur

    counts = shapely.get_num_coordinates(geoms)
    coords = shapely.get_coordinates(geoms)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]])
    last = np.cumsum(counts) - 1
    coords[first, 0], coords[first, 1] = cx[u_cl], cy[u_cl]
    coords[last, 0], coords[last, 1] = cx[v_cl], cy[v_cl]
    moved = shapely.linestrings(
        coords, indices=np.repeat(np.arange(len(geoms)), counts))

    out = cur.loc[keep].copy()
    out["geometry"] = moved
    return gpd.GeoDataFrame(out, geometry="geometry", crs=getattr(edges, "crs", None))


def merge_degree2_edges(
    edges: gpd.GeoDataFrame,
    node_precision: float = 0.05,
    min_edge_length: float = 0.5,
) -> gpd.GeoDataFrame:
    """
    Collapse chains of degree-2 nodes into single edges.

    Endpoints are snapped to `node_precision` so contiguous edges share exact
    coordinates, then shapely.linemerge joins runs that meet at exactly two
    line-ends (degree 2) and stops at junctions (degree >= 3) and dead-ends.
    Interior vertices are preserved, so geometry and length are unchanged; only
    the redundant degree-2 nodes (e.g. left behind where a spur was pruned from
    a 3-way junction) disappear.

    Returns a geometry-only LineString GeoDataFrame; the caller rebuilds the
    node/edge tables to recover u/v/length and (where they still apply) the
    passthrough columns.
    """
    if edges is None or edges.empty:
        return edges

    crs = getattr(edges, "crs", None)
    snapped = []
    for geom in edges.geometry:
        if geom is None or geom.is_empty or geom.geom_type != "LineString":
            continue
        coords = list(geom.coords)
        coords[0] = _snap(coords[0], node_precision)
        coords[-1] = _snap(coords[-1], node_precision)
        ls = LineString(coords)
        if ls.length > 1e-9:
            snapped.append(ls)

    if not snapped:
        return edges

    merged = linemerge(snapped)
    parts = [g for g in _line_parts(merged) if g.length >= min_edge_length]
    if not parts:
        return edges

    return gpd.GeoDataFrame(
        {"geometry": parts}, geometry="geometry", crs=crs
    ).reset_index(drop=True)


def remove_small_components(
    nodes: gpd.GeoDataFrame,
    edges: gpd.GeoDataFrame,
    min_component_length: float,
    min_component_edges: int = 1,
    node_precision: float = 0.05,
    min_edge_length: float = 0.5,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Drop connected components whose total edge length < min_component_length."""
    if edges is None or edges.empty:
        return nodes, edges

    G = to_networkx(nodes, edges)
    keep_nodes: set[int] = set()

    for component in nx.connected_components(G):
        sg = G.subgraph(component)
        total = sum(d.get("length", 0.0) for _, _, d in sg.edges(data=True))
        if total >= min_component_length and sg.number_of_edges() >= min_component_edges:
            keep_nodes.update(component)

    crs = getattr(edges, "crs", None)
    if not keep_nodes:
        return (
            gpd.GeoDataFrame(columns=nodes.columns, geometry="geometry", crs=crs),
            gpd.GeoDataFrame(columns=edges.columns, geometry="geometry", crs=crs),
        )

    kept_edges = edges[edges["u"].isin(keep_nodes) & edges["v"].isin(keep_nodes)].copy()
    kept_nodes = nodes[nodes["node_id"].isin(keep_nodes)].copy()
    return kept_nodes, kept_edges


# ─────────────────────────────────────────────────────────────────────────────
# Provenance
# ─────────────────────────────────────────────────────────────────────────────

def attach_source_tags(
    edges: gpd.GeoDataFrame,
    source: gpd.GeoDataFrame,
    columns: tuple[str, ...] = ("_layer_key", "shape_type", "skeleton_method"),
    max_distance: float | None = 2.0,
) -> gpd.GeoDataFrame:
    """Carry the skeleton's QA/provenance tags onto the cleaned edges.

    Stitching (unary_union → linemerge) and the degree-2 merge are geometry-only
    operations, so every per-line attribute is lost by the time the final edge
    table exists — which is why the tags only survived on `03_skeleton_linework`.
    Rather than thread attributes through noding, each finished edge is matched
    back to the nearest skeleton line at its **midpoint** (a midpoint is
    unambiguous, where an endpoint sits on a junction between differently-tagged
    lines). Edges further than `max_distance` from any skeleton line — the stitch
    connectors, which correspond to no input line — are left unset.

    Gives the final graph `skeleton_method`, `shape_type` and the source layer,
    so an edge can be told to be a crossing rather than a sidewalk.
    """
    if edges is None or edges.empty or source is None or source.empty:
        return edges

    cols = [c for c in columns if c in source.columns]
    if not cols:
        return edges

    src_geom = np.asarray(source.geometry.values, dtype=object)
    probes = shapely.line_interpolate_point(
        np.asarray(edges.geometry.values, dtype=object), 0.5, normalized=True
    )
    nearest = shapely.STRtree(src_geom).nearest(probes)
    dist = shapely.distance(probes, src_geom[nearest])
    out_of_range = (dist > max_distance) if max_distance is not None else None

    edges = edges.copy()
    for col in cols:
        vals = source[col].to_numpy()[nearest]
        if out_of_range is not None:
            vals = np.where(out_of_range, None, vals)
        edges[col] = vals
    return edges
