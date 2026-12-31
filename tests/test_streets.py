"""Tests for grouping network edges into streets (``street_corridors``, ``label_streets``)."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString

from walkscape.streets import ADDED_LINKS, label_streets, street_corridors

CRS = "EPSG:3003"
NO_BUILDINGS = gpd.GeoDataFrame(geometry=[], crs=CRS)


def _edges(rows: list[dict]) -> gpd.GeoDataFrame:
    frame = pd.DataFrame(rows)
    return gpd.GeoDataFrame(frame.drop(columns="geometry"), geometry=list(frame.geometry), crs=CRS)


def _row(highway, name, coords, footway=None):
    return {"highway": highway, "name": name, "footway": footway, "geometry": LineString(coords)}


def _corso() -> gpd.GeoDataFrame:
    """A corso: a central carriageway, two controviali 17.5 m either side, an unnamed sidewalk
    beside each controviale, a crossing over the whole corso, and an unrelated park path."""
    return _edges(
        [
            _row("primary", "Corso Regina", [(0, 0), (200, 0)]),
            _row("primary", "Corso Regina", [(200, 0), (400, 0)]),
            _row("residential", "Corso Regina", [(0, 17.5), (400, 17.5)]),
            _row("residential", "Corso Regina", [(0, -17.5), (400, -17.5)]),
            _row("footway", None, [(0, 25), (400, 25)], footway="sidewalk"),
            _row("footway", None, [(0, -25), (400, -25)]),
            _row("footway", None, [(100, -25), (100, 25)], footway="crossing"),
            _row("path", None, [(0, 300), (400, 300)]),
        ]
    )


def test_a_corso_its_controviali_and_sidewalks_are_one_street():
    result = street_corridors(_corso())

    assert result.street_id.iloc[:6].nunique() == 1
    assert (result.street_name.iloc[:6] == "Corso Regina").all()
    assert list(result.street_role.iloc[:6]) == [
        "carriageway",
        "carriageway",
        "side_road",
        "side_road",
        "sidewalk",
        "sidewalk",
    ]


def test_a_crossing_and_a_distant_path_join_no_street():
    result = street_corridors(_corso())

    assert list(result.street_role.iloc[6:]) == ["crossing", "path"]
    assert result.street_id.iloc[6:].isna().all()
    assert result.street_name.iloc[6:].isna().all()


def test_controviali_without_their_central_carriageway_stay_one_street_of_carriageways():
    edges = _corso().iloc[2:6]
    result = street_corridors(edges)

    assert result.street_id.nunique() == 1
    assert list(result.street_role) == ["carriageway", "carriageway", "sidewalk", "sidewalk"]


def test_controviali_beside_a_carriageway_left_out_of_the_network_are_side_roads():
    corso = _corso()
    result = street_corridors(corso.iloc[2:6], reference_roads=corso.iloc[0:2].to_crs(4326))

    assert list(result.street_role) == ["side_road", "side_road", "sidewalk", "sidewalk"]
    assert list(result.index) == list(corso.index[2:6])


def test_sidewalks_of_a_carriageway_left_out_of_the_network_stay_its_sidewalks():
    street = _edges(
        [
            _row("residential", "Via Po", [(0, 0), (300, 0)]),
            _row("footway", None, [(0, 8), (300, 8)]),
            _row("footway", None, [(0, -8), (300, -8)]),
        ]
    )
    result = street_corridors(street.iloc[1:], reference_roads=street.iloc[:1])

    assert list(result.street_role) == ["sidewalk", "sidewalk"]
    assert list(result.street_name) == ["Via Po", "Via Po"]
    assert result.street_id.nunique() == 1
    assert list(result.street_id) == [0, 0]


def test_a_reference_road_of_another_name_makes_no_side_road():
    corso = _corso()
    other = corso.iloc[0:2].assign(name="Corso Principe Oddone")
    result = street_corridors(corso.iloc[2:6], reference_roads=other)

    assert list(result.street_role[:2]) == ["carriageway", "carriageway"]


def test_every_edge_keeps_its_row():
    edges = _corso()
    result = street_corridors(edges, reference_roads=edges.iloc[0:2])

    assert len(result) == len(edges)


def test_a_pedestrian_street_crosses_a_square_and_keeps_its_arcades():
    edges = _edges(
        [
            _row("pedestrian", "Via Roma", [(0, 0), (0, 300)]),
            _row("pedestrian", "Via Roma", [(0, 450), (0, 750)]),
            _row("pedestrian", "Piazza San Carlo", [(-60, 300), (-60, 450)]),
            _row("footway", None, [(8, 0), (8, 300)]),
            _row("footway", None, [(-8, 450), (-8, 750)]),
        ]
    )
    result = street_corridors(edges)

    via_roma = result.street_id.iloc[0]
    assert list(result.street_id) == [
        via_roma,
        via_roma,
        result.street_id.iloc[2],
        via_roma,
        via_roma,
    ]
    assert result.street_id.iloc[2] != via_roma
    assert list(result.street_role) == ["pedestrian_street"] * 5
    assert result.street_name.iloc[3] == "Via Roma"


def test_two_streets_with_one_name_far_apart_stay_two_streets():
    edges = _edges(
        [
            _row("residential", "Via Roma", [(0, 0), (300, 0)]),
            _row("secondary", "Via Roma", [(0, 6000), (300, 6000)]),
        ]
    )
    result = street_corridors(edges)

    assert result.street_id.nunique() == 2


def test_names_match_whatever_their_case_and_spacing():
    edges = _edges(
        [
            _row("residential", "Via  Nizza", [(0, 0), (300, 0)]),
            _row("residential", "via nizza", [(300, 0), (600, 0)]),
        ]
    )
    result = street_corridors(edges)

    assert result.street_id.nunique() == 1


def test_an_untagged_walkway_must_run_alongside_for_most_of_its_length():
    # Only the last quarter of each walkway lies beside the road.
    edges = _edges(
        [
            _row("residential", "Via Po", [(0, 0), (100, 0)]),
            _row("footway", None, [(-200, 8), (80, 8)]),
            _row("footway", None, [(-200, -8), (80, -8)], footway="sidewalk"),
        ]
    )
    result = street_corridors(edges)

    assert list(result.street_role) == ["carriageway", "path", "sidewalk"]


def test_an_unnamed_road_has_no_street_and_its_sidewalk_none_either():
    edges = _edges(
        [
            _row("service", None, [(0, 0), (300, 0)]),
            _row("footway", None, [(0, 6), (300, 6)], footway="sidewalk"),
        ]
    )
    result = street_corridors(edges)

    assert list(result.street_role) == ["carriageway", "path"]
    assert result.street_id.isna().all()


def test_the_result_is_indexed_like_the_input_and_numbered_in_order():
    edges = _corso()
    edges.index = [f"e{i}" for i in range(len(edges))]
    result = street_corridors(edges)

    assert list(result.index) == list(edges.index)
    assert result.street_id.iloc[0] == 0


def test_a_geographic_crs_is_refused():
    with pytest.raises(ValueError, match="projected"):
        street_corridors(_corso().to_crs(4326))


def test_labelled_network_has_controviali_beside_a_carriageway_it_left_out():
    pytest.importorskip("cityImage")
    from walkscape.from_osm.sidewalks import pedestrian_network_from_osm_features

    features = gpd.GeoDataFrame(
        {
            "highway": ["primary", "residential", "residential", "footway"],
            "name": ["Corso Regina", "Corso Regina", "Corso Regina", None],
            "foot": ["no", None, None, None],
            "footway": [None, None, None, "crossing"],
        },
        geometry=[
            LineString([(0, 0), (400, 0)]),
            LineString([(0, 17.5), (400, 17.5)]),
            LineString([(0, -17.5), (400, -17.5)]),
            LineString([(200, -17.5), (200, 17.5)]),
        ],
        crs=CRS,
    )
    _, edges = pedestrian_network_from_osm_features(features, NO_BUILDINGS, CRS)
    edges = label_streets(edges, features, NO_BUILDINGS)

    assert "primary" not in set(edges["highway"])
    roads = edges[edges["highway"] == "residential"]
    assert set(roads["street_role"]) == {"side_road"}
    assert roads["street_id"].nunique() == 1
    assert set(edges.loc[edges["highway"] == "footway", "street_role"]) == {"crossing"}


def test_sidewalks_of_a_centreline_the_sidewalk_network_dropped_keep_its_street():
    pytest.importorskip("cityImage")
    from walkscape.from_osm.sidewalks import pedestrian_network_from_osm_features

    features = gpd.GeoDataFrame(
        {
            "highway": ["residential", "footway", "footway"],
            "name": ["Via Po", None, None],
            "sidewalk": ["separate", None, None],
            "footway": [None, "sidewalk", "sidewalk"],
        },
        geometry=[
            LineString([(0, 0), (200, 0)]),
            LineString([(0, 8), (200, 8)]),
            LineString([(0, -8), (200, -8)]),
        ],
        crs=CRS,
    )
    _, edges = pedestrian_network_from_osm_features(features, NO_BUILDINGS, CRS)
    edges = label_streets(edges, features, NO_BUILDINGS, sidewalk_policy="sidewalks")

    assert set(edges["highway"]) == {"footway"}
    assert set(edges["street_name"]) == {"Via Po"}
    assert set(edges["street_role"]) == {"sidewalk"}


# ── street_class ───────────────────────────────────────────────────────────────
def _sidewalk(coords):
    return _row("footway", None, coords, footway="sidewalk")


def _crossing(coords):
    return _row("footway", None, coords, footway="crossing")


def test_a_corso_has_the_class_of_the_carriageway_left_out_of_the_network():
    # The nearest road to each sidewalk is a residential controviale, 7.5 m away.
    corso = _corso()
    result = street_corridors(corso.iloc[2:6], reference_roads=corso.iloc[0:2])

    assert list(result.street_class) == ["primary"] * 4
    # The three columns there were are the same.
    assert list(result.street_role) == ["side_road", "side_road", "sidewalk", "sidewalk"]
    # In the network, the carriageway and a path in no street keep their own.
    whole = street_corridors(corso)
    assert list(whole.street_class.iloc[[0, 1, 7]]) == ["primary", "primary", "path"]


def test_a_parallel_street_of_another_name_keeps_its_class():
    corso, via = [(0, 0), (400, 0)], [(0, 30), (400, 30)]
    edges = _edges(
        [
            _row("residential", "Via Artisti", via),
            _sidewalk([(0, 36), (400, 36)]),
        ]
    )
    result = street_corridors(edges, reference_roads=_edges([_row("primary", "Corso Po", corso)]))

    assert list(result.street_class) == ["residential", "residential"]


def test_each_stretch_has_the_class_the_street_has_there():
    roads = _edges(
        [
            _row("primary", "Via Nizza", [(0, 0), (300, 0)]),
            _row("residential", "Via Nizza", [(300, 0), (600, 0)]),
        ]
    )
    edges = _edges([_sidewalk([(0, 8), (300, 8)]), _sidewalk([(300, 8), (600, 8)])])
    result = street_corridors(edges, reference_roads=roads)

    assert result.street_id.nunique() == 1
    assert list(result.street_class) == ["primary", "residential"]


def test_a_walkway_of_the_street_gives_no_class():
    # label_streets passes the walkways left out too: beside this sidewalk there is only one.
    roads = _edges(
        [
            _row("residential", "Via Po", [(0, 0), (100, 0)]),
            _row("pedestrian", "Via Po", [(100, 0), (400, 0)]),
        ]
    )
    result = street_corridors(_edges([_sidewalk([(200, 8), (400, 8)])]), reference_roads=roads)

    assert list(result.street_role) == ["sidewalk"]
    assert list(result.street_class) == ["footway"]


def test_on_equal_rank_the_nearest_road_gives_the_class():
    roads = _edges(
        [
            _row("primary", "Corso Moncalieri", [(0, 0), (300, 0)]),
            _row("primary_link", "Corso Moncalieri", [(0, 20), (300, 20)]),
        ]
    )
    edges = _edges([_sidewalk([(0, 27), (300, 27)]), _sidewalk([(0, -7), (300, -7)])])

    assert list(street_corridors(edges, reference_roads=roads).street_class) == [
        "primary_link",
        "primary",
    ]


def test_a_side_road_of_a_higher_class_than_the_roads_beside_it_keeps_its_own():
    # A side road of the primary along its first stretch; at its midpoint only a service road.
    roads = _edges(
        [
            _row("primary", "Corso Unione", [(0, 20), (100, 20)]),
            _row("service", "Corso Unione", [(0, -15), (400, -15)]),
        ]
    )
    edges = _edges([_row("tertiary", "Corso Unione", [(0, 0), (400, 0)])])
    result = street_corridors(edges, reference_roads=roads)

    assert list(result.street_role) == ["side_road"]
    assert list(result.street_class) == ["tertiary"]


def test_a_crossing_and_an_artificial_link_keep_their_highway():
    # Beside a primary: along it, between its two sidewalks, and a link, as a sidewalk would be.
    roads = _edges([_row("primary", "Corso Regina", [(0, 0), (400, 0)])])
    edges = _edges(
        [
            _sidewalk([(0, 8), (200, 8)]),
            _crossing([(200, 8), (210, 8)]),
            _crossing([(200, 8), (200, -8)]),
            _row("footway", None, [(210, 8), (225, 8)]),
            _row("footway", None, [(225, 8), (240, 8)]),
        ]
    ).assign(kept_by=[None, None, "crossing_link", "area_link", None])
    result = street_corridors(edges, reference_roads=roads)

    assert list(result.street_class) == ["primary", "footway", "footway", "footway", "primary"]
    # The link is a sidewalk of the corso by the three columns there were.
    assert list(result.street_role) == ["sidewalk", "crossing", "crossing", "sidewalk", "sidewalk"]


@pytest.mark.parametrize("kept_by", sorted(ADDED_LINKS))
def test_no_added_link_takes_the_class_of_the_street(kept_by):
    roads = _edges([_row("primary", "Corso Regina", [(0, 0), (400, 0)])])
    edges = _edges(
        [
            _sidewalk([(0, 8), (200, 8)]),
            _row("footway", None, [(200, 8), (215, 8)]),
            _sidewalk([(215, 8), (400, 8)]),
        ]
    ).assign(kept_by=[None, kept_by, None])
    result = street_corridors(edges, reference_roads=roads)
    assert list(result.street_class) == ["primary", "footway", "primary"]


def test_a_crossing_and_an_artificial_link_beside_an_unnamed_road_keep_their_highway():
    road = _edges([_row("tertiary", None, [(0, 0), (300, 0)])])
    edges = _edges(
        [
            _sidewalk([(50, 6), (100, 6)]),
            _crossing([(100, 6), (110, 6)]),
            _sidewalk([(110, 6), (160, 6)]),
        ]
    )
    result = street_corridors(edges.assign(kept_by=["area_link", None, None]), reference_roads=road)

    assert list(result.street_class) == ["footway", "footway", "tertiary"]


@pytest.mark.parametrize("in_network", [True, False])
def test_a_sidewalk_along_an_unnamed_road_has_its_class_and_no_street(in_network):
    # The road is cut in three: each piece is beside one of the three points.
    road = [_row("tertiary", None, [(a, 0), (a + 100, 0)]) for a in (0, 100, 200)]
    walkways = [
        _sidewalk([(0, 6), (300, 6)]),
        _row("path", None, [(0, -6), (300, -6)]),  # not a sidewalk
        _sidewalk([(0, 27), (300, 27)]),  # too far
        _sidewalk([(150, 6), (150, 24)]),
    ]  # not parallel
    if in_network:
        result = street_corridors(_edges(walkways + road)).iloc[:4]
    else:
        result = street_corridors(_edges(walkways), reference_roads=_edges(road))

    assert list(result.street_class) == ["tertiary", "path", "footway", "footway"]
    assert list(result.street_role) == ["path"] * 4
    assert result.street_id.isna().all()
    assert result.street_name.isna().all()


def test_a_sidewalk_along_two_unnamed_roads_has_the_class_of_most_of_its_length():
    # One point beside the service road, nearer; two beside the pieces of the tertiary.
    roads = _edges(
        [
            _row("service", None, [(0, 4), (100, 4)]),
            _row("tertiary", None, [(100, 0), (200, 0)]),
            _row("tertiary", None, [(200, 0), (300, 0)]),
        ]
    )
    edges = _edges([_sidewalk([(0, 8), (300, 8)]), _sidewalk([(-200, 8), (80, 8)])])

    # The second runs along the service road at one of the three points: one is enough.
    assert list(street_corridors(edges, reference_roads=roads).street_class) == [
        "tertiary",
        "service",
    ]


def test_an_unnamed_road_changes_nothing_for_a_sidewalk_of_a_street():
    # Nearer than the street, and of a higher class.
    roads = _edges(
        [
            _row("residential", "Via Po", [(0, 0), (300, 0)]),
            _row("primary", None, [(0, 12), (300, 12)]),
        ]
    )
    result = street_corridors(_edges([_sidewalk([(0, 8), (300, 8)])]), reference_roads=roads)

    assert list(result.street_name) == ["Via Po"]
    assert list(result.street_class) == ["residential"]


def test_the_class_needs_no_reference_roads():
    corso = _corso()
    result = street_corridors(corso)

    assert list(result.street_class) == ["primary"] * 6 + ["footway", "path"]
    assert list(street_corridors(corso.iloc[2:6]).street_class) == ["residential"] * 4


def test_a_labelled_network_has_the_class_of_the_corso_it_left_out():
    pytest.importorskip("cityImage")
    from walkscape.from_osm.sidewalks import pedestrian_network_from_osm_features

    name = "Corso Regina"
    walk = {"highway": "footway", "footway": "sidewalk"}
    rows = [
        ({"highway": "primary", "name": name}, [(0, 0), (200, 0), (400, 0)]),
        ({"highway": "residential", "name": name}, [(0, 17), (200, 17), (400, 17)]),
        ({"highway": "residential", "name": name}, [(0, -17), (200, -17), (400, -17)]),
        (walk, [(0, 25), (200, 25), (400, 25)]),
        (walk, [(0, -25), (200, -25), (400, -25)]),
        (
            {"highway": "footway", "footway": "crossing"},
            [(200, -25), (200, -17), (200, 0), (200, 17), (200, 25)],
        ),
    ]
    features = gpd.GeoDataFrame(
        [tags for tags, _ in rows], geometry=[LineString(c) for _, c in rows], crs=CRS
    )
    _, edges = pedestrian_network_from_osm_features(features, NO_BUILDINGS, CRS)
    labelled = label_streets(edges, features, NO_BUILDINGS)

    assert set(labelled["highway"]) == {"footway"}
    crossing = labelled["footway"] == "crossing"
    assert crossing.any()
    assert set(labelled.loc[~crossing, "street_class"]) == {"primary"}
    assert set(labelled.loc[crossing, "street_class"]) == {"footway"}
    assert labelled.geometry.equals(edges.geometry)
