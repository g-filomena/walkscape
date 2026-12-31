"""Tests for the steps that follow the road rules: cycleways, tunnels, roundabouts, links, last
cleaning (``walkscape.from_osm._cleaning``, ``docs/osm_manual.md``, sections 3.2 and 6 to 8)."""

from __future__ import annotations

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import LineString, Point, box

from walkscape.from_osm._lines import components
from walkscape.from_osm.sidewalks import (
    KEPT_BY,
    LINKS,
    REMOVAL_STEPS,
    pedestrian_osm_status,
)

CRS = "EPSG:32633"
# Far from the origin, as real coordinates are.
X0, Y0 = 500_000.0, 5_500_000.0
WIDE = box(-1000, -1000, 1000, 1000)
SIDEWALK = {"highway": "footway", "footway": "sidewalk"}


def _place(shape):
    return shapely.transform(shape, lambda xy: xy + [X0, Y0])


def _run(rows, area=WIDE, buildings=(), crossings=None, crs=CRS, **options):
    """The status of (tags, coordinates) lines, whose ends inside ``area`` lead nowhere."""
    lines = gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[_place(LineString(xy)) for _, xy in rows],
        crs=CRS,
    )
    houses = gpd.GeoDataFrame(
        {"building": ["yes"] * len(buildings)}, geometry=[_place(b) for b in buildings], crs=CRS
    )
    if crossings is not None:
        crossings = gpd.GeoSeries([_place(Point(p)) for p in crossings], crs=CRS)
    if area is not None:
        area = gpd.GeoSeries([_place(area)], crs=CRS)
    status = pedestrian_osm_status(
        lines.to_crs(crs), houses, crossings=crossings, area=area, **options
    )
    assert set(status["removed_by"].dropna()) <= set(REMOVAL_STEPS)
    assert set(status["kept_by"].dropna()) <= set(KEPT_BY)
    return status


def _network(status):
    return status[status["in_network"]]


def _parts(status) -> int:
    """How many parts the network has, joined where two ends have the same coordinates."""
    graph = nx.Graph()
    for line in _network(status).geometry:
        graph.add_edge(line.coords[0], line.coords[-1])
    return nx.number_connected_components(graph)


def _of(status, **tags):
    mask = np.ones(len(status), dtype=bool)
    for tag, value in tags.items():
        mask &= status[tag].eq(value).to_numpy()
    return status[mask]


def _long(highway="residential", name="Long Street", y=-400.0, **tags):
    """A street that goes on beyond the area on both sides."""
    return ({"highway": highway, "name": name, **tags}, [(-1100, y), (1100, y)])


# ── the parts of a network ─────────────────────────────────────────────────────
def test_components_are_numbered_by_their_first_member():
    assert components(6, np.array([4, 1]), np.array([0, 5])).tolist() == [0, 1, 2, 3, 0, 1]
    assert components(3, np.array([], dtype=int), np.array([], dtype=int)).tolist() == [0, 1, 2]


def test_components_are_those_of_a_graph():
    rng = np.random.default_rng(1)
    a, b = rng.integers(0, 2000, (2, 1500))
    graph = nx.Graph()
    graph.add_nodes_from(range(2000))
    graph.add_edges_from(zip(a.tolist(), b.tolist(), strict=True))
    label = components(2000, a, b)
    parts = list(nx.connected_components(graph))
    assert label.max() + 1 == len(parts)
    assert all(len(set(label[list(p)])) == 1 for p in parts)


# ── the tags as the rules read them ────────────────────────────────────────────
@pytest.mark.parametrize(
    ("highway", "stays"),
    [
        ("primary", True),
        ("secondary", True),
        ("tertiary", True),
        ("residential", False),
        ("unclassified", False),
    ],
)
def test_access_is_not_read_on_the_main_roads(highway, stays):
    status = _run([_long(highway, access="no"), _long(name="Other Street", y=100)])
    road = _of(status, name="Long Street")
    assert road["in_network"].all() == stays
    # The tag is left as it is on the map.
    assert set(road["access"]) == {"no"}


@pytest.mark.parametrize(
    ("cycleway", "road_goes"),
    [
        ({}, True),
        ({"foot": "no"}, False),
        ({"foot": "use_sidepath"}, False),
    ],
)
def test_a_cycleway_is_the_outer_side_of_a_street(cycleway, road_goes):
    # S - C - S: a road in the middle, a side road on each side, and a cycleway beyond the
    # northern one.
    rows = [
        ({"highway": "primary", "name": "Avenue"}, [(-1100, 0), (1100, 0)]),
        ({"highway": "residential", "name": "Avenue"}, [(-1100, 15), (1100, 15)]),
        ({"highway": "residential", "name": "Avenue"}, [(1100, -15), (-1100, -15)]),
        ({"highway": "cycleway", **cycleway}, [(-1100, 21), (1100, 21)]),
        (SIDEWALK, [(-1100, -23), (1100, -23)]),
    ]
    status = _run(rows)
    y = status.geometry.centroid.y - Y0
    north, path = status[(y - 15).abs() < 1], _of(status, highway="cycleway")
    assert north["in_network"].any() != road_goes
    assert path["in_network"].all() == road_goes
    if road_goes:
        assert set(north["removed_by"]) == {"side_road"}
        assert set(path["kept_by"]) == {"outer_cycleway"}
    if "foot" in status:
        assert set(path["foot"].dropna()) == set(cycleway.values())


