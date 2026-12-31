"""From the lines the road rules leave to the final network, a step at a time
(``docs/osm_manual.md``, stages D to I). Each step works on what the previous ones left."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import geopandas as gpd
import numpy as np
import shapely

from . import _crossings, _cycleways, _doubles, _drawn, _junctions, _last, _links, _roundabouts
from ._lines import Lines
from .sidewalks import _projected

# Where the data ends, if nobody says: the ground within twice ``DATA_CELL`` metres of the lines,
# less ``DATA_CELL``.
DATA_CELL = 100.0


def _useful_cycleways(net: Lines) -> None:
    _doubles.useful_cycleways(net, [face for face, _, _ in _roundabouts.circles(net)])


STEPS: tuple[tuple[str, Callable[[Lines], None]], ...] = (
    ("tie", Lines.tie),
    # D. Two lines for one path, and roads that lead only to motor traffic.
    ("useful cycleways", _useful_cycleways),
    ("doubled cycleways", _doubles.doubled_cycleways),
    ("bridges", _doubles.bridges),
    ("underpass ramps", _doubles.underpass_ramps),
    ("motor only", _doubles.motor_only),
    ("between removed", _doubles.between_removed),
    # E. Roundabouts.
    ("roundabouts", _roundabouts.roundabouts),
    # F and G. What is left in the junctions goes, the links join what is loose, and what the links
    # show to be left over goes too.
    ("leftovers", _junctions.leftovers),
    ("stubs before the links", lambda net: _junctions.stubs(net, facing=True)),
    ("corners", _links.corners),
    ("loose walkways", _links.loose_walkways),
    ("loose roads", _links.loose_roads),
    ("stubs", _junctions.stubs),
    ("gaps", _links.gaps),
    ("ends beside", _links.ends_beside),
    ("ends across", _links.ends_across),
    ("closed roundabouts", _roundabouts.close_again),
    ("triangles", _junctions.triangles),
    ("closed rings", _junctions.closed_rings),
    ("beside a road", _junctions.beside_a_road),
    ("last pieces", _junctions.last_pieces),
    ("stubs again", _junctions.stubs),
    # H. What goes back, and the last cleaning.
    ("in front of houses", _links.in_front_of_houses),
    ("short of a walkway", _links.short_of_a_walkway),
    ("crossing points", _links.at_crossing_points),
    ("sides that hold", _roundabouts.sides_that_hold),
    ("beside rings", _roundabouts.beside_rings),
    ("last cleaning", _links.last_cleaning),
    # I. With the network in one piece: what is not walked on after all, and what the crossings of the
    # map make useless.
    ("links of the rules", _crossings.links_of_the_rules),
    ("facing ends", _crossings.facing_ends),
    ("slip roads", _crossings.slip_roads),
    ("streets that stop", _crossings.streets_that_stop),
    ("islands", _crossings.islands),
    ("cycleways back", _crossings.cycleways_back),
    ("mark", Lines.mark),
    ("services with sidewalks", _cycleways.services_with_sidewalks),
    ("cycleways that join", _cycleways.cycleways_that_join),
    ("loose cycleways", _cycleways.loose_cycleways),
    ("areas over the crossing", _last.areas_over_the_crossing),
    ("short crossings", _crossings.short_crossings),
    ("between walkways", _crossings.between_walkways),
    ("last piece of a street", _crossings.last_piece_of_a_street),
    ("through the crossing", _crossings.through_the_crossing),
    # Two lines for one path once more, and what the roads that go leave to be joined.
    ("tie again", Lines.tie),
    ("middle cycleways", _cycleways.middle_cycleways),
    ("doubled by walkways", _cycleways.doubled_by_walkways),
    ("rings with arcades", _last.rings_with_arcades),
    ("close the ring", _last.close_the_ring),
    ("separate roads", _last.separate_roads),
    ("round the corner", _last.round_the_corner),
    ("tails beside", _last.tails_beside),
    ("streets that arrive", _last.streets_that_arrive),
    ("over to the corner", _last.over_to_the_corner),
    ("halfway over", _last.halfway_over),
    ("crossings that led there", _last.crossings_that_led_there),
    ("join again", _last.join_again),
    ("reconnecting nothing", _crossings.reconnecting_nothing),
    ("last stubs", _junctions.stubs),
    ("last cleaning again", _links.last_cleaning),
)


def clean(net: Lines) -> Lines:
    """Runs every step on ``net``, in place."""
    for _, step in STEPS:
        step(net)
    return net


def _in_metres(shapes: Any, crs: Any, like: Any) -> np.ndarray:
    """The geometries of a GeoDataFrame, a GeoSeries or one shape (in ``like``), in ``crs``."""
    if not isinstance(shapes, (gpd.GeoDataFrame, gpd.GeoSeries)):
        shapes = gpd.GeoSeries([shapes], crs=like)
    shapes = shapes.geometry[shapes.geometry.notna() & ~shapes.geometry.is_empty]
    if len(shapes) and crs is not None and shapes.crs is not None:
        shapes = shapes.to_crs(crs)
    return np.asarray(shapes.values, dtype=object)


def _ground_covered(lines: np.ndarray):
    """The ground the lines cover, less a margin: beyond it they may go on, and an end leads
    somewhere for all we know."""
    lines = lines[shapely.length(lines) > 0]
    xy = shapely.get_coordinates(shapely.segmentize(lines, DATA_CELL / 2))
    cells = np.unique(np.floor(xy / DATA_CELL).astype(int), axis=0) * DATA_CELL
    if not len(cells):
        return shapely.Polygon()
    ground = shapely.union_all(shapely.box(*cells.T, *(cells + DATA_CELL).T)).buffer(2 * DATA_CELL)
    ground = shapely.union_all([shapely.Polygon(p.exterior) for p in shapely.get_parts(ground)])
    return ground.buffer(-3 * DATA_CELL)


def finish(
    status: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    reach: float,
    crossings: gpd.GeoDataFrame | gpd.GeoSeries | None = None,
    area: Any = None,
    draw_sidewalks: bool = False,
) -> tuple[gpd.GeoDataFrame, np.ndarray]:
    """Stages D to I on the network the road rules leave (``status``,
    :func:`walkscape.from_osm.pedestrian_osm_status`): the table with the lines cut where they meet
    and the links added, and its geometries in metres. ``reach`` is the longest distance of a
    sidewalk from its road in the city; ``crossings``, ``area`` and ``draw_sidewalks`` are as
    given by the user."""
    projected = _projected(status)
    houses = shapely.make_valid(_in_metres(buildings, projected.crs, status.crs))
    houses = houses[np.isin(shapely.get_type_id(houses), (3, 6))]
    points = np.empty(0, dtype=object)
    if crossings is not None:
        if "crossing" in getattr(crossings, "columns", ()):
            crossings = crossings[crossings["crossing"].ne("no")]
        points = _in_metres(crossings, projected.crs, status.crs)
        points = points[shapely.get_type_id(points) == 0]
    lines = np.asarray(projected.geometry.values)
    ground = (
        _ground_covered(lines)
        if area is None
        else shapely.union_all(_in_metres(area, projected.crs, status.crs))
    )
    net = clean(Lines(projected, houses, points, reach, ground))
    if draw_sidewalks:
        _drawn.draw_sidewalks(net)
    return net.table(status)
