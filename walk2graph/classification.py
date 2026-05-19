from __future__ import annotations

import geopandas as gpd

from .geometry import oriented_rectangle_metrics, norm_text


def _semantic_contains(row, values) -> bool:
    values = {norm_text(v) for v in values}

    candidates = [
        row.get("walkable_type", ""),
        row.get("ZONA", ""),
        row.get("Zona", ""),
        row.get("TIPO", ""),
        row.get("Tipo", ""),
        row.get("TRANSITO", ""),
        row.get("Transito", ""),
    ]

    for candidate in candidates:
        text = norm_text(candidate)
        if text in values:
            return True

        for value in values:
            if value and value in text:
                return True

    return False


def classify_single(row, config) -> str:
    area = float(row.get("area_m2", row.geometry.area))
    metrics = oriented_rectangle_metrics(row.geometry)

    if area < config.sliver_area_threshold:
        return "sliver"

    if _semantic_contains(row, config.crossing_types):
        return "crossing"

    if _semantic_contains(row, config.manual_connector_types):
        return "manual_connector"

    if _semantic_contains(row, config.open_area_types) and area >= config.open_area_min_area:
        return "open_area"

    elongation = metrics["elongation"]
    rect_fill = metrics["rect_fill"]
    compactness = metrics["compactness"]
    mean_width = metrics["mean_width"]

    # Strong straight/rectangular strip.
    if (
        elongation >= config.axis_corridor_min_elongation
        and rect_fill >= config.axis_corridor_min_rect_fill
    ):
        return "axis_corridor"

    # Narrow, irregular, low-fill corridor: likely bent/branched.
    # This captures cases where the global oriented rectangle is a bad abstraction.
    if (
        rect_fill <= config.complex_corridor_max_rect_fill
        and compactness <= config.complex_corridor_max_compactness
        and mean_width <= config.complex_corridor_max_mean_width
        and area < config.large_open_area_threshold
    ):
        return "complex_corridor"

    # Elongated but not clean enough for one axis.
    if elongation >= config.complex_corridor_min_elongation and area < config.large_open_area_threshold:
        return "complex_corridor"

    # Large or compact polygon: open area.
    if area >= config.large_open_area_threshold:
        return "open_area"

    if area >= config.open_area_min_area and compactness >= config.compact_open_threshold:
        return "open_area"

    return "small_area"


def classify_polygons(gdf: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    out = gdf.copy()

    metrics = out.geometry.apply(oriented_rectangle_metrics).apply(dict)

    import pandas as pd
    metrics_df = pd.DataFrame(metrics.tolist(), index=out.index)

    for col in metrics_df.columns:
        out[col] = metrics_df[col]

    out["graph_class"] = out.apply(lambda row: classify_single(row, config), axis=1)

    priority = {
        "crossing": 100,
        "manual_connector": 95,
        "axis_corridor": 80,
        "complex_corridor": 70,
        "open_area": 50,
        "small_area": 10,
        "sliver": 0,
    }

    out["graph_priority"] = out["graph_class"].map(priority).fillna(0).astype(int)

    return out
