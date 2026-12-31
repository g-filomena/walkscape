"""Street isovists: openness and corners on shapes whose answer is known; the measures of one
isovist on ray fans whose answer is known, and on seeded random fans: the area is that of the
polygon through the ray tips, the compactness is in (0, 1], nothing changes when the rays are
numbered from another one, an occluding edge is exactly a pair of neighbouring rays at different
obstructions whose lengths differ by more than ``min_jump`` and ``jump_ratio`` times the shorter,
and walls only ever remove occluding edges."""

import math

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import LineString, Polygon, box

from walkscape.isovists import isovist_measures, street_isovists

CRS = "EPSG:3003"


def _edges(*lines):
    return gpd.GeoDataFrame(geometry=list(lines), crs=CRS)


def _buildings(*polygons):
    return gpd.GeoDataFrame(geometry=list(polygons), crs=CRS)


def test_a_street_between_two_long_blocks_is_narrow_and_has_no_corners():
    street = LineString([(0, 0), (40, 0)])
    blocks = [box(-200, 5, 240, 50), box(-200, -50, 240, -5)]
    out = street_isovists(_edges(street), _buildings(*blocks), max_distance=100.0)
    row = out.iloc[0]
    assert row.iso_points == 2
    # a 10 m wide corridor seen to 100 m each way: close to 10 * 200 m2
    assert 1500 < row.iso_area_mean < 2100
    assert row.iso_occlusions_mean == 0
    assert row.iso_compactness_mean < 0.3


def test_a_side_street_behind_a_corner_is_an_occlusion():
    street = LineString([(0, 0), (20, 0)])
    # blocks on both sides, with a gap on the north side between x = 30 and 40: a side street
    blocks = [box(-200, 5, 30, 50), box(40, 5, 240, 50), box(-200, -50, 240, -5)]
    out = street_isovists(_edges(street), _buildings(*blocks), spacing=40.0, max_distance=100.0)
    assert out.iloc[0].iso_occlusions_mean >= 1


def test_an_observer_inside_an_arcade_sees_out_of_it():
    street = LineString([(0, 0), (10, 0)])
    arcade = box(-20, -3, 30, 3)  # the observer's own footprint, ignored
    open_view = street_isovists(_edges(street), _buildings(), spacing=20.0, max_distance=50.0)
    under = street_isovists(_edges(street), _buildings(arcade), spacing=20.0, max_distance=50.0)
    assert under.iloc[0].iso_area_mean == pytest.approx(open_view.iloc[0].iso_area_mean)


def test_the_result_follows_the_edges_index_and_workers_agree():
    streets = _edges(*[LineString([(i * 30, 0), (i * 30 + 25, 0)]) for i in range(6)])
    streets.index = [10, 11, 12, 13, 14, 15]
    blocks = _buildings(box(-50, 6, 200, 40), box(60, -40, 90, -6))
    one = street_isovists(streets, blocks, chunk_size=2)
    many = street_isovists(streets, blocks, chunk_size=2, num_workers=2)
    assert list(one.index) == [10, 11, 12, 13, 14, 15]
    assert np.allclose(one.to_numpy(), many.to_numpy())


# --- the measures of one isovist ------------------------------------------------------------


def test_an_open_plane_is_a_circle_with_no_corners():
    k, r = 64, 100.0
    area, compactness, occlusions, occlusivity = isovist_measures(np.full(k, r), np.full(k, -1))
    assert area == pytest.approx(0.5 * k * r * r * np.sin(2 * np.pi / k))
    assert compactness == pytest.approx(1.0, abs=0.01)
    assert occlusions == 0
    assert occlusivity == 0.0


def test_a_facade_split_into_footprints_is_not_a_corner():
    radii = np.array([10.0, 10.5, 11.0, 10.5])
    hits = np.array([1, 2, 3, 4])
    assert isovist_measures(radii, hits)[2] == 0


def test_a_view_passing_a_corner_is_one_occluding_edge():
    radii = np.array([10.0, 10.0, 80.0, 80.0])
    hits = np.array([1, 1, -1, -1])
    area, compactness, occlusions, occlusivity = isovist_measures(radii, hits)
    # two jumps around the circle: 10 -> 80 and, wrapping round, 80 -> 10
    assert occlusions == 2
    assert occlusivity == pytest.approx(140.0)


def test_the_isovist_of_a_circle_is_nearly_round():
    area, compactness, occlusions, _ = isovist_measures(np.full(360, 10.0), np.full(360, -1))
    assert compactness == pytest.approx(1.0, abs=1e-4)
    assert area == pytest.approx(math.pi * 100, rel=1e-3)
    assert occlusions == 0


def _fan(seed):
    rng = np.random.default_rng(seed)
    k = int(rng.integers(4, 73))
    return rng.uniform(0.5, 500, k), rng.integers(-1, 5, k)


SEEDS = range(40)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_area_is_the_polygon_through_the_ray_tips(seed):
    radii, hits = _fan(seed)
    area, compactness, occlusions, occlusivity = isovist_measures(radii, hits)
    angles = np.arange(len(radii)) * 2 * math.pi / len(radii)
    polygon = Polygon(np.column_stack([radii * np.cos(angles), radii * np.sin(angles)]))
    assert area == pytest.approx(polygon.area, rel=1e-9)
    assert 0.0 < compactness <= 1.0 + 1e-12
    assert occlusions >= 0 and occlusivity >= 0.0


@pytest.mark.parametrize("seed", SEEDS)
def test_the_measures_do_not_depend_on_the_first_ray(seed):
    radii, hits = _fan(seed)
    shift = seed % len(radii)
    reference = isovist_measures(radii, hits)
    rolled = isovist_measures(np.roll(radii, shift), np.roll(hits, shift))
    assert rolled[0] == pytest.approx(reference[0], rel=1e-9)
    assert rolled[1] == pytest.approx(reference[1], rel=1e-9)
    assert rolled[2] == reference[2]
    assert rolled[3] == pytest.approx(reference[3], rel=1e-9)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize(("min_jump", "ratio"), [(0.0, 0.0), (2.0, 0.5), (20.0, 1.5)])
def test_occluding_edges_are_as_defined(seed, min_jump, ratio):
    radii, hits = _fan(seed)
    _, _, occlusions, occlusivity = isovist_measures(
        radii, hits, min_jump=min_jump, jump_ratio=ratio
    )
    expected, length = 0, 0.0
    for i in range(len(radii)):
        j = (i + 1) % len(radii)
        jump = abs(radii[j] - radii[i])
        if hits[i] != hits[j] and jump > min_jump and jump > ratio * min(radii[i], radii[j]):
            expected += 1
            length += jump
    assert occlusions == expected
    assert occlusivity == pytest.approx(length)


@pytest.mark.parametrize("seed", SEEDS)
def test_walls_only_remove_occluding_edges(seed):
    """Walls can only tell a jump along a facade from one past a corner: never add an edge."""
    radii, hits = _fan(seed)
    angles = np.arange(len(radii)) * 2 * math.pi / len(radii)
    # each ray's wall: a segment square to the ray at its tip
    walls = np.column_stack(
        [
            radii * np.cos(angles) - np.sin(angles),
            radii * np.sin(angles) + np.cos(angles),
            radii * np.cos(angles) + np.sin(angles),
            radii * np.sin(angles) - np.cos(angles),
        ]
    )
    without = isovist_measures(radii, hits)
    with_walls = isovist_measures(radii, hits, walls=walls)
    assert with_walls[2] <= without[2]
    assert with_walls[0] == without[0] and with_walls[1] == without[1]
