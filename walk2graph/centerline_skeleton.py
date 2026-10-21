"""
Centerline skeletonizer for walk2graph (v0.6).

Replaces the v0.5 dual strategy (Voronoi ridges + raster medial axis), both of
which produced heavy noise:

  - Voronoi (_voronoi_centerline): kept *every* interior ridge with no pruning
    and no branch merging -> ~70 barb segments per corridor (130k lines total).
  - Raster medial axis: pixel staircase + spurs at junctions, and the clearance
    filter sometimes deleted whole corridors.

This module uses pygeoops.centerline (a Voronoi medial axis done properly:
boundary densification + branch pruning + simplification) producing ONE clean
(multi)LineString per polygon.

Routing:
  linear / complex  -> centerline with corridor pruning  (the clean case)
  open_area         -> centerline with heavy pruning, tagged 'open_area_deferred'
                       because no medial axis is meaningful on a wide blob;
                       these are meant to be handled by a dedicated
                       access-point-bridging strategy in a later phase. Tagging
                       (rather than dropping) keeps them visible/separable in QA.

Output schema matches v0.5 build_skeleton exactly, so swapping it in builder.py
is a one-line import change:

    # from .skeleton import build_layer_components, build_skeleton
    from .skeleton import build_layer_components
    from .centerline_skeleton import build_skeleton_centerline as build_skeleton
"""
from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

try:
    import pygeoops
    _HAVE_PYGEOOPS = True
except ImportError:
    _HAVE_PYGEOOPS = False

from .config import WalkGraphConfig


_PARALLEL_MIN_POLYGONS = 500   # below this the process pool costs more than it saves

_OUT_COLS = ["_layer_key", "cluster_id", "component_id",
             "shape_type", "skeleton_method", "length_m", "geometry"]


def _cfg(config: WalkGraphConfig, name: str, default):
    """Read an optional config attribute with a fallback default."""
    return getattr(config, name, default)


def _explode_lines(geom):
    """Yield LineString parts from a (Multi)LineString / GeometryCollection."""
    if geom is None or geom.is_empty:
        return
    t = geom.geom_type
    if t == "LineString":
        yield geom
    elif t in ("MultiLineString", "GeometryCollection"):
        for g in geom.geoms:
            yield from _explode_lines(g)


def _centerline_chunk(args):
    """Worker: centerline a WKB-encoded chunk (module-level so it pickles).

    `simp` is already signed: negative = a multiple of the polygon's average
    width (pygeoops auto-tuning), positive = an absolute tolerance in metres.
    `dedupe` is (tol, min_len) or None -- the parallel-branch dedupe runs here,
    in the worker, because it is per-polygon and pure, and running it in the
    caller left the one parallel stage waiting on a serial tail (full city:
    linework 31 s -> 201 s).
    """
    wkb, densify, branch, simp, extend, dedupe = args
    geoms = shapely.from_wkb(wkb)
    res = pygeoops.centerline(
        geoms,
        densify_distance=densify,
        min_branch_length=-abs(branch),
        simplifytolerance=simp,
        extend=extend,
    )
    res = _apply_dedupe(np.asarray(res, dtype=object), dedupe)
    return shapely.to_wkb(res)


def _apply_dedupe(res: np.ndarray, dedupe) -> np.ndarray:
    """Run `_dedupe_parallel` on each polygon's branches, in place.

    The deduped branches go back as one MultiLineString per polygon, so the
    array shape is unchanged and the caller only ever explodes it.
    """
    if not dedupe:
        return res
    tol, min_len = dedupe
    if tol <= 0:
        return res
    out = np.empty(len(res), dtype=object)
    for i, g in enumerate(res):
        parts = _dedupe_parallel(list(_explode_lines(g)), tol, min_len)
        out[i] = shapely.multilinestrings(parts) if parts else shapely.LineString()
    return out


def _average_width(arr) -> np.ndarray:
    """pygeoops' own average-width estimate, vectorised.

    Reproduced here (rather than imported) because it is what pygeoops uses to
    turn a negative `simplifytolerance` into metres, and `centerline_simplify_max_m`
    has to know that number before deciding whether to override it.
    """
    q = shapely.length(arr) / 4.0
    return q - np.sqrt(np.maximum(q * q - shapely.area(arr), 0.0))


