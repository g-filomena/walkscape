"""Tests for the last steps with the network in one piece, one at a time: cycleways
(``walkscape.from_osm._cycleways``) and junctions (``walkscape.from_osm._last``);
``docs/osm_manual.md``, section 7.4."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import LineString, Point, box
from test_cleaning import CRS, SIDEWALK, X0, Y0, _network, _of, _place, _run

from walkscape.from_osm import _cycleways, _junctions, _last
from walkscape.from_osm._lines import Lines
from walkscape.from_osm.sidewalks import KEPT_BY, REMOVAL_STEPS

FOOTWAY, CROSSING = {"highway": "footway"}, {"highway": "footway", "footway": "crossing"}
CYCLEWAY = {"highway": "cycleway"}
WALKWAYS = ("footway", "cycleway", "pedestrian", "path")


def _shapes(shapes):
    out = np.empty(len(shapes), dtype=object)
    out[:] = [_place(s) for s in shapes]
    return out


def _net(rows, reach=12.0, buildings=(), crossings=()):
    """The lines of (tags, coordinates), in the network unless ``off`` says why not."""
    table = gpd.GeoDataFrame(
        pd.DataFrame([tags for tags, _ in rows]),
        geometry=[_place(LineString(xy)) for _, xy in rows],
        crs=CRS,
    )
    for column in ("off", "tag_left", "tag_right"):
        if column not in table:
            table[column] = None
    table["in_network"] = table["off"].isna()
    table["removed_by"] = table.pop("off")
    table["kept_by"] = table["ped"] = None
    table["line_class"] = np.where(table["highway"].isin(WALKWAYS), "walkway", "road")
    return Lines(
        table,
        _shapes(buildings),
        _shapes([Point(p) for p in crossings]),
        reach,
        _place(box(-1000, -1000, 1000, 1000)),
    )


def _links(net, kept_by):
    """The links added with that label, near the origin."""
    rows = np.flatnonzero((net.link == kept_by) & net.on)
    return [shapely.transform(net.line[i], lambda xy: xy - [X0, Y0]) for i in rows]


def _is(line, *xy):
    line, other = shapely.normalize(line), shapely.normalize(LineString(xy))
    return line.equals_exact(other, 0.02)


def _labels(net):
    assert set(net.gone_for[~net.on & (net.source >= 0)]) - {""} <= set(REMOVAL_STEPS)
    assert set(net.stays_for[net.on]) - {""} <= set(KEPT_BY)


# ── what the steps compare with ──────────────────────────────────────────────
def test_the_network_remembers_what_it_was():
    net = _net([(FOOTWAY, [(-50, 0), (0, 0)]), (FOOTWAY, [(0, 0), (50, 0)])])
    net.mark()
    assert not net.went().any()
    net.take_out([1], "stub")
    assert net.went().tolist() == [False, True]
    loose = {int(n): net.was_loose(int(n)) for n in np.unique(net.node)}
    assert sorted(loose.values()) == [False, True, True]


def test_the_houses_over_an_end_of_a_line_are_not_in_its_way():
    net = _net([(FOOTWAY, [(-50, 0), (0, 0)])], buildings=[box(8, -5, 20, 5)])
    to, through = (_place(LineString([(0, 0), (x, 0)])) for x in (12, 30))
    assert net.through_building(to) and not net.through_other_houses(to)
    assert net.through_other_houses(through)


# ── cycleways ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tail", ["none", "stub"])
def test_a_service_road_with_sidewalks_is_the_side_of_its_street_not_the_cycleway(tail):
    paved = {"highway": "service", "tag_left": "attached", "tag_right": "attached"}
    rows = [
        ({"highway": "tertiary", "name": "Road"}, [(-300, 0), (300, 0)]),
        ({**CYCLEWAY, "foot": "designated"}, [(-300, 6), (300, 6)]),
        ({**paved, "off": "walked_sides"}, [(-300, 11), (200, 11)]),
    ]
    if tail == "stub":
        rows.append(({**paved, "off": "stub"}, [(200, 11), (300, 11)]))
    net = _net(rows, reach=16.0)
    _cycleways.services_with_sidewalks(net)
    assert net.on[2:].all() and not net.on[1]
    _labels(net)
    # With no sidewalk of its own, it is a lane like any other.
    rows[2][0]["tag_left"] = rows[2][0]["tag_right"] = "no"
    net = _net(rows, reach=16.0)
    _cycleways.services_with_sidewalks(net)
    assert net.on[1] and not net.on[2]


def _gap(tags, *others):
    """A cycleway left out between two footways, 15 m apart."""
    net = _net(
        [
            ({**CYCLEWAY, "off": "plain_cycleway", **tags}, [(0, 0), (15, 0)]),
            (FOOTWAY, [(-200, 0), (0, 0)]),
            (FOOTWAY, [(15, 0), (200, 0)]),
            *others,
        ]
    )
    _cycleways.cycleways_that_join(net)
    _labels(net)
    return bool(net.on[0])


def test_a_cycleway_that_joins_two_ends_of_the_network_comes_back():
    assert _gap({})
    assert not _gap({"foot": "no"}) and not _gap({"foot": "use_sidepath"})
    # A walkway beside it does the same.
    assert not _gap({}, (FOOTWAY, [(0, 0), (0, 4), (15, 4), (15, 0)]))


def test_a_long_cycleway_comes_back_only_away_from_the_roads():
    def comes_back(*others):
        net = _net(
            [
                ({**CYCLEWAY, "off": "plain_cycleway"}, [(0, 0), (300, 0)]),
                (FOOTWAY, [(-200, 0), (0, 0)]),
                (FOOTWAY, [(300, 0), (500, 0)]),
                *others,
            ]
        )
        _cycleways.cycleways_that_join(net)
        return bool(net.on[0])

    assert comes_back()
    assert not comes_back(({"highway": "residential", "name": "Road"}, [(-200, 9), (500, 9)]))


def test_a_cycleway_that_ends_in_nothing_goes_on_to_the_first_walkway():
    net = _net(
        [
            ({**CYCLEWAY, "foot": "yes"}, [(-200, 0), (0, 0)]),
            ({**CYCLEWAY, "off": "plain_cycleway"}, [(0, 0), (40, 0)]),
            (FOOTWAY, [(10, -50), (10, 50)]),
        ]
    )
    _cycleways.loose_cycleways(net)
    more = net.on & (net.stays_for == "reaches_walkway")
    assert net.length[more].sum() == pytest.approx(10, abs=0.6)
    _labels(net)


def _boulevard(**tags):
    """A cycleway in the middle of a street, joined at both ends to its two sidewalks."""
    road = {"highway": "secondary", "name": "Avenue"}
    return _net(
        [
            ({**CYCLEWAY, **tags}, [(-300, 15), (300, 15)]),
            (road, [(-300, 0), (300, 0)]),
            (road, [(300, 30), (-300, 30)]),
            (SIDEWALK, [(-300, -6), (300, -6)]),
            (SIDEWALK, [(-300, 36), (300, 36)]),
            *[(FOOTWAY, [(x, a), (x, b)]) for x in (-300, 300) for a, b in ((-6, 15), (15, 36))],
        ]
    )


def test_a_cycleway_in_the_middle_of_a_street_goes_if_nothing_says_that_people_walk_on_it():
    for tags, stays in (({}, False), ({"foot": "designated"}, True), ({"segregated": "yes"}, True)):
        net = _boulevard(**tags)
        _cycleways.middle_cycleways(net)
        assert net.on[0] == stays
        _labels(net)


def _beside_a_walkway(half, *others, **tags):
    """A cycleway 4 m from a walkway, joined to it at both ends."""
    net = _net(
        [
            ({**CYCLEWAY, **tags}, [(-half, 4), (half, 4)]),
            (FOOTWAY, [(-half, 0), (half, 0)]),
            *[(FOOTWAY, [(x, 0), (x, 4)]) for x in (-half, half)],
            *[(FOOTWAY, [(np.sign(x) * 300, 0), (x, 0)]) for x in (-half, half)],
            *others,
        ]
    )
    _cycleways.doubled_by_walkways(net)
    _labels(net)
    return bool(net.on[0])


def test_a_cycleway_beside_a_walkway_goes_but_not_a_path_of_a_park():
    road = {"highway": "residential", "name": "Road"}
    along, over = (road, [(-300, 10), (300, 10)]), (road, [(0, -300), (0, 300)])
    assert not _beside_a_walkway(100, along, foot="designated")
    assert not _beside_a_walkway(100)
    assert _beside_a_walkway(100, foot="designated")
    # One that is there to cross a street is no path of a park; one that only happens to is.
    assert not _beside_a_walkway(12, over, foot="designated")
    assert _beside_a_walkway(100, over, foot="designated")


# ── squares ──────────────────────────────────────────────────────────────────
def test_a_square_reached_only_over_the_crossing_comes_back():
    ring = [(-20, 12), (20, 12), (20, 50), (-20, 50), (-20, 12)]
    rows = [
        ({"highway": "pedestrian", "area_ring": "outer", "off": "detached"}, ring),
        (SIDEWALK, [(-300, 0), (300, 0)]),
        ({"highway": "residential", "name": "Road", "off": "tagged"}, [(-300, 6), (300, 6)]),
    ]
    net = _net(rows, crossings=[(0, 6)])
    _last.areas_over_the_crossing(net)
    assert net.on[0] and [
        _is(link, (0, 0), (0, 6), (0, 12)) for link in _links(net, "crossing_point_link")
    ] == [True]
    _labels(net)
    net = _net(rows)
    _last.areas_over_the_crossing(net)
    assert not net.on[0]


# ── rings ────────────────────────────────────────────────────────────────────
def _junction(sides, buildings=()):
    """Two streets that cross at the origin, one of them gone, inside the walkways ``sides``."""
    kept, gone = (
        {"highway": "tertiary", "name": "Kept"},
        {"highway": "residential", "name": "Gone", "off": "tagged"},
    )
    return _net(
        [
            (kept, [(0, 0), (10, 0)]),
            (kept, [(-10, 0), (0, 0)]),
            (gone, [(0, 0), (0, 10)]),
            (gone, [(0, -10), (0, 0)]),
            (kept, [(10, 0), (300, 0)]),
            (kept, [(-300, 0), (-10, 0)]),
            (gone, [(0, 10), (0, 300)]),
            (gone, [(0, -300), (0, -10)]),
            *sides,
        ],
        buildings=buildings,
    )


def test_an_arcade_closes_the_ring_of_a_junction():
    north = {**SIDEWALK, "tunnel": "building_passage"}
    sides = [
        (SIDEWALK, [(10, 0), (10, 10)]),
        (SIDEWALK, [(10, -10), (10, 0)]),
        (SIDEWALK, [(-10, -10), (10, -10)]),
        (SIDEWALK, [(-10, -10), (-10, 0)]),
        (SIDEWALK, [(-10, 0), (-10, 10)]),
        (north, [(-10, 10), (10, 10)]),
    ]
    net = _junction(sides, buildings=[box(-10, 7, 10, 40)])
    _junctions.closed_rings(net)
    assert net.on[:2].all()
    _last.rings_with_arcades(net)
    assert not net.on[:2].any() and net.on[4:6].all() and net.on[8:].all()
    _labels(net)


def test_crossings_that_do_not_meet_are_joined_round_the_junction():
    crossing = {"highway": "footway", "footway": "crossing"}
    sides = [(crossing, [(s * 8, y), (0, y)]) for y in (-10, 10) for s in (-1, 1)]
    sides += [(crossing, [(x, s * 8), (x, 0)]) for x in (-10, 10) for s in (-1, 1)]
    net = _junction(sides)
    # Both streets are there, and a piece of a road that went is inside.
    net.put_back([2, 3], "houses")
    net.line[6] = _place(LineString([(0, 2), (3, 8)]))
    net.refresh()
    _last.close_the_ring(net)
    corners = _links(net, "crossing_link")
    assert len(corners) == 4 and sum(c.length for c in corners) == pytest.approx(
        8 * 2**0.5, abs=0.1
    )
    assert not net.on[:4].any() and net.on[4:6].all()
    _labels(net)
    # One side of it is not drawn at all: it is not a ring.
    net = _junction(sides[2:])
    net.put_back([2, 3], "houses")
    _last.close_the_ring(net)
    assert net.on[:4].all() and not _links(net, "crossing_link")


# ── roads that are not needed ────────────────────────────────────────────────
def test_a_road_with_its_sidewalks_drawn_apart_goes_even_if_they_are_far():
    path = {"highway": "path"}
    for walk, right, stays in (
        (SIDEWALK, "separate", False),
        (SIDEWALK, "attached", True),
        ({**path, "bicycle": "designated"}, "separate", False),
        (path, "separate", True),
    ):
        road = {
            "highway": "secondary",
            "name": "Avenue",
            "tag_left": "separate",
            "tag_right": right,
        }
        net = _net(
            [(road, [(-300, 0), (300, 0)]), *[(walk, [(-300, y), (300, y)]) for y in (-30, 30)]]
        )
        _last.separate_roads(net)
        assert net.on[0] == stays
        _labels(net)


def test_a_piece_of_road_goes_where_people_walk_round_the_corner():
    def stays(way=FOOTWAY, **tags):
        road = {"highway": "residential", "name": "Road"}
        net = _net(
            [
                ({**road, **tags}, [(0, 0), (10, 0)]),
                (way, [(0, 0), (0, 8), (10, 8), (10, 0)]),
                ({**road, "off": "junction"}, [(5, 0), (5, 60)]),
                (road, [(-300, 0), (0, 0)]),
                (road, [(10, 0), (300, 0)]),
            ]
        )
        _last.round_the_corner(net)
        _labels(net)
        return bool(net.on[0])

    assert not stays()
    assert stays(tag_left="attached")  # it is a sidewalk itself
    assert stays(way={"highway": "service"})  # nobody walks round it


def test_a_road_that_ends_in_nothing_goes_where_a_walkway_runs_beside_it():
    road, other = ({"highway": "residential", "name": name} for name in ("Road", "Other"))
    rows = [
        (road, [(0, 0), (200, 0)]),
        ({**road, "off": "tagged"}, [(200, 0), (400, 0)]),
        (other, [(0, -300), (0, 0)]),
        (other, [(0, 0), (0, 300)]),
    ]
    for beside, stays in (([], True), ([(SIDEWALK, [(0, 6), (400, 6)])], False)):
        net = _net([*rows, *beside])
        _last.tails_beside(net)
        assert net.on[0] == stays and net.on[2:4].all()
        _labels(net)


# ── what the roads that went leave ───────────────────────────────────────────
def test_the_last_piece_of_a_street_stays_beside_the_outline_of_a_garden():
    street, road = (
        {"highway": "residential", "name": "Street"},
        {"highway": "tertiary", "name": "Road"},
    )
    rows = [
        ({**street, "off": "side_road"}, [(0, 20), (0, 0)]),
        (street, [(0, 300), (0, 20)]),
        (road, [(-300, 0), (0, 0)]),
        (road, [(0, 0), (300, 0)]),
    ]
    garden = {"highway": "pedestrian", "area_ring": "outer"}
    for beside, stays in ((garden, True), (SIDEWALK, False)):
        net = _net([*rows, (beside, [(6, 1), (6, 19)])])
        _last.streets_that_arrive(net)
        assert net.on[0] == stays
        _labels(net)


@pytest.mark.parametrize(("crossings", "x"), [([], 0), ([(6, 0)], 6)])
def test_the_road_that_stays_is_joined_to_the_walkway_beside_it(crossings, x):
    road = {"highway": "tertiary", "name": "Road"}
    net = _net(
        [(road, [(0, 0), (300, 0)]), (road, [(-10, 0), (0, 0)]), (SIDEWALK, [(-300, 8), (300, 8)])],
        crossings=crossings,
    )
    net.mark()
    net.take_out([1], "junction")
    _last.over_to_the_corner(net)
    (link,) = _links(net, "crossing_point_link")
    assert _is(link, (x, 0), (x, 8))


def test_a_walkway_that_stops_halfway_over_a_road_that_went_is_carried_on():
    net = _net(
        [
            (FOOTWAY, [(0, -200), (0, 0)]),
            (SIDEWALK, [(-300, 8), (300, 8)]),
            ({"highway": "tertiary", "name": "Road", "off": "tagged"}, [(-300, 0), (300, 0)]),
        ]
    )
    _last.halfway_over(net)
    (link,) = _links(net, "crossing_link")
    assert _is(link, (0, 0), (0, 8))


def test_a_crossing_goes_with_the_line_it_led_to():
    def crossing_stays(gone):
        net = _net(
            [
                (CROSSING, [(0, 8), (0, -8)]),
                (SIDEWALK, [(-300, 8), (0, 8)]),
                (SIDEWALK, [(0, 8), (300, 8)]),
                (FOOTWAY, [(0, -8), (60, -8)]),
            ]
        )
        if not gone:
            net.take_out([3], "stub")
        net.mark()
        net.take_out([3], "stub")
        _last.crossings_that_led_there(net)
        _labels(net)
        return bool(net.on[0])

    # One that led nowhere on the map already is not for this step to judge.
    assert not crossing_stays(gone=True) and crossing_stays(gone=False)


def test_what_went_on_from_a_line_that_went_is_joined_to_the_one_beside_it():
    net = _net(
        [
            (FOOTWAY, [(-200, 0), (0, 0)]),
            (FOOTWAY, [(0, 0), (100, 0)]),
            (SIDEWALK, [(-300, 6), (300, 6)]),
        ]
    )
    net.mark()
    net.take_out([1], "doubled_line")
    _last.join_again(net)
    # The other end was loose before: it is not touched.
    (link,) = _links(net, "end_link")
    assert _is(link, (0, 0), (0, 6))


# ── the whole chain ──────────────────────────────────────────────────────────
def test_no_crossing_is_drawn_beside_a_walkway_that_goes_over_the_road_already():
    road = (
        {"highway": "secondary", "name": "Avenue", "sidewalk": "separate"},
        [(-1100, 0), (1100, 0)],
    )
    walks = [(SIDEWALK, [(-1100, y), (1100, y)]) for y in (-8, 8)]
    status = _run([road, *walks, (FOOTWAY, [(1, 8), (1, -8)])], crossings=[(0, 0)])
    assert _of(_network(status), kept_by="crossing_point_link").empty


def test_a_cycleway_is_not_moved_to_the_crossing_beside_it():
    road = ({"highway": "secondary", "name": "Road"}, [(-1100, 0), (1100, 0)])
    track = ({**CYCLEWAY, "foot": "designated"}, [(4, -1100), (4, 1100)])
    status = _run([road, track], crossings=[(0, 0)])
    tracks = shapely.union_all(list(_of(_network(status), highway="cycleway").geometry))
    assert tracks.distance(_place(Point(4, 0))) < 0.05