def test_a_forbidden_cycleway_does_not_take_the_place_of_a_road_with_a_sidewalk():
    status = _run(
        [
            ({"highway": "primary", "name": "Avenue"}, [(-1100, 0), (1100, 0)]),
            (
                {"highway": "residential", "name": "Avenue", "sidewalk": "left"},
                [(-1100, 15), (1100, 15)],
            ),
            ({"highway": "residential", "name": "Avenue"}, [(1100, -15), (-1100, -15)]),
            ({"highway": "cycleway", "foot": "no"}, [(-1100, 21), (1100, 21)]),
        ]
    )
    assert not _of(status, highway="cycleway")["in_network"].any()
    assert _of(status, sidewalk="left")["in_network"].all()


@pytest.mark.parametrize(("length", "stays"), [(40, True), (90, False)])
def test_an_underpass_stays_and_a_long_tunnel_does_not(length, stays):
    half = length / 2
    status = _run(
        [
            ({"highway": "residential", "name": "Under"}, [(-1100, 0), (-half, 0)]),
            ({"highway": "residential", "name": "Under", "tunnel": "yes"}, [(-half, 0), (half, 0)]),
            ({"highway": "residential", "name": "Under"}, [(half, 0), (1100, 0)]),
            # Another way, or the tunnel would go back to hold the network together.
            ({"highway": "residential", "name": "Over"}, [(-half, 0), (0, 80), (half, 0)]),
        ]
    )
    tunnel = _of(status, tunnel="yes")
    assert tunnel["in_network"].all() == stays
    assert set(tunnel["kept_by" if stays else "removed_by"]) == {
        "short_tunnel" if stays else "tunnel"
    }


# ── roundabouts ────────────────────────────────────────────────────────────────
def _roundabout(radius=15.0, drawn=True, **tags):
    """A roundabout with four arms: their sidewalks are ``drawn`` up to 24 m from the middle, or only
    tagged on the roads."""
    angle = np.linspace(0, 2 * np.pi, 41)
    ring = np.round(np.column_stack([np.cos(angle), np.sin(angle)]) * radius, 6)
    ring[-1] = ring[0]
    rows = [({"highway": "secondary", "junction": "roundabout", **tags}, ring)]
    for k, name in enumerate(("East", "North", "West", "South")):
        turn = shapely.affinity.rotate
        arm = [
            LineString([(radius, 0), (1100, 0)]),
            LineString([(24, 8), (1100, 8)]),
            LineString([(24, -8), (1100, -8)]),
        ]
        arm = [np.round(turn(a, 90 * k, origin=(0, 0)).coords, 6) for a in arm]
        rows.append(({"highway": "secondary", "name": f"{name} Road", "sidewalk": "both"}, arm[0]))
        if drawn:
            rows += [(SIDEWALK, a) for a in arm[1:]]
    return rows


@pytest.mark.parametrize("drawn", [True, False])
def test_a_roundabout_is_walked_round(drawn):
    status = _run(_roundabout(drawn=drawn))
    ring = _of(status, junction="roundabout")
    assert len(ring) and not ring["in_network"].any()
    assert set(ring["removed_by"]) == {"roundabout"}
    added = _of(status, kept_by="ring_link")
    # From arm to arm, or from the sidewalk of one street to that of the next, at every corner.
    assert len(added) == 4
    middle = _place(Point(0, 0))
    # Nobody walks on the carriageway of the ring, and everything is still joined.
    assert _network(status).distance(middle).min() > 15
    if not drawn:
        assert _parts(status) == 1


def test_no_new_line_of_a_roundabout_runs_through_a_house():
    house = box(14, 14, 40, 40)
    status = _run(_roundabout(drawn=False), buildings=[house])
    links = status[status["kept_by"].isin(LINKS)]
    assert len(links)
    assert links.intersection(_place(house.buffer(-0.5))).length.max() == 0


# ── junctions, stubs and links ─────────────────────────────────────────────────
@pytest.mark.parametrize(("length", "stays"), [(30, False), (60, True)])
def test_a_stub_goes_up_to_its_limit(length, stays):
    # A side street that met a road which went, and stops there.
    status = _run(
        [
            (
                {"highway": "primary", "name": "Avenue", "sidewalk": "separate"},
                [(-1100, 0), (0, 0), (1100, 0)],
            ),
            (SIDEWALK, [(-1100, 7), (1100, 7)]),
            (SIDEWALK, [(-1100, -7), (1100, -7)]),
            ({"highway": "residential", "name": "Side"}, [(0, 0), (0, 7), (0, 7 + length)]),
        ]
    )
    assert not _of(status, name="Avenue")["in_network"].any()
    side = _of(status, name="Side")
    beyond = side[side.geometry.centroid.y - Y0 > 7]
    assert beyond["in_network"].all() == stays


