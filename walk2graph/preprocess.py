from __future__ import annotations

import geopandas as gpd
import shapely
from shapely.geometry import Polygon

from .config import WalkGraphConfig


def clean_input_polygons(
    gdf: gpd.GeoDataFrame,
    config: WalkGraphConfig,
) -> gpd.GeoDataFrame:
    """
    Reproject, force 2D, make valid, explode, drop tiny polygons.
    Optionally fill holes.
    """
    gdf = gdf.copy()

    # CRS
    if gdf.crs is None and config.fallback_crs:
        gdf = gdf.set_crs(config.fallback_crs)
    if config.target_crs:
        gdf = gdf.to_crs(config.target_crs)

    # Force 2D
    if config.force_2d:
        gdf["geometry"] = gdf.geometry.apply(
            lambda g: shapely.force_2d(g) if g is not None else None
        )

    # Explode multi-part → one row per polygon
    gdf = gdf.explode(index_parts=False).reset_index(drop=True)

    # Make valid
    gdf["geometry"] = gdf.geometry.apply(
        lambda g: shapely.make_valid(g) if g is not None else None
    )

    # Keep only actual Polygons
    gdf = gdf[gdf.geometry.notna() & (gdf.geometry.geom_type == "Polygon")].copy()

    # Drop tiny polygons
    gdf = gdf[gdf.geometry.area >= config.min_polygon_area].copy()

    # Optional hole filling
    if config.fill_holes:
        def _fill(poly: Polygon) -> Polygon:
            if config.fill_holes_max_area > 0:
                keep = [r for r in poly.interiors
                        if Polygon(r).area > config.fill_holes_max_area]
            else:
                keep = []
            return Polygon(poly.exterior, keep)
        gdf["geometry"] = gdf.geometry.apply(_fill)

    return gdf.reset_index(drop=True)