def _centerline_batch(
    geoms,
    min_branch_factor: float,
    simplify_factor: float,
    densify_distance: float,
    extend: bool = False,
    n_jobs: int = 1,
    simplify_max: float = 0.0,
    dedupe: tuple | None = None,
) -> list:
    """
    Vectorised pygeoops.centerline over a GeoSeries / geometry array.

    Negative *_factor values are multiples of each polygon's average width
    (pygeoops auto-tuning), which adapts pruning/simplification to corridor
    width without hand-tuning per feature.

    `simplify_max` > 0 caps that relative simplification in metres: see
    `WalkGraphConfig.centerline_simplify_max_m`. pygeoops takes one scalar
    tolerance per call, so the polygons that exceed the cap form a second
    group, with the cap as an absolute tolerance. Both groups are chunked into
    the *same* process pool -- a pool per group balances badly, because the
    capped group is exactly the set of big polygons that dominate the runtime.

    `n_jobs` > 1 spreads the polygons over processes. The centerline is by far
    the most expensive stage (a Voronoi diagram per polygon) and each polygon is
    independent, so this is the one place where parallelism pays for a full-city
    run. n_jobs=-1 uses every core.
    """
    arr = np.asarray(getattr(geoms, "values", geoms), dtype=object)
    if arr.size == 0:
        return []

    # (indices, signed tolerance): negative = relative to average width.
    groups = [(np.arange(arr.size), -abs(simplify_factor))]
    if simplify_max > 0:
        capped = abs(simplify_factor) * _average_width(arr) > simplify_max
        if capped.any():
            groups = [(np.flatnonzero(~capped), -abs(simplify_factor)),
                      (np.flatnonzero(capped), float(simplify_max))]
            groups = [(idx, simp) for idx, simp in groups if idx.size]

    if n_jobs is not None and n_jobs != 1 and arr.size >= _PARALLEL_MIN_POLYGONS:
        import os
        from concurrent.futures import ProcessPoolExecutor

        workers = os.cpu_count() or 1 if n_jobs in (-1, 0) else int(n_jobs)
        workers = max(1, min(workers, arr.size))
        if workers > 1:
            payload, order = [], []
            for idx, simp in groups:
                n_chunks = max(1, round(workers * 4 * idx.size / arr.size))
                for c in np.array_split(idx, n_chunks):
                    if len(c):
                        payload.append((shapely.to_wkb(arr[c]), densify_distance,
                                        min_branch_factor, simp, extend, dedupe))
                        order.append(c)
            try:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    parts = list(pool.map(_centerline_chunk, payload))
                out: list = [None] * arr.size
                for c, p in zip(order, parts):
                    for k, g in zip(c, shapely.from_wkb(p)):
                        out[k] = g
                return out
            except Exception:
                pass    # fall back to in-process below

    if len(groups) == 1:
        res = pygeoops.centerline(
            arr,
            densify_distance=densify_distance,   # <0 => auto (avg width * |v|)
            min_branch_length=-abs(min_branch_factor),
            simplifytolerance=groups[0][1],
            extend=extend,
        )
        return list(_apply_dedupe(np.asarray(res, dtype=object), dedupe))

    out = [None] * arr.size
    for idx, simp in groups:
        res = pygeoops.centerline(
            arr[idx],
            densify_distance=densify_distance,
            min_branch_length=-abs(min_branch_factor),
            simplifytolerance=simp,
            extend=extend,
        )
        for k, g in zip(idx, _apply_dedupe(np.asarray(res, dtype=object), dedupe)):
            out[k] = g
    return out


