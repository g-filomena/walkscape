from __future__ import annotations

import numpy as np
import geopandas as gpd
import networkx as nx
from shapely.geometry import Point, LineString
from shapely.prepared import prep


def _require_skimage():
    try:
        from skimage.morphology import skeletonize
        return skeletonize
    except Exception as exc:
        raise ImportError(
            "Raster skeleton backend requires scikit-image. "
            "Install with `pip install scikit-image` or set "
            "`complex_corridor_backend='axis'`."
        ) from exc


def _raster_mask(poly, resolution: float, max_cells: int):
    minx, miny, maxx, maxy = poly.bounds
    pad = resolution * 4

    xs = np.arange(minx - pad, maxx + pad, resolution)
    ys = np.arange(miny - pad, maxy + pad, resolution)

    n_cells = len(xs) * len(ys)

    if n_cells > max_cells:
        raise ValueError(
            f"Raster skeleton mask too large: {n_cells:,} cells. "
            f"Increase raster_resolution or raster_max_cells."
        )

    prepared = prep(poly)
    mask = np.zeros((len(ys), len(xs)), dtype=bool)

    # Local rasterisation. This is intentionally simple and transparent.
    for r, y in enumerate(ys):
        row = []
        for x in xs:
            p = Point(float(x), float(y))
            row.append(prepared.contains(p) or prepared.touches(p))
        mask[r, :] = row

    return mask, xs, ys


def _pixel_graph(skel, xs, ys, connectivity: int = 8):
    rows, cols = np.where(skel)
    pix = set(zip(rows, cols))

    G = nx.Graph()

    if connectivity == 4:
        neighbours = [(-1, 0), (0, -1), (0, 1), (1, 0)]
    else:
        neighbours = [
            (-1, -1), (-1, 0), (-1, 1),
            (0, -1),           (0, 1),
            (1, -1),  (1, 0),  (1, 1),
        ]

    def coord(rc):
        r, c = rc
        return (float(xs[c]), float(ys[r]))

    for rc in pix:
        G.add_node(rc)

    for r, c in pix:
        for dr, dc in neighbours:
            nb = (r + dr, c + dc)
            if nb in pix:
                p1 = np.array(coord((r, c)))
                p2 = np.array(coord(nb))
                G.add_edge((r, c), nb, weight=float(np.linalg.norm(p2 - p1)))

    return G, coord


def _collapse_pixel_graph_to_branches(G, coord, min_branch_length: float, simplify_tolerance: float):
    # Anchors are terminal or junction pixels.
    anchors = {n for n, d in G.degree() if d != 2}

    branches = []
    visited = set()

    def edge_key(a, b):
        return tuple(sorted([a, b]))

    for start in anchors:
        for nb in list(G.neighbors(start)):
            ek = edge_key(start, nb)
            if ek in visited:
                continue

            path = [start, nb]
            visited.add(ek)

            prev = start
            curr = nb

            while curr not in anchors:
                next_nodes = [x for x in G.neighbors(curr) if x != prev]
                if len(next_nodes) != 1:
                    break

                nxt = next_nodes[0]
                visited.add(edge_key(curr, nxt))
                path.append(nxt)

                prev, curr = curr, nxt

            coords = [coord(rc) for rc in path]

            if len(coords) < 2:
                continue

            line = LineString(coords)

            if line.length < min_branch_length:
                continue

            if simplify_tolerance > 0:
                line = line.simplify(simplify_tolerance, preserve_topology=False)

            if line.length >= min_branch_length:
                branches.append(line)

    return branches


def raster_skeleton_lines(poly, config):
    """
    Convert a narrow/branched polygon into vector skeleton branches.

    Intended only for complex corridor polygons.
    """
    skeletonize = _require_skimage()

    mask, xs, ys = _raster_mask(
        poly,
        resolution=config.raster_resolution,
        max_cells=config.raster_max_cells,
    )

    if mask.sum() == 0:
        return []

    skel = skeletonize(mask)

    if skel.sum() == 0:
        return []

    G, coord = _pixel_graph(
        skel,
        xs,
        ys,
        connectivity=config.raster_connectivity,
    )

    branches = _collapse_pixel_graph_to_branches(
        G,
        coord,
        min_branch_length=config.raster_min_branch_length,
        simplify_tolerance=config.raster_simplify_tolerance,
    )

    # Keep only branches whose midpoint lies inside/touches polygon buffer.
    out = []
    for line in branches:
        if line.is_empty:
            continue

        mid = line.interpolate(0.5, normalized=True)

        if poly.buffer(config.raster_resolution * 1.5).contains(mid):
            out.append(line)

    return out


def build_raster_skeleton_lines(polygons_gdf: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    rows = []

    if polygons_gdf is None or polygons_gdf.empty:
        return gpd.GeoDataFrame(
            columns=["source_feature_id", "source_row_id", "graph_class", "line_type", "geometry", "length_m"],
            geometry="geometry",
            crs=getattr(polygons_gdf, "crs", None),
        )

    for idx, row in polygons_gdf.iterrows():
        try:
            lines = raster_skeleton_lines(row.geometry, config)
        except Exception:
            lines = []

        for branch_id, line in enumerate(lines):
            if line.length < config.raster_min_branch_length:
                continue

            rows.append(
                {
                    "source_feature_id": row.get("source_feature_id", idx),
                    "source_row_id": row.get("source_row_id", idx),
                    "graph_class": row.get("graph_class", "complex_corridor"),
                    "line_type": "complex_corridor_raster_skeleton",
                    "branch_id": branch_id,
                    "geometry": line,
                    "length_m": line.length,
                }
            )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=polygons_gdf.crs)
