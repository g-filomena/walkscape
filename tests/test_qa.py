"""Tests for the geometric quality audit and the parallel-branch dedupe."""
import geopandas as gpd
import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Polygon

from walk2graph.centerline_skeleton import (_average_width, _centerline_batch,
                                            _dedupe_parallel)
from walk2graph.qa import _turning_angle_per_m, audit

X, Y = 1395600.0, 4991500.0
CRS = "EPSG:3003"


class _Result:
    """Minimal stand-in for WalkGraphResult."""

    def __init__(self, edges, nodes, components=None):
        self.edges, self.nodes, self.layer_components = edges, nodes, components


def _graph(lines):
    """Build node/edge tables from lines, the way the pipeline does."""
    from walk2graph.topology import build_node_edge_tables
    gdf = gpd.GeoDataFrame({"geometry": lines}, geometry="geometry", crs=CRS)
    return build_node_edge_tables(gdf, node_precision=0.05, min_edge_length=0.5)


# ── off_surface ──────────────────────────────────────────────────────────────
def test_off_surface_is_clean_when_the_edge_stays_inside():
    corridor = Polygon([(X, Y - 2), (X + 100, Y - 2), (X + 100, Y + 2), (X, Y + 2)])
    comp = gpd.GeoDataFrame({"geometry": [corridor]}, geometry="geometry", crs=CRS)
    nodes, edges = _graph([LineString([(X + 1, Y), (X + 99, Y)])])

    rep = audit(_Result(edges, nodes, comp))
    assert rep.metrics["off_surface_edges"] == 0
    assert rep.metrics["off_surface_pct"] == pytest.approx(0.0, abs=1e-6)


def test_off_surface_catches_an_edge_that_leaves_the_walkable_area():
    """The headline check: a shortcut across a street must be flagged."""
    left = Polygon([(X, Y - 2), (X + 40, Y - 2), (X + 40, Y + 2), (X, Y + 2)])
    right = Polygon([(X + 60, Y - 2), (X + 100, Y - 2),
                     (X + 100, Y + 2), (X + 60, Y + 2)])
    comp = gpd.GeoDataFrame({"geometry": [left, right]}, geometry="geometry", crs=CRS)
    # an edge bridging the 20 m gap: entirely outside the walkable polygons
    nodes, edges = _graph([LineString([(X + 39, Y), (X + 61, Y)])])

    rep = audit(_Result(edges, nodes, comp))
    assert rep.metrics["off_surface_edges"] == 1
    assert rep.metrics["off_surface_pct"] > 50
    assert (rep.flags.qa_flag == "off_surface").any()


def test_off_surface_severity_is_distance_not_fraction():
    """A shortcut 5 m into a carriageway must outrank a line drifting 0.4 m off
    a sidewalk, even when the drifting line is outside for all of its length."""
    # A: drifts 0.4 m outside a 2 m-wide corridor for its whole length
    corridor = Polygon([(X, Y - 1), (X + 60, Y - 1), (X + 60, Y + 1), (X, Y + 1)])
    drift = LineString([(X + 5, Y + 1.4), (X + 55, Y + 1.4)])
    # B: a 20 m chord across a gap, 5 m clear of both sides at its midpoint
    left = Polygon([(X, Y + 100), (X + 40, Y + 100),
                    (X + 40, Y + 104), (X, Y + 104)])
    right = Polygon([(X + 60, Y + 100), (X + 100, Y + 100),
                     (X + 100, Y + 104), (X + 60, Y + 104)])
    shortcut = LineString([(X + 39, Y + 102), (X + 50, Y + 97), (X + 61, Y + 102)])

    comp = gpd.GeoDataFrame({"geometry": [corridor, left, right]},
                            geometry="geometry", crs=CRS)
    nodes, edges = _graph([drift, shortcut])
    rep = audit(_Result(edges, nodes, comp))

    assert rep.metrics["off_surface_edges"] == 2
    assert rep.metrics["off_surface_severe_edges"] == 1     # only the chord
    assert rep.metrics["off_surface_max_dev_m"] > 4.0
    worst = rep.worst("off_surface", 1).iloc[0]
    assert worst.qa_severity > 4.0                          # metres, not a fraction
    assert worst.geometry.equals_exact(edges.geometry.iloc[1], 1e-6) or \
           shapely.hausdorff_distance(worst.geometry, shortcut) < 1.0


