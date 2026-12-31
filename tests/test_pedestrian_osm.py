"""Tests for the OSM chain of ``walkscape.from_osm.sidewalks``: cut at junctions, rules, then filter.

The rules are in ``docs/osm_manual.md``.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString

from walkscape.from_osm._osm import PED_NO_EVIDENCE, PED_YES, pedestrian_status
from walkscape.from_osm.sidewalks import (
    pedestrian_osm_features,
    pedestrian_osm_status,
    split_at_junctions,
)

CRS = "EPSG:3003"
NO_BUILDINGS = gpd.GeoDataFrame(geometry=[], crs=CRS)


def _lines(rows):
    return gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[LineString(coords) for _, coords in rows],
        crs=CRS,
    )


def _status_of(tags: dict) -> str | None:
    return pedestrian_status(_lines([(tags, [(0, 0), (10, 0)])])).iloc[0]


# ── the filter ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "footway"}, PED_YES),
        ({"highway": "living_street"}, PED_YES),
        ({"highway": "residential"}, PED_NO_EVIDENCE),
        ({"highway": "unclassified"}, PED_NO_EVIDENCE),
        ({"highway": "unclassified", "sidewalk": "both"}, PED_YES),
        ({"highway": "service", "service": "alley"}, PED_NO_EVIDENCE),
        ({"highway": "service"}, None),
        ({"highway": "service", "foot": "yes"}, PED_YES),
        ({"highway": "primary_link"}, None),
        ({"highway": "primary_link", "sidewalk": "right"}, PED_YES),
        ({"highway": "cycleway"}, None),
        ({"highway": "cycleway", "foot": "designated"}, PED_YES),
        ({"highway": "trunk", "foot": "yes"}, None),
        ({"highway": "motorway"}, None),
        ({"highway": "primary", "foot": "no"}, None),
        ({"highway": "footway", "access": "private"}, None),
        ({"highway": "footway", "access": "private", "foot": "yes"}, PED_YES),
        # A pedestrian area is walked round: its outline is in (2026-12-10); other areas are out.
        ({"highway": "pedestrian", "area": "yes"}, PED_YES),
        ({"highway": "service", "area": "yes"}, None),
        # segregated=yes|no is tagged only on ways shared with walkers (2026-12-10).
        ({"highway": "cycleway", "segregated": "no"}, PED_YES),
        ({"highway": "cycleway", "segregated": "yes", "foot": "no"}, None),
        # A service road open to the public (2026-12-10).
        ({"highway": "service", "access": "permissive"}, PED_YES),
        ({"highway": "service", "access": "destination"}, PED_YES),
        ({"highway": "service", "service": "driveway"}, None),
    ],
)
def test_the_pedestrian_filter(tags, expected):
    assert _status_of(tags) == expected


def test_the_centrelines_policy_drops_the_drawn_sidewalks():
    features = _lines(
        [
            (
                {"highway": "residential", "name": "Via Po", "sidewalk": "separate"},
                [(0, 0), (200, 0)],
            ),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 8), (200, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
        ]
    )
    kept = pedestrian_osm_features(features, NO_BUILDINGS, sidewalk_policy="centrelines")
    assert list(kept["highway"]) == ["residential"]
    # The default, the sidewalks: the centreline goes.
    assert set(pedestrian_osm_features(features, NO_BUILDINGS)["highway"]) == {"footway"}


def test_keep_both_is_gone():
    with pytest.raises(ValueError, match="sidewalk_policy"):
        pedestrian_osm_status(
            _lines([({"highway": "footway"}, [(0, 0), (1, 0)])]), NO_BUILDINGS, "keep_both"
        )


# ── cut at junctions ───────────────────────────────────────────────────────────
def test_a_way_is_cut_where_another_way_shares_a_vertex():
    features = _lines(
        [
            ({"highway": "residential", "id": 1}, [(0, 0), (50, 0), (100, 0)]),
            ({"highway": "footway", "id": 2}, [(50, 0), (50, 30)]),
            # A bridge over the road: no shared vertex, no cut.
            ({"highway": "footway", "id": 3}, [(80, -10), (80, 10)]),
        ]
    )
    lines = split_at_junctions(features)
    road = lines[lines["id"] == 1]
    assert len(road) == 2
    assert sorted(road.geometry.length) == [50, 50]
    assert (lines["id"] == 3).sum() == 1


# ── rules first, then the filter ──────────────────────────────────────────────
def _corso(side_tags: dict):
    """A walkable primary carriageway with a side road on each side (named alike), sidewalk
    lines outside the side roads."""
    name = {"name": "Corso Regina"}
    return _lines(
        [
            ({"highway": "primary", **name}, [(0, 0), (400, 0)]),
            ({"highway": "residential", **name, **side_tags}, [(0, 17), (400, 17)]),
            ({"highway": "residential", **name, **side_tags}, [(0, -17), (400, -17)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 25), (400, 25)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -25), (400, -25)]),
        ]
    )


def test_a_side_road_counts_whatever_the_filter_makes_of_it():
    # Corso Regina Margherita: side roads tagged foot=no are still side roads. The rules take
    # the central carriageway out; the filter then leaves the side roads out too.
    status = pedestrian_osm_status(_corso({"foot": "no"}), NO_BUILDINGS, offset=45.0)
    assert status.loc[0, "removed_by"] == "main_carriageway"
    assert list(status.loc[status["in_network"], "highway"]) == ["footway", "footway"]


def test_a_walkway_the_filter_drops_is_no_sidewalk():
    road = {"highway": "residential", "name": "Via Po", "sidewalk": "separate"}
    private = {"highway": "footway", "footway": "sidewalk", "access": "private"}
    features = _lines(
        [
            (road, [(0, 0), (200, 0)]),
            (private, [(0, 8), (200, 8)]),
            (private, [(0, -8), (200, -8)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS)
    # The road stays: the sidewalks beside it are not in the network.
    assert status.loc[0, "removed_by"] is None
    assert list(status["in_network"]) == [True, False, False]


def test_a_walkway_the_filter_drops_still_closes_the_street():
    # F(private) between two same-name roads: they are not one street (3.4).
    name = {"name": "Corso Bolzano"}
    features = _lines(
        [
            ({"highway": "tertiary", **name}, [(0, 0), (300, 0)]),
            ({"highway": "residential", **name}, [(0, 20), (300, 20)]),
            ({"highway": "footway", "access": "private"}, [(0, 10), (300, 10)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert status.loc[1, "street_group"] == -1 or (
        status.loc[1, "street_group"] != status.loc[0, "street_group"]
    )


def test_the_report_counts_what_the_filter_left_out():
    features = _lines(
        [
            ({"highway": "footway"}, [(0, 0), (100, 0)]),
            ({"highway": "motorway"}, [(0, 500), (1000, 500)]),
        ]
    )
    report = pedestrian_osm_status(features, NO_BUILDINGS).attrs["sidewalk_report"]
    assert report["filtered_out"] == {"edges": 1, "km": 1.0}
    assert report["filtered_out_by_highway"] == {"motorway": 1.0}
    assert report["network"]["edges"] == 1


def test_a_pedestrian_area_comes_as_its_outline():
    from shapely.geometry import Point

    from walkscape.from_osm._osm import _area_outlines

    areas = gpd.GeoDataFrame(
        {"highway": ["pedestrian", "service", "footway"], "area": ["yes", "yes", None]},
        geometry=[Point(0, 0).buffer(20), Point(100, 0).buffer(20), LineString([(0, 0), (10, 0)])],
        crs=CRS,
    )
    lines = _area_outlines(areas)
    assert list(lines["highway"]) == ["footway", "pedestrian"]
    # A multipolygon relation is an area without area=yes.
    relation = areas.iloc[[0]].assign(area=None, element="relation")
    assert len(_area_outlines(relation)) == 1
    assert len(_area_outlines(relation.assign(element="way"))) == 0
    assert set(lines.geometry.geom_type) <= {"LineString", "MultiLineString"}
