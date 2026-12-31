"""OSM tag values, line bearings, the pedestrian filter, the highway and building downloads.

Shared by `streets`, `sidewalks` and `isovists`. The tag helpers and the filter are copied
rather than imported from cityImage, whose versions are private or (the filter) gone.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

# OSM-style affirmative spellings.
OSM_YES_VALUES = {"yes", "true", "1", "y"}

# Highway classes whose edges are walking surfaces in their own right.
WALKWAY_HIGHWAYS = {
    "footway",
    "pedestrian",
    "path",
    "steps",
    "corridor",
    "track",
    "bridleway",
    "cycleway",
}
# The roads, surfaces shared with vehicles. Any other value is neither: the platform of a tram
# stop often has the name of its street, and is no carriageway of it; an elevator, a bus stop, a
# road that is only proposed (2026-12-25).
ROAD_HIGHWAYS = {
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "motorway_link",
    "trunk_link",
    "primary_link",
    "secondary_link",
    "tertiary_link",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "road",
    "busway",
    "bus_guideway",
    "raceway",
    "escape",
    "construction",
}


def _as_tokens(value: Any) -> list[str]:
    """Return a normalised list of lowercase OSM tag tokens."""
    if isinstance(value, str):
        return [value.strip().lower()] if value.strip() else []
    if isinstance(value, Iterable) and not isinstance(value, (bytes, str)):
        tokens: list[str] = []
        for item in value:
            tokens.extend(_as_tokens(item))
        return tokens
    if pd.isna(value):
        return []
    token = str(value).strip().lower()
    return [token] if token else []


def _first_token(value: Any) -> str | None:
    """Return the first normalised OSM tag token, if available."""
    tokens = _as_tokens(value)
    return tokens[0] if tokens else None


def _ensure_columns(gdf: gpd.GeoDataFrame, columns: Iterable[str]) -> gpd.GeoDataFrame:
    """Ensure all requested columns exist, filled with NA values when absent."""
    gdf = gdf.copy()
    for column in columns:
        if column not in gdf.columns:
            gdf[column] = pd.NA
    return gdf


def _line_geometries_only(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Keep only LineString and MultiLineString geometries."""
    return gdf[gdf.geometry.geom_type.isin({"LineString", "MultiLineString"})].copy()


# A pedestrian area (``highway=pedestrian|footway`` + ``area=yes``) is walked round, as most
# routers do: it enters the network as the outline of its polygon (2026-12-10).
AREA_WALKWAY_HIGHWAYS = {"pedestrian", "footway"}


