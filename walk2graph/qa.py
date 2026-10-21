"""
Geometric quality audit for a built walk2graph network.

Connectivity is easy to check (count components, measure the gap to the main
one) and the pipeline already does. The failures that actually matter are the
ones you only see by *looking* at the result: a centerline that cuts across a
street, a staircased corridor, two parallel lines where there is one sidewalk,
a junction exploded into a knot of nodes. This module turns each of those into
a number, so a run can be judged without opening QGIS, and flags the specific
edges responsible so that opening QGIS goes straight to the problem.

The organising idea is that every check is a *physical* statement about a
pedestrian network, not a tuning knob:

  off_surface   an edge outside the walkable polygons is wrong by definition --
                this is the check that catches false shortcuts across a street,
                open-area webbing, and stitch connectors that leap a building
  zigzag        a real sidewalk does not turn 200 degrees per metre; that is
                skeleton noise or raster staircasing
  detour        a centerline much longer than the chord it spans is looping
  duplicate     two long, non-adjacent, near-parallel edges mean one sidewalk
                got two centerlines
  clutter       many nodes inside a couple of metres is stitching residue
  dead_end      a spur that survived pruning

`audit()` returns a QAReport: `.metrics` (scalars, for tracking across runs) and
`.flags` (a GeoDataFrame of the offending features, ready to export as a GPKG
layer). Thresholds are arguments with physical defaults, not magic numbers.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely


# ── helpers ──────────────────────────────────────────────────────────────────
def _sample_points(geoms: np.ndarray, spacing: float):
    """Sample each line every `spacing` m (always at least its two endpoints).

    Returns the flat point array and the edge index each point came from, so a
    single vectorised STRtree query answers "how much of every edge lies
    outside the surface" in one pass.
    """
    lengths = shapely.length(geoms)
    counts = np.maximum(2, np.ceil(lengths / spacing).astype(int) + 1)
    owner = np.repeat(np.arange(len(geoms)), counts)
    frac = np.concatenate([np.linspace(0.0, 1.0, c) for c in counts])
    pts = shapely.line_interpolate_point(geoms[owner], frac, normalized=True)
    return pts, owner, counts


def _turning_angle_per_m(geom) -> float:
    """Total absolute turning angle (degrees) per metre of line."""
    c = np.asarray(geom.coords)
    if len(c) < 3:
        return 0.0
    d = np.diff(c[:, :2], axis=0)
    seg = np.hypot(d[:, 0], d[:, 1])
    ok = seg > 1e-9
    d, seg = d[ok], seg[ok]
    if len(d) < 2:
        return 0.0
    ang = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
    turn = np.abs((np.diff(ang) + 180.0) % 360.0 - 180.0)
    total = seg.sum()
    return float(turn.sum() / total) if total > 0 else 0.0


# ── report ───────────────────────────────────────────────────────────────────
@dataclass
class QAReport:
    metrics: dict = field(default_factory=dict)
    flags: gpd.GeoDataFrame | None = None

    def worst(self, flag: str | None = None, n: int = 10) -> gpd.GeoDataFrame:
        """The n most severe flagged features, optionally of one kind."""
        f = self.flags
        if f is None or f.empty:
            return f
        if flag is not None:
            f = f[f.qa_flag == flag]
        return f.sort_values("qa_severity", ascending=False).head(n)

    def summary(self) -> str:
        m = self.metrics
        out = ["walk2graph QA", "=" * 60]
        order = ["edges", "length_m", "components", "main_component_pct",
                 "off_surface_pct", "off_surface_m", "off_surface_edges",
                 "off_surface_severe_edges", "off_surface_severe_m",
                 "off_surface_max_dev_m", "zigzag_edges",
                 "detour_edges", "duplicate_edges", "clutter_nodes",
                 "dead_end_nodes", "dead_end_pct"]
        for k in order:
            if k in m:
                v = m[k]
                out.append(f"  {k:24s} {v:>14,.2f}" if isinstance(v, float)
                           else f"  {k:24s} {v:>14,}")
        if self.flags is not None and not self.flags.empty:
            out.append("-" * 60)
            for k, v in self.flags.qa_flag.value_counts().items():
                out.append(f"  flagged: {k:16s} {v:>10,}")
        return "\n".join(out)

    def __str__(self) -> str:      # pragma: no cover - convenience
        return self.summary()


# ── the audit ────────────────────────────────────────────────────────────────
def audit(
    result,
    surface: gpd.GeoDataFrame | None = None,
    *,
    surface_tol: float = 0.25,
    off_surface_frac: float = 0.10,
    off_surface_severe_dev: float = 2.0,
    sample_spacing: float = 1.0,
    zigzag_deg_per_m: float = 60.0,
    zigzag_min_length: float = 3.0,
    detour_ratio: float = 2.5,
    detour_min_length: float = 10.0,
    duplicate_dist: float = 1.5,
    duplicate_min_overlap: float = 10.0,
    clutter_radius: float = 2.0,
    clutter_min_nodes: int = 4,
) -> QAReport:
    """Audit a built network.

    `result` is a WalkGraphResult (or anything with `.nodes` / `.edges` and,
    for the surface check, `.layer_components`). `surface` overrides which
    polygons count as walkable.
    """
    edges, nodes = result.edges, result.nodes
    if edges is None or nodes is None:
        raise ValueError("audit() needs a built graph: call clean_graph() first")

    geoms = np.asarray(edges.geometry.values, dtype=object)
    lengths = shapely.length(geoms)
    m: dict = {"edges": int(len(edges)), "length_m": float(lengths.sum()),
               "nodes": int(len(nodes))}
    flags: list[dict] = []

    # ── connectivity ─────────────────────────────────────────────────────────
    import networkx as nx
    G = nx.Graph()
    G.add_nodes_from(nodes.node_id.tolist())
    for u, v, L in zip(edges.u, edges.v, lengths):
        G.add_edge(int(u), int(v), length=float(L))
    comps = list(nx.connected_components(G))
    clen = lambda c: sum(G[a][b]["length"] for a, b in G.subgraph(c).edges())
    m["components"] = len(comps)
    if comps and lengths.sum() > 0:
        m["main_component_pct"] = float(clen(max(comps, key=clen)) / lengths.sum() * 100)

    # ── off-surface ──────────────────────────────────────────────────────────
    # The headline check: a walkable edge that leaves the walkable polygons.
    if surface is None:
        surface = getattr(result, "layer_components", None)
    if surface is not None and len(surface):
        poly = np.asarray(surface.geometry.values, dtype=object)
        poly = poly[~(shapely.is_missing(poly) | shapely.is_empty(poly))]
        pts, owner, counts = _sample_points(geoms, sample_spacing)
        tree = shapely.STRtree(poly)
        hit = tree.query(pts, predicate="dwithin", distance=surface_tol)[0]
        inside = np.zeros(len(pts), dtype=bool)
        inside[np.unique(hit)] = True
        out_per_edge = np.bincount(owner[~inside], minlength=len(geoms))
        frac_out = out_per_edge / counts
        out_len = frac_out * lengths
        m["off_surface_pct"] = float(out_len.sum() / lengths.sum() * 100)
        m["off_surface_m"] = float(out_len.sum())

        # *How far* outside, not just how much of the edge is. The two are very
        # different faults: a line that drifts 0.5 m off a 2 m-wide sidewalk is
        # geometric slop, a line 7 m into a carriageway is a false shortcut, and
        # ranking by fraction-of-length puts the first above the second. The
        # deviation is measured only on the sampled points that fell outside.
        dev_per_edge = np.zeros(len(geoms))
        out_pts = pts[~inside]
        if out_pts.size:
            owner_out = owner[~inside]
            dev = shapely.distance(out_pts, poly[tree.nearest(out_pts)])
            np.maximum.at(dev_per_edge, owner_out, dev)
        severe = dev_per_edge > off_surface_severe_dev
        m["off_surface_max_dev_m"] = float(dev_per_edge.max()) if len(geoms) else 0.0
        m["off_surface_severe_edges"] = int(severe.sum())
        m["off_surface_severe_m"] = float(out_len[severe].sum())

        bad = np.flatnonzero(frac_out > off_surface_frac)
        m["off_surface_edges"] = int(bad.size)
        for i in bad:
            # Severity is the distance, in metres, so `worst()` ranks shortcuts
            # above slop; the fraction stays in the detail string.
            flags.append({"qa_flag": "off_surface", "qa_severity": float(dev_per_edge[i]),
                          "qa_detail": f"up to {dev_per_edge[i]:.1f} m outside "
                                       f"({frac_out[i]*100:.0f}% of {lengths[i]:.1f} m)",
                          "edge_id": int(edges.edge_id.iloc[i]), "geometry": geoms[i]})

    # ── zigzag ───────────────────────────────────────────────────────────────
    long_enough = lengths >= zigzag_min_length
    zz = np.array([_turning_angle_per_m(g) if ok else 0.0
                   for g, ok in zip(geoms, long_enough)])
    bad = np.flatnonzero(zz > zigzag_deg_per_m)
    m["zigzag_edges"] = int(bad.size)
    m["zigzag_deg_per_m_p99"] = float(np.percentile(zz, 99)) if len(zz) else 0.0
    for i in bad:
        flags.append({"qa_flag": "zigzag", "qa_severity": float(zz[i]),
                      "qa_detail": f"{zz[i]:.0f} deg/m over {lengths[i]:.1f} m",
                      "edge_id": int(edges.edge_id.iloc[i]), "geometry": geoms[i]})

    # ── detour ───────────────────────────────────────────────────────────────
    p0 = shapely.get_coordinates(shapely.get_point(geoms, 0))
    p1 = shapely.get_coordinates(shapely.get_point(geoms, -1))
    chord = np.hypot(p0[:, 0] - p1[:, 0], p0[:, 1] - p1[:, 1])
    ratio = np.where(chord > 1e-6, lengths / np.maximum(chord, 1e-6), 1.0)
    bad = np.flatnonzero((ratio > detour_ratio) & (lengths > detour_min_length))
    m["detour_edges"] = int(bad.size)
    for i in bad:
        flags.append({"qa_flag": "detour", "qa_severity": float(ratio[i]),
                      "qa_detail": f"{lengths[i]:.1f} m spanning a {chord[i]:.1f} m chord",
                      "edge_id": int(edges.edge_id.iloc[i]), "geometry": geoms[i]})

    # ── duplicate / parallel ─────────────────────────────────────────────────
    # Two long non-adjacent edges running side by side: one sidewalk, two lines.
    tree = shapely.STRtree(geoms)
    cand_a, cand_b = tree.query(geoms, predicate="dwithin", distance=duplicate_dist)
    uv = list(zip(edges.u.tolist(), edges.v.tolist()))
    seen: set[tuple[int, int]] = set()
    dup = 0
    for a, b in zip(cand_a.tolist(), cand_b.tolist()):
        if a >= b or (a, b) in seen:
            continue
        if lengths[a] < duplicate_min_overlap or lengths[b] < duplicate_min_overlap:
            continue
        if set(uv[a]) & set(uv[b]):          # share a node: legitimately adjacent
            continue
        shared = shapely.length(shapely.intersection(
            geoms[a], shapely.buffer(geoms[b], duplicate_dist)))
        if shared >= duplicate_min_overlap:
            seen.add((a, b))
            dup += 1
            flags.append({"qa_flag": "duplicate", "qa_severity": float(shared),
                          "qa_detail": f"{shared:.1f} m within {duplicate_dist} m of edge "
                                       f"{int(edges.edge_id.iloc[b])}",
                          "edge_id": int(edges.edge_id.iloc[a]), "geometry": geoms[a]})
    m["duplicate_edges"] = dup

    # ── node clutter ─────────────────────────────────────────────────────────
    npts = np.asarray(nodes.geometry.values, dtype=object)
    ntree = shapely.STRtree(npts)
    qa, qb = ntree.query(npts, predicate="dwithin", distance=clutter_radius)
    neigh = np.bincount(qa, minlength=len(npts))       # includes self
    bad = np.flatnonzero(neigh >= clutter_min_nodes)
    m["clutter_nodes"] = int(bad.size)
    for i in bad:
        flags.append({"qa_flag": "clutter", "qa_severity": float(neigh[i]),
                      "qa_detail": f"{neigh[i]} nodes within {clutter_radius} m",
                      "edge_id": -1, "geometry": npts[i]})

    # ── dead ends ────────────────────────────────────────────────────────────
    deg = np.zeros(len(nodes), dtype=int)
    idx = {int(n): i for i, n in enumerate(nodes.node_id)}
    for u, v in zip(edges.u, edges.v):
        deg[idx[int(u)]] += 1
        deg[idx[int(v)]] += 1
    d1 = np.flatnonzero(deg == 1)
    m["dead_end_nodes"] = int(d1.size)
    m["dead_end_pct"] = float(d1.size / len(nodes) * 100) if len(nodes) else 0.0

    gdf = gpd.GeoDataFrame(
        flags or {"qa_flag": [], "qa_severity": [], "qa_detail": [],
                  "edge_id": [], "geometry": []},
        geometry="geometry", crs=getattr(edges, "crs", None),
    )
    return QAReport(metrics=m, flags=gdf)


# ── visual QA ────────────────────────────────────────────────────────────────
def render_flags(result, report: QAReport, out_dir, n: int = 8,
                 flags: tuple[str, ...] = ("off_surface", "duplicate",
                                           "detour", "clutter"),
                 dpi: int = 115) -> list:
    """Write one PNG per flag: the `n` worst sites as zoom tiles.

    A number tells you a run got worse; only a picture tells you why. Each tile
    puts the offending feature in red over the walkable polygons and the rest of
    the network, at a scale set by the feature itself, which is enough to tell a
    genuine fault from a legitimate one (an open-area connector crossing a gap
    on purpose, say) without loading the GPKG.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from pathlib import Path

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    edges = result.edges
    comp = getattr(result, "layer_components", None)
    written = []

    for kind in flags:
        f = report.worst(kind, n)
        if f is None or f.empty:
            continue
        cols = min(4, len(f))
        rows = (len(f) + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols, figsize=(4.2 * cols, 4.4 * rows),
                                 squeeze=False)
        flat = list(axes.flat)
        for ax, (_, row) in zip(flat, f.iterrows()):
            g = row.geometry
            c = g.centroid
            r = max(15.0, float(shapely.length(g)) * 0.8)
            if comp is not None:
                comp.cx[c.x - r:c.x + r, c.y - r:c.y + r].plot(
                    ax=ax, facecolor="#e8eef2", edgecolor="#90a4ae",
                    linewidth=.6, zorder=1)
            edges.cx[c.x - r:c.x + r, c.y - r:c.y + r].plot(
                ax=ax, color="#1565c0", linewidth=1.1, zorder=2)
            gpd.GeoSeries([g], crs=edges.crs).plot(
                ax=ax, color="#d32f2f", linewidth=3.0, markersize=45, zorder=4)
            ax.set_xlim(c.x - r, c.x + r)
            ax.set_ylim(c.y - r, c.y + r)
            ax.set_aspect("equal")
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_title(f"sev={row.qa_severity:.2f}\n{row.qa_detail}", fontsize=8)
        for ax in flat[len(f):]:
            ax.axis("off")
        fig.suptitle(f"walk2graph QA — worst '{kind}'", fontsize=12)
        fig.tight_layout()
        path = out_dir / f"qa_{kind}.png"
        fig.savefig(path, dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        written.append(path)
    return written
