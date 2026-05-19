from __future__ import annotations

import geopandas as gpd
import shapely
from shapely.ops import unary_union
from tqdm.auto import tqdm

from .geometry import clean_geom_base, polygon_parts, norm_text


def clean_input_polygons(gdf: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    if gdf is None or gdf.empty:
        raise ValueError("Input GeoDataFrame is empty.")

    out = gdf.copy()

    if out.crs is None:
        out = out.set_crs(config.fallback_crs)

    if config.target_crs is not None:
        out = out.to_crs(config.target_crs)

    if "source_feature_id" not in out.columns:
        out["source_feature_id"] = [str(i) for i in range(len(out))]

    rows = []

    for idx, row in out.iterrows():
        geom = clean_geom_base(
            row.geometry,
            fill_internal_rings=config.fill_holes,
            force_2d=config.force_2d,
        )

        for part_id, poly in enumerate(polygon_parts(geom)):
            if poly.is_empty or poly.area < config.min_polygon_area:
                continue

            item = row.drop(labels=["geometry"]).to_dict()
            item["source_row_id"] = idx
            item["polygon_part_id"] = part_id
            item["geometry"] = poly
            rows.append(item)

    cleaned = gpd.GeoDataFrame(rows, geometry="geometry", crs=out.crs)

    if cleaned.empty:
        return gpd.GeoDataFrame(
            columns=list(out.columns) + ["source_row_id", "polygon_part_id"],
            geometry="geometry",
            crs=out.crs,
        )

    cleaned["area_m2"] = cleaned.geometry.area
    cleaned["perimeter_m"] = cleaned.geometry.length

    return cleaned


def _is_protected_contained(row, config) -> bool:
    value = norm_text(row.get("walkable_type", ""))
    protected = {norm_text(v) for v in config.protected_contained_types}
    return value in protected


def remove_contained_polygons(gdf: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    if gdf is None or gdf.empty:
        return gdf

    work = gdf.copy().reset_index(drop=True)
    work["__area"] = work.geometry.area

    # Larger polygons first.
    order = work.sort_values("__area", ascending=False).index.to_list()
    dropped = set()

    sindex = work.sindex

    for i in order:
        if i in dropped:
            continue

        geom_i = work.geometry.iloc[i]

        if geom_i is None or geom_i.is_empty:
            dropped.add(i)
            continue

        candidate_idx = list(sindex.query(geom_i, predicate="contains"))

        for j in candidate_idx:
            if j == i or j in dropped:
                continue

            geom_j = work.geometry.iloc[j]

            if geom_j is None or geom_j.is_empty:
                dropped.add(j)
                continue

            if _is_protected_contained(work.iloc[j], config):
                continue

            # If j is contained by i and smaller, drop j.
            if geom_i.contains(geom_j) and work["__area"].iloc[j] <= work["__area"].iloc[i]:
                dropped.add(j)

    out = work.drop(index=list(dropped)).drop(columns=["__area"]).reset_index(drop=True)
    out["area_m2"] = out.geometry.area
    out["perimeter_m"] = out.geometry.length
    return out


def graph_priority(row) -> int:
    wt = norm_text(row.get("walkable_type", ""))

    if wt in {"zebra_crossing", "crossing", "pedestrian_crossing", "attraversamento", "attraversamenti_pedonali"}:
        return 100

    if wt in {"manual_connection", "stairs", "ramp"}:
        return 95

    if wt in {"cycle_area_connection", "traffic_island_connection"}:
        return 80

    if wt in {"pedestrian_circulation_area", "vehicular_area_promiscuous_pedestrian"}:
        return 70

    if wt in {"ordinance_pedestrian_area", "transport_infrastructure_pedestrian"}:
        return 50

    return 40


def resolve_overlaps_by_priority(gdf: gpd.GeoDataFrame, config, show_progress: bool = False) -> gpd.GeoDataFrame:
    if gdf is None or gdf.empty:
        return gdf

    work = gdf.copy().reset_index(drop=True)
    work["__priority"] = work.apply(graph_priority, axis=1)
    work["__area"] = work.geometry.area

    work = work.sort_values(["__priority", "__area"], ascending=[False, False]).reset_index(drop=True)

    accepted_geoms = []
    accepted_rows = []

    iterator = work.iterrows()
    if show_progress:
        iterator = tqdm(iterator, total=len(work), desc="Resolving polygon overlaps")

    for _, row in iterator:
        geom = row.geometry

        if geom is None or geom.is_empty:
            continue

        if accepted_geoms:
            mask = unary_union(accepted_geoms)
            try:
                geom = geom.difference(mask)
            except Exception:
                geom = shapely.make_valid(geom).difference(shapely.make_valid(mask))

        for part_id, part in enumerate(polygon_parts(geom)):
            if part.is_empty or part.area < config.min_polygon_area:
                continue

            item = row.drop(labels=["geometry"]).to_dict()
            item["overlap_part_id"] = part_id
            item["geometry"] = part
            accepted_rows.append(item)
            accepted_geoms.append(part)

    out = gpd.GeoDataFrame(accepted_rows, geometry="geometry", crs=gdf.crs)

    if out.empty:
        return gpd.GeoDataFrame(columns=gdf.columns, geometry="geometry", crs=gdf.crs)

    out = out.drop(columns=[c for c in ["__priority", "__area"] if c in out.columns])
    out["area_m2"] = out.geometry.area
    out["perimeter_m"] = out.geometry.length

    return out.reset_index(drop=True)