def test_a_marked_crossing_joins_a_road_to_the_sidewalk_on_its_side():
    rows = [_long(name="Street", y=0), (SIDEWALK, [(-1100, 8), (1100, 8)])]
    assert not len(_of(_run(rows), kept_by="crossing_point_link"))
    status = _run(rows, crossings=[(100, 0)])
    link = _of(status, kept_by="crossing_point_link")
    assert len(link) == 1 and link.geometry.iloc[0].length == pytest.approx(8, abs=0.01)
    assert link.geometry.iloc[0].distance(_place(Point(100, 0))) < 0.01
    assert set(link["highway"]) == {"footway"} and link["name"].isna().all()
    assert _parts(_run(rows)) == 2 and _parts(status) == 1


def test_a_crossing_where_nobody_may_cross_is_not_one():
    rows = [_long(name="Street", y=0), (SIDEWALK, [(-1100, 8), (1100, 8)])]
    lines = gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[LineString(xy) for _, xy in rows],
        crs=CRS,
    )
    points = gpd.GeoDataFrame(
        {"crossing": ["no", None]}, geometry=[Point(100, 0), Point(300, 0)], crs=CRS
    )
    status = pedestrian_osm_status(
        lines, gpd.GeoDataFrame(geometry=[], crs=CRS), crossings=points, area=WIDE
    )
    link = _of(status, kept_by="crossing_point_link")
    assert [round(g.centroid.x) for g in link.geometry] == [300]


@pytest.mark.parametrize(("length", "stays"), [(200, False), (400, True)])
def test_a_small_part_joined_to_nothing_goes(length, stays):
    status = _run([_long(), ({"highway": "footway", "name": "Alone"}, [(0, 200), (length, 200)])])
    alone = _of(status, name="Alone")
    assert alone["in_network"].all() == stays
    assert stays or set(alone["removed_by"]) == {"detached"}


def test_what_reaches_the_edge_of_the_data_is_not_loose():
    rows = [_long(), ({"highway": "footway", "name": "Alone"}, [(900, 200), (1050, 200)])]
    assert _of(_run(rows), name="Alone")["in_network"].all()
    # With no area given, the edge is where the lines stop.
    assert _of(_run(rows, area=None), name="Alone")["in_network"].all()


# ── the table ──────────────────────────────────────────────────────────────────
def test_two_ends_at_one_node_have_the_same_coordinates():
    # Two footways that stop 0.3 m apart are one for the rules, and one in the table.
    status = _run(
        [
            ({"highway": "footway"}, [(-1100, 0), (0, 0)]),
            ({"highway": "footway"}, [(0.3, 0), (1100, 0)]),
        ]
    )
    assert _parts(status) == 1


def test_no_end_moves_further_than_two_ends_can_be_apart():
    # A flight of steps drawn as strips 0.4 m wide: every end is one node with the next.
    path = {"highway": "footway"}
    rows = [(path, [(-1100, 0), (0, 0)])]
    rows += [(path, [(0.4 * k, 0), (0.4 * k, 1100)]) for k in range(8)]
    status = _run(rows)
    x = np.sort(
        [line.coords[0][0] - X0 for line in _network(status).geometry if line.bounds[0] > X0 - 1]
    )
    assert np.abs(x - 0.4 * np.arange(8)).max() <= 0.5


def test_lines_are_cut_where_they_cross_and_never_on_a_bridge():
    path = {"highway": "footway"}
    crossing = [(path, [(-1100, 0), (1100, 0)]), (path, [(0, -1100), (0, 1100)])]
    assert (len(_network(_run(crossing))), _parts(_run(crossing))) == (4, 1)
    over = [crossing[0], ({**path, "bridge": "yes", "layer": "1"}, crossing[1][1])]
    assert (len(_network(_run(over))), _parts(_run(over))) == (2, 2)


def test_the_table_keeps_the_crs_and_the_lines_of_the_map():
    rows = _roundabout(drawn=False)
    metres, degrees = _run(rows), _run(rows, crs="EPSG:4326")
    assert degrees.crs == "EPSG:4326" and _parts(degrees) == 1
    assert len(_network(metres)) == len(_network(degrees))
    there = degrees.to_crs(CRS).geometry
    far = [there.distance(g).min() for g in metres.geometry]
    assert max(far) < 0.01


def test_the_report_counts_the_final_network():
    status = _run(_roundabout())
    report = status.attrs["sidewalk_report"]
    assert report["network"]["edges"] == int(status["in_network"].sum())
    for column in ("removed_by", "kept_by"):
        for value, count in report[column].items():
            own = _of(status, **{column: value})
            if column == "removed_by":
                own = own[~own["in_network"]]
            assert count["edges"] == len(own), value


def test_a_line_of_no_length_does_no_harm():
    status = _run([_long(), ({"highway": "footway"}, [(0, -400), (0, -400)])], area=None)
    assert _of(status, name="Long Street")["in_network"].all()
