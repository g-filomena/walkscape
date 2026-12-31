"""Tests for the walking-surface network from OSM (``walkscape.from_osm.sidewalks``)."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from walkscape.from_osm.sidewalks import (
    STREET_FALLBACK_OFFSET,
    _offset_from,
    _sidewalk_sides,
    carriageway_offset,
    drop_mapped_centrelines,
    sidewalk_coverage,
    sidewalk_side_status,
)

PROJECTED = "EPSG:3003"
NO_BUILDINGS = gpd.GeoDataFrame(geometry=[], crs=PROJECTED)


@pytest.mark.parametrize(
    ("tags", "sides"),
    [
        ({"sidewalk": "separate"}, ("separate", "separate")),
        ({"sidewalk": "both"}, ("attached", "attached")),
        ({"sidewalk": "right"}, ("no", "attached")),
        ({"sidewalk:left": "separate", "sidewalk:right": "yes"}, ("separate", "attached")),
        ({"sidewalk:both": "separate", "sidewalk:right": "no"}, ("separate", "no")),
        ({}, (None, None)),
    ],
)
def test_sidewalk_sides_read_from_tags(tags, sides):
    assert _sidewalk_sides(pd.Series(tags)) == sides


def _street_with_sidewalks(road_tags: dict, north: bool, south: bool, crs=PROJECTED):
    """An eastbound road, and footways 8 m to its north (its left) and south (its right)."""
    rows = [{"highway": "residential", "name": "Via Po", **road_tags}]
    geometries = [LineString([(0, 0), (200, 0)])]
    if north:
        rows.append({"highway": "footway", "footway": "sidewalk"})
        geometries.append(LineString([(0, 8), (200, 8)]))
    if south:
        rows.append({"highway": "footway"})
        geometries.append(LineString([(0, -8), (200, -8)]))
    features = gpd.GeoDataFrame(pd.DataFrame(rows), geometry=geometries, crs=PROJECTED)
    return features.to_crs(crs)


def _road_kept(features) -> bool:
    from walkscape.from_osm.sidewalks import pedestrian_osm_features

    kept = pedestrian_osm_features(features, NO_BUILDINGS)
    return "residential" in set(kept["highway"])


def test_sidewalk_features_drops_a_centreline_whose_sidewalks_are_all_drawn():
    assert not _road_kept(_street_with_sidewalks({"sidewalk": "separate"}, True, True))
    # Sidewalks kept, whatever happens to the road.
    from walkscape.from_osm.sidewalks import pedestrian_osm_features

    kept = pedestrian_osm_features(
        _street_with_sidewalks({"sidewalk": "separate"}, True, True), NO_BUILDINGS
    )
    assert list(kept["highway"]) == ["footway", "footway"]


def test_sidewalk_features_works_on_osm_coordinates():
    assert not _road_kept(_street_with_sidewalks({"sidewalk": "separate"}, True, True, 4326))


def test_sidewalk_features_keeps_a_centreline_when_a_separate_side_is_not_drawn():
    assert _road_kept(_street_with_sidewalks({"sidewalk": "separate"}, True, False))


def test_sidewalk_features_checks_an_attached_sidewalk_against_what_is_drawn():
    # A tag says where to look: drawn on every tagged side, the road goes; not drawn, it stays.
    tags = {"sidewalk:left": "separate", "sidewalk:right": "yes"}
    assert _road_kept(_street_with_sidewalks(tags, True, False))
    assert not _road_kept(_street_with_sidewalks({"sidewalk": "both"}, True, True))


def test_sidewalk_features_reads_left_and_right_from_the_road_direction():
    tags = {"sidewalk:left": "separate", "sidewalk:right": "no"}
    assert not _road_kept(_street_with_sidewalks(tags, north=True, south=False))
    assert _road_kept(_street_with_sidewalks(tags, north=False, south=True))


def test_sidewalk_features_never_takes_a_crossing_for_a_sidewalk():
    features = _street_with_sidewalks({"sidewalk": "separate"}, True, True)
    features["footway"] = [None, "crossing", "crossing"]
    assert _road_kept(features)


def test_sidewalk_coverage_measures_each_side_of_each_road():
    features = _street_with_sidewalks({}, north=True, south=False)
    coverage = sidewalk_coverage(features)

    assert coverage.loc[0, "sidewalk_left"] == pytest.approx(1.0)
    assert coverage.loc[0, "sidewalk_right"] == 0.0
    assert coverage.loc[1].isna().all()


def test_sidewalk_coverage_ignores_a_path_that_meets_the_road_across():
    features = gpd.GeoDataFrame(
        {"highway": ["residential", "footway"]},
        geometry=[LineString([(0, 0), (200, 0)]), LineString([(100, 2), (100, 40)])],
        crs=PROJECTED,
    )
    assert sidewalk_coverage(features).loc[0, "sidewalk_left"] == 0.0


def test_the_network_has_the_sidewalks_and_not_the_centreline():
    pytest.importorskip("cityImage")
    from walkscape.from_osm.sidewalks import pedestrian_network_from_osm_features

    _, edges = pedestrian_network_from_osm_features(
        _street_with_sidewalks({"sidewalk": "separate"}, True, True), NO_BUILDINGS, PROJECTED
    )
    assert set(edges["highway"]) == {"footway"}
    assert len(edges) == 2


# ── the side rule ──────────────────────────────────────────────────────────────
def _lines(rows):
    """A GeoDataFrame from (tags, coordinates) pairs."""
    return gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[LineString(coords) for _, coords in rows],
        crs=PROJECTED,
    )


def _status(rows, carriageways=None, offset=45.0, buildings=NO_BUILDINGS):
    other = _lines(carriageways) if carriageways else None
    return sidewalk_side_status(_lines(rows), buildings, carriageways=other, offset=offset)


def _removed_by(status, n):
    return [v if isinstance(v, str) else None for v in status["removed_by"][:n]]


def test_a_separate_side_alone_says_nothing_of_the_other():
    # 2026-12-23; until then the other side was read as having none.
    assert _sidewalk_sides(pd.Series({"sidewalk:right": "separate"})) == (None, "separate")
    assert _sidewalk_sides(pd.Series({"sidewalk:left": "separate"})) == ("separate", None)
    assert _sidewalk_sides(pd.Series({"sidewalk": "right"})) == ("no", "attached")


@pytest.mark.parametrize(("tags", "dropped"), [({"sidewalk": "separate"}, True), ({}, False)])
def test_a_tagged_side_is_trusted_at_lower_coverage(tags, dropped):
    # Walkways along the first 100 m of a 200 m road: about 60 % of it.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via Po", **tags}, [(0, 0), (200, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 8), (100, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (100, -8)]),
        ]
    )
    assert 0.5 <= status.loc[0, "sidewalk_left"] < 0.8
    assert bool(status.loc[0, "drop"]) is dropped


@pytest.mark.parametrize("highway", ["tertiary", "residential"])
def test_an_untagged_road_between_sidewalk_lines_goes_whatever_its_class(highway):
    # Via Sospello 3455: a residential road with footway=sidewalk drawn on both sides.
    status = _status(
        [
            ({"highway": highway, "name": "Via Po"}, [(0, 0), (200, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 8), (200, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
        ]
    )
    assert status.loc[0, "removed_by"] == "sides"
    assert status.loc[0, "side_left"] == "walkway"


def test_an_untagged_road_with_a_sidewalk_line_on_one_side_only_stays():
    status = _status(
        [
            ({"highway": "residential", "name": "Via Po"}, [(0, 0), (200, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 8), (200, 8)]),
        ]
    )
    assert not status.loc[0, "drop"]


def test_a_park_path_is_no_sidewalk_for_an_untagged_road():
    # Corso Mortara: generic footways (36272-36275) beside an untagged road are not its sidewalks.
    status = _status(
        [
            ({"highway": "residential", "name": "Via Po"}, [(0, 0), (200, 0)]),
            ({"highway": "footway"}, [(0, 8), (200, 8)]),
            ({"highway": "path"}, [(0, -8), (200, -8)]),
        ]
    )
    assert not status.loc[0, "drop"]
    assert (status.loc[0, "side_left"], status.loc[0, "side_right"]) == ("open", "open")


def test_a_plain_cycleway_leaves_the_network():
    status = _status(
        [
            ({"highway": "cycleway"}, [(0, 0), (200, 0)]),
            ({"highway": "cycleway", "foot": "designated"}, [(0, 30), (200, 30)]),
        ]
    )
    assert _removed_by(status, 2) == ["plain_cycleway", None]


@pytest.mark.parametrize(
    ("tags", "counts"),
    [
        ({"highway": "cycleway", "foot": "designated"}, True),
        ({"highway": "cycleway", "foot": "yes"}, True),
        # The outer side of the street, with nothing else drawn there: better than the carriageway.
        ({"highway": "cycleway"}, True),
        ({"highway": "cycleway", "foot": "use_sidepath"}, False),
        ({"highway": "steps"}, False),
        ({"highway": "track"}, True),
    ],
)
def test_what_counts_as_a_sidewalk_line(tags, counts):
    status = _status(
        [
            (
                {"highway": "residential", "name": "Via Po", "sidewalk": "separate"},
                [(0, 0), (200, 0)],
            ),
            (tags, [(0, 8), (200, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
        ]
    )
    assert bool(status.loc[0, "drop"]) is counts


def test_an_untagged_road_with_nothing_beside_it_stays():
    status = _status([({"highway": "residential"}, [(0, 0), (200, 0)])])
    assert (status.loc[0, "side_left"], status.loc[0, "side_right"]) == ("open", "open")
    assert not status.loc[0, "drop"]


# ── step 1: streets with side roads ────────────────────────────────────────────
def test_a_central_carriageway_between_its_side_roads_goes():
    # Corso Francesco Ferrucci: a secondary central carriageway tagged sidewalk=no, a
    # residential controviale of the same name 12 m either side, the sidewalks beyond them.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso F", "sidewalk": "no"}, [(0, 0), (200, 0)]),
            (
                {"highway": "residential", "name": "Corso F", "sidewalk": "right"},
                [(200, 12), (0, 12)],
            ),
            (
                {"highway": "residential", "name": "Corso F", "sidewalk": "right"},
                [(0, -12), (200, -12)],
            ),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 20), (200, 20)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -20), (200, -20)]),
        ]
    )
    # F - S - M - S - F: the carriageway goes for its side roads, the side roads for their
    # sidewalks (tagged on their right, drawn there).
    assert _removed_by(status, 3) == ["main_carriageway", "tagged", "tagged"]
    assert list(status["street_role"][:3]) == ["middle", "outer", "outer"]
    assert len(set(status["street_group"][:3])) == 1


def test_a_carriageway_with_a_side_road_on_one_side_only_is_in_the_middle_too():
    # Via Ala di Stura: two tertiary carriageways (44992, 642) and one controviale (41638,
    # residential, sidewalk:right=separate) with its sidewalk drawn outside it (25975). C - C - S
    # reads like S - C - S (2026-12-23): the road in the middle goes, the other carriageway stays
    # with no sidewalk drawn on its outer side.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via Ala di Stura"}, [(0, 0), (140, 0)]),
            ({"highway": "tertiary", "name": "Via Ala di Stura"}, [(140, 14), (0, 14)]),
            (
                {
                    "highway": "residential",
                    "name": "Via Ala di Stura",
                    "sidewalk:right": "separate",
                },
                [(140, 35), (0, 35)],
            ),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 42), (140, 42)]),
        ]
    )
    assert list(status["street_role"][:3]) == ["outer", "middle", "outer"]
    assert _removed_by(status, 3) == [None, "main_carriageway", "tagged"]


@pytest.mark.parametrize(
    "classes",
    [
        ("residential", "primary", "primary", "tertiary"),  # Corso Francia 1503878709
        ("tertiary", "primary", "primary", "tertiary"),  # Corso Principe Oddone
        ("residential", "tertiary", "tertiary", "residential"),
        ("residential",) * 4,
        ("primary", "residential", "residential", "primary"),
    ],
)
@pytest.mark.parametrize("southern_sidewalk", [True, False])
def test_the_place_across_the_street_is_read_from_the_drawing_not_from_the_class(
    classes, southern_sidewalk
):
    # F - S - C - C - S: whatever their classes, the two in the middle go, and an outer road goes
    # only with the sidewalk on its outer side drawn.
    rows = [
        ({"highway": h, "name": "Corso F"}, [(0, y), (200, y)])
        for h, y in zip(classes, (33, 20, 10, 0), strict=True)
    ]
    rows.append(({"highway": "footway", "footway": "sidewalk"}, [(0, 39), (200, 39)]))
    if southern_sidewalk:
        rows.append(({"highway": "footway", "footway": "sidewalk"}, [(0, -6), (200, -6)]))
    status = _status(rows)
    assert list(status["street_role"][:4]) == ["outer", "middle", "middle", "outer"]
    assert _removed_by(status, 4) == [
        "side_road",
        "main_carriageway",
        "main_carriageway",
        "side_road" if southern_sidewalk else None,
    ]


def test_a_slip_road_between_carriageway_and_side_road_is_in_the_middle():
    # Corso Grosseto 38282026: the carriageway bends off to join the controviale; it drifts away
    # from both, between them.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso G"}, [(0, 0), (200, 0)]),
            ({"highway": "secondary", "name": "Corso G"}, [(60, 3), (140, 21)]),
            ({"highway": "residential", "name": "Corso G"}, [(0, 24), (200, 24)]),
        ]
    )
    assert list(status["street_role"][:3]) == ["outer", "middle", "outer"]
    assert _removed_by(status, 3) == [None, "main_carriageway", None]


def test_a_street_that_splits_in_two_ends_its_strand_there():
    # One road that divides into two carriageways: each carries it on, neither is its strand.
    from walkscape.from_osm.sidewalks import _Roads, _strands

    corso = {"highway": "tertiary", "name": "Corso Y"}
    rows = [
        (corso, [(-100, 0), (0, 0)]),
        (corso, [(0, 0), (40, 8)]),
        (corso, [(0, 0), (40, -8)]),
        (corso, [(40, 8), (200, 8)]),
        (corso, [(40, -8), (200, -8)]),
    ]
    strand = _strands(_Roads(_lines(rows), None))
    assert strand[1] == strand[3] != strand[2] == strand[4]
    assert strand[0] not in strand[1:]
    status = _status(rows)
    assert list(status["street_role"][3:5]) == ["outer", "outer"]
    assert not status["drop"][:5].any()


def test_side_roads_on_both_sides_beyond_the_other_carriageway_count():
    # S - M - M - S: each carriageway has a side road on its outer side, and the other one
    # beyond its twin.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via A"}, [(0, 0), (140, 0)]),
            ({"highway": "tertiary", "name": "Via A"}, [(140, 14), (0, 14)]),
            ({"highway": "residential", "name": "Via A"}, [(140, 35), (0, 35)]),
            ({"highway": "residential", "name": "Via A"}, [(0, -21), (140, -21)]),
        ]
    )
    assert _removed_by(status, 2) == ["main_carriageway", "main_carriageway"]


def test_an_untagged_side_road_goes_with_a_sidewalk_line_on_its_outer_side():
    # F - S - M - M - S, nothing tagged (Corso Novara 5130).
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso N"}, [(0, 0), (200, 0)]),
            ({"highway": "secondary", "name": "Corso N"}, [(200, 10), (0, 10)]),
            ({"highway": "residential", "name": "Corso N"}, [(0, 27), (200, 27)]),
            ({"highway": "residential", "name": "Corso N"}, [(200, -17), (0, -17)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 34), (200, 34)]),
        ]
    )
    assert _removed_by(status, 4) == ["main_carriageway", "main_carriageway", "side_road", None]


def test_a_tag_with_nothing_drawn_does_not_protect_a_carriageway_with_side_roads():
    # Corso Castelfidardo 45831: S - M[right] - S. A side road is no evidence for the tag; P1
    # does not decide, and the carriageway goes for its side roads.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso C", "sidewalk": "right"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Corso C"}, [(0, 15), (200, 15)]),
            ({"highway": "residential", "name": "Corso C"}, [(0, -15), (200, -15)]),
        ]
    )
    assert status.loc[0, "removed_by"] == "main_carriageway"
    assert status.loc[0, "side_right"] == "attached"


def test_a_walkway_does_not_part_a_street_with_a_road_in_the_middle():
    # Corso Bolzano: F - C(4364) - C(4860) - F(19343) - S(2597). A walkway does not part a street
    # that has a road in the middle (4860): both carriageways go, one for its place and one for
    # the sidewalk on its outer side; 2597 has nothing drawn on its own and stays.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Corso B"}, [(0, 0), (200, 0)]),
            ({"highway": "tertiary", "name": "Corso B"}, [(200, 10), (0, 10)]),
            ({"highway": "residential", "name": "Corso B"}, [(0, 40), (200, 40)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 18), (200, 18)]),
        ]
    )
    assert len(set(status["street_group"][:3])) == 1
    assert _removed_by(status, 3) == ["side_road", "main_carriageway", None]


def test_two_roads_with_a_walkway_between_them_are_not_one_street():
    status = _status(
        [
            ({"highway": "tertiary", "name": "Corso B"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Corso B"}, [(0, 30), (200, 30)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 12), (200, 12)]),
        ]
    )
    assert list(status["street_group"][:2]) == [-1, -1]
    assert status["street_role"][:2].isna().all()


def test_a_side_road_drifting_away_is_no_side_road():
    # Corso Moncalieri 6514: an access road leaving the corso, 13 m from it at one end and 37 m
    # at the other.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso M"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Corso M"}, [(20, 12), (180, 40)]),
        ]
    )
    assert status.loc[1, "side_road_left_out"] == "diverging"
    assert not status.loc[0, "drop"]


def test_a_road_beside_a_short_stretch_only_puts_no_road_in_the_middle():
    # Corso Casale 412 / 3356: two 400 m carriageways and a 75 m piece of a same-name road
    # beside one end, under half of the carriageway's length.
    status = _status(
        [
            ({"highway": "primary", "name": "Corso C", "sidewalk": "both"}, [(0, 0), (400, 0)]),
            ({"highway": "primary", "name": "Corso C"}, [(400, 15), (0, 15)]),
            ({"highway": "residential", "name": "Corso C"}, [(320, 35), (395, 35)]),
        ]
    )
    assert list(status["street_role"][:3]) == ["outer"] * 3
    assert not status["drop"][:3].any()


def test_squares_are_no_streets():
    status = _status(
        [
            ({"highway": "secondary", "name": "Piazza Statuto"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Piazza Statuto"}, [(200, 15), (0, 15)]),
            ({"highway": "secondary", "name": "Alexanderplatz"}, [(0, 100), (200, 100)]),
            ({"highway": "residential", "name": "Alexanderplatz"}, [(200, 115), (0, 115)]),
        ]
    )
    assert list(status["street_group"][:4]) == [-1] * 4
    assert status["square"][:4].all()
    assert not status["drop"][:4].any()


def test_two_lesser_roads_side_by_side_with_nothing_drawn_stay():
    # Two residential roads of one name side by side (Via Pergolesi): a street like any other.
    status = _status(
        [
            ({"highway": "residential", "name": "Via P"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Via P"}, [(200, 20), (0, 20)]),
        ]
    )
    assert list(status["street_role"][:2]) == ["outer", "outer"]
    assert not status["drop"][:2].any()


def test_a_main_carriageway_left_out_of_the_features_still_makes_the_street():
    # Corso Trapani: the central carriageways are foot=no; the controviali are still side roads.
    status = _status(
        [
            ({"highway": "residential", "name": "Corso T"}, [(0, 15), (200, 15)]),
            ({"highway": "residential", "name": "Corso T"}, [(200, -15), (0, -15)]),
        ],
        carriageways=[
            ({"highway": "primary", "name": "Corso T", "foot": "no"}, [(0, 0), (200, 0)])
        ],
    )
    assert status.loc[0, "street_role"] == "outer"
    assert not status.loc[0, "drop"]


def test_roads_side_by_side_for_less_than_half_the_shorter_are_no_street():
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso C"}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": "Corso C"}, [(170, 20), (300, 20)]),
        ]
    )
    assert list(status["street_group"][:2]) == [-1, -1]


def test_a_road_that_turns_back_is_in_no_street():
    # Via Servais 1927: a U-turn closing the corso, beside its side road.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via S"}, [(0, 0), (100, 0), (100, 12), (0, 12)]),
            ({"highway": "residential", "name": "Via S"}, [(0, 30), (100, 30)]),
        ]
    )
    assert status.loc[0, "turns_back"]
    assert status.loc[0, "street_group"] == -1
    assert not status.loc[0, "drop"]


def test_a_bus_bay_sharing_both_ends_with_the_carriageway_is_no_side_road():
    # Corso Palermo: a residential bay leaving the secondary carriageway and rejoining it.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso P"}, [(0, 0), (100, 0)]),
            ({"highway": "residential", "name": "Corso P"}, [(0, 0), (20, 7), (80, 7), (100, 0)]),
        ]
    )
    assert list(status["street_group"][:2]) == [-1, -1]
    assert not status["drop"][:2].any()


def test_an_unnamed_piece_takes_the_name_of_the_road_it_continues():
    # Corso Ferrucci 48943: an unnamed secondary between two named ones.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso F"}, [(0, 0), (100, 0)]),
            ({"highway": "secondary"}, [(100, 0), (200, 0)]),
            ({"highway": "secondary", "name": "Corso F"}, [(200, 0), (300, 0)]),
            ({"highway": "residential", "name": "Corso F"}, [(300, 12), (0, 12)]),
            ({"highway": "residential", "name": "Corso F"}, [(0, -12), (300, -12)]),
        ]
    )
    assert status.loc[1, "street"] == "corso f"
    assert status.loc[1, "street_name_inherited"]
    assert status.loc[1, "removed_by"] == "main_carriageway"


def test_a_short_piece_across_a_junction_goes_with_its_street():
    # Corso Galileo Ferraris 48858: 6 m of central carriageway across Via Tirreno, between two
    # stretches that go; the side roads stop at the junction.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso G"}, [(0, 0), (100, 0)]),
            ({"highway": "secondary", "name": "Corso G"}, [(100, 0), (106, 0)]),
            ({"highway": "secondary", "name": "Corso G"}, [(106, 0), (206, 0)]),
            ({"highway": "residential", "name": "Corso G"}, [(0, 12), (95, 12)]),
            ({"highway": "residential", "name": "Corso G"}, [(111, 12), (206, 12)]),
            ({"highway": "residential", "name": "Corso G"}, [(206, -12), (111, -12)]),
            ({"highway": "residential", "name": "Corso G"}, [(95, -12), (0, -12)]),
        ]
    )
    assert _removed_by(status, 3) == ["main_carriageway", "between_removed", "main_carriageway"]


# ── dual carriageways ──────────────────────────────────────────────────────────
def test_a_dual_carriageway_with_nothing_drawn_stays_unless_asked():
    # Via Reiss Romoli: two carriageways, a sidewalk tagged on the first only, nothing drawn.
    rows = [
        ({"highway": "secondary", "name": "Via R", "sidewalk": "right"}, [(0, 0), (200, 0)]),
        ({"highway": "secondary", "name": "Via R"}, [(200, 20), (0, 20)]),
    ]
    assert _removed_by(_status(rows), 2) == [None, None]
    removed = sidewalk_side_status(
        _lines(rows), NO_BUILDINGS, offset=45.0, unevidenced_major="remove"
    )
    # The tag is evidence of a sidewalk on the road: the first stays.
    assert _removed_by(removed, 2) == [None, "unevidenced"]


def test_unevidenced_removal_has_a_switch_for_major_roads_and_one_for_tertiary():
    # 2026-12-09: primary + secondary together, tertiary apart, both "keep" by default; lesser
    # roads always stay.
    rows = [
        ({"highway": "residential"}, [(0, 0), (200, 0)]),
        ({"highway": "tertiary"}, [(0, 50), (200, 50)]),
        ({"highway": "secondary"}, [(0, 100), (200, 100)]),
        ({"highway": "primary"}, [(0, 150), (200, 150)]),
    ]
    assert _removed_by(_status(rows), 4) == [None] * 4
    major = sidewalk_side_status(
        _lines(rows), NO_BUILDINGS, offset=45.0, unevidenced_major="remove"
    )
    assert _removed_by(major, 4) == [None, None, "unevidenced", "unevidenced"]
    tertiary = sidewalk_side_status(
        _lines(rows), NO_BUILDINGS, offset=45.0, unevidenced_tertiary="remove"
    )
    assert _removed_by(tertiary, 4) == [None, "unevidenced", None, None]


def test_each_carriageway_of_a_dual_carriageway_looks_at_its_outer_side():
    # Corso Mortara 41797 / 12092: K - M - M - nothing. The carriageway beside the hybrid
    # cycleway goes; the other has nothing on its side and stays.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso M"}, [(0, 0), (200, 0)]),
            ({"highway": "secondary", "name": "Corso M"}, [(200, 15), (0, 15)]),
            ({"highway": "cycleway", "foot": "yes"}, [(0, -8), (200, -8)]),
        ]
    )
    assert _removed_by(status, 2) == ["dual_carriageway", None]


def test_a_tagged_sidewalk_is_carried_along_its_carriageway_only():
    # The first carriageway is in five pieces, the sidewalk tagged on the second; it is carried
    # back to the first and on to the third, and stops at the fourth, which has tags of its own.
    # The other carriageway does not get it.
    rows = [
        ({"highway": "secondary", "name": "Via R"}, [(0, 0), (100, 0)]),
        ({"highway": "secondary", "name": "Via R", "sidewalk": "right"}, [(100, 0), (200, 0)]),
        ({"highway": "secondary", "name": "Via R"}, [(200, 0), (300, 0)]),
        ({"highway": "secondary", "name": "Via R", "sidewalk": "no"}, [(300, 0), (400, 0)]),
        ({"highway": "secondary", "name": "Via R"}, [(400, 0), (500, 0)]),
        ({"highway": "secondary", "name": "Via R"}, [(500, 20), (0, 20)]),
    ]
    status = _status(rows)
    assert list(status["sidewalk_carried"][:6]) == [True, False, True, False, False, False]
    assert list(status["side_right"][:3]) == ["attached"] * 3
    removed = sidewalk_side_status(
        _lines(rows), NO_BUILDINGS, offset=45.0, unevidenced_major="remove"
    )
    assert _removed_by(removed, 6) == [None, None, None, None, "unevidenced", "unevidenced"]


def test_a_carried_tag_is_checked_like_its_own():
    # Strada Castello di Mirafiori 43213: a sidewalk carried from the next segment, a footway
    # drawn along that side: the segment goes.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via R", "sidewalk": "right"}, [(0, 0), (100, 0)]),
            ({"highway": "tertiary", "name": "Via R"}, [(100, 0), (300, 0)]),
            ({"highway": "footway"}, [(100, -8), (300, -8)]),
        ]
    )
    assert status.loc[1, "sidewalk_carried"]
    assert _removed_by(status, 2) == [None, "tagged"]


def test_the_other_carriageway_can_be_a_road_left_out_of_the_features():
    features = [
        ({"highway": "tertiary", "name": "Corso X"}, [(0, 0), (200, 0)]),
        ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
    ]
    other = [({"highway": "tertiary", "name": "Corso X", "foot": "no"}, [(200, 20), (0, 20)])]
    assert not _status(features)["drop"][0]
    assert _status(features, carriageways=other).loc[0, "removed_by"] == "dual_carriageway"


# ── the street width ───────────────────────────────────────────────────────────
def test_the_street_width_falls_back_without_enough_streets(caplog):
    features = _lines(
        [
            ({"highway": "tertiary", "name": "Corso X"}, [(0, 0), (200, 0)]),
            ({"highway": "tertiary", "name": "Corso X"}, [(200, 20), (0, 20)]),
        ]
    )
    width = carriageway_offset(features)
    assert width["method"] == "fallback"
    assert width["value"] == STREET_FALLBACK_OFFSET
    assert "street width" in caplog.text


def test_the_street_width_is_where_the_distances_fall_to_background():
    # Streets up to 20 m wide, 40 km of them, and a thin background of name-sharers to 80 m.
    rng = np.random.default_rng(0)
    dist = np.concatenate([rng.uniform(6, 20, 400), rng.uniform(20, 80, 60)])
    n = len(dist)
    points = pd.DataFrame({"i": np.arange(n), "j": np.arange(n) + n, "p": 0, "dist": dist})
    width = _offset_from(points, np.ones(2 * n, dtype=int), np.full(2 * n, 100.0))
    assert width["method"] == "drop_to_background"
    assert 18 <= width["value"] <= 26


# ── removal ────────────────────────────────────────────────────────────────────
def test_a_removal_that_cuts_part_of_the_network_off_is_not_undone():
    # A short stretch with its sidewalk tagged on the road and nothing drawn beside it (R2)
    # between two stretches whose sidewalks are drawn as their own ways (R1, R3): R2 is left an
    # island.
    features = _lines(
        [
            ({"highway": "residential", "sidewalk": "separate"}, [(0, 0), (100, 0)]),  # R1
            ({"highway": "residential", "sidewalk": "both"}, [(100, 0), (300, 0)]),  # R2
            ({"highway": "residential", "sidewalk": "separate"}, [(300, 0), (400, 0)]),  # R3
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 8), (100, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (100, -8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(300, 8), (400, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(300, -8), (400, -8)]),
        ]
    )
    result = drop_mapped_centrelines(features, NO_BUILDINGS, offset=45.0)
    assert 1 in result.index
    assert not {0, 2} & set(result.index)
    assert result.attrs["sidewalk_report"]["removed_by"]["tagged"]["edges"] == 2


def test_the_report_counts_the_separate_roads_left():
    features = _street_with_sidewalks({"sidewalk": "separate"}, north=True, south=False)
    report = drop_mapped_centrelines(features, NO_BUILDINGS).attrs["sidewalk_report"]
    assert report["removed"]["edges"] == 0
    assert report["separate_left"]["edges"] == 1
    assert report["separate_both_sides_left"] == 1
    assert report["separate_left_by_side"] == {"walkway/missing": 1}
    assert report["street_width"]["method"] == "fallback"


# ── decisions of 2026-12-08 / 12-10 ───────────────
def test_sidewalk_coverage_ignores_a_sidewalk_that_starts_past_the_junction():
    # Via Teresa Mattei 1217725283: 10.6 m, sidewalk=both, the sidewalks drawn only beyond the
    # junction at its end. Their ends are near, but they are not beside it.
    status = _status(
        [
            ({"highway": "residential", "name": "Via M", "sidewalk": "both"}, [(0, 0), (10.6, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(12, 8), (200, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(12, -8), (200, -8)]),
        ]
    )
    assert status.loc[0, "sidewalk_left"] == 0.0
    assert not status.loc[0, "drop"]


def test_a_side_road_that_starts_past_the_junction_is_not_beside_the_carriageway():
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso X"}, [(0, 0), (100, 0)]),
            ({"highway": "residential", "name": "Corso X"}, [(100, 15), (300, 15)]),
            ({"highway": "residential", "name": "Corso X"}, [(100, -15), (300, -15)]),
        ]
    )
    assert status.loc[0, "street_group"] == -1
    assert list(status["street_role"][1:3]) == ["outer", "outer"]


@pytest.mark.parametrize(
    "side_road",
    [
        {"highway": "busway"},
        {"highway": "service", "access": "private"},
        {"highway": "service", "service": "parking_aisle", "access": "no"},
        {"highway": "service", "service": "driveway"},
    ],
)
def test_what_is_never_a_side_road(side_road):
    # Corso Giulio Cesare 134767305 (busway), Via Gottardo 22894461 (private service).
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso G", "sidewalk": "right"}, [(0, 0), (200, 0)]),
            ({**side_road, "name": "Corso G"}, [(0, 10), (200, 10)]),
            ({**side_road, "name": "Corso G"}, [(200, -10), (0, -10)]),
        ]
    )
    assert list(status["street_group"][:3]) == [-1, -1, -1]
    assert not status.loc[0, "drop"]


def _parking_corso(footway_outside: bool):
    rows = [
        ({"highway": "primary", "name": "Corso U"}, [(0, 0), (300, 0)]),
        (
            {"highway": "service", "service": "parking_aisle", "name": "Corso U"},
            [(0, 12), (300, 12)],
        ),
        (
            {"highway": "service", "service": "parking_aisle", "name": "Corso U"},
            [(300, -12), (0, -12)],
        ),
    ]
    if footway_outside:
        rows.append(({"highway": "footway"}, [(0, 18), (300, 18)]))
    return _lines(rows)


def test_a_parking_aisle_side_road_stays_unless_a_walkway_is_drawn_along_it():
    # Corso Unione Sovietica 673079913 stays; Corso Agnelli 733303076 has a footway beside it. But
    # car parks on the two sides of a road do not make it the middle of a street.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(_parking_corso(False), NO_BUILDINGS, offset=45.0)
    assert pd.isna(status.loc[0, "removed_by"]) and status.loc[0, "in_network"]
    assert list(status["kept_by"][1:3]) == ["side_road_parking"] * 2
    assert status["in_network"][1:3].all()
    status = pedestrian_osm_status(_parking_corso(True), NO_BUILDINGS, offset=45.0)
    assert pd.isna(status.loc[1, "kept_by"]) and not status.loc[1, "in_network"]
    assert status.loc[2, "kept_by"] == "side_road_parking"


def test_a_parking_aisle_alongside_stands_for_a_tagged_sidewalk():
    # Viale Enrico Thovez 890119490: sidewalk=right, a parking strip 6 m to the right.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "tertiary", "name": "Viale T", "sidewalk": "right"}, [(0, 0), (200, 0)]),
            ({"highway": "service", "service": "parking_aisle"}, [(0, -6), (200, -6)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert status.loc[0, "removed_by"] == "tagged"
    assert status.loc[0, "side_right"] == "walkway"
    assert status.loc[1, "kept_by"] == "parking_sidewalk"
    assert status.loc[1, "in_network"]


def test_a_car_park_is_no_sidewalk():
    # Corso Monte Cucco 678628383: a comb of aisles 20 m away, one parallel, the rest across.
    # The aisles meet at shared vertices, as OSM draws them once cut at junctions.
    aisle = {"highway": "service", "service": "parking_aisle"}
    rows = [({"highway": "tertiary", "name": "Corso M", "sidewalk": "right"}, [(0, 0), (200, 0)])]
    rows += [(aisle, [(x, -20), (x + 25, -20)]) for x in range(0, 200, 25)]
    rows += [(aisle, [(x, -20), (x, -60)]) for x in range(25, 200, 25)]
    status = _status(rows)
    assert status.loc[0, "side_right"] == "attached"
    assert not status.loc[0, "drop"]


def test_a_short_piece_between_two_removed_pieces_goes_with_them():
    # Via Tirreno 1307818996: 27 m in front of the mouth of Via Arbe, where the footway turns
    # the corner, between 1307818997 and 1307818998, both removed.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Via T", "sidewalk": "right"}, [(0, 0), (100, 0)]),
            ({"highway": "tertiary", "name": "Via T", "sidewalk": "right"}, [(100, 0), (127, 0)]),
            ({"highway": "tertiary", "name": "Via T", "sidewalk": "right"}, [(127, 0), (227, 0)]),
            ({"highway": "residential", "name": "Via A"}, [(127, 0), (127, -100)]),
            ({"highway": "footway"}, [(0, -8), (100, -8), (100, -100)]),
            ({"highway": "footway"}, [(135, -100), (135, -8), (227, -8)]),
        ]
    )
    assert _removed_by(status, 3) == ["tagged", "between_removed", "tagged"]


def test_a_segregated_cycleway_is_a_sidewalk_line_not_a_plain_cycleway():
    status = _status(
        [
            ({"highway": "residential", "name": "Via Po"}, [(0, 0), (200, 0)]),
            ({"highway": "cycleway", "segregated": "no"}, [(0, 8), (200, 8)]),
            ({"highway": "cycleway", "segregated": "yes"}, [(0, -8), (200, -8)]),
        ]
    )
    assert _removed_by(status, 3) == ["sides", None, None]


@pytest.mark.parametrize(("footway_level", "removed"), [({}, None), ({"tunnel": "yes"}, "tagged")])
def test_a_tunnel_sees_only_walkways_in_a_tunnel(footway_level, removed):
    rows = [
        (
            {"highway": "tertiary", "name": "Sottopasso S", "tunnel": "yes", "sidewalk": "both"},
            [(0, 0), (200, 0)],
        ),
        ({"highway": "footway", **footway_level}, [(0, 6), (200, 6)]),
        ({"highway": "footway", **footway_level}, [(0, -6), (200, -6)]),
    ]
    assert _status(rows).loc[0, "removed_by"] == removed


@pytest.mark.parametrize(
    ("tags", "removed"),
    [
        ({"tunnel": "yes"}, "tunnel"),
        ({"tunnel": "building_passage"}, None),
        ({"tunnel": "yes", "sidewalk": "both"}, None),
    ],
)
def test_a_tunnel_with_no_sidewalk_tag_goes(tags, removed):
    # Sottopasso Spezia 49581285; Piazza C.L.N. 192217505 is a building passage.
    status = _status(
        [({"highway": "secondary", "name": "Sottopasso S", **tags}, [(0, 0), (200, 0)])]
    )
    assert status.loc[0, "removed_by"] == removed


@pytest.mark.parametrize(("footway_level", "removed"), [({}, None), ({"bridge": "yes"}, "tagged")])
def test_a_bridge_sees_only_walkways_on_a_bridge(footway_level, removed):
    rows = [
        (
            {"highway": "secondary", "name": "Ponte P", "bridge": "yes", "sidewalk": "both"},
            [(0, 0), (200, 0)],
        ),
        ({"highway": "footway", **footway_level}, [(0, 6), (200, 6)]),
        ({"highway": "footway", **footway_level}, [(0, -6), (200, -6)]),
    ]
    assert _status(rows).loc[0, "removed_by"] == removed


def test_the_next_piece_in_line_is_not_beside_a_road():
    # Strada Castello di Mirafiori 112568282: two pieces in line, a side road on one side only.
    # The three are one street with no road in the middle, and nothing is drawn: all stay.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Strada C"}, [(0, 0), (100, 0)]),
            ({"highway": "tertiary", "name": "Strada C"}, [(100, 0), (200, 0)]),
            ({"highway": "residential", "name": "Strada C"}, [(0, 8), (200, 8)]),
        ]
    )
    assert list(status["street_role"][:3]) == ["outer"] * 3
    assert not status["drop"][:3].any()


def test_a_removal_that_would_cut_the_network_is_undone():
    # Corso Unità d'Italia 37856849: removed for its drawn sidewalks, it was the only link
    # between two parts of the network (the drawn sidewalks touch neither).
    features = _lines(
        [
            ({"highway": "residential", "name": "Via X"}, [(-100, 0), (0, 0)]),
            (
                {"highway": "residential", "name": "Via R", "sidewalk": "separate"},
                [(0, 0), (100, 0)],
            ),
            ({"highway": "residential", "name": "Via Y"}, [(100, 0), (200, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(2, 8), (98, 8)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(2, -8), (98, -8)]),
        ]
    )
    result = drop_mapped_centrelines(features, NO_BUILDINGS, offset=45.0)
    assert 1 in result.index
    assert result.attrs["sidewalk_report"]["kept_by"]["reconnects"]["edges"] == 1


def test_a_service_road_goes_back_only_to_join_a_part_cut_off():
    # Viale Maestri del Lavoro 917753802: a service road with no type or access joins an island.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "residential", "name": "Via X"}, [(0, 0), (100, 0)]),
            ({"highway": "service"}, [(100, 0), (107, 0)]),
            ({"highway": "residential", "name": "Via Y"}, [(107, 0), (200, 0)]),
            ({"highway": "service"}, [(200, 0), (200, 50)]),  # a dead end: stays out
            ({"highway": "service", "service": "driveway"}, [(0, 0), (0, -30)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert list(status["in_network"]) == [True, True, True, False, False]
    assert status.loc[1, "kept_by"] == "reconnects"


# ── 2026-12-13/14 ──────────────────────────────────────────────────────────────
def test_a_walkway_between_carriageway_and_side_road_does_not_part_them():
    # Corso Castelfidardo 45831: S(81672207) - F(731004153) - M(133960539) - M(748627488,
    # sidewalk=right) - S(748671325). The walkway is no edge of the street: S - M - M - S, a street
    # with side roads, both carriageways go. What stays is S - F - S.
    status = _status(
        [
            ({"highway": "secondary", "name": "Corso C", "sidewalk": "right"}, [(0, 0), (200, 0)]),
            ({"highway": "secondary", "name": "Corso C"}, [(200, 10), (0, 10)]),
            ({"highway": "residential", "name": "Corso C"}, [(0, 40), (200, 40)]),
            ({"highway": "residential", "name": "Corso C"}, [(200, -15), (0, -15)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 25), (200, 25)]),
        ]
    )
    assert _removed_by(status, 2) == ["main_carriageway", "main_carriageway"]
    assert list(status["street_role"][:4]) == ["middle", "middle", "outer", "outer"]


@pytest.mark.parametrize(
    ("walkway_name", "removed"),
    [
        (None, "tagged"),
        ("Corso Casale", "tagged"),
        ("Via Monferrato", None),
    ],
)
def test_a_named_walkway_is_no_sidewalk_of_a_road_of_another_name(walkway_name, removed):
    # Controviale of Corso Casale 1303560872 (sidewalk=right): Via Monferrato 29180293,
    # pedestrian, to its right, is a street of its own and not its sidewalk.
    walkway = {"highway": "pedestrian"} | ({"name": walkway_name} if walkway_name else {})
    status = _status(
        [
            (
                {"highway": "residential", "name": "Corso Casale", "sidewalk": "right"},
                [(0, 0), (100, 0)],
            ),
            (walkway, [(0, -9), (100, -9)]),
        ]
    )
    assert _removed_by(status, 1) == [removed]


def _cycleway_between(east: list, west: list | None = None):
    """A plain cycleway from (0, 0) to (150, 0), with the given lines at its ends."""
    west = west if west is not None else [({"highway": "footway"}, [(-100, 0), (0, 0)])]
    return _lines([({"highway": "cycleway"}, [(0, 0), (150, 0)]), *west, *east])


@pytest.mark.parametrize(
    ("east", "kept_by"),
    [
        # Corso Casale 188452499: walkways carry on in line at both ends.
        ([({"highway": "cycleway", "foot": "yes"}, [(150, 0), (250, 5)])], "continues_walkway"),
        # Within 30 degrees.
        ([({"highway": "footway"}, [(150, 0), (250, 45)])], "continues_walkway"),
        # Only a crossing at one end, across, or a road: it joins them, with nothing else that does.
        (
            [
                ({"highway": "footway", "footway": "crossing"}, [(150, 0), (150, 20)]),
                ({"highway": "footway", "footway": "crossing"}, [(150, 0), (150, -20)]),
            ],
            "joins_network",
        ),
        ([({"highway": "residential", "name": "Via V"}, [(150, 0), (250, 0)])], "joins_network"),
        # It leads nowhere.
        ([], None),
    ],
)
def test_a_plain_cycleway_is_walkable_where_it_goes_on_or_joins(east, kept_by):
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(_cycleway_between(east), NO_BUILDINGS, offset=45.0)
    assert bool(status.loc[0, "in_network"]) is (kept_by is not None)
    assert (status.loc[0, "kept_by"] or None) == kept_by
    if kept_by is None:
        assert status.loc[0, "removed_by"] == "plain_cycleway"


def test_a_cycleway_forbidden_to_walkers_never_continues_walkways():
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "cycleway", "foot": "no"}, [(0, 0), (150, 0)]),
            ({"highway": "footway"}, [(-100, 0), (0, 0)]),
            ({"highway": "footway"}, [(150, 0), (250, 0)]),
        ]
    )
    assert not pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0).loc[0, "in_network"]


def test_a_chain_of_plain_cycleways_continues_walkways_and_its_branches_do_not():
    # The chain in line is walkable. A branch leaving it across joins it to a road; one to nowhere
    # stays out.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "cycleway"}, [(0, 0), (80, 0)]),
            ({"highway": "cycleway"}, [(80, 0), (150, 0)]),
            ({"highway": "cycleway"}, [(80, 0), (80, 10)]),
            ({"highway": "footway"}, [(-100, 0), (0, 0)]),
            ({"highway": "footway"}, [(150, 0), (250, 0)]),
            ({"highway": "residential", "name": "Via R"}, [(0, 10), (80, 10), (200, 10)]),
            ({"highway": "cycleway"}, [(80, 0), (80, -30)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert list(status["kept_by"][:3]) == [
        "continues_walkway",
        "continues_walkway",
        "joins_network",
    ]
    assert not status["in_network"].iloc[-1]


def test_a_cycleway_carrying_on_a_walkway_is_the_sidewalk_of_the_road_beside_it():
    # Corso Casale 476368084 (sidewalk=separate on both sides), a carriageway of a dual
    # carriageway: the cycleway 188452499, 11 m on its outer side, is its sidewalk there.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "cycleway"}, [(0, 0), (150, 0)]),
            ({"highway": "footway"}, [(-100, 0), (0, 0)]),
            ({"highway": "footway"}, [(150, 0), (250, 0)]),
            (
                {"highway": "primary", "name": "Corso Casale", "sidewalk": "separate"},
                [(150, 11), (0, 11)],
            ),
            ({"highway": "primary", "name": "Corso Casale", "foot": "no"}, [(0, 21), (150, 21)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert status.loc[3, "removed_by"] == "dual_carriageway"


def _corso_and_side_street(street_length: float, crossing: bool):
    """A dual carriageway Corso K (y = 0 and 10, each piece cut at x = 100) with sidewalk lines
    outside both, and Via R leaving the northern carriageway at x = 100 northwards; with
    ``crossing`` the northern sidewalk crosses it at y = 18 (both cut there)."""
    corso = {"highway": "tertiary", "name": "Corso K"}
    rows = [
        (corso, [(0, 0), (100, 0)]),
        (corso, [(100, 0), (200, 0)]),
        (corso, [(200, 10), (100, 10)]),
        (corso, [(100, 10), (0, 10)]),
        ({"highway": "footway", "footway": "sidewalk"}, [(0, -8), (200, -8)]),
    ]
    street = {"highway": "residential", "name": "Via R"}
    if crossing:
        rows += [
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 18), (100, 18)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(100, 18), (200, 18)]),
            (street, [(100, 10), (100, 18)]),
            (street, [(100, 18), (100, 10 + street_length)]),
        ]
    else:
        rows += [
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 18), (200, 18)]),
            (street, [(100, 10), (100, 10 + street_length)]),
        ]
    return _lines(rows)


def test_a_stub_left_by_removed_carriageways_goes():
    # Via Felice Romani 626663506: 7.5 + 9.1 m from the controviale of Corso Casale to its
    # central carriageways, both removed. The stretch up to the crossing goes; the rest stays.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(
        _corso_and_side_street(60, crossing=True), NO_BUILDINGS, offset=45.0
    )
    assert list(status["removed_by"][:4]) == ["dual_carriageway"] * 4
    assert list(status["removed_by"][7:9].fillna("-")) == ["stub", "-"]
    assert status["in_network"][8]


@pytest.mark.parametrize(
    ("name", "end", "beyond", "stays"),
    [
        ("Via M", (130, 0), 100, True),  # the same street, in line, the tip of a long stretch
        ("Via M", (130, 0), 5, False),  # ... of a stretch of 35 m (Corso Grosseto 1111212598)
        ("Via M", (100, 30), 100, False),  # the same street, round a corner
        ("Via N", (130, 0), 100, False),  # another street
    ],
)
def test_the_tip_of_a_long_stretch_of_the_street_is_no_stub(name, end, beyond, stays):
    # Strada Castello di Mirafiori 112568282: a 30 m piece beside a piece removed by its tag, the
    # tip of 357 m of the street that stay (2026-12-23).
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "residential", "name": "Via M", "sidewalk": "left"}, [(0, 0), (100, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (90, 6)]),
            ({"highway": "residential", "name": name, "sidewalk": "no"}, [(100, 0), end]),
            (
                {"highway": "residential", "name": name, "sidewalk": "no"},
                [end, (end[0] + beyond, end[1])],
            ),
            ({"highway": "footway"}, [end, (end[0], end[1] + 200)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert status.loc[0, "removed_by"] == "tagged"
    assert (status.loc[2, "removed_by"] == "stub") is (not stays)
    assert bool(status.loc[2, "in_network"]) is stays


def test_a_stub_longer_than_the_limit_stays():
    from walkscape.from_osm.sidewalks import STUB_MAX_LENGTH, pedestrian_osm_status

    features = _corso_and_side_street(STUB_MAX_LENGTH + 10, crossing=False)
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert pd.isna(status.loc[6, "removed_by"])


def test_an_untyped_service_road_beside_a_street_stays_and_so_does_the_street():
    # Via Livorno 122914364: a service road with no type and no access as a controviale. It is one
    # for itself, not for the road in the middle.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _lines(
        [
            ({"highway": "primary", "name": "Corso U"}, [(0, 0), (300, 0)]),
            ({"highway": "service", "name": "Corso U"}, [(0, 12), (300, 12)]),
            ({"highway": "service", "name": "Corso U"}, [(300, -12), (0, -12)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert pd.isna(status.loc[0, "removed_by"]) and status.loc[0, "in_network"]
    assert list(status["kept_by"][1:3]) == ["side_road_service"] * 2
    assert status["in_network"][1:3].all()


# ── 2026-12-23: the thirteen rules ───────────────────────────
def _town(distance=6.0, generic_separate=False, km=2.0):
    """Streets far from the ones under test, that set what is read from the city: ``km`` of road
    with a ``footway=sidewalk`` at ``distance`` on both sides and, with ``generic_separate``, as
    much tagged ``separate`` with only a generic footway there."""
    length = km * 1000
    kinds = [({"sidewalk": "separate"}, {"footway": "sidewalk"})]
    if generic_separate:
        kinds.append(({"sidewalk": "separate"}, {}))
    rows = []
    for i, (road, walkway) in enumerate(kinds):
        y = 5000 + 1000 * i
        rows.append(
            ({"highway": "tertiary", "name": f"Via Lontana {i}", **road}, [(0, y), (length, y)])
        )
        rows += [
            ({"highway": "footway", **walkway}, [(0, y + d), (length, y + d)])
            for d in (distance, -distance)
        ]
    return rows


@pytest.mark.parametrize(
    ("town", "attached", "untagged", "method"),
    [
        (_town(7.0, generic_separate=True), 7.0, 7.0, "city"),
        (_town(7.0), 7.0, None, "city"),  # no sidewalk drawn as a generic footway
        (_town(7.0, True, km=0.4), 10.4, 5.8, "fallback"),  # 0.8 km of sides: under 1 km
    ],
)
def test_the_limits_of_a_generic_walkway_are_read_from_the_city(town, attached, untagged, method):
    from walkscape.from_osm.sidewalks import sidewalk_limits

    limits = sidewalk_limits(_lines(town))
    assert (limits["attached"], limits["untagged"], limits["method"]) == (
        attached,
        untagged,
        method,
    )


def test_a_city_that_draws_few_sidewalks_uses_the_fallback_limits():
    # 4 km of sides with a sidewalk, on 100: under 5 %. Half of the ``separate`` sides are drawn
    # as generic footways, so the untagged limit is in use, with its own fallback.
    from walkscape.from_osm.sidewalks import sidewalk_limits

    rows = _town(7.0, generic_separate=True)
    rows += [
        ({"highway": "residential"}, [(0, 20000 + 100 * i), (2000, 20000 + 100 * i)])
        for i in range(24)
    ]
    limits = sidewalk_limits(_lines(rows))
    assert limits["share"] < 0.05
    assert (limits["method"], limits["attached"], limits["untagged"]) == ("fallback", 10.4, 5.8)


@pytest.mark.parametrize(
    ("tags", "distance", "removed"),
    [
        ({"sidewalk": "left"}, 6.0, "tagged"),
        ({"sidewalk": "left"}, 23.0, None),
        ({"sidewalk:left": "separate", "sidewalk:right": "no"}, 23.0, "tagged"),
    ],
)
def test_a_far_generic_footway_is_no_sidewalk_of_a_side_with_one_on_it(tags, distance, removed):
    # Corso Enrico De Nicola 862447333 (sidewalk=left): a park walk 23 m away.
    status = _status(
        [
            ({"highway": "tertiary", "name": "Corso D", **tags}, [(0, 0), (200, 0)]),
            ({"highway": "footway"}, [(0, distance), (200, distance)]),
            *_town(7.0),
        ]
    )
    assert _removed_by(status, 1) == [removed]


def test_a_far_sidewalk_line_is_still_the_sidewalk_of_a_side_with_one_on_it():
    status = _status(
        [
            ({"highway": "tertiary", "name": "Corso D", "sidewalk": "left"}, [(0, 0), (200, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, 23), (200, 23)]),
            *_town(7.0),
        ]
    )
    assert _removed_by(status, 1) == ["tagged"]


@pytest.mark.parametrize(
    ("generic_city", "distance", "tags", "removed"),
    [
        (True, 6.0, {}, "sides"),
        (True, 9.0, {}, None),  # beyond the median
        (False, 6.0, {}, None),  # a city that draws its sidewalks as sidewalks
        (True, 6.0, {"sidewalk": "no"}, None),  # only a side with no tag
    ],
)
def test_a_near_generic_footway_is_the_sidewalk_of_an_untagged_side(
    generic_city, distance, tags, removed
):
    # Via Carlo Marenco 108637163.
    status = _status(
        [
            ({"highway": "residential", "name": "Via M", **tags}, [(0, 0), (200, 0)]),
            ({"highway": "footway"}, [(0, distance), (200, distance)]),
            ({"highway": "footway"}, [(0, -distance), (200, -distance)]),
            *_town(7.0, generic_separate=generic_city),
        ]
    )
    assert _removed_by(status, 1) == [removed]


@pytest.mark.parametrize(
    ("path", "removed"),
    [
        ({}, None),
        ({"foot": "designated"}, "tagged"),
        ({"bicycle": "designated"}, "tagged"),
        ({"footway": "sidewalk"}, "tagged"),
    ],
)
def test_a_plain_path_is_no_sidewalk_and_stays_in_the_network(path, removed):
    # Corso Vigevano 133266938: path 1426202485, 13.2 m away.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(
        _lines(
            [
                (
                    {"highway": "tertiary", "name": "Corso V", "sidewalk": "left"},
                    [(0, 0), (200, 0)],
                ),
                ({"highway": "path", **path}, [(0, 6), (200, 6)]),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
    )
    assert _removed_by(status, 1) == [removed]
    assert status.loc[1, "in_network"]


@pytest.mark.parametrize(("access", "removed"), [({}, "tagged"), ({"access": "customers"}, None)])
def test_a_parking_aisle_for_customers_is_no_sidewalk(access, removed):
    # Strada Castello di Mirafiori 112568282, beside the aisle 1177018568.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(
        _lines(
            [
                (
                    {"highway": "tertiary", "name": "Strada C", "sidewalk": "right"},
                    [(0, 0), (200, 0)],
                ),
                (
                    {"highway": "service", "service": "parking_aisle", **access},
                    [(0, -6), (200, -6)],
                ),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
    )
    assert _removed_by(status, 1) == [removed]
    assert bool(status.loc[1, "in_network"]) is (removed is not None)


@pytest.mark.parametrize(
    ("tags", "left_drawn", "removed"),
    [
        ({"sidewalk:right": "separate"}, True, "tagged"),  # Via Vittorio Alfieri 135856934, 110 m
        ({"sidewalk:right": "separate"}, False, None),  # ... and its 89 m piece
        ({"sidewalk:right": "separate", "sidewalk:left": "no"}, False, "tagged"),
        ({"sidewalk": "right"}, False, "tagged"),  # says the left has none
    ],
)
def test_a_separate_side_opposite_an_unknown_one(tags, left_drawn, removed):
    rows = [
        ({"highway": "residential", "name": "Via A", **tags}, [(0, 0), (200, 0)]),
        ({"highway": "footway", "footway": "sidewalk"}, [(0, -6), (200, -6)]),
    ]
    if left_drawn:
        rows.append(({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (200, 6)]))
    assert _removed_by(_status(rows), 1) == [removed]


@pytest.mark.parametrize(
    ("other", "y", "removed"),
    [
        ({"name": "Via A"}, 15, "tagged"),  # Via Ala di Stura 81633688: its left faces the street
        ({"name": "Via B"}, 15, None),  # another street
        ({"name": "Via A"}, 60, None),  # too far to be the same street
        ({"name": "Via A"}, -15, None),  # on the other side, beyond the sidewalk
        ({"name": "Via A", "highway": "service", "service": "driveway"}, 15, None),
    ],
)
def test_an_unknown_side_facing_another_carriageway_of_the_street_needs_no_sidewalk(
    other, y, removed
):
    status = _status(
        [
            (
                {"highway": "residential", "name": "Via A", "sidewalk:right": "separate"},
                [(0, 0), (200, 0)],
            ),
            ({"highway": "footway", "footway": "sidewalk"}, [(0, -6), (200, -6)]),
            ({"highway": "residential", **other}, [(0, y), (200, y)]),
        ]
    )
    assert _removed_by(status, 1) == [removed]


@pytest.mark.parametrize(("half", "removed"), [(14.0, "between_removed"), (25.0, None)])
def test_a_street_cut_by_another_goes_across_the_junction_with_it(half, removed):
    # Via Vela 81096832 / Via Bricherasio 38306582: two pieces of 14.9 and 14.7 m between the
    # removed stretches, cut in the middle by the other street.
    far = half + 100
    status = _status(
        [
            (
                {"highway": "residential", "name": "Via V", "sidewalk": "left"},
                [(-far, 0), (-half, 0)],
            ),
            ({"highway": "residential", "name": "Via V"}, [(-half, 0), (0, 0)]),
            ({"highway": "residential", "name": "Via V"}, [(0, 0), (half, 0)]),
            (
                {"highway": "residential", "name": "Via V", "sidewalk": "left"},
                [(half, 0), (far, 0)],
            ),
            ({"highway": "residential", "name": "Via B", "sidewalk": "no"}, [(0, -80), (0, 0)]),
            ({"highway": "residential", "name": "Via B", "sidewalk": "no"}, [(0, 0), (0, 80)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(-far, 6), (-half, 6)]),
            ({"highway": "footway", "footway": "sidewalk"}, [(half, 6), (far, 6)]),
        ]
    )
    # The tag is carried to the two pieces, with nothing drawn beside them.
    assert _removed_by(status, 4) == ["tagged", removed, removed, "tagged"]


@pytest.mark.parametrize("way_round", [20.0, 300.0])
def test_a_road_stays_out_however_long_the_way_round(way_round):
    # Corso Vigevano 133266938: 61 m, and 635 m round without it. Its sidewalk is drawn.
    from walkscape.from_osm.sidewalks import KEPT_BY, pedestrian_osm_status

    street = {"highway": "residential", "name": "Via X", "sidewalk": "no"}
    status = pedestrian_osm_status(
        _lines(
            [
                ({"highway": "tertiary", "name": "Corso V", "sidewalk": "left"}, [(0, 0), (60, 0)]),
                ({"highway": "footway", "footway": "sidewalk"}, [(1, 6), (59, 6)]),
                (street, [(0, 0), (0, -way_round), (60, -way_round), (60, 0)]),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
    )
    assert status.loc[0, "removed_by"] == "tagged"
    assert not status.loc[0, "in_network"] and status.loc[0, "drop"]
    assert "long_detour" not in KEPT_BY and status["kept_by"].isna().all()


@pytest.mark.parametrize(
    ("walkway", "stays"),
    [
        ([(0, 5), (150, 5)], False),  # Corso Grosseto 1561356841: a sidewalk 2.3 m away
        ([(0, 5), (60, 5)], True),  # along less than half of it
        ([(0, 12), (150, 12)], True),  # further than 8 m
        ([(75, 1), (75, 80)], True),  # across
    ],
)
def test_a_plain_cycleway_beside_a_walkway_does_not_come_back(walkway, stays):
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _cycleway_between(
        [
            ({"highway": "footway"}, [(150, 0), (250, 0)]),
            ({"highway": "footway"}, [(-100, 0), (-100, 60), (250, 60), (250, 0)]),
            ({"highway": "footway", "footway": "sidewalk"}, walkway),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert bool(status.loc[0, "in_network"]) is stays


def test_a_doubled_cycleway_stays_where_it_joins_two_parts():
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = _cycleway_between(
        [
            ({"highway": "footway"}, [(150, 0), (250, 0)]),
            ({"highway": "footway"}, [(5, 5), (145, 5)]),
        ]
    )
    status = pedestrian_osm_status(features, NO_BUILDINGS, offset=45.0)
    assert (status.loc[0, "in_network"], status.loc[0, "kept_by"]) == (True, "reconnects")


@pytest.mark.parametrize(
    ("tags", "kept_by"),
    [
        ({"sidewalk": "right"}, "tagged_cycleway"),
        ({}, "joins_network"),
        ({"foot": "no"}, None),
    ],
)
def test_a_plain_cycleway_joins_two_parts_unless_it_is_closed_to_walkers(tags, kept_by):
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(
        _lines(
            [
                ({"highway": "residential", "name": "Via X"}, [(0, 0), (100, 0)]),
                ({"highway": "cycleway", **tags}, [(100, 0), (130, 0)]),
                ({"highway": "residential", "name": "Via Y"}, [(130, 0), (230, 0)]),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
    )
    assert bool(status.loc[1, "in_network"]) is (kept_by is not None)
    assert (status.loc[1, "kept_by"] or None) == kept_by


def _square_ring(x0, y0, side):
    return [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side), (x0, y0)]


def _piazza(tags=None, distance=8.0, hole=True, others=()):
    """A road of 300 m and, ``distance`` north of it, a pedestrian area of 60 m with a hole."""
    from shapely.geometry import MultiLineString

    rings = [_square_ring(100, distance, 60)] + (
        [_square_ring(120, distance + 20, 10)] if hole else []
    )
    rows = [({"highway": "residential", "name": "Corso M"}, [(0, 0), (300, 0)]), *others]
    frame = _lines(rows)
    area = gpd.GeoDataFrame(
        pd.DataFrame([{"highway": "pedestrian", "area": "yes", **(tags or {})}]),
        geometry=[MultiLineString(rings)],
        crs=PROJECTED,
    )
    out = pd.concat([frame, area], ignore_index=True)
    out["element"], out["id"] = "way", np.arange(len(out)) + 1000
    return out


def _parts_of(status):
    from walkscape.from_osm.sidewalks import _parts

    net = status[status["in_network"]]
    return len(set(_parts(np.asarray(net.geometry.values), np.ones(len(net), dtype=bool))))


def test_the_edge_of_a_hole_in_an_area_goes_unless_something_reaches_it():
    # Piazza Solferino 8024783: the edges of its flower beds.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(_piazza(), NO_BUILDINGS, offset=45.0)
    inner = status[status["area_ring"] == "inner"]
    assert list(inner["removed_by"]) == ["detached_outline"] and not inner["in_network"].any()
    walk = ({"highway": "footway"}, [(100, 38), (120, 38)])  # from the outer edge to the hole
    piazza = _piazza(others=[walk])
    # The outlines have a vertex where the walk meets them.
    from shapely.geometry import MultiLineString

    outer, hole = (list(g.coords) for g in piazza.geometry.iloc[-1].geoms)
    piazza.loc[len(piazza) - 1, "geometry"] = MultiLineString(
        [outer[:4] + [(100, 38)] + outer[4:], hole[:4] + [(120, 38)] + hole[4:]]
    )
    status = pedestrian_osm_status(piazza, NO_BUILDINGS, offset=45.0)
    inner = status[status["area_ring"] == "inner"]
    # But for the piece of no length between the two vertices in one place.
    assert len(inner) and inner["in_network"][inner.length > 0].all()


def test_an_area_on_another_level_goes_unless_something_reaches_it():
    # Pista del Lingotto 6707208, layer=5: on the roof.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(_piazza({"layer": "5"}), NO_BUILDINGS, offset=45.0)
    assert set(status.loc[status["area_ring"].notna(), "removed_by"]) == {"detached_outline"}
    assert not (status["kept_by"] == "area_link").any()
    reached = _piazza(
        {"layer": "5"}, hole=False, others=[({"highway": "steps"}, [(100, 0), (100, 8)])]
    )
    assert pedestrian_osm_status(reached, NO_BUILDINGS, offset=45.0)["in_network"].all()


@pytest.mark.parametrize("crs", [PROJECTED, 4326])
def test_an_area_cut_off_is_linked_to_the_line_beside_it(crs):
    # Piazza Aleramo Beccuti 664704146, 8.0 m from Corso Molise.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(_piazza().to_crs(crs), NO_BUILDINGS, offset=45.0)
    link = status[status["kept_by"] == "area_link"]
    assert len(link) == 1
    assert link.to_crs(PROJECTED).length.iloc[0] == pytest.approx(8.0, abs=0.01)
    assert link["in_network"].all() and link["highway"].iloc[0] == "footway"
    assert link["id"].iloc[0] == 1001 and pd.isna(link["area"].iloc[0])
    # Both lines are cut where it reaches them: one network, and nothing lost.
    net = status[status["in_network"]]
    ends = [c for g in net.geometry for c in (g.coords[0], g.coords[-1])]
    assert all(
        ends.count(c) >= 3
        for c in (link.geometry.iloc[0].coords[0], link.geometry.iloc[0].coords[-1])
    )
    assert net.to_crs(PROJECTED).length.sum() == pytest.approx(300 + 240 + 8, abs=0.1)
    assert status.attrs["sidewalk_report"]["kept_by"]["area_link"]["edges"] == 1


@pytest.mark.parametrize(
    ("distance", "others"),
    [
        (30.0, []),  # further than the city's sidewalks from their roads
        # Piazza Santa Rita 1219384285: another road in between, out of the network.
        (8.0, [({"highway": "residential", "name": "Via S", "foot": "no"}, [(0, 4), (300, 4)])]),
    ],
)
def test_an_area_too_far_or_beyond_another_road_is_not_linked(distance, others):
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    status = pedestrian_osm_status(
        _piazza(distance=distance, others=others), NO_BUILDINGS, offset=45.0
    )
    assert not (status["kept_by"] == "area_link").any()
    assert status.loc[status["area_ring"] == "outer", "in_network"].all()


def test_a_linked_area_is_joined_in_the_network():
    pytest.importorskip("cityImage")
    from walkscape.from_osm.sidewalks import pedestrian_network_from_osm_features

    nodes, edges = pedestrian_network_from_osm_features(_piazza(), NO_BUILDINGS, PROJECTED)
    import networkx as nx

    graph = nx.MultiGraph(list(zip(edges["u"], edges["v"], strict=True)))
    assert nx.number_connected_components(graph) == 1
    assert (edges["kept_by"] == "area_link").sum() == 1


@pytest.mark.parametrize(
    "name", ["Plaça de la Bonanova", "Placeta del Pi", "Plaza Mayor", "Plac Nowy", "Rynek Główny"]
)
def test_squares_in_spanish_catalan_and_polish(name):
    status = _status(
        [
            ({"highway": "secondary", "name": name}, [(0, 0), (200, 0)]),
            ({"highway": "residential", "name": name}, [(200, 15), (0, 15)]),
        ]
    )
    assert status["square"][:2].all()
    assert not status["drop"][:2].any()


def test_a_street_named_after_nothing_like_a_square_is_no_square():
    status = _status([({"highway": "secondary", "name": "Placida Street"}, [(0, 0), (200, 0)])])
    assert not status["square"][0]


# ── junctions (2026-12-23) ────────────────────────────────────────────────────
def _status_of_lines(rows):
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    features = gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[LineString(xy) for _, xy in rows],
        crs=PROJECTED,
    )
    return pedestrian_osm_status(features, NO_BUILDINGS)


def _half_drawn_junction(walkway_x: float):
    """Corso Mediterraneo / Via Martini Mauri: a carriageway (x = 0) whose sidewalk is drawn to the
    west, a side road to the east (x = 20) whose sidewalk is only tagged, a street across (y = 0),
    and two crossings that go from the carriageway to the side road."""
    corso = {
        "highway": "secondary",
        "name": "Corso M",
        "oneway": "yes",
        "sidewalk:left": "separate",
        "sidewalk:right": "no",
    }
    side = {
        "highway": "residential",
        "name": "Corso M",
        "oneway": "yes",
        "sidewalk:left": "no",
        "sidewalk:right": "yes",
    }
    across = {"highway": "residential", "name": "Via A", "sidewalk": "both"}
    crossing = {"highway": "footway", "footway": "crossing"}
    return _status_of_lines(
        [
            (
                {"highway": "cycleway", "foot": "designated"},
                [(walkway_x, -60), (walkway_x, 0), (walkway_x, 60)],
            ),
            (corso, [(0, -60), (0, -10), (0, 0), (0, 10), (0, 60)]),
            (side, [(20, -60), (20, -10), (20, 0), (20, 10), (20, 60)]),
            (across, [(-90, 0), (walkway_x, 0), (0, 0), (20, 0), (90, 0)]),
            ({**crossing, "id": 7}, [(0, 10), (20, 10)]),
            ({**crossing, "id": 8}, [(0, -10), (20, -10)]),
        ]
    )


def test_a_crossing_drawn_up_to_the_carriageway_reaches_the_walkway_and_closes_the_junction():
    status = _half_drawn_junction(walkway_x=-8)
    links = status[status["kept_by"] == "crossing_link"]
    # Only the ends on the carriageway that went; those on the side road, which stays, do not.
    assert sorted(g.wkt for g in links.geometry) == [
        "LINESTRING (0 -10, -8 -10)",
        "LINESTRING (0 10, -8 10)",
    ]
    assert set(links["footway"]) == {"crossing"} and set(links["id"]) == {7, 8}
    assert links["in_network"].all() and links["highway"].eq("footway").all()
    # The street across goes between the walkway and the side road, and only there.
    across = status[status["name"] == "Via A"]
    middle = across.geometry.interpolate(0.5, normalized=True).x.between(-8, 20)
    assert middle.sum() == 2 and across.loc[middle, "removed_by"].eq("junction").all()
    assert not across.loc[middle, "in_network"].any() and across.loc[~middle, "in_network"].all()
    side = status[(status["name"] == "Corso M") & (status["highway"] == "residential")]
    assert side["in_network"].all()
    assert status.attrs["sidewalk_report"]["kept_by"]["crossing_link"]["edges"] == 2
    assert status.attrs["sidewalk_report"]["removed_by"]["junction"]["edges"] == 2


def test_a_crossing_does_not_reach_further_than_the_sidewalks_of_the_city_stand():
    status = _half_drawn_junction(walkway_x=-20)  # over the 10.4 m a city this small falls back to
    assert not (status["kept_by"] == "crossing_link").any()
    assert not (status["removed_by"] == "junction").any()


def _ring(middle: dict, half: float = 10.0, side_street: bool = True):
    """A road (y = 0) between two paths too far to be walked for it, with a crossing on it at each
    x = ± ``half``; the tags of its middle are ``middle``, and a side street may leave it there."""
    road = {"highway": "residential", "sidewalk": "both"}
    out = max(14.0, half - 2)
    crossing = {"highway": "footway", "footway": "crossing"}
    rows = [
        ({"highway": "path"}, [(-90, out), (-half, out), (half, out), (90, out)]),
        ({"highway": "path"}, [(-90, -out), (-half, -out), (0, -out), (half, -out), (90, -out)]),
        ({**road, "name": "Via U"}, [(-90, 0), (-half, 0)]),
        ({**road, **middle}, [(-half, 0), (0, 0), (half, 0)]),
        ({**road, "name": "Via U"}, [(half, 0), (90, 0)]),
        (crossing, [(-half, -out), (-half, 0), (-half, out)]),
        (crossing, [(half, -out), (half, 0), (half, out)]),
    ]
    if side_street:
        rows.append(({**road, "name": "Via T"}, [(0, 0), (0, -out), (0, -120)]))
    status = _status_of_lines(rows)
    mid = status.geometry.interpolate(0.5, normalized=True)
    inside = (mid.x.abs() < half) & (mid.y.abs() < out) & status["line_class"].eq("road")
    return status, inside


@pytest.mark.parametrize(
    ("middle", "half", "side_street", "goes"),
    [
        ({"name": "Via U"}, 10, True, True),
        # Two crossings of one road are four pieces of crossing, but no junction: Via Susa.
        ({"name": "Via U"}, 10, False, False),
        # A ring wider than JUNCTION_MAX_RADIUS is no junction.
        ({"name": "Via U"}, 40, True, False),
        # A street that is all in the ring, with no walkway beside it: Via Santarosa.
        ({"name": "Via S"}, 10, True, False),
        # A square and a roundabout go all the same.
        ({"name": "Piazza S"}, 10, True, True),
        ({"name": "Rondo S", "junction": "roundabout"}, 10, True, True),
    ],
)
def test_the_roads_in_the_middle_of_a_junction_go(middle, half, side_street, goes):
    status, inside = _ring(middle, half, side_street)
    own = inside & status["name"].eq(middle["name"])
    assert own.sum() == (2 if side_street else 1)
    assert status.loc[own, "removed_by"].eq("junction").all() == goes
    assert status.loc[own, "in_network"].all() != goes
    # Outside the ring nothing changes.
    assert status.loc[~inside, "in_network"].all()


# ── buildings between two roads ───────────────────────────────────────────────
def _via_plava(gaps=((0, 300),)):
    """Via Plava, Turin (45.019387, 7.617576): two carriageways 14 m apart, and 34 m south of
    them, behind the houses, a service road with the same name. The roads are cut at ``gaps``."""
    name = {"name": "Via Plava"}
    return [
        ({"highway": highway, **name, **tags}, [(a, y), (b, y)])
        for y, highway, tags in (
            (0, "residential", {"sidewalk:right": "yes"}),
            (13.7, "residential", {"sidewalk:right": "yes"}),
            (-34, "service", {"service": "alley"}),
        )
        for a, b in gaps
    ]


def _houses(*spans, crs=PROJECTED, **tags):
    """Blocks 12 m deep between the street and the road behind, from x to x."""
    houses = gpd.GeoDataFrame(
        [{"building": "apartments", **tags} for _ in spans],
        geometry=[box(a, -28, b, -16) for a, b in spans],
        crs=PROJECTED,
    )
    return houses.to_crs(crs)


def test_a_road_behind_the_houses_is_not_the_street_in_front():
    # Until 2026-12-24 the south carriageway was in the middle of three roads, and went.
    before = _status(_via_plava())
    assert before.loc[0, "removed_by"] == "main_carriageway"
    status = _status(_via_plava(), buildings=_houses((0, 300)))
    assert _removed_by(status, 3) == [None, None, None]
    assert list(status["street_role"][:2]) == ["outer", "outer"]
    assert status.loc[0, "street_group"] == status.loc[1, "street_group"]
    assert status.loc[2, "street_group"] == -1


def test_buildings_are_read_on_the_whole_strand_not_on_each_piece():
    # The middle piece runs past the gap between two houses.
    status = _status(
        _via_plava(gaps=((0, 130), (130, 170), (170, 300))), buildings=_houses((0, 130), (170, 300))
    )
    assert _removed_by(status, 9) == [None] * 9


def test_a_building_along_less_than_half_of_the_roads_parts_nothing():
    status = _status(_via_plava(), buildings=_houses((100, 200)))
    assert status.loc[0, "removed_by"] == "main_carriageway"


@pytest.mark.parametrize(
    "tags",
    [{"building": "roof"}, {"building": "carport"}, {"location": "underground"}, {"layer": "-1"}],
)
def test_a_building_with_no_walls_on_the_street_parts_nothing(tags):
    status = _status(_via_plava(), buildings=_houses((0, 300), **tags))
    assert status.loc[0, "removed_by"] == "main_carriageway"


def test_buildings_come_in_any_crs():
    status = _status(_via_plava(), buildings=_houses((0, 300), crs=4326))
    assert status.loc[0, "removed_by"] is None


def test_the_buildings_are_not_optional():
    from walkscape.from_osm import pedestrian_osm_status

    with pytest.raises(TypeError, match="buildings"):
        pedestrian_osm_status(_lines(_via_plava()))
    with pytest.raises(TypeError, match="buildings"):
        pedestrian_osm_status(_lines(_via_plava()), None)


def test_a_download_without_buildings_stops(monkeypatch):
    # cityImage turns an Overpass error into an empty answer: the rule must not be skipped.
    from walkscape.from_osm import sidewalks

    monkeypatch.setattr(sidewalks, "highways_from_osm", lambda *a, **k: _lines(_via_plava()))
    monkeypatch.setattr(sidewalks, "buildings_from_osm", lambda *a, **k: NO_BUILDINGS)
    with pytest.raises(ValueError, match="no buildings"):
        sidewalks.pedestrian_network_from_osm("Torino, Italy")


# ── fill_sidewalks (2026-12-24) ───────────────────────────────
def _short_sidewalk(
    road=None, sidewalk=((0, 6), (60, 6)), more=(), buildings=NO_BUILDINGS, fill=True, crs=None
):
    """A residential street along x with its sidewalk drawn for the first 60 m only, and the street
    it ends on (x = 200)."""
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    street = {"highway": "residential", "name": "Via A", "sidewalk": "both", **(road or {})}
    rows = [
        (street, [(0, 0), (200, 0)]),
        ({"highway": "footway", "footway": "sidewalk", "id": 5}, list(sidewalk)),
        ({"highway": "residential", "name": "Via B"}, [(200, -80), (200, 0), (200, 80)]),
        *more,
    ]
    features = gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[LineString(xy) for _, xy in rows],
        crs=PROJECTED,
    )
    if crs:
        features, buildings = features.to_crs(crs), buildings.to_crs(crs)
    return pedestrian_osm_status(features, buildings, offset=45.0, fill_sidewalks=fill)


def _fills(status):
    return status[status["kept_by"] == "sidewalk_fill"]


def test_a_sidewalk_that_stops_short_is_carried_on_to_the_street_at_the_corner():
    status = _short_sidewalk()
    fill = _fills(status)
    assert [g.wkt for g in fill.geometry] == ["LINESTRING (60 6, 200 6)"]
    assert fill["highway"].eq("footway").all() and fill["footway"].eq("sidewalk").all()
    assert fill["id"].eq(5).all() and fill["in_network"].all()
    assert fill["ped"].eq("noEvidence").all()
    # The street it reaches is cut there, so that the two are joined.
    ends = {p for g in status.loc[status["name"] == "Via B"].geometry for p in g.coords}
    assert (200.0, 6.0) in ends
    assert status.attrs["sidewalk_report"]["kept_by"]["sidewalk_fill"] == {"edges": 1, "km": 0.1}


def test_no_sidewalk_is_carried_on_unless_asked():
    assert _fills(_short_sidewalk(fill=False)).empty


def test_fill_sidewalks_needs_the_sidewalk_policy():
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    with pytest.raises(ValueError, match="fill_sidewalks"):
        pedestrian_osm_status(
            _lines([({"highway": "footway"}, [(0, 0), (9, 0)])]),
            NO_BUILDINGS,
            sidewalk_policy="centrelines",
            fill_sidewalks=True,
        )


@pytest.mark.parametrize(
    ("road", "filled"),
    [
        ({"sidewalk": "left"}, True),  # y = 6 is the left of a road drawn eastwards
        ({"sidewalk": "right"}, False),
        ({"sidewalk": "no"}, False),
        ({"sidewalk": None}, False),  # no tag: nothing is guessed
        ({"sidewalk": None, "sidewalk:left": "separate"}, True),
        ({"highway": "tertiary"}, False),
        ({"name": "Piazza A"}, False),
    ],
)
def test_a_sidewalk_is_carried_on_only_where_a_residential_road_has_the_tag(road, filled):
    assert (not _fills(_short_sidewalk(road)).empty) is filled


@pytest.mark.parametrize(
    ("first", "then", "filled"),
    [
        ("both", "both", True),
        (None, "left", True),
        ("both", "no", False),
        ("both", None, False),
    ],
)
@pytest.mark.parametrize("ends_at", [60, 40])
def test_the_road_may_be_cut_where_the_sidewalk_stops(first, then, filled, ends_at):
    # What counts is the tag of the pieces it is carried along, not of the one it is drawn beside.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    road = {"highway": "residential", "name": "Via A"}
    status = pedestrian_osm_status(
        _lines(
            [
                ({**road, "sidewalk": first}, [(0, 0), (60, 0)]),
                ({**road, "sidewalk": then}, [(60, 0), (200, 0)]),
                ({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (ends_at, 6)]),
                ({"highway": "residential", "name": "Via B"}, [(200, -80), (200, 0), (200, 80)]),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
        fill_sidewalks=True,
    )
    fill = _fills(status)
    if ends_at < 60 and first is None:
        filled = False
    assert (not fill.empty) is filled
    if filled:
        assert fill.length.sum() == pytest.approx(200 - ends_at, abs=0.1)


@pytest.mark.parametrize("ends_at", [60, 100])
@pytest.mark.parametrize("foot", ["no", None])
def test_a_sidewalk_is_not_carried_across_a_road_left_out(ends_at, foot):
    # Via Musinè: the sidewalk ended on a carriageway the network had left out, and was carried to
    # the other side of it.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    road = {"highway": "residential", "name": "Via A", "sidewalk": "both"}
    status = pedestrian_osm_status(
        _lines(
            [
                (road, [(0, 0), (100, 0)]),
                (road, [(100, 0), (200, 0)]),
                ({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (ends_at, 6)]),
                (
                    {"highway": "secondary", "name": "Via C", "foot": foot},
                    [(100, -80), (100, 0), (100, 80)],
                ),
                ({"highway": "residential", "name": "Via B"}, [(200, -80), (200, 0), (200, 80)]),
            ]
        ),
        NO_BUILDINGS,
        offset=45.0,
        fill_sidewalks=True,
    )
    fill = _fills(status)
    if foot == "no" or ends_at == 100:
        assert fill.empty
    else:
        assert [g.wkt for g in fill.geometry] == ["LINESTRING (60 6, 100 6)"]


def test_the_side_is_read_along_the_road_however_it_is_drawn():
    # The road drawn westwards: y = 6 is its right.
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    for tag, filled in (("right", True), ("left", False)):
        status = pedestrian_osm_status(
            _lines(
                [
                    (
                        {"highway": "residential", "name": "Via A", "sidewalk": tag},
                        [(200, 0), (0, 0)],
                    ),
                    ({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (60, 6)]),
                    (
                        {"highway": "residential", "name": "Via B"},
                        [(200, -80), (200, 0), (200, 80)],
                    ),
                ]
            ),
            NO_BUILDINGS,
            offset=45.0,
            fill_sidewalks=True,
        )
        assert (not _fills(status).empty) is filled


def test_a_gap_between_two_pieces_of_sidewalk_is_filled_once():
    other = ({"highway": "footway", "footway": "sidewalk", "id": 6}, [(120, 6.5), (199, 6.5)])
    fill = _fills(_short_sidewalk(more=[other]))
    fill = fill[fill.length > 5]
    assert len(fill) == 1 and fill.length.iloc[0] == pytest.approx(60, abs=1)
    assert fill.geometry.iloc[0].bounds[2] == pytest.approx(120, abs=0.1)


@pytest.mark.parametrize(
    ("house", "filled"), [((100, 4, 120, 30), False), ((100, 8, 120, 30), True)]
)
def test_a_sidewalk_is_not_carried_on_through_a_building(house, filled):
    from shapely.geometry import box

    status = _short_sidewalk(buildings=gpd.GeoDataFrame(geometry=[box(*house)], crs=PROJECTED))
    assert (not _fills(status).empty) is filled


@pytest.mark.parametrize(("house", "filled"), [(None, False), ((0, 10, 200, 20), True)])
def test_a_sidewalk_in_the_middle_of_a_street_is_not_carried_on(house, filled):
    # Via Catania: another road on the outer side, of another name, with no building before it.
    from shapely.geometry import box

    status = _short_sidewalk(
        more=[({"highway": "residential", "name": "Via C"}, [(0, 30), (200, 30)])],
        buildings=NO_BUILDINGS
        if house is None
        else gpd.GeoDataFrame(geometry=[box(*house)], crs=PROJECTED),
    )
    assert (not _fills(status).empty) is filled


def test_a_sidewalk_of_a_street_with_more_roads_is_not_carried_on():
    twin = ({"highway": "residential", "name": "Via A"}, [(0, -15), (200, -15)])
    status = _short_sidewalk(more=[twin])
    assert status.loc[0, "street_role"] == "outer" and _fills(status).empty


def test_the_service_road_a_sidewalk_crosses_is_joined_to_it():
    lane = ({"highway": "service", "foot": "yes"}, [(100, 0), (100, 50)])
    status = _short_sidewalk(more=[lane])
    assert sorted(g.wkt for g in _fills(status).geometry) == [
        "LINESTRING (100 6, 200 6)",
        "LINESTRING (60 6, 100 6)",
    ]
    ends = {p for g in status.loc[status["highway"] == "service"].geometry for p in g.coords}
    assert (100.0, 6.0) in ends


def test_a_carried_on_sidewalk_follows_the_bends_of_its_road_in_any_crs():
    from walkscape.from_osm.sidewalks import pedestrian_osm_status

    rows = [
        (
            {"highway": "residential", "name": "Via A", "sidewalk": "left"},
            [(0, 0), (100, 0), (200, 40)],
        ),
        ({"highway": "footway", "footway": "sidewalk"}, [(0, 6), (60, 6)]),
        ({"highway": "residential", "name": "Via B"}, [(230, -35), (200, 40), (170, 115)]),
    ]
    x, y = 1_395_000, 4_990_000
    lines = gpd.GeoDataFrame(
        pd.DataFrame([t for t, _ in rows]),
        geometry=[LineString([(a + x, b + y) for a, b in xy]) for _, xy in rows],
        crs=PROJECTED,
    )
    for crs in (PROJECTED, "EPSG:4326"):
        status = pedestrian_osm_status(
            lines.to_crs(crs), NO_BUILDINGS.to_crs(crs), offset=45.0, fill_sidewalks=True
        )
        fill = _fills(status).to_crs(PROJECTED).geometry
        assert len(fill) == 1 and len(fill.iloc[0].coords) == 3
        road = lines.geometry.iloc[0]
        away = [road.distance(fill.iloc[0].interpolate(d)) for d in range(1, 130, 10)]
        assert away == pytest.approx([6.0] * len(away), abs=0.15)
