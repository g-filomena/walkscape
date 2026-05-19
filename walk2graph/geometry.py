from __future__ import annotations

import math
import numpy as np
import shapely
from shapely.geometry import Polygon, MultiPolygon, GeometryCollection, Point, LineString, MultiLineString
from shapely.ops import unary_union, linemerge


def norm_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip().casefold()


def is_empty(geom) -> bool:
    return geom is None or geom.is_empty


def force_2d_safe(geom):
    if is_empty(geom):
        return geom
    try:
        return shapely.force_2d(geom)
    except Exception:
        return geom


def polygon_parts(geom) -> list:
    if is_empty(geom):
        return []

    if geom.geom_type == "Polygon":
        return [geom]

    if geom.geom_type == "MultiPolygon":
        return list(geom.geoms)

    if hasattr(geom, "geoms"):
        out = []
        for part in geom.geoms:
            out.extend(polygon_parts(part))
        return out

    return []


def line_parts(geom) -> list:
    if is_empty(geom):
        return []

    if geom.geom_type == "LineString":
        return [geom]

    if geom.geom_type == "MultiLineString":
        return list(geom.geoms)

    if hasattr(geom, "geoms"):
        out = []
        for part in geom.geoms:
            out.extend(line_parts(part))
        return out

    return []


def fill_polygon_holes(poly: Polygon) -> Polygon:
    return Polygon(poly.exterior)


def fill_holes(geom):
    if is_empty(geom):
        return geom

    parts = []
    for poly in polygon_parts(geom):
        if not poly.is_empty:
            parts.append(fill_polygon_holes(poly))

    if not parts:
        return GeometryCollection()

    if len(parts) == 1:
        return parts[0]

    return MultiPolygon(parts)


def clean_geom_base(geom, fill_internal_rings=True, force_2d=True):
    if is_empty(geom):
        return GeometryCollection()

    if force_2d:
        geom = force_2d_safe(geom)

    geom = shapely.make_valid(geom)

    if fill_internal_rings:
        geom = fill_holes(geom)

    return geom


def oriented_rectangle_metrics(geom) -> dict:
    if is_empty(geom) or geom.area <= 0:
        return {
            "area_m2": 0.0,
            "perimeter_m": 0.0,
            "compactness": 0.0,
            "rect_area": 0.0,
            "rect_fill": 0.0,
            "hull_area": 0.0,
            "hull_fill": 0.0,
            "long_side": 0.0,
            "short_side": 0.0,
            "elongation": 0.0,
            "mean_width": 0.0,
        }

    area = float(geom.area)
    perimeter = float(geom.length)

    compactness = 4.0 * math.pi * area / (perimeter ** 2) if perimeter > 0 else 0.0

    rect = geom.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)

    side_lengths = []
    if len(coords) >= 5:
        for i in range(4):
            side_lengths.append(LineString([coords[i], coords[i + 1]]).length)

    long_side = max(side_lengths) if side_lengths else 0.0
    short_side = min(side_lengths) if side_lengths else 0.0
    elongation = long_side / short_side if short_side > 0 else 0.0
    mean_width = area / long_side if long_side > 0 else 0.0

    rect_area = float(rect.area)
    hull_area = float(geom.convex_hull.area)

    return {
        "area_m2": area,
        "perimeter_m": perimeter,
        "compactness": compactness,
        "rect_area": rect_area,
        "rect_fill": area / rect_area if rect_area > 0 else 0.0,
        "hull_area": hull_area,
        "hull_fill": area / hull_area if hull_area > 0 else 0.0,
        "long_side": long_side,
        "short_side": short_side,
        "elongation": elongation,
        "mean_width": mean_width,
    }


def long_axis_line(geom, clip_to_polygon=True, buffer_eps=1e-6):
    if is_empty(geom):
        return None

    parts = polygon_parts(geom)
    if not parts:
        return None

    poly = max(parts, key=lambda g: g.area)
    rect = poly.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:-1]

    if len(coords) != 4:
        return None

    edges = []
    for i in range(4):
        p1 = coords[i]
        p2 = coords[(i + 1) % 4]
        edge = LineString([p1, p2])
        edges.append((edge.length, p1, p2))

    short_edges = sorted(edges, key=lambda item: item[0])[:2]

    midpoints = []
    for _, p1, p2 in short_edges:
        midpoints.append(((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0))

    if len(midpoints) != 2:
        return None

    axis = LineString(midpoints)

    if not clip_to_polygon:
        return axis

    clipped = axis.intersection(poly.buffer(buffer_eps))

    if clipped.is_empty:
        return axis

    if clipped.geom_type == "LineString":
        return clipped

    if clipped.geom_type == "MultiLineString":
        return max(list(clipped.geoms), key=lambda g: g.length)

    return axis


def oriented_axes_and_diagonals(geom, include_axes=True, include_diagonals=True, clip_to_polygon=True, buffer_eps=1e-6):
    if is_empty(geom):
        return []

    poly = max(polygon_parts(geom), key=lambda g: g.area)
    rect = poly.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:-1]

    if len(coords) != 4:
        return []

    lines = []

    # Edge midpoints.
    mids = []
    for i in range(4):
        p1 = coords[i]
        p2 = coords[(i + 1) % 4]
        mids.append(((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0))

    if include_axes:
        lines.append(LineString([mids[0], mids[2]]))
        lines.append(LineString([mids[1], mids[3]]))

    if include_diagonals:
        lines.append(LineString([coords[0], coords[2]]))
        lines.append(LineString([coords[1], coords[3]]))

    out = []
    for line in lines:
        if line.is_empty or line.length == 0:
            continue

        if clip_to_polygon:
            clipped = line.intersection(poly.buffer(buffer_eps))
            for part in line_parts(clipped):
                if not part.is_empty and part.length > 0:
                    out.append(part)
        else:
            out.append(line)

    return out


def safe_linemerge(geom):
    if is_empty(geom):
        return None

    if geom.geom_type == "LineString":
        return geom

    lines = line_parts(geom)

    if not lines:
        return None

    if len(lines) == 1:
        return lines[0]

    return linemerge(MultiLineString(lines))


def union_and_linemerge(lines):
    lines = [line for line in lines if line is not None and not line.is_empty]

    if not lines:
        return None

    if len(lines) == 1:
        return lines[0]

    return safe_linemerge(unary_union(lines))


def xy_key(point: Point, precision: float):
    return (
        round(float(point.x) / precision) * precision,
        round(float(point.y) / precision) * precision,
    )