def _axis_line(poly, min_len: float):
    """The straight line spanning a bar-shaped polygon, kerb to kerb.

    A pedestrian crossing has no interesting medial axis: it is a painted bar
    across a carriageway and the only line that means anything is the straight
    one along its length. Taking it from the oriented envelope (the minimum
    rotated rectangle) rather than from a Voronoi diagram makes straightness a
    property of the construction instead of something simplification has to
    achieve -- and it cannot wander into the kerb, cut a corner, or come back
    as three branches.

    The axis joins the midpoints of the envelope's two short sides, and is then
    clipped to the polygon so a skewed or slightly bent bar keeps only the part
    that is actually walkable. Returns [] if nothing usable survives, so the
    caller can fall back to the centerline.
    """
    try:
        obb = shapely.oriented_envelope(poly)
        ring = shapely.get_coordinates(obb)[:4]
    except Exception:
        return []
    if len(ring) < 4:
        return []

    sides = [(ring[i], ring[(i + 1) % 4]) for i in range(4)]
    lens = [math.dist(a, b) for a, b in sides]
    i = int(np.argmin(lens))                   # one of the two short sides
    mid = lambda ab: ((ab[0][0] + ab[1][0]) / 2.0, (ab[0][1] + ab[1][1]) / 2.0)
    axis = shapely.LineString([mid(sides[i]), mid(sides[(i + 2) % 4])])

    clipped = shapely.intersection(axis, poly)
    parts = [g for g in _explode_lines(clipped) if g.length >= min_len]
    if not parts:
        return []
    # A bar clipped by its own concavities can come back in pieces; the longest
    # one is the crossing, the rest are slivers behind a kerb notch.
    return [max(parts, key=lambda g: g.length)]


def _extend_axes(rows: list, max_ext: float) -> None:
    """Extend each straight crossing axis, along its own direction, until it
    reaches the footway network -- in place.

    A crossing's axis stops at the kerb, which is where the polygon stops, but
    the footway centerline runs down the middle of the pavement a metre or so
    further on (measured on Turin: median 1.1 m, 90% within 3 m). Left alone,
    every crossing end is a dangling stub that the stitcher has to bridge with
    a connector, which means an extra node and an extra edge at every kerb --
    the junction clutter. Extending along the axis costs nothing geometrically
    (the line stays exactly as straight as it was, it just reaches the line it
    was always meant to meet) and makes the contact a plain node instead of a
    bridged near-miss.

    Only non-axis lines are targets: a crossing must reach the *footway*, not
    another crossing, or two bars meeting at a kerb corner would be welded into
    one line through the corner -- exactly the shape this strategy exists to
    avoid.
    """
    if max_ext <= 0:
        return
    axis_pos = [i for i, r in enumerate(rows) if r["skeleton_method"] == "axis"]
    others = [r["geometry"] for r in rows if r["skeleton_method"] != "axis"]
    if not axis_pos or not others:
        return

    arr = np.asarray(others, dtype=object)
    tree = shapely.STRtree(arr)

    for i in axis_pos:
        coords = list(rows[i]["geometry"].coords)
        changed = False
        for end in (0, -1):
            p = np.asarray(coords[end], dtype=float)
            q = np.asarray(coords[1 if end == 0 else -2], dtype=float)
            v = p - q
            n = math.hypot(*v)
            if n < 1e-9:
                continue
            probe = shapely.LineString([p, p + v / n * max_ext])
            hits = tree.query(probe, predicate="intersects")
            best, best_d = None, np.inf
            for j in hits:
                x = shapely.intersection(probe, arr[j])
                if x.is_empty:
                    continue
                for pt in shapely.get_coordinates(x):
                    d = math.dist(p, pt)
                    if 1e-9 < d < best_d:
                        best, best_d = tuple(pt), d
            if best is not None:
                coords[end] = best
                changed = True
        if changed:
            g = shapely.LineString(coords)
            rows[i]["geometry"] = g
            rows[i]["length_m"] = float(g.length)


