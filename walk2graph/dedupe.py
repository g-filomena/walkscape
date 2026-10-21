"""
Cross-layer overlap dedup for walk2graph (v0.6).

When layers cover the same ground (e.g. a coarse pedestrian-zone layer over
detailed sidewalk cadastre), each polygon is skeletonised independently and you
get duplicate parallel centerlines. This removes the duplication by DROPPING a
polygon entirely when most of it is already covered by a higher-priority layer
(rather than subtracting it, which would leave Swiss-cheese slivers / fragment
piazze). Polygons that merely *touch* across layers, or that add genuinely new
area, are kept whole — so distinct adjacent surfaces (e.g. a shared roadway
beside its sidewalks) keep their own centerlines.

Priority: explicit `layer_priority` if given, else automatic — the layer with
the smaller median polygon area (finer geometry) wins.
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely


def dedupe_layer_overlaps(
    gdf: gpd.GeoDataFrame,
    layer_col: str = "_layer_name",
    layer_priority: tuple = (),
    drop_if_covered: float = 0.7,
) -> gpd.GeoDataFrame:
    """Drop polygons whose area is >= `drop_if_covered` already covered by a
    higher-priority layer."""
    if layer_col not in gdf.columns:
        return gdf

    layers = list(gdf[layer_col].dropna().unique())
    if len(layers) <= 1:
        return gdf

    if layer_priority:
        order = [l for l in layer_priority if l in layers]
        order += [l for l in layers if l not in order]
    else:
        med = {l: gdf.loc[gdf[layer_col] == l].geometry.area.median()
               for l in layers}
        order = sorted(layers, key=lambda l: med.get(l, 1e18))

    # Higher-priority coverage is kept as a *list* of polygons behind an
    # STRtree, not as one accumulated union: unioning the whole city after each
    # layer, then intersecting every polygon against that single huge geometry,
    # is quadratic in practice and dominated the runtime on a full-city run.
    # Each polygon is now tested only against the few that actually overlap it.
    covering: list = []
    out = []
    for layer in order:
        sub = gdf[gdf[layer_col] == layer]
        if covering and not sub.empty:
            cov_arr = np.asarray(covering, dtype=object)
            sub_arr = np.asarray(sub.geometry.values, dtype=object)
            tree = shapely.STRtree(cov_arr)
            src, tgt = tree.query(sub_arr, predicate="intersects")
            covered_area = np.zeros(len(sub_arr))
            if src.size:
                pieces = shapely.intersection(sub_arr[src], cov_arr[tgt])
                order_idx = np.argsort(src, kind="stable")
                src_s, pieces = src[order_idx], pieces[order_idx]
                bounds = np.flatnonzero(np.diff(src_s, prepend=-1))
                for b, e in zip(bounds, np.append(bounds[1:], len(src_s))):
                    # union the overlapping pieces so shared ground between two
                    # higher-priority polygons is not counted twice
                    covered_area[src_s[b]] = shapely.union_all(pieces[b:e]).area
            own = shapely.area(sub_arr)
            frac = np.divide(covered_area, own, out=np.zeros_like(own),
                             where=own > 0)
            sub = sub[frac < drop_if_covered]
        if not sub.empty:
            out.append(sub)
            covering.extend(sub.geometry.values)

    if not out:
        return gdf.iloc[0:0]
    return gpd.GeoDataFrame(pd.concat(out, ignore_index=True),
                            geometry="geometry", crs=gdf.crs)