def _area_outlines(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """The lines of ``gdf``, and the pedestrian areas among its polygons as their outlines
    (every ring, holes included); other polygons are left out.

    A pedestrian area is a :data:`AREA_WALKWAY_HIGHWAYS` polygon tagged ``area=yes``, or a
    multipolygon relation (an area by definition, ``area=yes`` or not)."""
    lines = _line_geometries_only(gdf)
    polygons = gdf[gdf.geometry.geom_type.isin({"Polygon", "MultiPolygon"})]
    if polygons.empty:
        return lines

    def tokens(column):
        if column in polygons:
            return [set(_as_tokens(v)) for v in polygons[column]]
        if column in (polygons.index.names or []):
            return [set(_as_tokens(v)) for v in polygons.index.get_level_values(column)]
        return [set()] * len(polygons)

    keep = [
        bool(h & AREA_WALKWAY_HIGHWAYS) and bool(a & OSM_YES_VALUES or "relation" in e)
        for h, a, e in zip(tokens("highway"), tokens("area"), tokens("element"), strict=True)
    ]
    areas = polygons[keep].copy()
    if areas.empty:
        return lines
    areas = areas.set_geometry(areas.geometry.boundary)
    return pd.concat([lines, areas])


def _chord_bearings(geometries: np.ndarray) -> np.ndarray:
    """Return each line's first-to-last-point bearing in degrees, folded to [0, 180)."""
    lines = shapely.line_merge(geometries)
    first = shapely.get_point(lines, 0)
    last = shapely.get_point(lines, -1)
    dx = shapely.get_x(last) - shapely.get_x(first)
    dy = shapely.get_y(last) - shapely.get_y(first)
    return np.degrees(np.arctan2(dy, dx)) % 180.0


def _bearing_gap(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    gap = np.abs(a - b) % 180.0
    return np.minimum(gap, 180.0 - gap)


def _require_cityimage(what: str):
    try:
        import cityImage
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(f"{what} needs cityImage: pip install 'walkscape[streets]'") from exc
    return cityImage


# ── the pedestrian filter ──────────────────────────────────────────────────────────────────────
# Copied from cityImage 2.x (``cityImage.pedestrian``, removed in cityImage 3.0), with
# ``unclassified`` moved among the roads kept without evidence (2026-11-30). It says which OSM
# highway lines are walkable; it runs after the sidewalk rules (`walkscape.from_osm.sidewalks`), which
# judge every road whatever its fate here.

# Never walkable.
EXCLUDED_HIGHWAY_VALUES = {
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "busway",
    "construction",
    "proposed",
    "raceway",
}
EXCLUDED_ACCESS_VALUES = {"private", "no"}
# ``foot`` values that grant public pedestrian access, and those that take it away; ``foot``
# takes precedence over ``access``. ``use_sidepath`` means "walk on the parallel path".
PEDESTRIAN_OK_FOOT_VALUES = {"yes", "designated", "permissive", "destination", "official"}
FOOT_NO_VALUES = {"no", "use_sidepath", "discouraged", "private"}
# A ``sidewalk*`` value saying a sidewalk is there.
SIDEWALK_EVIDENCE_VALUES = OSM_YES_VALUES | {"both", "left", "right", "separate"}
# Walkable in their own right.
INHERENTLY_PEDESTRIAN_HIGHWAYS = {
    "footway",
    "pedestrian",
    "path",
    "steps",
    "corridor",
    "track",
    "bridleway",
}
KEEP_REGARDLESS = {"living_street"}
# Kept without evidence, flagged ``ped="noEvidence"``: when in doubt, people walk on them.
KEEP_WITH_EVIDENCE_FLAG = {"residential", "unclassified", "tertiary", "secondary", "primary"}
# ``service=*`` values kept like the roads above; other service roads need evidence.
WALKABLE_SERVICE_VALUES = {"alley"}
# ``access`` values that open a service road to the public: evidence enough (2026-12-10).
OPEN_ACCESS_VALUES = {"yes", "permissive", "destination"}
# ``segregated`` is tagged only on ways shared by pedestrians and cyclists: either value says
# people walk there (2026-12-10).
SEGREGATED_VALUES = {"yes", "no"}

# A ``building`` value with no walls at street level, and the smallest building that counts, in
# square metres: a kiosk or a cabin does not part two roads (2026-12-24).
OPEN_BUILDING_VALUES = {"no", "roof", "carport", "bridge", "ruins"}
BUILDING_MIN_AREA = 20.0

PED_YES = "yes"
PED_NO_EVIDENCE = "noEvidence"

_FILTER_COLUMNS = ("highway", "area", "foot", "footway", "access", "service", "segregated")


def _pedestrian_status(row: pd.Series | dict, drop_sidewalks: bool = False) -> str | None:
    """``"yes"``, ``"noEvidence"`` or None (not walkable) for one OSM highway line.

    The first match decides: excluded highways, ``area=yes`` (but for the outline of a
    pedestrian area, :data:`AREA_WALKWAY_HIGHWAYS`), a ``foot`` that forbids walking, an
    ``access`` restriction without a ``foot`` that allows it are out; with ``drop_sidewalks``,
    so is a ``footway=sidewalk``. A cycleway needs evidence (``segregated=yes|no`` is some).
    Walkways and living streets are in. Residential, unclassified, tertiary, secondary and
    primary roads, and alleys, are in, flagged ``noEvidence`` without evidence. Anything else
    (other service roads, ``*_link``, ``road``) needs evidence: a ``foot`` that allows walking,
    a ``sidewalk*`` tag saying a sidewalk is there or, on a service road, an open ``access``.
    """
    highways = set(_as_tokens(row.get("highway")))
    if not highways or highways & EXCLUDED_HIGHWAY_VALUES:
        return None
    if OSM_YES_VALUES & set(_as_tokens(row.get("area"))) and not highways & AREA_WALKWAY_HIGHWAYS:
        return None
    foot = set(_as_tokens(row.get("foot")))
    if foot & FOOT_NO_VALUES:
        return None
    foot_ok = bool(foot & PEDESTRIAN_OK_FOOT_VALUES)
    access = set(_as_tokens(row.get("access")))
    if access & EXCLUDED_ACCESS_VALUES and not foot_ok:
        return None
    sidewalk = set()
    for column, value in row.items():
        if str(column).startswith("sidewalk"):
            sidewalk.update(_as_tokens(value))
    evidence = foot_ok or bool(sidewalk & SIDEWALK_EVIDENCE_VALUES)
    if drop_sidewalks and "footway" in highways and "sidewalk" in _as_tokens(row.get("footway")):
        return None
    if _first_token(row.get("highway")) == "cycleway":
        shared = bool(set(_as_tokens(row.get("segregated"))) & SEGREGATED_VALUES)
        return PED_YES if evidence or shared else None
    if highways & (INHERENTLY_PEDESTRIAN_HIGHWAYS | KEEP_REGARDLESS):
        return PED_YES
    if highways & KEEP_WITH_EVIDENCE_FLAG or (
        "service" in highways and set(_as_tokens(row.get("service"))) & WALKABLE_SERVICE_VALUES
    ):
        return PED_YES if evidence else PED_NO_EVIDENCE
    if "service" in highways and access & OPEN_ACCESS_VALUES:
        return PED_YES
    return PED_YES if evidence else None


def pedestrian_status(highways_gdf: gpd.GeoDataFrame, drop_sidewalks: bool = False) -> pd.Series:
    """Say for every line whether people may walk on it, from its tags.

    Parameters
    ----------
    highways_gdf
        OSM highway lines with their tags.
    drop_sidewalks
        If True, a ``footway=sidewalk`` is not walkable either: one line per street, the road
        centreline.

    Returns
    -------
    pandas.Series
        ``"yes"`` where the tags say people may walk, ``"noEvidence"`` where nothing says they may
        not, None where the line is not walkable.
    """
    columns = [
        c for c in highways_gdf.columns if c in _FILTER_COLUMNS or str(c).startswith("sidewalk")
    ]
    tags = _ensure_columns(pd.DataFrame(highways_gdf[columns]), _FILTER_COLUMNS)
    return pd.Series(
        [_pedestrian_status(row, drop_sidewalks) for row in tags.to_dict("records")],
        index=highways_gdf.index,
        dtype=object,
    )


def highways_from_osm(
    query: Any,
    download_method: str = "OSMplace",
    distance: float | None = None,
    crs: Any = None,
) -> gpd.GeoDataFrame:
    """Download every OSM ``highway=*`` line of an area, with all its tags.

    The download is cityImage's ``features_from_osm`` (OSMnx). A pedestrian area
    (``highway=pedestrian|footway`` + ``area=yes``) comes as the outline of its polygon; other
    polygons are left out.

    Parameters
    ----------
    query
        What to download: a place name, an address, a ``(lat, lon)`` point or a polygon, as
        ``download_method`` says.
    download_method
        ``"OSMplace"`` (a place name), ``"distance_from_address"``, ``"distance_from_point"`` or
        ``"polygon"``.
    distance
        How far from the address or the point, in metres.
    crs
        Projected CRS of the result, in metres. ``None`` takes the local UTM zone.

    Returns
    -------
    geopandas.GeoDataFrame
        One row per line, with the OSM tags, ``element`` and ``id`` as columns.
    """
    ci = _require_cityimage("highways_from_osm")
    features = ci.features_from_osm(
        query, {"highway": True}, download_method=download_method, distance=distance
    )
    features = _area_outlines(features[features.geometry.notna()])
    if features.empty:
        return features
    features = features.reset_index()
    # A large area is downloaded in tiles, and a way crossing two tiles comes twice.
    if {"element", "id"} <= set(features.columns):
        features = features.drop_duplicates(subset=["element", "id"]).reset_index(drop=True)
    if crs is None:
        crs = features.estimate_utm_crs()
    return features.to_crs(crs)


def buildings_from_osm(
    query: Any,
    download_method: str = "OSMplace",
    distance: float | None = None,
    crs: Any = None,
) -> gpd.GeoDataFrame:
    """Download every OSM ``building=*`` polygon of an area, with all its tags.

    The sidewalk rules need them beside the highways of
    :func:`~walkscape.from_osm.highways_from_osm`.

    Parameters
    ----------
    query
        What to download: a place name, an address, a ``(lat, lon)`` point or a polygon, as
        ``download_method`` says.
    download_method
        ``"OSMplace"`` (a place name), ``"distance_from_address"``, ``"distance_from_point"`` or
        ``"polygon"``.
    distance
        How far from the address or the point, in metres.
    crs
        Projected CRS of the result, in metres. ``None`` takes the local UTM zone.

    Returns
    -------
    geopandas.GeoDataFrame
        One row per building, with the OSM tags as columns.
    """
    ci = _require_cityimage("buildings_from_osm")
    features = ci.features_from_osm(
        query, {"building": True}, download_method=download_method, distance=distance
    )
    features = features[features.geometry.notna()]
    features = features[features.geometry.geom_type.isin({"Polygon", "MultiPolygon"})]
    if features.empty:
        return features
    features = features.reset_index()
    if {"element", "id"} <= set(features.columns):
        features = features.drop_duplicates(subset=["element", "id"]).reset_index(drop=True)
    if crs is None:
        crs = features.estimate_utm_crs()
    return features.to_crs(crs)


def crossings_from_osm(
    query: Any,
    download_method: str = "OSMplace",
    distance: float | None = None,
    crs: Any = None,
) -> gpd.GeoDataFrame:
    """Download the crossings OSM marks as points on the roads of an area.

    These are the ``highway=crossing`` nodes, without the ones where nobody may cross
    (``crossing=no``).

    Parameters
    ----------
    query
        What to download: a place name, an address, a ``(lat, lon)`` point or a polygon, as
        ``download_method`` says.
    download_method
        ``"OSMplace"`` (a place name), ``"distance_from_address"``, ``"distance_from_point"`` or
        ``"polygon"``.
    distance
        How far from the address or the point, in metres.
    crs
        Projected CRS of the result, in metres. ``None`` takes the local UTM zone.

    Returns
    -------
    geopandas.GeoDataFrame
        One row per crossing point, with the OSM tags as columns.
    """
    ci = _require_cityimage("crossings_from_osm")
    features = ci.features_from_osm(
        query, {"highway": "crossing"}, download_method=download_method, distance=distance
    )
    features = features[features.geometry.notna()]
    features = features[features.geometry.geom_type.eq("Point")]
    if "crossing" in features:
        features = features[features["crossing"].ne("no")]
    if features.empty:
        return features
    features = features.reset_index()
    if {"element", "id"} <= set(features.columns):
        features = features.drop_duplicates(subset=["element", "id"]).reset_index(drop=True)
    if crs is None:
        crs = features.estimate_utm_crs()
    return features.to_crs(crs)


def _building_polygons(buildings: gpd.GeoDataFrame, crs: Any) -> np.ndarray:
    """The buildings that stand between two roads, as polygons in ``crs``: without the ones
    with no walls at street level (:data:`OPEN_BUILDING_VALUES`), under the ground, or smaller
    than :data:`BUILDING_MIN_AREA`."""
    if not isinstance(buildings, (gpd.GeoDataFrame, gpd.GeoSeries)):
        raise TypeError(
            "buildings must be a GeoDataFrame of the area's building polygons "
            "(walkscape.from_osm.buildings_from_osm), "
            f"not {type(buildings).__name__}"
        )
    buildings = buildings[buildings.geometry.notna()]
    if buildings.empty:
        return np.empty(0, dtype=object)
    if (buildings.crs is None) != (crs is None):
        raise ValueError("the buildings and the highways must both have a CRS")
    if crs is not None:
        buildings = buildings.to_crs(crs)
    if isinstance(buildings, gpd.GeoDataFrame):
        tags = _ensure_columns(buildings, ("building", "location", "layer"))
        kind, place, level = (
            [_first_token(v) or "" for v in tags[column]]
            for column in ("building", "location", "layer")
        )
        stands = [
            k not in OPEN_BUILDING_VALUES and p != "underground" and not v.startswith("-")
            for k, p, v in zip(kind, place, level, strict=True)
        ]
        buildings = buildings[np.array(stands, dtype=bool)]
    polygons = shapely.make_valid(np.asarray(buildings.geometry.values))
    return polygons[shapely.area(polygons) >= BUILDING_MIN_AREA]