# ── zigzag ───────────────────────────────────────────────────────────────────
def test_turning_angle_is_zero_for_a_straight_line():
    assert _turning_angle_per_m(LineString([(X, Y), (X + 10, Y)])) == 0.0


def test_turning_angle_detects_staircasing():
    """A 1 m staircase turns 90 degrees every step."""
    pts = []
    for i in range(10):
        pts += [(X + i, Y + i), (X + i + 1, Y + i)]
    assert _turning_angle_per_m(LineString(pts)) > 40


# ── detour ───────────────────────────────────────────────────────────────────
def test_detour_flags_a_line_much_longer_than_its_chord():
    detour = LineString([(X, Y), (X + 10, Y + 40), (X + 20, Y)])
    nodes, edges = _graph([detour])
    rep = audit(_Result(edges, nodes))
    assert rep.metrics["detour_edges"] == 1


# ── duplicate ────────────────────────────────────────────────────────────────
def test_duplicate_flags_two_parallel_non_adjacent_edges():
    a = LineString([(X, Y), (X + 60, Y)])
    b = LineString([(X, Y + 0.4), (X + 60, Y + 0.4)])      # 0.4 m apart, disjoint
    nodes, edges = _graph([a, b])
    rep = audit(_Result(edges, nodes))
    assert rep.metrics["duplicate_edges"] >= 1


def test_duplicate_ignores_edges_that_share_a_node():
    """Two arms of a junction are adjacent, not duplicates."""
    a = LineString([(X, Y), (X + 60, Y)])
    b = LineString([(X, Y), (X + 60, Y + 0.4)])            # shares a's start
    nodes, edges = _graph([a, b])
    rep = audit(_Result(edges, nodes))
    assert rep.metrics["duplicate_edges"] == 0


# ── parallel-branch dedupe ───────────────────────────────────────────────────
def test_dedupe_drops_a_branch_that_retraces_another():
    trunk = LineString([(X, Y), (X + 100, Y)])
    twin = LineString([(X, Y + 0.3), (X + 100, Y + 0.3)])  # pygeoops' second copy
    out = _dedupe_parallel([trunk, twin], tol=1.0, min_len=0.5)
    assert len(out) == 1
    assert out[0].length == pytest.approx(100.0)


def test_dedupe_keeps_trunk_and_arm_but_only_one_copy_of_the_trunk():
    """Branch B = trunk + arm, so B is the longer branch and is kept whole;
    the bare second copy of the trunk is what gets dropped. Either way the
    result must cover trunk *and* arm exactly once."""
    trunk = LineString([(X, Y), (X + 100, Y)])
    arm = LineString([(X + 100, Y + 0.3), (X + 130, Y + 40)])
    b = LineString([(X, Y + 0.3), (X + 100, Y + 0.3), (X + 130, Y + 40)])

    out = _dedupe_parallel([trunk, b], tol=1.0, min_len=0.5)
    total = sum(g.length for g in out)
    assert total == pytest.approx(100.0 + arm.length, rel=0.05), "no trunk left over"

    covered = shapely.union_all(out)
    assert shapely.length(shapely.difference(trunk, shapely.buffer(covered, 1.0))) \
        == pytest.approx(0.0, abs=0.5), "the trunk is still represented"
    assert shapely.length(shapely.difference(arm, shapely.buffer(covered, 1.0))) \
        == pytest.approx(0.0, abs=0.5), "the arm survived"


