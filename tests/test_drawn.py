"""Tests for ``draw_sidewalks``: a line on each side of the residential streets whose sidewalks are only
in the tags (``walkscape.from_osm._drawn``, ``docs/osm_manual.md``, section 7.5)."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Point, box
from test_cleaning import SIDEWALK, X0, Y0, _network, _of, _parts, _run

from walkscape.from_osm._drawn import SHARE_FALLBACK
from walkscape.streets import street_corridors

BOTH = {"highway": "residential", "sidewalk": "both"}


def _here(line):
    return shapely.transform(line, lambda xy: xy - [X0, Y0])


def _street(name="Street", y=0.0, **tags):
    return ({**BOTH, "name": name, **tags}, [(-1100, y), (1100, y)])


def _across(name="Cross Street", x=0.0, **tags):
    return ({**BOTH, "name": name, **tags}, [(x, -1100), (x, 1100)])


def _houses(north=8.0, south=8.0):
    """Two rows of houses, their fronts at these distances from a street along y = 0."""
    return [box(-1100, north, 1100, north + 10), box(-1100, -south - 10, 1100, -south)]


def _corners(near=8.0):
    """The four blocks around a crossroads."""
    return [
        box(
            min(sx * near, sx * 1100),
            min(sy * near, sy * 1100),
            max(sx * near, sx * 1100),
            max(sy * near, sy * 1100),
        )
        for sx in (1, -1)
        for sy in (1, -1)
    ]


def _drawn(status, value="drawn_sidewalk"):
    return [_here(g) for g in _of(_network(status), kept_by=value).geometry]


def _heights(status):
    return sorted(
        {round(float(y), 1) for g in _drawn(status) for _, y in np.asarray(g.coords)[:, :2]}
    )


def test_the_road_gives_way_to_a_line_on_each_side():
    status = _run([_street()], buildings=_houses(), draw_sidewalks=True)
    road = _of(status, name="Street")
    assert not road["in_network"].any() and set(road["removed_by"]) == {"drawn_sidewalks"}
    assert _heights(status) == [-round(8 * SHARE_FALLBACK, 1), round(8 * SHARE_FALLBACK, 1)]
    assert sum(g.length for g in _drawn(status)) == pytest.approx(4400, rel=0.01)


def test_it_is_off_unless_asked_for_and_needs_the_sidewalks_policy():
    assert _of(_run([_street()], buildings=_houses()), name="Street")["in_network"].all()
    with pytest.raises(ValueError, match="draw_sidewalks"):
        _run([_street()], sidewalk_policy="centrelines", draw_sidewalks=True)


@pytest.mark.parametrize(
    "tags", [{"highway": "tertiary"}, {"sidewalk": "right"}, {"sidewalk": "no"}, {"sidewalk": None}]
)
def test_only_residential_streets_with_both_sidewalks(tags):
    status = _run([_street(**tags)], buildings=_houses(), draw_sidewalks=True)
    assert _of(status, name="Street")["in_network"].all() and not _drawn(status)


def test_a_street_with_something_drawn_beside_it_is_left_alone():
    status = _run(
        [_street(), (SIDEWALK, [(-1100, 5), (1100, 5)])], buildings=_houses(), draw_sidewalks=True
    )
    assert not _drawn(status)


def test_a_side_with_no_houses_is_as_wide_as_the_other():
    status = _run([_street()], buildings=_houses()[:1], draw_sidewalks=True)
    assert _heights(status) == [-round(8 * SHARE_FALLBACK, 1), round(8 * SHARE_FALLBACK, 1)]


def test_the_sidewalk_follows_the_houses_and_not_the_one_that_stands_out():
    row = [box(x, 10, x + 50, 20) for x in range(-1100, 1100, 50)]
    out = [*row, box(0, 9, 10, 20)]
    top = max(_heights(_run([_street()], buildings=[*out, _houses()[1]], draw_sidewalks=True)))
    assert top == pytest.approx(min(10 * SHARE_FALLBACK, 9 - 1), abs=0.11)


def test_houses_too_far_on_both_sides_leave_the_road():
    status = _run([_street()], buildings=_houses(18, 18), draw_sidewalks=True)
    assert _of(status, name="Street")["in_network"].all() and not _drawn(status)


def test_the_corners_of_a_crossroads_meet_and_every_arm_has_a_crossing():
    status = _run([_street(), _across()], buildings=_corners(), draw_sidewalks=True)
    far = 8 * SHARE_FALLBACK
    ends = [tuple(p) for g in _drawn(status) for p in (g.coords[0], g.coords[-1])]
    for x in (far, -far):
        for y in (far, -far):
            assert min(np.hypot(px - x, py - y) for px, py in ends) < 0.05
    crossings = _drawn(status, "drawn_crossing")
    assert len(crossings) == 4 and _parts(status) == 1
    assert all(g.length == pytest.approx(2 * far, abs=0.05) for g in crossings)


def test_a_crossing_is_drawn_where_the_map_marks_it():
    status = _run(
        [_street(), _across()], buildings=_corners(), crossings=[(12, 0)], draw_sidewalks=True
    )
    crossings = _drawn(status, "drawn_crossing")
    assert len(crossings) == 4
    assert min(g.distance(Point(12, 0)) for g in crossings) < 0.01
    assert not any(g.distance(Point(8 * SHARE_FALLBACK, 0)) < 0.5 for g in crossings)


def test_a_crossing_has_the_angle_of_the_streets():
    leaning = ({**BOTH, "name": "Leaning Street"}, [(-550, -1100), (0, 0), (550, 1100)])
    status = _run([_street(), leaning], draw_sidewalks=True)
    along = [g for g in _drawn(status, "drawn_crossing") if g.bounds[3] - g.bounds[1] > 4]
    assert along and _parts(status) == 1
    for g in along:
        dx, dy = np.abs(np.subtract(g.coords[-1], g.coords[0])[:2])
        assert dx / dy == pytest.approx(0.5, abs=0.06)


def test_the_sidewalks_reach_a_road_that_stays():
    main = ({"highway": "tertiary", "name": "Main Road"}, [(-1100, 0), (1100, 0)])
    street = ({**BOTH, "name": "Side Street"}, [(0, 0), (0, 1100)])
    status = _run([main, street], draw_sidewalks=True)
    assert _of(_network(status), name="Main Road").geometry.length.sum() == pytest.approx(2200)
    assert len(_drawn(status)) == 2 and _parts(status) == 1
    assert all(g.distance(LineString([(-50, 0), (50, 0)])) < 0.01 for g in _drawn(status))


def test_a_dead_end_is_closed():
    main = ({"highway": "tertiary", "name": "Main Road"}, [(-1100, 0), (1100, 0)])
    street = ({**BOTH, "name": "Cul-de-sac"}, [(0, 0), (0, 80)])
    status = _run([main, street], draw_sidewalks=True)
    whole = shapely.union_all(_drawn(status))
    assert _parts(status) == 1 and whole.distance(Point(0, 80)) < 0.1


def test_a_walkway_that_ended_on_the_road_ends_at_the_sidewalk():
    path = ({"highway": "footway"}, [(200, 0), (200, 1100)])
    status = _run([_street(), path], buildings=_houses()[1:], draw_sidewalks=True)
    own = shapely.union_all(
        [
            _here(g)
            for g in _of(_network(status), highway="footway").geometry
            if _here(g).bounds[3] > 50
        ]
    )
    assert own.bounds[1] == pytest.approx(8 * SHARE_FALLBACK, abs=0.05)
    assert min(g.distance(own) for g in _drawn(status)) < 0.01


def test_the_lines_are_sidewalks_of_their_street():
    status = _run([_street(), _across()], buildings=_corners(), draw_sidewalks=True)
    edges, roads = _network(status), status[~status["in_network"]]
    classes = street_corridors(edges, reference_roads=roads)["street_class"]
    assert set(classes[edges["kept_by"].eq("drawn_sidewalk")]) == {"residential"}
    # A crossing has no class but its own.
    assert set(classes[edges["kept_by"].eq("drawn_crossing")]) == {"footway"}
