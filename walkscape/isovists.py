"""How open each street is, and how many corners along it hide what is beyond them.

The isovist from a point is the area visible from it (Benedikt 1979). Seen from a street, its
size is how open the street is - how far ahead and around a pedestrian can see - and the corners
along its edge, where the view stops at one building and continues past it, are where someone
could stand unseen: the prospect and refuge of Fisher and Nasar (1992). `street_isovists` casts
rays from points along every street and summarises each street by them; what is measured on one
isovist is `cityImage.isovist_measures`.

Needs cityImage (`pip install walkscape[streets]`).
"""
from __future__ import annotations

import numpy as np
import shapely

from .from_osm._osm import _require_cityimage

ISOVIST_COLUMNS = [
    "iso_points",
    "iso_area_mean",
    "iso_area_min",
    "iso_compactness_mean",
    "iso_occlusions_mean",
    "iso_occlusivity_mean",
]


def _isovist_measures():
    return _require_cityimage("street_isovists").isovist_measures


def _obstruction_segments(obstructions_gdf):
    """The boundary of every obstruction as line segments, grouped by obstruction.

    Returns the polygons the segments came from (one per part of a multipolygon), the start and
    end of every segment, which polygon each belongs to, and for each polygon the slice of the
    segment arrays that holds its boundary.
    """
    polygons = []
    for geometry in obstructions_gdf.geometry:
        if geometry is None or geometry.is_empty:
            continue
        parts = geometry.geoms if geometry.geom_type == "MultiPolygon" else [geometry]
        polygons.extend(p for p in parts if p.geom_type == "Polygon" and not p.is_empty)
    if not polygons:
        empty = np.empty((0, 2))
        return [], empty, empty, np.empty(0, dtype=np.int64), np.zeros(1, dtype=np.int64)
    starts, ends, owners, offsets = [], [], [], [0]
    for n, polygon in enumerate(polygons):
        count = 0
        for ring in [polygon.exterior, *polygon.interiors]:
            coords = np.asarray(ring.coords)[:, :2]
            starts.append(coords[:-1])
            ends.append(coords[1:])
            count += len(coords) - 1
        owners.append(np.full(count, n, dtype=np.int64))
        offsets.append(offsets[-1] + count)
    return (
        polygons,
        np.concatenate(starts),
        np.concatenate(ends),
        np.concatenate(owners),
        np.asarray(offsets, dtype=np.int64),
    )


def _cast_rays(origin, directions, max_distance, seg_start, seg_end):
    """Distance along each ray to the first segment it meets, and which segment; the full
    ``max_distance`` and -1 for a ray that meets none."""
    if len(seg_start) == 0:
        return np.full(len(directions), max_distance), np.full(len(directions), -1)
    w = seg_start - origin  # (M, 2)
    e = seg_end - seg_start  # (M, 2)
    dx, dy = directions[:, 0][:, None], directions[:, 1][:, None]
    den = dx * e[:, 1][None, :] - dy * e[:, 0][None, :]  # (K, M)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0])[None, :] / den
        u = (w[:, 0][None, :] * dy - w[:, 1][None, :] * dx) / den
    valid = (np.abs(den) > 1e-12) & (u >= 0.0) & (u <= 1.0) & (t > 1e-9) & (t <= max_distance)
    t = np.where(valid, t, np.inf)
    nearest = np.argmin(t, axis=1)
    distance = t[np.arange(len(directions)), nearest]
    met = np.isfinite(distance)
    return np.where(met, distance, max_distance), np.where(met, nearest, -1)


def _observer_points(edges_gdf, spacing):
    """Points along every edge, ``spacing`` apart and centred on it; at least one per edge."""
    points, owners = [], []
    for n, line in enumerate(edges_gdf.geometry):
        count = max(1, int(round(line.length / spacing)))
        for i in range(count):
            p = line.interpolate((i + 0.5) / count, normalized=True)
            points.append((p.x, p.y))
            owners.append(n)
    return np.asarray(points, dtype=float).reshape(-1, 2), np.asarray(owners, dtype=np.int64)


_ISOVIST_CONTEXT = None


def _init_isovist_worker(context):
    global _ISOVIST_CONTEXT
    context = dict(context)
    context["tree"] = shapely.STRtree(context["polygons"])
    _ISOVIST_CONTEXT = context


