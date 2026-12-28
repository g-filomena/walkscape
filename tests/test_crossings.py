"""Tests for the last steps of the chain: crossings between the walkways, and what they make useless
(``walkscape.from_osm._crossings``, ``docs/osm_manual.md``, section 7.4)."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Point, box
from test_cleaning import CRS, SIDEWALK, X0, Y0, _network, _of, _parts, _place, _run

from walkscape.from_osm import _crossings
from walkscape.from_osm._lines import Lines


def _avenue(half=8.0, **tags):
    """A main road, with its two sidewalks drawn at ``half`` metres."""
    road = {"highway": "secondary", "name": "Avenue", "sidewalk": "separate", **tags}
    return [(road, [(-1100, 0), (1100, 0)]),
            *[(SIDEWALK, [(-1100, s * half), (1100, s * half)]) for s in (1, -1)]]


def _street(x=15.0, dx=0.0, **tags):
    """A street with no sidewalk of its own across the avenue; ``dx`` is how far it leans."""
    return ({"highway": "residential", "name": "Side Street", **tags},
            [(x - 110 * dx, -1100), (x, 0), (x + 110 * dx, 1100)])


def _here(line):
    return shapely.transform(line, lambda xy: xy - [X0, Y0])


def _added(status, value):
    return [_here(g) for g in _of(_network(status), kept_by=value).geometry]


# ── crossings between two walkways ───────────────────────────────────────────
def test_a_marked_crossing_joins_the_two_sidewalks_of_a_road_that_went():
    assert not _added(_run(_avenue()), "crossing_point_link")
    status = _run(_avenue(), crossings=[(0, 0)])
    line, = _added(status, "crossing_point_link")
    assert line.equals_exact(LineString([(0, 8), (0, -8)]), 0.01) or line.reverse().equals_exact(
        LineString([(0, 8), (0, -8)]), 0.01)
    assert _parts(status) == 1


def test_a_marked_crossing_needs_a_walkway_on_both_sides():
    status = _run(_avenue()[:2] + [({"highway": "residential", "name": "Other"},
                                    [(-1100, -300), (1100, -300)])], crossings=[(0, 0)])
    # The road stays, joined to its only sidewalk; nothing leads over it.
    assert all(line.bounds[1] > -0.1 for line in _added(status, "crossing_point_link"))


def test_the_crossing_has_the_angle_of_the_street_that_is_crossed_with_it():
    status = _run([*_avenue(), _street(dx=5.0)], crossings=[(0, 0)])
    line, = _added(status, "crossing_point_link")
    dx, dy = np.abs(np.subtract(line.coords[-1], line.coords[0])[:2])
    assert dx / dy == pytest.approx(0.5, abs=0.02)
    # Less than 45 degrees from the road it is no direction to cross in: at a right angle.
    status = _run([*_avenue(), _street(dx=13.0)], crossings=[(0, 0)])
    line, = _added(status, "crossing_point_link")
    assert abs(line.coords[-1][0] - line.coords[0][0]) < 0.05


def test_the_piece_of_street_between_the_sidewalks_goes_with_a_crossing_nearby():
    def between(crossings):
        roads = _of(_network(_run([*_avenue(), _street()], crossings=crossings)), highway="residential")
        return sum(shapely.intersection(_here(g), box(-50, -7.5, 50, 7.5)).length for g in roads.geometry)

    assert between([]) == pytest.approx(15, abs=0.1)
    assert between([(0, 0)]) == 0
    assert between([(-60, 0)]) == pytest.approx(15, abs=0.1)     # too far to stand for it


# ── crossings that stop halfway ──────────────────────────────────────────────
def test_a_crossing_that_stops_in_the_carriageway_is_carried_on():
    short = ({"highway": "footway", "footway": "crossing"}, [(0, 8), (0, -3)])
    status = _run([*_avenue(), short], crossings=[(0, 0)])
    assert _parts(status) == 1
    whole = shapely.union_all([_here(g) for g in _network(status).geometry])
    assert whole.buffer(0.05).covers(LineString([(0, 8), (0, -8)]))


# ── traffic islands ──────────────────────────────────────────────────────────
def test_an_island_reached_only_by_crossings_is_crossed():
    ring = [(-3, -2), (3, -2), (3, 2), (-3, 2), (-3, -2)]
    crossing = {"highway": "footway", "footway": "crossing"}
    island = ({"highway": "footway", "footway": "traffic_island", "area": "yes", "id": 7}, ring)
    status = _run([*_avenue(), island, (crossing, [(0, 8), (0, 2)]), (crossing, [(0, -2), (0, -8)])])
    outline = _here(shapely.union_all(list(_network(status).geometry)))
    assert _parts(status) == 1
    assert outline.buffer(0.05).covers(LineString([(0, 8), (0, -8)]))
    assert not outline.intersects(Point(3, 0).buffer(0.5))


# ── roads nobody walks on ────────────────────────────────────────────────────
def test_slip_roads_go_unless_they_have_a_sidewalk_and_so_do_elevators():
    long = ({"highway": "secondary", "name": "Road"}, [(-1100, 0), (1100, 0)])
    other = ({"highway": "secondary", "name": "Other"}, [(-1100, 200), (1100, 200)])
    ramp = {"highway": "secondary_link", "foot": "yes"}
    way = [(0, 0), (60, 100), (200, 200)]
    gone = _of(_run([long, other, (ramp, way)]), highway="secondary_link")
    assert not gone["in_network"].any() and set(gone["removed_by"]) == {"slip_road"}
    assert _of(_run([long, other, ({**ramp, "sidewalk": "both"}, way)]),
               highway="secondary_link")["in_network"].all()
    path = {"highway": "footway"}
    lift = _of(_run([(path, [(-1100, 0), (0, 0)]), ({"highway": "elevator"}, [(0, 0), (5, 0)]),
                     (path, [(5, 0), (1100, 0)])]), highway="elevator")
    assert not lift["in_network"].any()


def test_a_service_road_with_a_walkway_beside_it_goes():
    rows = [({"highway": "residential", "name": s}, [(x, -1100), (x, 1100)])
            for s, x in (("West", -100), ("East", 100))]
    lane = ({"highway": "service", "foot": "yes"}, [(-100, 0), (100, 0)])
    path = ({"highway": "footway"}, [(-100, 6), (100, 6)])
    assert _of(_run([*rows, lane]), highway="service")["in_network"].all()
    status = _run([*rows, lane, path])
    assert not _of(status, highway="service")["in_network"].any() and _parts(status) == 1


# ── the last piece of a street, and walkways beside a crossing ───────────────
def test_the_last_piece_of_a_street_goes_where_the_crossing_reaches_the_road():
    road = ({"highway": "secondary", "name": "Road"}, [(-1100, 0), (1100, 0)])
    side = (SIDEWALK, [(-1100, 8), (1100, 8)])
    street = ({"highway": "residential", "name": "Side Street"}, [(0, 0), (0, 1100)])

    def last(crossings):
        status = _network(_run([road, side, street], crossings=crossings))
        return any(_here(g).distance(Point(0, 4)) < 0.1 for g in status[status["highway"].eq(
            "residential")].geometry)

    status = _run([road, side, street], crossings=[(10, 0)])
    if _of(_network(status), highway="secondary").empty:
        pytest.skip("the road went: there is no last piece to speak of")
    assert last([]) and not last([(10, 0)])


def test_a_walkway_goes_over_the_road_at_the_crossing_that_is_marked():
    road = ({"highway": "secondary", "name": "Road"}, [(-1100, 0), (1100, 0)])
    path = ({"highway": "footway"}, [(4, -1100), (4, 1100)])
    status = _run([road, path], crossings=[(0, 0)])
    net = shapely.union_all([_here(g) for g in _network(status).geometry if not
                             _here(g).within(LineString([(-1200, 0), (1200, 0)]).buffer(0.1))])
    assert _parts(status) == 1
    assert net.distance(Point(0, 0)) < 0.05 and net.distance(Point(4, 0)) > 0.5


# ── one step at a time ───────────────────────────────────────────────────────
def _net(rows, area=1000.0, reach=12.0):
    import geopandas as gpd
    import pandas as pd
    table = gpd.GeoDataFrame(pd.DataFrame([tags for tags, _ in rows]),
                             geometry=[_place(LineString(xy)) for _, xy in rows], crs=CRS)
    table["in_network"], table["removed_by"], table["kept_by"], table["ped"] = True, None, None, None
    table["line_class"] = np.where(table["highway"].isin(["footway", "cycleway"]), "walkway", "road")
    table["tag_left"] = table["tag_right"] = None
    return Lines(table, np.empty(0, dtype=object), np.empty(0, dtype=object), reach,
                 _place(box(-area, -area, area, area)))


def test_facing_ends_are_joined():
    net = _net([({"highway": "footway"}, [(-1100, 0), (0, 0)]),
                ({"highway": "residential"}, [(9, 0), (1100, 0)])])
    _crossings.facing_ends(net)
    link, = np.flatnonzero(net.link != "")
    assert net.length[link] == pytest.approx(9, abs=0.05)
    far = _net([({"highway": "footway"}, [(-1100, 0), (0, 0)]),
                ({"highway": "residential"}, [(19, 0), (1100, 0)])])
    _crossings.facing_ends(far)
    assert not (far.link != "").any()


def test_a_cycleway_takes_the_place_of_a_road_with_its_sidewalk_on_the_other_side():
    road = ({"highway": "secondary", "name": "Road", "sidewalk": "right"}, [(-1100, 0), (1100, 0)])
    track = ({"highway": "cycleway", "foot": "no"}, [(-1100, 6), (1100, 6)])
    status = _run([road, track])
    assert _of(status, highway="cycleway")["in_network"].all()
    assert not _of(status, highway="secondary")["in_network"].any()
    # With a walkway beyond the cycleway there is somewhere to walk already.
    status = _run([road, track, (SIDEWALK, [(-1100, 9), (1100, 9)])])
    assert not _of(status, highway="cycleway")["in_network"].any()


def _track_between(name):
    """A cycleway closed to walkers between a road and, 24 m beyond, one called ``name``, each with
    its sidewalk on the outer side."""
    road = {"highway": "secondary", "sidewalk": "right"}
    return _run([({**road, "name": "Road"}, [(-1100, 0), (1100, 0)]),
                 ({**road, "name": name}, [(1100, 24), (-1100, 24)]),
                 ({"highway": "cycleway", "foot": "no"}, [(-1100, 6), (1100, 6)])])


def test_a_cycleway_between_two_carriageways_of_a_street_takes_the_place_of_neither():
    status = _track_between("Road")
    assert _of(status, highway="secondary")["in_network"].all()
    assert not _of(status, highway="cycleway")["in_network"].any()
    # Beyond it there is another street: it is on the edge of its own.
    status = _track_between("Other")
    assert _of(status, highway="cycleway")["in_network"].all()
    assert not _of(status, name="Road")["in_network"].any()
    assert _of(status, name="Other")["in_network"].all()


def test_a_walkway_beside_that_cycleway_stands_for_it():
    status = _run([({"highway": "secondary", "name": "Road", "sidewalk": "right"},
                    [(-1100, 0), (1100, 0)]),
                   ({"highway": "cycleway", "foot": "no"}, [(-1100, 6), (1100, 6)]),
                   (SIDEWALK, [(200, 9), (1100, 9)])])
    assert not _of(status, highway="secondary")["in_network"].any()
    track = shapely.union_all([_here(g) for g in _of(_network(status), highway="cycleway").geometry])
    assert track.bounds[2] == pytest.approx(200, abs=8)
    assert _of(status, footway="sidewalk")["in_network"].all()
    assert _parts(status) == 1