def test_dedupe_keeps_genuinely_separate_sidewalks():
    """Opposite sides of a street are metres apart and must both survive."""
    a = LineString([(X, Y), (X + 100, Y)])
    b = LineString([(X, Y + 12), (X + 100, Y + 12)])
    out = _dedupe_parallel([a, b], tol=1.0, min_len=0.5)
    assert len(out) == 2


def test_dedupe_is_a_no_op_when_disabled():
    a = LineString([(X, Y), (X + 100, Y)])
    b = LineString([(X, Y + 0.3), (X + 100, Y + 0.3)])
    assert _dedupe_parallel([a, b], tol=0.0, min_len=0.5) == [a, b]


def test_dedupe_is_order_independent():
    """Longest-first ordering, so the input order must not matter."""
    a = LineString([(X, Y), (X + 100, Y)])
    b = LineString([(X, Y + 0.3), (X + 60, Y + 0.3)])
    assert (sum(g.length for g in _dedupe_parallel([a, b], 1.0, 0.5))
            == pytest.approx(sum(g.length for g in _dedupe_parallel([b, a], 1.0, 0.5))))


# ── centerline_simplify_max_m ────────────────────────────────────────────────
def _quarter_band(r_in: float, r_out: float, n: int = 80) -> Polygon:
    """A curved corridor: the medial axis is the arc at (r_in + r_out) / 2."""
    th = np.linspace(0, np.pi / 2, n)
    return Polygon([(X + r_out * np.cos(t), Y + r_out * np.sin(t)) for t in th]
                   + [(X + r_in * np.cos(t), Y + r_in * np.sin(t)) for t in th[::-1]])


def _deviation_from_arc(line, radius: float) -> float:
    p = shapely.get_coordinates(shapely.line_interpolate_point(
        line, np.linspace(0, 1, 120), normalized=True))
    return float(np.abs(np.hypot(p[:, 0] - X, p[:, 1] - Y) - radius).max())


def test_simplify_cap_keeps_the_centerline_on_its_medial_axis():
    """pygeoops reads a negative tolerance as a multiple of the polygon's
    average width, so a wide corridor is simplified with a tolerance of many
    metres and its medial axis collapses into a chord. The cap is the physical
    statement that the centerline may not stray that far from the axis."""
    band = _quarter_band(30, 50)
    assert _average_width(np.asarray([band], dtype=object))[0] > 15   # tol would be >7 m

    loose = _centerline_batch([band], 1.5, 0.5, -1.0, True, 1, simplify_max=0.0)[0]
    tight = _centerline_batch([band], 1.5, 0.5, -1.0, True, 1, simplify_max=1.0)[0]

    assert shapely.get_num_coordinates(loose) == 2          # a straight chord
    assert shapely.get_num_coordinates(tight) > 2           # follows the curve
    assert _deviation_from_arc(loose, 40) > 5.0
    assert _deviation_from_arc(tight, 40) < _deviation_from_arc(loose, 40) / 2


def test_simplify_cap_only_touches_the_polygons_that_exceed_it():
    """Narrow corridors keep the relative tolerance (their absolute one is
    already below the cap); only the wide ones are overridden, and the batch
    comes back in input order."""
    narrow = Polygon([(X, Y - 1.5), (X + 60, Y - 1.5),
                      (X + 60, Y + 1.5), (X, Y + 1.5)])
    band = _quarter_band(30, 50)

    plain = _centerline_batch([narrow], 1.5, 0.5, -1.0, True, 1, simplify_max=0.0)[0]
    mixed = _centerline_batch([narrow, band, narrow], 1.5, 0.5, -1.0, True, 1,
                              simplify_max=1.0)

    assert len(mixed) == 3
    assert mixed[0].equals_exact(plain, 1e-9)               # untouched
    assert mixed[2].equals_exact(plain, 1e-9)
    assert shapely.get_num_coordinates(mixed[1]) > 2        # the wide one was capped