def _dedupe_parallel(parts: list, tol: float, min_len: float) -> list:
    """Collapse branches that retrace a path another branch already covers.

    `pygeoops.centerline` returns the medial axis as a set of branches, and
    where several branches share a trunk each one carries its own copy of it.
    The copies are *not* identical -- pygeoops simplifies each branch on its
    own, so the shared trunk comes back 0.05-1 m apart in each version, which
    is why `unary_union` cannot dissolve them: they are no longer collinear.
    The result is one corridor carrying two centerlines for its whole length.

    Longest branch first, each subsequent branch keeps only the part that is
    not already within `tol` of what has been kept. That removes the duplicated
    trunk while preserving every branch's own arm. A cut arm is left dangling
    within `tol` of the trunk, which is well inside `stitch_node_snap`, so the
    stitching stage rejoins it.
    """
    if tol <= 0 or len(parts) < 2:
        return parts

    order = sorted(range(len(parts)), key=lambda i: parts[i].length, reverse=True)
    kept: list = []
    kept_union = None
    for i in order:
        g = parts[i]
        if kept_union is not None:
            g = shapely.difference(g, shapely.buffer(kept_union, tol))
        frags = [f for f in _explode_lines(g) if f.length >= min_len]
        if not frags:
            continue                      # wholly retraced a kept branch
        kept.extend(frags)
        new = shapely.union_all(frags)
        kept_union = new if kept_union is None else shapely.union_all([kept_union, new])
    return kept


