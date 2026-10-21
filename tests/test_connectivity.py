"""Regression tests for the connectivity layer.

The near-miss cases below are magnitude-dependent: they only reproduce at real
projected-coordinate values (EPSG:3003 eastings are ~1.4e6 m, where one
double-precision ulp is ~2.3e-10 m). Written around the origin they pass
trivially, which is exactly why the bug survived.
"""
import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import linemerge, unary_union

from walk2graph.connectivity import (
    _bridge_components,
    _component_labels,
    _explode,
    _weld,
    repair_connectivity,
)

X, Y = 1395600.0, 4991500.0          # Turin, EPSG:3003
YUP = np.nextafter(Y, Y + 1.0)       # the next representable double above Y
ULP = YUP - Y                        # ~9.3e-10 m at this magnitude


def _ncomp(lines, prec=0.05):
    return len(np.unique(_component_labels(lines, prec)))


def _renode(lines):
    return list(_explode(linemerge(unary_union(lines))))


def test_ulp_near_miss_is_welded_not_skipped():
    """A T-junction whose endpoint misses the target line by one ulp.

    `shortest_line` reports a gap of ~0, but the lines do not intersect, so
    noding alone can never join them. The pass must weld them onto a shared
    coordinate; if it merely counts the merge and adds nothing, the two lines
    stay in separate components forever.
    """
    a = LineString([(X, Y), (X + 50, Y)])
    b = LineString([(X + 25, YUP), (X + 25, Y + 40)])   # ends *just* off `a`
    assert not a.intersects(b)
    assert a.distance(b) < 1e-9

    lines = [a, b]
    assert _ncomp(lines) == 2

    bridged, merges = _bridge_components(lines, max_gap=6.0)
    assert merges == 1
    assert _ncomp(_renode(bridged)) == 1, "welded lines must node into one component"


def test_repair_converges_and_joins_ulp_near_miss():
    import geopandas as gpd

    a = LineString([(X, Y), (X + 50, Y)])
    b = LineString([(X + 25, YUP), (X + 25, Y + 40)])
    gdf = gpd.GeoDataFrame({"geometry": [a, b]}, geometry="geometry", crs="EPSG:3003")

    out = repair_connectivity(gdf, max_gap=6.0, node_precision=0.05)
    lines = [g for g in out.geometry if g.geom_type == "LineString"]
    assert _ncomp(lines) == 1


def test_repair_terminates_when_nothing_can_be_joined():
    """Two components far apart: the loop must stop, not spin `max_passes`."""
    import geopandas as gpd

    a = LineString([(X, Y), (X + 50, Y)])
    b = LineString([(X, Y + 100), (X + 50, Y + 100)])       # 100 m away
    gdf = gpd.GeoDataFrame({"geometry": [a, b]}, geometry="geometry", crs="EPSG:3003")

    out = repair_connectivity(gdf, max_gap=6.0, node_precision=0.05)
    assert _ncomp([g for g in out.geometry]) == 2


def test_bridge_still_connects_a_real_gap():
    """The ordinary case must keep working: a 1.2 m mid-span gap gets a connector."""
    a = LineString([(X, Y), (X + 50, Y)])
    b = LineString([(X + 10, Y + 1.2), (X + 40, Y + 1.2)])

    bridged, merges = _bridge_components([a, b], max_gap=6.0)
    assert merges == 1
    assert len(bridged) == 3, "a real gap is spanned by an explicit connector"
    assert abs(shapely.length(bridged[-1]) - 1.2) < 1e-9
    assert _ncomp(_renode(bridged)) == 1


def test_bridge_never_links_within_one_component():
    """Parallel sidewalks already joined at one end must not get a shortcut."""
    a = LineString([(X, Y), (X + 50, Y)])
    b = LineString([(X, Y), (X + 50, Y + 3.0)])             # shares a's start node
    before = len([a, b])

    bridged, merges = _bridge_components([a, b], max_gap=6.0)
    assert merges == 0
    assert len(bridged) == before


def test_weld_inserts_exact_coordinate_midspan():
    line = LineString([(X, Y), (X + 50, Y)])
    pt = (X + 25.0, Y)
    out = _weld(line, pt)
    assert pt in list(out.coords)
    assert abs(out.length - line.length) < 1e-9


def test_weld_moves_an_endpoint_rather_than_duplicating_it():
    line = LineString([(X, YUP), (X + 50, YUP)])
    pt = (X, Y)
    out = _weld(line, pt)
    assert out.coords[0] == pt
    assert len(out.coords) == len(line.coords), "no duplicate vertex introduced"
