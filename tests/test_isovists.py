"""Street isovists: openness and corners on shapes whose answer is known."""

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import LineString, box

pytest.importorskip("cityImage")

from walkscape.isovists import street_isovists  # noqa: E402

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
