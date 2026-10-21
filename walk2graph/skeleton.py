"""
Core skeleton computation for walk2graph v0.5.

Two strategies, chosen automatically per component:

  LINEAR    (elongated, narrow corridors/marciapiedi)
            → Voronoi centerline on densified boundary points.
              No rasterisation, no pixel noise, respects curves and branches.

  COMPLEX   (branching corridors, park paths)
  OPEN_AREA (piazze, large pedestrian areas)
            → Medial-axis raster + distance-transform pruning
              + branch-tracing vectorisation.
              Branch tracing turns one LineString per pixel pair (v0.4, noisy)
              into one LineString per topological branch (clean).

Key improvement over v0.4:
  - Grouping by *layer name*, not attribute fields like CODICE_CEN.
  - Distance-transform pruning removes skeleton branches with insufficient
    clearance rather than just short branches (geometrically meaningful).
  - Branch tracing eliminates per-pixel-pair edge explosion.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
import geopandas as gpd
import networkx as nx
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import linemerge, unary_union
import pandas as pd

try:
    from scipy.spatial import Voronoi
    from scipy.ndimage import distance_transform_edt
    from skimage.morphology import skeletonize as _skeletonize
    _HAVE_DEPS = True
except ImportError:
    _HAVE_DEPS = False

from .config import WalkGraphConfig


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _polygon_parts(geom):
    """Yield individual Polygon parts from any geometry."""
    if geom is None or geom.is_empty:
        return
    t = geom.geom_type
    if t == "Polygon":
        yield geom
    elif t in ("MultiPolygon", "GeometryCollection"):
        for g in geom.geoms:
            yield from _polygon_parts(g)


def _line_parts(geom):
    """Yield individual LineString parts from any geometry."""
    if geom is None or geom.is_empty:
        return
    t = geom.geom_type
    if t == "LineString":
        yield geom
    elif t in ("MultiLineString", "GeometryCollection"):
        for g in geom.geoms:
            yield from _line_parts(g)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Layer grouping  →  union components
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_layer_key(gdf: gpd.GeoDataFrame, config: WalkGraphConfig) -> gpd.GeoDataFrame:
    """Add '_layer_key' column based on the first matching group field."""
    gdf = gdf.copy()
    present = [f for f in config.layer_group_fields if f in gdf.columns]

    if not present:
        gdf["_layer_key"] = "default"
        return gdf

    if config.layer_group_mode == "first_existing":
        key_col = present[0]
        gdf["_layer_key"] = gdf[key_col].fillna("UNKNOWN").astype(str)
    else:  # concat
        gdf["_layer_key"] = (
            gdf[present].fillna("UNKNOWN").astype(str).agg("|".join, axis=1)
        )

    return gdf


def _spatial_clusters(group: gpd.GeoDataFrame, distance: float) -> list[list[int]]:
    """
    Cluster rows by spatial proximity.
    Features that touch, intersect, or are within `distance` of each other
    end up in the same cluster.
    Returns list of positional-index lists.
    """
    work = group.reset_index(drop=True)
    n = len(work)
    if n <= 1:
        return [[0]] if n else []

    # One batched spatial query instead of buffering every polygon and testing
    # each candidate pair in Python — the same predicate, but it is the
    # difference between minutes and seconds on a full-city layer.
    geoms = np.asarray(work.geometry.values, dtype=object)
    ok = ~(shapely.is_missing(geoms) | shapely.is_empty(geoms))
    tree = shapely.STRtree(geoms)
    if distance > 0:
        src, tgt = tree.query(geoms, predicate="dwithin", distance=distance)
    else:
        src, tgt = tree.query(geoms, predicate="intersects")
    pair = (src < tgt) & ok[src] & ok[tgt]

    G: nx.Graph = nx.Graph()
    G.add_nodes_from(range(n))
    G.add_edges_from(zip(src[pair].tolist(), tgt[pair].tolist()))

    return [sorted(c) for c in nx.connected_components(G)]


def build_layer_components(
    gdf: gpd.GeoDataFrame,
    config: WalkGraphConfig,
) -> gpd.GeoDataFrame:
    """
    Group by layer key, spatially cluster, union each cluster,
    explode into connected polygon components, classify each component.

    Returns one row per physical polygon with shape_type annotation.
    """
    gdf = _resolve_layer_key(gdf, config)
    rows = []
    global_cluster_id = 0

    axis_layers = tuple(getattr(config, "axis_layers", ()) or ())

    for layer_key, group in gdf.groupby("_layer_key", dropna=False, sort=False):
        group = group.reset_index(drop=True)

        # Bar layers (crossings) are kept polygon by polygon. Unioning them
        # turns two crossings meeting at a kerb corner into one L-shaped area,
        # and the medial axis of that L is a diagonal that belongs to neither
        # crossing -- it cuts the corner instead of spanning the carriageway.
        if str(layer_key) in axis_layers:
            for local_id, poly in enumerate(group.geometry):
                poly = shapely.make_valid(poly) if poly is not None else None
                for comp_id, part in enumerate(_polygon_parts(poly)):
                    if part is None or part.is_empty or part.area < config.min_polygon_area:
                        continue
                    obb_stats = _obb_stats(part)
                    rows.append({
                        "_layer_key": str(layer_key),
                        "cluster_id": global_cluster_id,
                        "local_cluster_id": local_id,
                        "component_id": comp_id,
                        "shape_type": _classify_bar(part, obb_stats, config),
                        "area_m2": float(part.area),
                        "perimeter_m": float(part.length),
                        **obb_stats,
                        "geometry": part,
                    })
                global_cluster_id += 1
            continue

        clusters = _spatial_clusters(group, config.cluster_distance)

        for local_id, idxs in enumerate(clusters):
            members = group.iloc[idxs]
            geoms = [
                shapely.make_valid(g)
                for g in members.geometry
                if g is not None and not g.is_empty
            ]
            if not geoms:
                continue

            if config.close_small_gaps and config.closing_distance > 0:
                d = float(config.closing_distance)
                unioned = shapely.union_all([g.buffer(d) for g in geoms]).buffer(-d)
            else:
                unioned = shapely.union_all(geoms)

            unioned = shapely.make_valid(unioned)

            for comp_id, poly in enumerate(_polygon_parts(unioned)):
                if poly is None or poly.is_empty or poly.area < config.min_polygon_area:
                    continue

                obb_stats = _obb_stats(poly)
                shape_type = _classify_shape(poly, obb_stats, config)

                rows.append({
                    "_layer_key": str(layer_key),
                    "cluster_id": global_cluster_id,
                    "local_cluster_id": local_id,
                    "component_id": comp_id,
                    "shape_type": shape_type,
                    "area_m2": float(poly.area),
                    "perimeter_m": float(poly.length),
                    **obb_stats,
                    "geometry": poly,
                })

            global_cluster_id += 1

    if not rows:
        return gpd.GeoDataFrame(
            columns=["_layer_key", "cluster_id", "component_id",
                     "shape_type", "area_m2", "geometry"],
            geometry="geometry",
            crs=gdf.crs,
        )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=gdf.crs).reset_index(drop=True)


# ─────────────────────────────────────────────────────────────────────────────
# 2. Shape classification
# ─────────────────────────────────────────────────────────────────────────────

def _obb_stats(poly) -> dict:
    """OBB elongation and short-side width."""
    try:
        obb = poly.minimum_rotated_rectangle
        coords = list(obb.exterior.coords)
        d0 = math.hypot(coords[1][0] - coords[0][0], coords[1][1] - coords[0][1])
        d1 = math.hypot(coords[2][0] - coords[1][0], coords[2][1] - coords[1][1])
        long_side = max(d0, d1)
        short_side = min(d0, d1)
        elongation = long_side / short_side if short_side > 1e-9 else 1.0
    except Exception:
        long_side = short_side = 1.0
        elongation = 1.0
    return {
        "obb_length_m": float(long_side),
        "obb_width_m": float(short_side),
        "obb_elongation": float(elongation),
        "avg_width_m": _average_width(poly),
    }


def _classify_bar(poly, obb_stats: dict, config: WalkGraphConfig) -> str:
    """`bar` for a polygon that really is a crossing bar, else the usual class.

    The straight axis is only right for something bar-shaped. A painted
    junction area or a wide shared surface filed under the same layer is not,
    and falls back to the medial axis by being classified normally.
    """
    if (obb_stats["obb_elongation"] >= float(getattr(config, "axis_min_elongation", 1.6))
            and obb_stats["obb_width_m"] <= float(getattr(config, "axis_max_width", 12.0))):
        return "bar"
    return _classify_shape(poly, obb_stats, config)


def _average_width(poly) -> float:
    """Mean width of a polygon, from its area and perimeter.

    For a corridor of width w this returns w; for a compact shape it returns
    roughly its short side.

    The honest discriminator between a footway and an open area. A sidewalk is
    2-4 m wide however much it curves, branches or wraps a block; a piazza is
    tens of metres across. Bounding-box elongation cannot tell them apart --
    the sidewalk ring around a city block is as long as it is wide, so it looks
    "open" to an OBB and looked it in the output: 235 km of the 311 km centre
    network was filed as `open_area` and every metre of it was pavement.

    This is also the number pygeoops derives its relative tolerances from, so
    classification and simplification now agree about how wide a thing is.
    """
    q = float(poly.length) / 4.0
    return q - math.sqrt(max(q * q - float(poly.area), 0.0))


def _classify_shape(poly, obb_stats: dict, config: WalkGraphConfig) -> str:
    """`corridor` (footway/sidewalk) or `open_area` (piazza), by mean width.

    Only three behaviours exist downstream -- follow the medial axis, connect
    the entrances, or draw the straight bar -- so there are three classes, and
    each one says what the thing physically is.
    """
    w = obb_stats.get("avg_width_m")
    if w is None:
        w = _average_width(poly)
    if w > float(getattr(config, "open_area_min_width", 8.0)) \
            and float(poly.area) >= float(getattr(config, "open_area_min_area", 500.0)):
        return "open_area"
    return "corridor"


# ─────────────────────────────────────────────────────────────────────────────
# 3. Voronoi centerline  (linear polygons)
# ─────────────────────────────────────────────────────────────────────────────

def _voronoi_centerline(poly, config: WalkGraphConfig) -> list:
    """
    Skeleton of a linear/corridor polygon via scipy Voronoi.

    Steps:
      1. Densify boundary at voronoi_densify_distance intervals.
      2. Compute Voronoi diagram of those points.
      3. Keep ridge segments where BOTH vertices lie inside the polygon.
      4. Return the list of LineString segments.

    Automatically falls back to the long-axis line if Voronoi fails or
    scipy is not available.
    """
    if not _HAVE_DEPS:
        return _long_axis_fallback(poly)

    d = config.voronoi_densify_distance
    poly_dense = poly.segmentize(d)

    pts = list(poly_dense.exterior.coords)[:-1]
    for ring in poly_dense.interiors:
        pts.extend(list(ring.coords)[:-1])

    if len(pts) < 4:
        return _long_axis_fallback(poly)

    pts_arr = np.array(pts, dtype=float)
    # Deduplicate
    _, keep_idx = np.unique(pts_arr, axis=0, return_index=True)
    pts_arr = pts_arr[np.sort(keep_idx)]

    if len(pts_arr) < 4:
        return _long_axis_fallback(poly)

    try:
        vor = Voronoi(pts_arr)
    except Exception:
        return _long_axis_fallback(poly)

    # Small inward buffer to avoid spurious "on-boundary" hits from floating point
    poly_check = poly.buffer(1e-4)

    lines = []
    for ridge in vor.ridge_vertices:
        if -1 in ridge:          # infinite ridge — skip
            continue
        v0 = vor.vertices[ridge[0]]
        v1 = vor.vertices[ridge[1]]
        if poly_check.contains(Point(v0)) and poly_check.contains(Point(v1)):
            seg = LineString([v0, v1])
            if seg.length > 1e-6:
                lines.append(seg)

    return lines if lines else _long_axis_fallback(poly)


def _long_axis_fallback(poly) -> list:
    """Last-resort: midline of the OBB long axis, clipped to polygon."""
    try:
        obb = poly.minimum_rotated_rectangle
        coords = list(obb.exterior.coords)
        d0 = math.hypot(coords[1][0]-coords[0][0], coords[1][1]-coords[0][1])
        d1 = math.hypot(coords[2][0]-coords[1][0], coords[2][1]-coords[1][1])
        if d0 >= d1:
            mA = ((coords[0][0]+coords[3][0])/2, (coords[0][1]+coords[3][1])/2)
            mB = ((coords[1][0]+coords[2][0])/2, (coords[1][1]+coords[2][1])/2)
        else:
            mA = ((coords[0][0]+coords[1][0])/2, (coords[0][1]+coords[1][1])/2)
            mB = ((coords[3][0]+coords[2][0])/2, (coords[3][1]+coords[2][1])/2)
        clipped = LineString([mA, mB]).intersection(poly)
        return list(_line_parts(clipped)) if not clipped.is_empty else []
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
# 4. Medial-axis raster  (complex / open-area polygons)
# ─────────────────────────────────────────────────────────────────────────────

def _rasterise(poly, resolution: float, max_cells: int):
    """
    Rasterise a polygon to a boolean mask.
    Returns (mask uint8, xs 1-D, ys 1-D).
    Pixel (row r, col c) → real-world coord (xs[c], ys[r]).
    """
    minx, miny, maxx, maxy = poly.bounds
    pad = resolution * 4

    xs = np.arange(minx - pad, maxx + pad + resolution, resolution)
    ys = np.arange(miny - pad, maxy + pad + resolution, resolution)
    xx, yy = np.meshgrid(xs, ys)

    if xx.size > max_cells:
        raise ValueError(
            f"Component too large: {xx.size:,} cells > max {max_cells:,}. "
            "Increase raster_resolution or raster_max_cells."
        )

    mask = shapely.contains_xy(poly, xx, yy).astype(np.uint8)
    return mask, xs, ys


def _vectorize_skeleton(skel: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> list:
    """
    Convert a binary skeleton image to a list of LineStrings using branch tracing.

    A "branch" is a maximal chain of pixels between two node pixels
    (where node pixel = degree != 2: junctions, endpoints, isolated pixels).
    This yields one LineString per topological branch, not one per pixel pair.

    Result: dramatically fewer, cleaner edges compared to the pixel-pair approach.
    """
    rows_idx, cols_idx = np.where(skel > 0)
    if len(rows_idx) == 0:
        return []

    # Build pixel set for O(1) membership test
    pixel_set: set = set(zip(rows_idx.tolist(), cols_idx.tolist()))

    _NB8 = [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]

    def neighbors(r: int, c: int) -> list:
        return [(r+dr, c+dc) for dr,dc in _NB8 if (r+dr, c+dc) in pixel_set]

    # Degree of each pixel
    degree: dict = {p: len(neighbors(*p)) for p in pixel_set}

    # Node pixels: junctions (>=3), endpoints (1), isolated (0)
    node_set: set = {p for p, d in degree.items() if d != 2}
    if not node_set:
        # Pure loop with no junctions: pick one arbitrary anchor
        node_set = {next(iter(pixel_set))}

    def to_coord(r: int, c: int) -> tuple:
        return (float(xs[c]), float(ys[r]))

    visited: set = set()
    branches = []

    for start in sorted(node_set):   # sorted for determinism
        for nb in neighbors(*start):
            fwd = (start, nb)
            if fwd in visited:
                continue

            # ── Trace branch: start → nb → ... → next node pixel ────────────
            path = [start, nb]
            visited.add(fwd)
            visited.add((nb, start))

            prev, cur = start, nb
            while cur not in node_set:
                nbs = [n for n in neighbors(*cur) if n != prev]
                if not nbs:
                    break
                nxt = nbs[0]
                fwd2 = (cur, nxt)
                if fwd2 in visited:
                    break
                visited.add(fwd2)
                visited.add((nxt, cur))
                path.append(nxt)
                prev, cur = cur, nxt

            if len(path) >= 2:
                coords = [to_coord(r, c) for r, c in path]
                line = LineString(coords)
                if line.length > 1e-9:
                    branches.append(line)

    return branches


def _medial_axis_skeleton(poly, config: WalkGraphConfig, is_open_area: bool = False) -> list:
    """
    Raster medial axis with distance-transform pruning, then branch-tracing.

    Distance-transform value at each skeleton pixel = clearance from boundary.
    Pixels with clearance < min_radius are pruned.  This removes noisy thin
    branches and pixel-edge artefacts while preserving the main axis.
    """
    if not _HAVE_DEPS:
        return _long_axis_fallback(poly)

    res = config.raster_resolution

    # Try rasterising; fall back to coarser resolution if too large
    for scale in (1, 2, 4):
        try:
            mask, xs, ys = _rasterise(poly, res * scale, config.raster_max_cells)
            used_res = res * scale
            break
        except ValueError:
            continue
    else:
        return _long_axis_fallback(poly)

    if mask.sum() < 4:
        return _long_axis_fallback(poly)

    # Distance transform  (in pixels)
    dist = distance_transform_edt(mask)

    # Skeleton
    skel = _skeletonize(mask)

    # Prune by clearance
    min_r = (config.medial_axis_open_area_min_radius if is_open_area
             else config.medial_axis_min_radius)
    min_r_px = min_r / used_res

    pruned = skel & (dist >= min_r_px)

    if pruned.sum() == 0:
        # Relax to half threshold before giving up
        pruned = skel & (dist >= min_r_px * 0.5)

    if pruned.sum() == 0:
        return _long_axis_fallback(poly)

    return _vectorize_skeleton(pruned, xs, ys)


# ─────────────────────────────────────────────────────────────────────────────
# 5. Main entry: build skeleton for all components
# ─────────────────────────────────────────────────────────────────────────────

def build_skeleton(
    components: gpd.GeoDataFrame,
    config: WalkGraphConfig,
) -> gpd.GeoDataFrame:
    """
    Compute skeleton for every component in the layer_components GeoDataFrame.
    Returns a GeoDataFrame of LineStrings with method and provenance columns.
    """
    _empty = gpd.GeoDataFrame(
        columns=["_layer_key", "cluster_id", "component_id",
                 "shape_type", "skeleton_method", "length_m", "geometry"],
        geometry="geometry",
        crs=getattr(components, "crs", None),
    )

    if components is None or components.empty:
        return _empty

    crs = components.crs
    rows = []

    for _, comp in components.iterrows():
        poly = comp.geometry
        if poly is None or poly.is_empty:
            continue

        shape_type = comp.get("shape_type", "complex")
        is_open = shape_type == "open_area"

        if shape_type == "linear":
            lines = _voronoi_centerline(poly, config)
            method = "voronoi"
        else:
            lines = _medial_axis_skeleton(poly, config, is_open_area=is_open)
            method = "medial_axis"

        # Fallback if nothing was produced
        if not lines:
            lines = _long_axis_fallback(poly)
            method = "fallback_long_axis"

        for line in lines:
            if line is None or line.is_empty:
                continue

            # Clip to a slightly buffered polygon to avoid floating-point leakage
            clip_buf = poly.buffer(0.1)
            clipped = line.intersection(clip_buf)

            for part in _line_parts(clipped):
                if part.length < config.min_edge_length:
                    continue
                rows.append({
                    "_layer_key": comp.get("_layer_key", ""),
                    "cluster_id": comp.get("cluster_id", 0),
                    "component_id": comp.get("component_id", 0),
                    "shape_type": shape_type,
                    "skeleton_method": method,
                    "length_m": float(part.length),
                    "geometry": part,
                })

    if not rows:
        return _empty

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=crs).reset_index(drop=True)
