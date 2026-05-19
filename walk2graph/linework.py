from __future__ import annotations

import pandas as pd
import geopandas as gpd

from .geometry import long_axis_line, oriented_axes_and_diagonals, line_parts


def _empty_lines(crs):
    return gpd.GeoDataFrame(
        columns=["source_feature_id", "source_row_id", "graph_class", "line_type", "geometry", "length_m"],
        geometry="geometry",
        crs=crs,
    )


def build_axis_lines(polygons: gpd.GeoDataFrame, config, line_type: str) -> gpd.GeoDataFrame:
    if polygons is None or polygons.empty:
        return _empty_lines(getattr(polygons, "crs", None))

    rows = []

    for idx, row in polygons.iterrows():
        line = long_axis_line(
            row.geometry,
            clip_to_polygon=True,
            buffer_eps=config.axis_clip_buffer,
        )

        if line is None or line.is_empty:
            continue

        for part in line_parts(line):
            if part.length < config.min_axis_length:
                continue

            rows.append(
                {
                    "source_feature_id": row.get("source_feature_id", idx),
                    "source_row_id": row.get("source_row_id", idx),
                    "graph_class": row.get("graph_class", None),
                    "line_type": line_type,
                    "geometry": part,
                    "length_m": part.length,
                }
            )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=polygons.crs)


def build_open_area_mesh(polygons: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    if polygons is None or polygons.empty or not config.build_open_area_mesh:
        return _empty_lines(getattr(polygons, "crs", None))

    rows = []

    for idx, row in polygons.iterrows():
        mesh_lines = oriented_axes_and_diagonals(
            row.geometry,
            include_axes=config.open_area_include_axes,
            include_diagonals=config.open_area_include_diagonals,
            clip_to_polygon=True,
            buffer_eps=config.axis_clip_buffer,
        )

        for line_id, line in enumerate(mesh_lines):
            for part in line_parts(line):
                if part.length < config.open_area_min_mesh_line_length:
                    continue

                rows.append(
                    {
                        "source_feature_id": row.get("source_feature_id", idx),
                        "source_row_id": row.get("source_row_id", idx),
                        "graph_class": row.get("graph_class", None),
                        "line_type": "open_area_mesh",
                        "mesh_line_id": line_id,
                        "geometry": part,
                        "length_m": part.length,
                    }
                )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=polygons.crs)


def build_complex_corridor_lines(polygons: gpd.GeoDataFrame, config) -> gpd.GeoDataFrame:
    if polygons is None or polygons.empty:
        return _empty_lines(getattr(polygons, "crs", None))

    if config.complex_corridor_backend == "raster":
        try:
            from .raster_skeleton import build_raster_skeleton_lines
            out = build_raster_skeleton_lines(polygons, config)
            if out is not None and not out.empty:
                return out
        except Exception:
            pass

        return build_axis_lines(polygons, config, line_type="complex_corridor_axis_fallback")

    if config.complex_corridor_backend == "pygeoops":
        try:
            import pygeoops
        except Exception:
            return build_axis_lines(polygons, config, line_type="complex_corridor_axis_fallback")

        rows = []

        for idx, row in polygons.iterrows():
            try:
                centre = pygeoops.centerline(
                    row.geometry,
                    densify_distance=config.pygeoops_densify_distance,
                    min_branch_length=config.pygeoops_min_branch_length,
                    simplifytolerance=config.pygeoops_simplify_tolerance,
                    extend=False,
                )
            except Exception:
                centre = long_axis_line(row.geometry, clip_to_polygon=True, buffer_eps=config.axis_clip_buffer)

            for part in line_parts(centre):
                if part.length < config.min_axis_length:
                    continue

                rows.append(
                    {
                        "source_feature_id": row.get("source_feature_id", idx),
                        "source_row_id": row.get("source_row_id", idx),
                        "graph_class": row.get("graph_class", None),
                        "line_type": "complex_corridor_pygeoops",
                        "geometry": part,
                        "length_m": part.length,
                    }
                )

        return gpd.GeoDataFrame(rows, geometry="geometry", crs=polygons.crs)

    return build_axis_lines(polygons, config, line_type="complex_corridor_axis")


def build_linework(classified: gpd.GeoDataFrame, config) -> dict[str, gpd.GeoDataFrame]:
    crs = classified.crs

    layers = {}

    layers["crossing_axes"] = build_axis_lines(
        classified[classified["graph_class"] == "crossing"].copy(),
        config,
        line_type="crossing_axis",
    )

    layers["manual_connector_axes"] = build_axis_lines(
        classified[classified["graph_class"] == "manual_connector"].copy(),
        config,
        line_type="manual_connector_axis",
    )

    layers["axis_corridor_lines"] = build_axis_lines(
        classified[classified["graph_class"] == "axis_corridor"].copy(),
        config,
        line_type="axis_corridor",
    )

    layers["complex_corridor_lines"] = build_complex_corridor_lines(
        classified[classified["graph_class"] == "complex_corridor"].copy(),
        config,
    )

    layers["open_area_mesh"] = build_open_area_mesh(
        classified[classified["graph_class"] == "open_area"].copy(),
        config,
    )

    parts = [
        gdf for gdf in layers.values()
        if gdf is not None and not gdf.empty
    ]

    if parts:
        raw_linework = gpd.GeoDataFrame(
            pd.concat(parts, ignore_index=True),
            geometry="geometry",
            crs=crs,
        )
        raw_linework["length_m"] = raw_linework.geometry.length
    else:
        raw_linework = _empty_lines(crs)

    layers["raw_linework"] = raw_linework

    return layers