def _isovist_chunk(points):
    """Measures for a block of observer points: one row of ``(area, compactness, occlusions,
    occlusivity)`` per point."""
    isovist_measures = _isovist_measures()
    c = _ISOVIST_CONTEXT
    max_distance = c["max_distance"]
    tree, offsets = c["tree"], c["offsets"]
    seg_start, seg_end, seg_owner = c["seg_start"], c["seg_end"], c["seg_owner"]
    angles = np.arange(c["n_rays"]) * (2.0 * np.pi / c["n_rays"])
    directions = np.column_stack([np.cos(angles), np.sin(angles)])
    observers = shapely.points(points)
    near = [[] for _ in range(len(points))]
    inside = [set() for _ in range(len(points))]
    if len(c["polygons"]):
        for i, j in zip(*tree.query(shapely.buffer(observers, max_distance, quad_segs=2))):
            near[i].append(j)
        for i, j in zip(*tree.query(observers, predicate="within")):
            inside[i].add(j)
    out = np.empty((len(points), 4))
    for i, origin in enumerate(points):
        # An obstruction the observer stands inside does not block its view: a pavement under an
        # arcade, or a footway mapped across a building's footprint.
        owners = sorted(j for j in near[i] if j not in inside[i])
        walls = np.full((len(directions), 4), np.nan)
        if owners:
            idx = np.concatenate([np.arange(offsets[j], offsets[j + 1]) for j in owners])
            radii, hit = _cast_rays(origin, directions, max_distance, seg_start[idx], seg_end[idx])
            met = hit >= 0
            hits = np.where(met, seg_owner[idx][np.maximum(hit, 0)], -1)
            segment = idx[hit[met]]
            walls[met] = np.hstack([seg_start[segment] - origin, seg_end[segment] - origin])
        else:
            radii = np.full(len(directions), max_distance)
            hits = np.full(len(directions), -1)
        out[i] = isovist_measures(radii, hits, c["min_jump"], c["jump_ratio"], walls)
    return out


def street_isovists(
    edges_gdf,
    obstructions_gdf,
    spacing=20.0,
    n_rays=64,
    max_distance=100.0,
    min_jump=2.0,
    jump_ratio=0.5,
    num_workers=1,
    chunk_size=2000,
):
    """How open each street is, and how many corners along it hide what is beyond them.

    Isovists are computed from points along every street, ``spacing`` apart, with ``n_rays`` rays
    reaching out to ``max_distance`` and stopping at the first obstruction boundary they meet. An
    obstruction the point stands inside is ignored. See ``cityImage.isovist_measures`` for what is
    measured on each isovist.

    Parameters
    ----------
    edges_gdf
        Street segments, in a projected CRS.
    obstructions_gdf
        Polygons that block the view (building footprints), in the same CRS.
    spacing
        Distance between observer points along a street; every street has at least one, at its
        middle.
    n_rays
        Rays per isovist, equally spaced around the circle.
    max_distance
        Length of a ray that meets nothing, in CRS units: the radius beyond which openness is no
        longer told apart.
    min_jump, jump_ratio
        The test for an occluding edge; see ``cityImage.isovist_measures``.
    num_workers
        Processes to compute the observer points in; 1 computes them here. Workers start from a
        fork server where there is one, otherwise they spawn.
    chunk_size
        Observer points per unit of work.

    Returns
    -------
    pandas.DataFrame
        Indexed like ``edges_gdf``, with ``iso_points`` (observer points on the street),
        ``iso_area_mean`` and ``iso_area_min`` (isovist area), ``iso_compactness_mean``,
        ``iso_occlusions_mean`` (occluding edges per isovist) and ``iso_occlusivity_mean``
        (their length per isovist).
    """
    import concurrent.futures
    import multiprocessing

    import pandas as pd

    _isovist_measures()     # fail here, not in a worker, when cityImage is missing
    if (
        edges_gdf.crs is not None
        and obstructions_gdf.crs is not None
        and edges_gdf.crs != obstructions_gdf.crs
    ):
        raise ValueError("edges_gdf and obstructions_gdf must share a CRS")
    polygons, seg_start, seg_end, seg_owner, offsets = _obstruction_segments(obstructions_gdf)
    points, point_edge = _observer_points(edges_gdf, spacing)
    context = {
        "polygons": polygons,
        "seg_start": seg_start,
        "seg_end": seg_end,
        "seg_owner": seg_owner,
        "offsets": offsets,
        "n_rays": n_rays,
        "max_distance": float(max_distance),
        "min_jump": min_jump,
        "jump_ratio": jump_ratio,
    }
    chunks = [points[i : i + chunk_size] for i in range(0, len(points), chunk_size)]
    if num_workers <= 1 or len(chunks) <= 1:
        _init_isovist_worker(context)
        results = [_isovist_chunk(chunk) for chunk in chunks]
    else:
        methods = multiprocessing.get_all_start_methods()
        method = "forkserver" if "forkserver" in methods else "spawn"
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=num_workers,
            mp_context=multiprocessing.get_context(method),
            initializer=_init_isovist_worker,
            initargs=(context,),
        ) as pool:
            results = list(pool.map(_isovist_chunk, chunks))
    measures = np.vstack(results) if results else np.empty((0, 4))

    per_point = pd.DataFrame(measures, columns=["area", "compactness", "occlusions", "occlusivity"])
    per_point["edge"] = point_edge
    grouped = per_point.groupby("edge")
    summary = pd.DataFrame(
        {
            "iso_points": grouped.size(),
            "iso_area_mean": grouped["area"].mean(),
            "iso_area_min": grouped["area"].min(),
            "iso_compactness_mean": grouped["compactness"].mean(),
            "iso_occlusions_mean": grouped["occlusions"].mean(),
            "iso_occlusivity_mean": grouped["occlusivity"].mean(),
        }
    )
    summary.index = edges_gdf.index[summary.index.to_numpy()]
    return summary.reindex(edges_gdf.index)[ISOVIST_COLUMNS]
