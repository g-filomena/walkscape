"""Per-class skeleton strategy: bars, corridors, open areas, and the junction
consolidation that follows from them.

The pipeline has exactly three behaviours -- draw the straight bar, follow the
medial axis, connect the entrances -- so these tests are about a polygon being
given the right one, and about the junction where they meet being one node.
"""
import geopandas as gpd
import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Polygon

from walk2graph.centerline_skeleton import _axis_line
from walk2graph.config import WalkGraphConfig
from walk2graph.skeleton import _average_width, _classify_shape, _obb_stats
from walk2graph.topology import build_node_edge_tables, consolidate_junctions

X, Y = 1395600.0, 4991500.0
CRS = "EPSG:3003"


# ── bars: a crossing is a straight line, whatever the polygon does ───────────
def test_axis_line_is_straight_and_spans_the_bar():
    bar = Polygon([(X, Y), (X + 12, Y + 1), (X + 11.6, Y + 4), (X - 0.4, Y + 3)])
    line = _axis_line(bar, 0.5)[0]

    assert shapely.get_num_coordinates(line) == 2          # straight by construction
    assert line.within(bar.buffer(1e-9))                   # stays on the crossing
    assert line.length > 11.5                              # kerb to kerb


def test_axis_line_of_an_L_keeps_only_the_part_on_the_polygon():
    """Two crossings meeting at a kerb corner must not become one diagonal.

    Union them and the medial axis cuts the corner; the axis of the L is
    clipped to the polygon instead, so nothing is invented across the gap."""
    L = Polygon([(X, Y), (X + 14, Y), (X + 14, Y + 3), (X + 3, Y + 3),
                 (X + 3, Y + 14), (X, Y + 14)])
    parts = _axis_line(L, 0.5)
    for p in parts:
        assert p.within(L.buffer(1e-6))


def test_axis_line_declines_a_polygon_it_cannot_span():
    """The axis is clipped, never invented: across a polygon with a hole in the
    middle it keeps only the band it really crosses, and if nothing survives
    the length floor the caller falls back to the centerline."""
    ring = Polygon([(X, Y), (X + 30, Y), (X + 30, Y + 30), (X, Y + 30)],
                   [[(X + 5, Y + 5), (X + 25, Y + 5), (X + 25, Y + 25), (X + 5, Y + 25)]])
    kept = _axis_line(ring, 1.0)
    assert all(p.within(ring.buffer(1e-6)) for p in kept)
    assert sum(p.length for p in kept) < 30 * 0.5      # nothing spans the hole
    assert _axis_line(ring, 6.0) == []                 # -> fall back


# ── classes: width, not bounding-box elongation ──────────────────────────────
def _class(poly):
    return _classify_shape(poly, _obb_stats(poly), WalkGraphConfig())


def test_a_block_perimeter_ring_is_a_corridor_not_an_open_area():
    """The failure this classifier replaced: a sidewalk wrapping a block is as
    long as it is wide, so an OBB calls it open. It is 3 m of pavement."""
    outer = Polygon([(X, Y), (X + 80, Y), (X + 80, Y + 80), (X, Y + 80)])
    ring = outer.difference(outer.buffer(-3.0))
    assert ring.area > 500 and _average_width(ring) < 8
    assert _class(ring) == "corridor"


def test_a_piazza_is_an_open_area():
    piazza = Polygon([(X, Y), (X + 60, Y), (X + 60, Y + 50), (X, Y + 50)])
    assert _average_width(piazza) > 8
    assert _class(piazza) == "open_area"


def test_a_wide_but_small_patch_is_still_a_corridor():
    """Width alone would call a 20 m x 20 m landing an open area; it is too
    small to be a square, and the medial axis is the right answer for it."""
    patch = Polygon([(X, Y), (X + 20, Y), (X + 20, Y + 20), (X, Y + 20)])
    assert _average_width(patch) > 8 and patch.area < 500
    assert _class(patch) == "corridor"


# ── junction consolidation ───────────────────────────────────────────────────
def _lines(*seqs):
    return gpd.GeoDataFrame({"geometry": [LineString(s) for s in seqs]},
                            geometry="geometry", crs=CRS)


def test_consolidate_collapses_a_kerb_corner_delta():
    """Three arms meeting through a 1.2 m delta of two junction nodes: one
    junction, so one node."""
    a, b = (X, Y), (X + 1.2, Y)
    edges = _lines(
        [(X - 20, Y), a], [a, (X, Y + 20)],            # arms into node a
        [a, b],                                        # the delta
        [b, (X + 20, Y)], [b, (X + 1.2, Y - 20)],      # arms into node b
    )
    n0, e0 = build_node_edge_tables(edges, 0.05, 0.5)
    out = consolidate_junctions(edges, merge_dist=2.0)
    n1, e1 = build_node_edge_tables(out, 0.05, 0.5)

    assert len(n0) == 6 and len(n1) == 5               # a and b became one node
    assert len(e1) == len(e0) - 1                      # the delta edge is gone
    assert max(np.bincount(np.concatenate([e1.u, e1.v]))) == 4   # all four arms meet


def test_consolidate_never_links_lines_that_merely_pass_close():
    """The property that makes the tolerance safe: contraction acts on an edge,
    so two sidewalks 1 m apart with no edge between them stay separate."""
    edges = _lines([(X, Y), (X + 40, Y)], [(X, Y + 1.0), (X + 40, Y + 1.0)])
    out = consolidate_junctions(edges, merge_dist=2.0)
    n, e = build_node_edge_tables(out, 0.05, 0.5)

    assert len(n) == 4 and len(e) == 2
    assert np.all(np.bincount(np.concatenate([e.u, e.v])) == 1)


def test_consolidate_leaves_a_short_spur_alone():
    """A 1 m stub into a dead end is a spur for prune_short_spurs to judge, not
    a junction: one of its ends has degree 1, so it is not contracted."""
    edges = _lines([(X - 20, Y), (X, Y)], [(X, Y), (X + 20, Y)],
                   [(X, Y), (X, Y + 1.0)])
    out = consolidate_junctions(edges, merge_dist=2.0)
    n, e = build_node_edge_tables(out, 0.05, 0.5)
    assert len(e) == 3 and len(n) == 4