def build_skeleton_centerline(
    components: gpd.GeoDataFrame,
    config: WalkGraphConfig,
) -> gpd.GeoDataFrame:
    """
    Compute a clean centerline for every component.

    Parameters used (read from config with sane fallbacks):
      centerline_densify_distance        : float (default -1 => auto)
      centerline_corridor_branch_factor  : float (default 1.5)  corridor pruning
      centerline_corridor_simplify_factor: float (default 0.5)
      centerline_open_branch_factor      : float (default 3.0)  heavier pruning
      centerline_open_simplify_factor    : float (default 1.0)
      min_edge_length                    : existing field, used to drop slivers
    """
    crs = getattr(components, "crs", None)
    empty = gpd.GeoDataFrame(columns=_OUT_COLS, geometry="geometry", crs=crs)

    if components is None or components.empty:
        return empty
    if not _HAVE_PYGEOOPS:
        raise ImportError(
            "pygeoops is required for the centerline skeletonizer. "
            "Install with: pip install pygeoops"
        )

    densify   = float(_cfg(config, "centerline_densify_distance", -1.0))
    corr_br   = float(_cfg(config, "centerline_corridor_branch_factor", 1.5))
    corr_simp = float(_cfg(config, "centerline_corridor_simplify_factor", 0.5))
    open_br   = float(_cfg(config, "centerline_open_branch_factor", 3.0))
    open_simp = float(_cfg(config, "centerline_open_simplify_factor", 1.0))
    dedupe_tol = float(_cfg(config, "centerline_dedupe_tol", 0.0))
    simp_max  = float(_cfg(config, "centerline_simplify_max_m", 0.0))
    extend    = bool(_cfg(config, "centerline_extend", True))
    min_len   = float(_cfg(config, "min_edge_length", 0.5))

    # Open-area connector parameters (physical, not dataset-tuned).
    blob_min_area     = float(_cfg(config, "open_blob_min_area", 1500.0))
    blob_min_solidity = float(_cfg(config, "open_blob_min_solidity", 0.85))
    blob_max_hole_frac= float(_cfg(config, "open_blob_max_hole_frac", 0.05))
    gap_tol       = float(_cfg(config, "open_gap_tol", 7.0))
    access_sep    = float(_cfg(config, "open_access_min_sep", 3.0))
    open_simp_tol = float(_cfg(config, "open_simplify_tol", 1.0))
    open_sparsify = bool(_cfg(config, "open_sparsify", False))

    comp = components.reset_index(drop=True).copy()
    comp = comp[comp.geometry.notna() & ~comp.geometry.is_empty].copy()
    if comp.empty:
        return empty

    # 1) Centerline every component with corridor params.
    #    Corridors and block-rings come out clean; wide blobs come out "webby"
    #    (many branches) -> that segment count is the symptom we detect next.
    n_jobs = int(_cfg(config, "n_jobs", 1))

    # Bars (crossings) are not skeletonised at all -- they get the straight
    # axis below -- so they are kept out of the Voronoi batch entirely.
    is_bar = (comp["shape_type"].to_numpy() == "bar")
    cls: list = [None] * len(comp)
    not_bar = np.flatnonzero(~is_bar)
    if not_bar.size:
        res = _centerline_batch(comp["geometry"].to_numpy()[not_bar], corr_br,
                                corr_simp, densify, extend, n_jobs=n_jobs,
                                simplify_max=simp_max, dedupe=(dedupe_tol, min_len))
        for k, g in zip(not_bar, res):
            cls[k] = g

    def _nseg(g):
        if g is None or (hasattr(g, "is_empty") and g.is_empty):
            return 0
        return 1 if g.geom_type == "LineString" else len(g.geoms)

    # 2) Flag true open-area blobs that need the access connector. This is
    #    ONLY a large, near-empty, near-convex area (a bare piazza): there the
    #    medial axis is meaningless noise. Areas with internal obstacles
    #    (gardens with beds, markets with stalls) are corridor networks whose
    #    medial axis IS the real walkway layout -> keep the centerline.
    area = comp.get("area_m2")
    if area is None:
        area = comp.geometry.area
    area = area.values

    def _hole_frac(p):
        if not p.interiors:
            return 0.0
        from shapely.geometry import Polygon
        holes = sum(Polygon(r).area for r in p.interiors)
        return holes / (p.area + holes + 1e-9)

    solidity = (comp.geometry.area / comp.geometry.convex_hull.area).values
    hole_frac = comp.geometry.apply(_hole_frac).values

    # An access-point connector is only right for a *large, empty, compact open
    # area* -- a bare piazza. The class already says whether the thing is an
    # open area at all (mean width, not bounding-box elongation), so the tests
    # left here are the ones about its interior: big enough, not a ring or an
    # L, and without the internal obstacles that make a garden or a market a
    # corridor network whose medial axis IS the walkway map.
    is_open = (comp["shape_type"].to_numpy() == "open_area")
    is_blob = (
        is_open
        & (area >= blob_min_area)
        & (solidity >= blob_min_solidity)
        & (hole_frac <= blob_max_hole_frac)
    )

    from .open_area import access_points_across_gap, connect_open_area
    sindex = comp.sindex

    rows = []
    for pos, (i, c) in enumerate(comp.iterrows()):
        if is_bar[pos]:
            parts = _axis_line(c.geometry, min_len)
            method = "axis"
            if not parts:
                # Not usable as a bar after all (a crossing wrapped around an
                # island, say): fall back rather than drop the polygon.
                parts = list(_explode_lines(_centerline_batch(
                    [c.geometry], corr_br, corr_simp, densify, extend,
                    simplify_max=simp_max)[0]))
                method = "centerline"
        elif is_blob[pos]:
            poly = c.geometry
            nb_pos = [j for j in sindex.query(poly.buffer(gap_tol))
                      if j != pos]
            neighbours = [comp.geometry.iloc[j] for j in nb_pos
                          if comp.geometry.iloc[j].distance(poly) <= gap_tol]
            acc = access_points_across_gap(poly, neighbours, gap_tol, access_sep)
            geoms = connect_open_area(poly, acc, simplify_tol=open_simp_tol,
                                      sparsify=open_sparsify)
            method = "open_area_connected"
            if not geoms:
                # No detectable entrances: fall back to a pruned centerline so
                # the area is not silently dropped.
                pruned = _centerline_batch(
                    comp.geometry.iloc[[pos]], open_br, open_simp, densify,
                    extend, simplify_max=simp_max
                )[0]
                geoms = list(_explode_lines(pruned))
                method = "open_area_isolated"
            parts = geoms
        else:
            parts = list(_explode_lines(cls[pos]))   # dedupe ran in the batch
            method = "centerline"

        for part in parts:
            if part is None or part.is_empty or part.length < min_len:
                continue
            rows.append({
                "_layer_key":      c.get("_layer_key", ""),
                "cluster_id":      c.get("cluster_id", 0),
                "component_id":    c.get("component_id", 0),
                "shape_type":      c.get("shape_type", "complex"),
                "skeleton_method": method,
                "length_m":        float(part.length),
                "geometry":        part,
            })

    if not rows:
        return empty

    _extend_axes(rows, float(_cfg(config, "axis_extend_max", 0.0)))

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=crs).reset_index(drop=True)
