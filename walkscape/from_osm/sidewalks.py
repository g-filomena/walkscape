"""A walking-surface network from OSM: sidewalks and crossings, not road centrelines.

Where OSM maps a street's sidewalks as ways of their own (``highway=footway`` +
``footway=sidewalk``), the road centreline describes the same street a second
time, down the middle of the carriageway: a third, parallel route that nobody
walks. For pedestrian simulation and routing the sidewalks are the network.

`pedestrian_network_from_osm` downloads every OSM highway, building and marked crossing of an
area and builds that network, in order: the ways are cut at junctions; every road, walkable or
not, is grouped into streets and judged by the rules below; the pedestrian filter
(`walkscape.from_osm._osm.pedestrian_status`) keeps what is walkable; and a last stage cleans what
is left and joins what ends in nothing. Only a walkway the filter keeps can stand for a road's
sidewalk. The whole chain, and what wins over what, is in ``docs/osm_manual.md``.

The rules (`sidewalk_side_status`) in short:

**Line classes.** A *walkway* is a footway (not a crossing), pedestrian, path or
track, or a *hybrid cycleway* (``cycleway`` with ``foot=yes|designated``, or
``segregated=yes|no``, a way shared with walkers). A *sidewalk line* is a
``footway=sidewalk`` or a hybrid cycleway; any other walkway is *generic*. A plain
path (no ``footway=sidewalk``, ``foot=designated`` or ``bicycle=designated``) stays
in the network but is never a road's sidewalk. A plain cycleway (no ``foot``) is not
walkable and is removed, unless at both ends of its chain a pedestrian line
carries on in line with it (:data:`CYCLEWAY_CONTINUATION_MAX_ANGLE`; never with
``foot=no``) and none already runs along it (:data:`CYCLEWAY_DOUBLED_OFFSET`): it is
then a hybrid cycleway (``kept_by="continues_walkway"``). Two more plain cycleways are: one whose
own tags say it has a sidewalk (``kept_by="tagged_cycleway"``), and one that is the outer side of a
street with no walkway there (:func:`_outer_cycleways`, ``kept_by="outer_cycleway"``). A
walkway is beside a road only where the road's points fall alongside it, not
past its end (:data:`SIDEWALK_END_MARGIN`); a road in a tunnel sees only walkways
in a tunnel, a road on a bridge only walkways on a bridge; a walkway with a name
is never beside a road with another name.

**How far a sidewalk can be.** A sidewalk line, or any walkway on a side tagged
``separate``, is looked for up to :data:`SIDEWALK_MAX_OFFSET`. A generic walkway on a
side with a sidewalk on it (``yes``, ``both``, ``left``, ``right``) counts only as far
as nine in ten of the city's own sidewalks stand from their roads; on a side with no
tag only as far as half of them do, and only in a city that draws its sidewalks as
generic walkways. Both distances are read from the city (:func:`sidewalk_limits`),
with a fallback for one that draws too few.

**Streets.** Roads of the same name running side by side are one street: a boulevard, its
side roads, the two carriageways of a dual carriageway. The roads the pedestrian filter
left out (``foot=no``) take part; a busway, a driveway or a private service road never does,
nor a square (:data:`SQUARE_NAME_PATTERNS`). A road's place across its street is read from
the drawing alone, never from its class (:func:`_streets`): with others of the street on both
sides it is in the *middle*, with others on one side only it is an *outer* road::

    S - C - C - S      outer, middle, middle, outer
    S - C - S          outer, middle, outer
    C - C              outer, outer

A road that drifts away from the others or runs at an angle to them is not of the street. Two
roads with a walkway between them are not one street, unless it has a road in the middle
(S - F - C - C - S). Two roads with buildings between them never are, whatever their name: the
road behind the houses is not the street in front of them (:func:`_built_between`). So the
rules need the buildings of the area as well as its highways.

**Per road**, the first rule that applies decides:

1. *tunnel*: a road in a tunnel with no sidewalk tag of its own goes, unless it is a short one
   between two roads that stay (:data:`TUNNEL_SHORT_LENGTH`, ``kept_by="short_tunnel"``);
2. *tagged*: a road with a sidewalk tagged on a side (``yes``, ``both``,
   ``left``, ``right``, ``separate``, its own or carried along the same
   carriageway) goes when a walkway is drawn along every tagged side, or a
   parking aisle runs alongside it like a side road (:func:`_parking_sidewalks`;
   never one for customers only). Opposite a ``separate`` side with no tag on the other
   nothing is known of the other: the road goes only with a walkway drawn there too,
   or where that side faces another carriageway of the same street;
3. *main_carriageway*: a road in the middle of its street goes;
4. *side_road*: an outer road of a street with a road in the middle goes when a sidewalk
   line runs along its outer side (the inner side faces the rest of the street);
5. *dual_carriageway*: so does each of the two roads of a street with none in the middle;
6. *sides*: any other road goes when every side has a sidewalk line (or, with no tag,
   a generic walkway near enough) or is tagged ``no``, and at least one has a line;
7. *unevidenced*: with ``unevidenced_major="remove"`` (``secondary`` and up) or
   ``unevidenced_tertiary="remove"``, a road with no evidence at all (no tag, no
   sidewalk line) goes. By default it stays: people walk on it.

Then the short pieces of a street between two removed pieces of it go too, up to
:data:`STREET_GAP_MAX_LENGTH` in all (*between_removed*: in front of a side street's
mouth, where the sidewalk turns the corner, or in the middle of a crossing); and a
road whose end meets only removed lines goes, piece by piece, up to
:data:`STUB_MAX_LENGTH` (*stub*: the stretch of a side street that led only to a
carriageway that went). An end where a removed piece of the same street carries on
in line makes no stub if it is the tip of a longer stretch of the street that stays.

**Junctions.** A crossing drawn only up to a carriageway that went is carried on, straight
ahead, to the pedestrian line in front, no further than nine in ten of the city's
sidewalks stand from their roads (:func:`_unfinished_crossings`,
``kept_by="crossing_link"``). Then the roads in the middle of a junction go (*junction*,
:func:`_junction_roads`): those inside a closed ring of walkways and crossings, no wider than
a circle of :data:`JUNCTION_MAX_RADIUS`, with at least :data:`JUNCTION_MIN_CROSSINGS` pieces of
crossing in it and a node inside where :data:`JUNCTION_MIN_ROADS` pieces of road meet. A road
that stays, between two crossings that end on it, closes the ring too. A named street that
lies mostly inside with no walkway beside it stays, but not a square or a roundabout.

**Walked on both sides.** Last, a road that is still in the network goes when a drawn walkway of
any type, name or tag can be followed along it on both sides, from one end to the other
(*walked_sides*, :func:`_walked_sides`): before the houses and before any other road, no further
than 95 in 100 of the city's sidewalks stand from their roads, or along the houses, and not
drifting away. A sidewalk that stops short beside it is carried on, straight ahead, to the first
line in front (``kept_by="sidewalk_link"``); with nothing there, the road stays.

How far apart the roads of a street may be is read from the city
(:func:`carriageway_offset`), not fixed.

A removal must not cut part of the network off: the fewest, shortest lines go back
that join it again (:func:`_reconnect`, ``kept_by="reconnects"``). ``removed_by`` still
says which rule had taken it. A parking
aisle that stands for a tagged sidewalk, or a parking aisle or a service road with no type
and no access that is the outer road of a street with a road in the middle, stays in the
network (``kept_by``).

**Pedestrian areas** are walked round, along their outline. The edge of a hole in one
(a flower bed, a building), or an area on another level, goes when nothing reaches it
(*detached_outline*). A street-level area cut off from the network gets one short link
to the nearest line of it, if it crosses no other road (:func:`_link_areas`,
``kept_by="area_link"``). These links and the ends of the crossings carried on are the only
lines of the network that are not in OSM, with the last metres of the sidewalks beside a road
walked on both sides, and the missing ends of the sidewalks if ``fill_sidewalks`` is on
(:func:`_missing_sidewalks`, ``kept_by="sidewalk_fill"``), until the last stage adds its own.

**The last stage** works on the network the rules leave, a step at a time
(`walkscape.from_osm._cleaning`): of two lines for one path one stays; roads that go on only as
motorways, slip roads or long tunnels go; so do the rings of the roundabouts, with a way round in
their place; what is left in the junctions and the short dead ends go; what ends in nothing is
joined to the line in front, at a crossing first of all; and the crumbs joined to nothing go. Then the
crossings of the map are drawn from walkway to walkway, and the pieces of road they make useless go.
With ``draw_sidewalks``, the residential streets that have their sidewalks only in the tags give way,
at the very end, to a line on each side.

Every run reports what each step removed and kept and
what is left (``attrs["sidewalk_report"]``): the roads tagged ``separate`` that
survive, not only the centrelines removed.

Needs cityImage (`pip install walkscape[streets]`) for the download and the network.
"""

from __future__ import annotations

import copy
import heapq
import logging
import re
from collections import defaultdict
from collections.abc import Iterable
from types import SimpleNamespace
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

from ._osm import (
    AREA_WALKWAY_HIGHWAYS,
    EXCLUDED_ACCESS_VALUES,
    FOOT_NO_VALUES,
    OSM_YES_VALUES,
    PED_NO_EVIDENCE,
    PEDESTRIAN_OK_FOOT_VALUES,
    ROAD_HIGHWAYS,
    SEGREGATED_VALUES,
    WALKWAY_HIGHWAYS,
    _bearing_gap,
    _building_polygons,
    _first_token,
    _require_cityimage,
    buildings_from_osm,
    crossings_from_osm,
    highways_from_osm,
    pedestrian_status,
)

log = logging.getLogger(__name__)

# A walkway is drawn along a side when it runs parallel to the road (within ``SIDEWALK_MAX_ANGLE``
# degrees), on that side and within ``SIDEWALK_MAX_OFFSET`` metres, at ``SIDEWALK_MIN_COVERAGE``
# of the points taken every ``SIDEWALK_SAMPLE_STEP`` metres along it; at
# ``SIDEWALK_TAGGED_COVERAGE`` when the side is tagged ``separate``.
SIDEWALK_MAX_OFFSET = 25.0
SIDEWALK_MAX_ANGLE = 20.0
SIDEWALK_MIN_COVERAGE = 0.8
SIDEWALK_TAGGED_COVERAGE = 0.5
SIDEWALK_SAMPLE_STEP = 10.0
# A line is beside a point of a road only when the point's nearest place on it falls inside it,
# more than ``SIDEWALK_END_MARGIN`` metres from its ends: a walkway that starts past the
# junction, or the next piece of the same carriageway, only meets the road end to end.
SIDEWALK_END_MARGIN = 0.5
# How far a generic walkway (drawn, but not as ``footway=sidewalk``) can be from a road and still
# be its sidewalk is read from the city (:func:`sidewalk_limits`): the distances at which its
# ``footway=sidewalk`` lines stand from their roads. On a side with a sidewalk on it (``yes``,
# ``both``, ``left``, ``right``) the ``SIDEWALK_ATTACHED_PERCENTILE``; on a side with no tag the
# ``SIDEWALK_UNTAGGED_PERCENTILE``, and only in a city that draws its sidewalks as generic
# walkways, where they are all there is along ``SIDEWALK_GENERIC_MIN_SHARE`` of the sides tagged
# ``separate``. A ``separate`` side is looked at up to ``SIDEWALK_MAX_OFFSET`` (2026-12-23).
SIDEWALK_ATTACHED_PERCENTILE = 90
SIDEWALK_UNTAGGED_PERCENTILE = 50
SIDEWALK_WALKED_PERCENTILE = 95
SIDEWALK_GENERIC_MIN_SHARE = 0.10
# The city's own distances are used where a ``footway=sidewalk`` runs along at least
# ``SIDEWALK_LIMITS_MIN_SHARE`` of its road sides and ``SIDEWALK_LIMITS_MIN_KM`` in all; the
# fallbacks otherwise, the medians of seven cities (Turin, Milan, Barcelona, Lyon, Berlin,
# Krakow, Liverpool).
SIDEWALK_LIMITS_MIN_SHARE = 0.05
SIDEWALK_LIMITS_MIN_KM = 1.0
SIDEWALK_ATTACHED_FALLBACK = 10.4
SIDEWALK_UNTAGGED_FALLBACK = 5.8
SIDEWALK_WALKED_FALLBACK = 12.4
# How many points are measured in one go: a bound on memory, no effect on the result.
_BLOCK = 50_000
# The roads those distances are measured from.
SIDEWALK_LIMITS_HIGHWAYS = {
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "unclassified",
    "living_street",
}
SIDEWALK_LIMITS_STEP = 20.0
# Lines that count as a sidewalk beside a road; a cycleway counts when walking is allowed on it
# (``foot`` in ``SIDEWALK_CYCLEWAY_FOOT``, or ``segregated=yes|no``, a way shared with walkers).
SIDEWALK_HIGHWAYS = {"footway", "pedestrian", "path", "track"}
SIDEWALK_CYCLEWAY_FOOT = {"designated", "yes"}
# A road in a tunnel (``tunnel`` in ``TUNNEL_VALUES``) with no sidewalk tag of its own goes; with
# one, only lines in a tunnel can be its sidewalks, and only lines on a bridge for a road on a
# bridge. ``tunnel=building_passage`` (under a building, walked through) is ground level.
TUNNEL_VALUES = {"yes"}
LEVEL_GROUND, LEVEL_TUNNEL, LEVEL_BRIDGE = 0, 1, 2
# A tunnel up to this long in all, between two roads that stay, is an underpass: people walk it.
TUNNEL_SHORT_LENGTH = 60.0

# ``access=no`` or ``private`` is not read on these roads: there it is about vehicles, or left from
# a building site. ``foot=no`` always is.
ACCESS_UNREAD_HIGHWAYS = {
    f"{h}{link}" for h in ("primary", "secondary", "tertiary") for link in ("", "_link")
}
# A cycleway is the outer side of a street where, over ``OUTER_CYCLEWAY_SHARE`` of the points taken
# every ``OUTER_CYCLEWAY_STEP`` metres, a road runs beside it (:func:`_outer_cycleways`).
OUTER_CYCLEWAY_SHARE, OUTER_CYCLEWAY_STEP = 0.5, 8.0
# The roads it can be the side of.
OUTER_CYCLEWAY_ROADS = ROAD_HIGHWAYS - {"service", "busway", "construction", "raceway"}
# The ways whose name is their own, not the name of a street.
NAMELESS_HIGHWAYS = (WALKWAY_HIGHWAYS - {"pedestrian"}) | {"platform"}

# Two roads of the same name are one street when one has the other parallel beside it (within
# ``SIDEWALK_MAX_ANGLE``) and within the street's width over ``STREET_MIN_ALONGSIDE`` of its
# length: over half of the shorter one.
STREET_MIN_ALONGSIDE = 0.5
# The street's width is read from the city (:func:`carriageway_offset`). The distances between
# same-name roads side by side, looked for within ``STREET_SEARCH_RADIUS`` and binned every
# ``STREET_OFFSET_BIN`` metres by the length of road they hold, fall to a background past the
# street's width (the median of the outer third of the radius). The width is where the
# histogram, smoothed over three bins, first drops to ``STREET_BACKGROUND_FACTOR`` times the
# background after its peak. With less than ``STREET_MIN_EVIDENCE_KM`` of roads side by side,
# or no drop, it is ``STREET_FALLBACK_OFFSET``, with a warning.
STREET_SEARCH_RADIUS = 80.0
STREET_OFFSET_BIN = 2.0
STREET_BACKGROUND_FACTOR = 3.0
STREET_MIN_EVIDENCE_KM = 5.0
STREET_FALLBACK_OFFSET = 40.0
# A road that turns back on itself, more than ``TURN_BACK_MAX_ANGLE`` degrees within
# ``TURN_BACK_WINDOW`` metres (a U-turn closing a corso, an internal road zigzagging up a
# hill), is in no street group.
TURN_BACK_WINDOW = 50.0
TURN_BACK_MAX_ANGLE = 135.0
# Two road ends closer than ``NODE_TOLERANCE`` metres are one node. A road continues another in
# line at a node when the two leave it in opposite directions, within ``SIDEWALK_MAX_ANGLE``.
NODE_TOLERANCE = 0.5
# The pieces of a street between two removed pieces of it, continued in line by roads of its name
# and class, go too up to ``STREET_GAP_MAX_LENGTH`` metres in all (:func:`_short_gap`).
STREET_GAP_MAX_LENGTH = 40.0
# The report counts the removed roads whose ends are left further apart than
# max(DETOUR_RATIO * L, L + DETOUR_SLACK) (:func:`_detours`). They do not go back (2026-12-24).
DETOUR_RATIO = 1.5
DETOUR_SLACK = 50.0

# Never in a street: a busway, a driveway, a service road closed to the public (``access`` in
# ``EXCLUDED_ACCESS_VALUES`` without a ``foot`` that allows walking). A parking aisle can
# be the outer road of one; it then stays in the network, standing for the sidewalk beside it,
# unless a walkway is drawn along it.
SIDE_ROAD_EXCLUDED_HIGHWAYS = {"busway"}
SIDE_ROAD_EXCLUDED_SERVICES = {"driveway"}
PARKING_AISLE = "parking_aisle"
# A parking aisle for customers only is never the sidewalk of the road beside it (2026-12-23).
PARKING_SIDEWALK_EXCLUDED_ACCESS = {"customers"}
# Two roads side by side are not of one street when they drift apart at
# ``SIDE_ROAD_MAX_DIVERGENCE`` degrees or more (the spread of their distance over the length they
# share), or run at ``SIDE_ROAD_MAX_MEAN_ANGLE`` degrees or more to each other on average: an
# access road, a slip road. A parking aisle passes the same tests to stand for a sidewalk.
SIDE_ROAD_MAX_DIVERGENCE = 8.0
SIDE_ROAD_MAX_MEAN_ANGLE = 10.0
# Two roads of one name are not one street when a walkway runs between them over
# ``STREET_MAX_SEPARATED`` of the points where they are side by side, unless the street has a
# road in the middle (2026-12-13, 2026-12-23).
STREET_MAX_SEPARATED = 0.5
# Nor are they when a building stands between them over the same share of those points, whatever
# the street has in the middle. The straight line from one road to the other must run inside the
# building for more than ``BUILDING_MIN_CROSSED`` metres (2026-12-24).
BUILDING_MIN_CROSSED = 1.0
# A plain cycleway (no ``foot``) is walkable when, at both ends of its chain, a pedestrian line
# carries on in line with it, within ``CYCLEWAY_CONTINUATION_MAX_ANGLE`` degrees (2026-12-14);
# never with ``foot=no`` or a closed ``access``.
CYCLEWAY_CONTINUATION_MAX_ANGLE = 30.0
# Unless a pedestrian line already runs parallel to it within ``CYCLEWAY_DOUBLED_OFFSET`` metres
# over ``CYCLEWAY_DOUBLED_SHARE`` of its length: people walk on that one (2026-12-23).
CYCLEWAY_DOUBLED_OFFSET = 8.0
CYCLEWAY_DOUBLED_SHARE = 0.5
# A road whose end meets only removed lines (nothing of the network) goes too, piece by piece,
# up to ``STUB_MAX_LENGTH`` metres of each stub (2026-12-14): the stretch of a side street that
# led only to a carriageway that went. A removed piece of the road's own street that carries on in
# line, within ``STUB_CONTINUATION_MAX_ANGLE`` degrees, makes no stub (2026-12-22) where the road is
# the tip of a longer stretch of the street that stays, over ``STUB_MAX_LENGTH`` in all
# (2026-12-23).
STUB_MAX_LENGTH = 40.0
STUB_CONTINUATION_MAX_ANGLE = 30.0
# A crossing drawn only up to a carriageway (its end on a road, no other line of the network
# there) carries on to the pedestrian line in front (2026-12-23): straight on, turning by the
# degrees in ``CROSSING_TURNS`` at most, tried in that order, and no further than the city's
# sidewalks stand from their roads (``sidewalk_limits``, ``attached``).
CROSSING_TURNS = (0.0, 5.0, -5.0, 10.0, -10.0)
# ``fill_sidewalks`` (2026-12-24): a drawn sidewalk that stops short is carried on along its road
# where the road is one of ``FILL_HIGHWAYS`` and its tags say there is a sidewalk on that side
# (:func:`_missing_sidewalks`): up to ``FILL_MAX_LENGTH`` metres, onto pieces of the road that
# leave within ``FILL_MAX_ANGLE`` degrees of straight on, and joined to a walkway that passes
# within ``FILL_REACH`` metres.
FILL_HIGHWAYS = {"residential"}
FILL_MAX_LENGTH = 300.0
FILL_MAX_ANGLE = 30.0
FILL_REACH = 2.5
# A road walked on both sides goes, whatever its tags and the type or name of the walkways
# (:func:`_walked_sides`). On each side, every ``WALKED_STEP`` metres, the first walkway met going
# out from the road, before any building and any road parallel to it, no further than nearly all of
# the city's sidewalks stand from their roads (``sidewalk_limits``, ``walked``, the
# ``SIDEWALK_WALKED_PERCENTILE``); up to ``SIDEWALK_MAX_OFFSET`` for one that runs along the houses, with a front no more than
# ``WALKED_FRONT`` metres behind it, or under an arcade up to ``WALKED_ARCADE`` metres deep.
WALKED_STEP = 4.0
WALKED_FRONT = 5.0
WALKED_ARCADE = 6.0
# The walkway may be missing at an end of the road, where it turns the corner: as far as the city's
# sidewalks stand from their roads, or up to ``WALKED_CORNER`` metres where the end is reached on
# foot. A gap, there or in the middle, is walked round on other walkways in at most
# ``WALKED_ROUND`` times its length and ``WALKED_SLACK`` metres.
WALKED_CORNER = 35.0
WALKED_ROUND = 1.5
WALKED_SLACK = 15.0
# The middle of a junction: a closed ring of pedestrian lines no wider than a circle of
# ``JUNCTION_MAX_RADIUS`` metres, with at least ``JUNCTION_MIN_CROSSINGS`` pieces of crossing in
# it and, inside, a node where ``JUNCTION_MIN_ROADS`` pieces of road meet. The roads inside go
# (2026-12-23). A road of the network between two crossings that end on it closes the ring too.
JUNCTION_MAX_RADIUS = 30.0
JUNCTION_MIN_CROSSINGS = 4
JUNCTION_MIN_ROADS = 3
# A named street, no square and no roundabout, stays where at least ``JUNCTION_STREET_SHARE`` of
# it is inside the ring and a walkway runs beside less than ``JUNCTION_STREET_LINED`` of that
# (Via Santarosa). Its pieces no more than ``JUNCTION_STREET_GAP`` metres apart are one street.
JUNCTION_STREET_SHARE = 0.5
JUNCTION_STREET_LINED = 0.5
JUNCTION_STREET_GAP = 30.0
ROUNDABOUT_VALUES = {"roundabout", "circular"}
# Squares are never street groups: the roads around one are judged one by one. A square is
# recognised by its name (normalised, lower case); one regular expression per language.
SQUARE_NAME_PATTERNS = (
    r"^(piazza|piazzale|piazzetta|largo)\b",  # Italian
    r"^(place|placette|parvis)\b",  # French; "... Place" is an English street type
    r"^(plaza|plaça|placeta)\b",  # Spanish, Catalan
    r"^(plac|rynek)\b",  # Polish
    r"\b(square|plaza|circus)$",  # English, US
    r"\b(platz|markt)\b|(platz|markt)$",  # German, as a word or the end of a compound
)

# Values of ``side_left`` / ``side_right`` in :func:`sidewalk_side_status`.
SIDE_STATES = ("walkway", "no", "attached", "missing", "open")
# Values of ``removed_by``, in the order the rules apply (see the module docstring).
REMOVAL_STEPS = (
    "plain_cycleway",
    "tunnel",
    "tagged",
    "main_carriageway",
    "side_road",
    "dual_carriageway",
    "sides",
    "unevidenced",
    "between_removed",
    "walked_sides",
    "junction",
    "stub",
    "detached_outline",
    "doubled_line",
    "bridge",
    "underpass_ramp",
    "motor_only",
    "slip_road",
    "elevator",
    "roundabout",
    "walkway_stub",
    "crossing_to_nothing",
    "detached",
    "drawn_sidewalks",
    "middle_cycleway",
)
UNEVIDENCED_POLICIES = ("keep", "remove")
# Values of ``kept_by``: why a line is in the network that the rules or the filter would leave out.
# Lines of OSM first: ``side_road_parking``, a parking aisle that is a side road;
# ``side_road_service``, a service road with no type and no access that is one;
# ``parking_sidewalk``, a parking aisle standing for the tagged sidewalk of a road that went;
# ``continues_walkway``, a plain cycleway that carries walkways on in line at both ends;
# ``tagged_cycleway``, one with a sidewalk in its own tags; ``outer_cycleway``, one that is the outer
# side of a street; ``short_tunnel``, an underpass; ``reconnects``, a line put back because without
# it part of the network would be cut off; ``houses``, a road put back in front of houses with no
# other line; ``closes_ring``, a line that closes the way round a roundabout; ``reaches_walkway``,
# what takes a street or a cycleway to the walkway in front; ``joins_network``, a cycleway or a
# square that joins what is on both sides of it; ``last_piece``, the last piece of a street, with no
# other line to the road it ends on.
KEPT_AS_DRAWN = (
    "side_road_parking",
    "side_road_service",
    "parking_sidewalk",
    "continues_walkway",
    "tagged_cycleway",
    "outer_cycleway",
    "short_tunnel",
    "reconnects",
    "houses",
    "closes_ring",
    "reaches_walkway",
    "joins_network",
    "last_piece",
)
# Then the lines that are added (``docs/osm_manual.md``, sections 4.2, 6, 7.1 and 9): drawn lines
# carried on (``crossing_link``, ``sidewalk_link`` and, only with ``fill_sidewalks``,
# ``sidewalk_fill``) and links; last, only with ``draw_sidewalks``, what stands for the sidewalks
# that are only in the tags of a road (``drawn_sidewalk``, ``drawn_crossing``).
LINKS = (
    "crossing_link",
    "sidewalk_link",
    "sidewalk_fill",
    "area_link",
    "ring_link",
    "corner_link",
    "end_link",
    "road_link",
    "gap_link",
    "crossing_point_link",
    "drawn_sidewalk",
    "drawn_crossing",
)
KEPT_BY = KEPT_AS_DRAWN + LINKS

# Road classes from the most to the least important; ``*_link`` takes its parent's rank.
_ROAD_RANKS = {
    "motorway": 0,
    "trunk": 1,
    "primary": 2,
    "secondary": 3,
    "tertiary": 4,
    "unclassified": 5,
    "residential": 5,
    "living_street": 6,
    "service": 7,
}


def _road_rank(highway: Any) -> int:
    token = _first_token(highway) or ""
    return _ROAD_RANKS.get(token.removesuffix("_link"), len(_ROAD_RANKS))


def _name_key(value: Any) -> str | None:
    if isinstance(value, (list, tuple)):
        value = value[0] if len(value) else None
    if not isinstance(value, str):
        return None
    key = " ".join(value.split()).casefold()
    return key or None


def _sidewalk_sides(row: pd.Series | dict) -> tuple[str | None, str | None]:
    """Return what each side of a road has, from its ``sidewalk*`` tags.

    Each side is ``"separate"`` (mapped as its own way), ``"no"``, ``"attached"``
    (present, and drawn only by the road's own centreline) or ``None`` (unknown).
    ``sidewalk:left`` / ``sidewalk:right`` override ``sidewalk:both``, which
    overrides ``sidewalk``. ``sidewalk=right`` says the left has none;
    ``sidewalk:right=separate`` alone says nothing of the left (2026-12-23).
    """

    def side(value: Any) -> str | None:
        token = _first_token(value)
        if token == "separate":
            return "separate"
        if token in {"no", "none"}:
            return "no"
        if token in OSM_YES_VALUES:
            return "attached"
        return None

    left = right = None
    general = _first_token(row.get("sidewalk"))
    if general == "separate":
        left = right = "separate"
    elif general in {"no", "none"}:
        left = right = "no"
    elif general == "both" or general in OSM_YES_VALUES:
        left = right = "attached"
    elif general == "left":
        left, right = "attached", "no"
    elif general == "right":
        left, right = "no", "attached"
    both = side(row.get("sidewalk:both"))
    if both is not None:
        left = right = both
    left = side(row.get("sidewalk:left")) or left
    right = side(row.get("sidewalk:right")) or right
    return left, right


def _all_sides(features: gpd.GeoDataFrame) -> list[tuple[str | None, str | None]]:
    """:func:`_sidewalk_sides` of every row."""
    columns = [
        c for c in ("sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right") if c in features
    ]
    if not columns:
        return [(None, None)] * len(features)
    return [_sidewalk_sides(row) for row in pd.DataFrame(features[columns]).to_dict("records")]


def _tagged_separate(features: gpd.GeoDataFrame) -> np.ndarray:
    """True where any ``sidewalk*`` tag of a row says ``separate``."""
    columns = [
        c for c in ("sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right") if c in features
    ]
    result = np.zeros(len(features), dtype=bool)
    for column in columns:
        result |= np.array([_first_token(v) == "separate" for v in features[column]])
    return result


def _projected(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if gdf.crs is not None and gdf.crs.is_geographic:
        return gdf.to_crs(gdf.estimate_utm_crs())
    return gdf


def _tag(features: gpd.GeoDataFrame, column: str) -> list[str | None]:
    """The first token of ``column`` in every row, None where the column or the tag is missing."""
    if column not in features:
        return [None] * len(features)
    try:
        codes, values = pd.factorize(features[column])
    except TypeError:  # a list of values, on the edges of a simplified graph
        return [_first_token(v) for v in features[column]]
    tokens = [*(_first_token(v) for v in values), None]  # code -1, a missing value, is the last
    return [tokens[c] for c in codes]


def _hybrid_mask(features: gpd.GeoDataFrame) -> np.ndarray:
    """True for a cycleway walking is allowed on: ``foot`` in :data:`SIDEWALK_CYCLEWAY_FOOT`, or
    ``segregated=yes|no`` (tagged only on ways shared with walkers) without a ``foot=no``."""
    highways = _tag(features, "highway")
    foot = _tag(features, "foot")
    segregated = _tag(features, "segregated")
    return np.array(
        [
            h == "cycleway"
            and (
                f in SIDEWALK_CYCLEWAY_FOOT or (s in SEGREGATED_VALUES and f not in FOOT_NO_VALUES)
            )
            for h, f, s in zip(highways, foot, segregated, strict=True)
        ],
        dtype=bool,
    )


def _levels(features: gpd.GeoDataFrame) -> np.ndarray:
    """:data:`LEVEL_TUNNEL` for a line in a tunnel (:data:`TUNNEL_VALUES`), :data:`LEVEL_BRIDGE`
    for one on a bridge, :data:`LEVEL_GROUND` otherwise."""
    level = np.full(len(features), LEVEL_GROUND, dtype=int)
    level[[b is not None and b != "no" for b in _tag(features, "bridge")]] = LEVEL_BRIDGE
    level[[t in TUNNEL_VALUES for t in _tag(features, "tunnel")]] = LEVEL_TUNNEL
    return level


def _walkway_mask(features: gpd.GeoDataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(walkway, sidewalk line) masks over the rows of ``features``.

    A walkway is any of :data:`WALKWAY_HIGHWAYS`, a walking surface in its own right and not a
    road; what is neither (:data:`ROAD_HIGHWAYS`), such as a platform, goes with the walkways. A
    sidewalk line is a walkway that can stand for a road's sidewalk: one of
    :data:`SIDEWALK_HIGHWAYS`, or a hybrid cycleway (:func:`_hybrid_mask`), and never a
    ``footway=crossing``. A plain path (:func:`_plain_path_mask`) is one here, since it parts two
    roads like any other walkway, but it is never a road's sidewalk.
    """
    highways = [h or "" for h in _tag(features, "highway")]
    walkway = np.array([bool(h) and h not in ROAD_HIGHWAYS for h in highways], dtype=bool)
    footway = _tag(features, "footway")
    hybrid = _hybrid_mask(features)
    line = np.array(
        [
            (h in SIDEWALK_HIGHWAYS or y) and fw != "crossing"
            for h, y, fw in zip(highways, hybrid, footway, strict=True)
        ],
        dtype=bool,
    )
    return walkway, line


def _plain_path_mask(features: gpd.GeoDataFrame) -> np.ndarray:
    """True for a ``highway=path`` that nothing says is made for walkers along a road: no
    ``footway=sidewalk``, ``foot=designated`` or ``bicycle=designated``. It stays in the network,
    but it is no road's sidewalk (2026-12-23)."""
    return np.array(
        [
            h == "path" and fw != "sidewalk" and f != "designated" and b != "designated"
            for h, fw, f, b in zip(
                _tag(features, "highway"),
                _tag(features, "footway"),
                _tag(features, "foot"),
                _tag(features, "bicycle"),
                strict=True,
            )
        ],
        dtype=bool,
    )


def _line_classes(features: gpd.GeoDataFrame) -> dict[str, np.ndarray]:
    """The line classes of the rules, as masks over the rows of ``features``.

    ``walkway`` (not a road), ``line`` (a walkway that can stand for a sidewalk: a footway that
    is not a crossing, pedestrian, path, track, or a hybrid cycleway), ``sidewalk_line``
    (``footway=sidewalk``, or a hybrid cycleway: evidence on an untagged road), ``generic`` (a
    ``line`` that is neither a sidewalk line nor a plain path) and ``plain_cycleway`` (a cycleway
    walking is not allowed on).
    """
    walkway, line = _walkway_mask(features)
    footway = _tag(features, "footway")
    cycleway = np.array([h == "cycleway" for h in _tag(features, "highway")], dtype=bool)
    hybrid = _hybrid_mask(features)
    sidewalk_line = (line & np.array([fw == "sidewalk" for fw in footway], dtype=bool)) | hybrid
    return {
        "walkway": walkway,
        "line": line,
        "sidewalk_line": sidewalk_line,
        "generic": line & ~sidewalk_line & ~_plain_path_mask(features),
        "plain_cycleway": cycleway & ~hybrid,
    }


def _tangents(lines: np.ndarray, at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Direction of each line at distance ``at`` along it, over two metres."""
    length = shapely.length(lines)
    ahead = shapely.line_interpolate_point(lines, np.minimum(at + 1.0, length))
    behind = shapely.line_interpolate_point(lines, np.maximum(at - 1.0, 0.0))
    return (
        shapely.get_x(ahead) - shapely.get_x(behind),
        shapely.get_y(ahead) - shapely.get_y(behind),
    )


def _samples(line, step: float) -> np.ndarray:
    count = max(3, int(line.length // step))
    return (np.arange(count) + 0.5) * line.length / count


def _sampled(
    lines: np.ndarray, step: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Points every ``step`` metres along each line (at least three), each in the middle of its
    stretch: how many on each line, and for each point its line, its number on the line and how
    far along it is."""
    length = shapely.length(lines)
    counts = np.maximum(3, (length // step).astype(int))
    of = np.repeat(np.arange(len(lines)), counts)
    k = np.arange(len(of)) - np.repeat(np.cumsum(counts) - counts, counts)
    return counts, of, k, (k + 0.5) * length[of] / counts[of]


def _beside(
    lines: np.ndarray,
    measured: Iterable[int],
    targets: np.ndarray,
    max_offset: float,
    max_angle: float,
    step: float,
    names: np.ndarray | None = None,
    target_names: np.ndarray | None = None,
) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """How far the nearest parallel target is on the left and on the right of each measured line.

    Points are taken every ``step`` metres along the line (at least three). For each, on each
    side, the distance to the nearest target that lies on that side within ``max_offset`` and
    runs parallel to the line there, within ``max_angle`` degrees, with the point's nearest place
    on the target inside it (:data:`SIDEWALK_END_MARGIN`): a target that starts past the
    junction, beyond the end of the line, is not beside it. Infinite where there is none. Left
    and right follow the line's direction. Returns ``{line: (left, right)}``, one distance per
    point (:func:`_share` turns them into the share of the line covered).

    With ``names`` (by line) and ``target_names`` (by target), a named target is never beside a
    line with another name (2026-12-14): Via Monferrato is no sidewalk of Corso Casale. A
    target or a line without a name is not held back.
    """
    lines = np.asarray(lines, dtype=object)
    rows = np.array(
        [
            i
            for i in measured
            if lines[i] is not None
            and lines[i].geom_type == "LineString"
            and lines[i].length >= 1.0
        ],
        dtype=int,
    )
    if not len(rows):
        return {}
    counts, of, _, at = _sampled(lines[rows], step)
    dist = np.full((2, len(of)), np.inf)
    if len(targets):
        own = lines[rows][of]
        points = shapely.line_interpolate_point(own, at)
        tx, ty = _tangents(own, at)
        tree, target_length = shapely.STRtree(targets), shapely.length(targets)
        name = target_name = None
        if names is not None and target_names is not None:
            codes = pd.factorize(np.concatenate([names[rows], target_names]))[0]
            name, target_name = codes[: len(rows)][of], codes[len(rows) :]
        for start in range(0, len(of), _BLOCK):
            p, w = tree.query(
                points[start : start + _BLOCK], predicate="dwithin", distance=max_offset
            )
            p = p + start
            if name is not None:
                same = (name[p] < 0) | (target_name[w] < 0) | (name[p] == target_name[w])
                p, w = p[same], w[same]
            along = shapely.line_locate_point(targets[w], points[p])
            inside = (along > SIDEWALK_END_MARGIN) & (
                along < target_length[w] - SIDEWALK_END_MARGIN
            )
            p, w, along = p[inside], w[inside], along[inside]
            nearest = shapely.line_interpolate_point(targets[w], along)
            ux, uy = _tangents(targets[w], along)
            parallel = (
                _bearing_gap(
                    np.degrees(np.arctan2(ty[p], tx[p])) % 180.0,
                    np.degrees(np.arctan2(uy, ux)) % 180.0,
                )
                <= max_angle
            )
            p, nearest = p[parallel], nearest[parallel]
            far = shapely.distance(points[p], nearest)
            # Positive on the left of the line's direction.
            cross = tx[p] * (shapely.get_y(nearest) - shapely.get_y(points[p])) - ty[p] * (
                shapely.get_x(nearest) - shapely.get_x(points[p])
            )
            np.minimum.at(dist[0], p[cross > 0], far[cross > 0])
            np.minimum.at(dist[1], p[cross < 0], far[cross < 0])
    ends = np.cumsum(counts)
    return {
        int(i): (dist[0, e - c : e], dist[1, e - c : e])
        for i, e, c in zip(rows, ends, counts, strict=True)
    }


def _beside_by_level(
    lines: np.ndarray,
    measured: np.ndarray,
    targets: np.ndarray,
    level: np.ndarray,
    max_offset: float = SIDEWALK_MAX_OFFSET,
    max_angle: float = SIDEWALK_MAX_ANGLE,
    step: float = SIDEWALK_SAMPLE_STEP,
    names: np.ndarray | None = None,
) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """:func:`_beside` with ``targets`` given as indices into ``lines``: a line in a tunnel looks
    only at targets in a tunnel, a line on a bridge only at targets on a bridge (``level``,
    :func:`_levels`); a line on the ground at every target. ``names`` (normalised, by line, None
    for none) keeps a named target from standing beside a line of another name."""
    out: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    measured = np.asarray(measured, dtype=int)
    targets = np.asarray(targets, dtype=int)
    for lv in np.unique(level[measured]):
        group = measured[level[measured] == lv]
        usable = targets if lv == LEVEL_GROUND else targets[level[targets] == lv]
        out.update(
            _beside(
                lines,
                group,
                lines[usable],
                max_offset,
                max_angle,
                step,
                names,
                None if names is None else names[usable],
            )
        )
    return out


def _share(
    n: int, *near: tuple[dict[int, tuple[np.ndarray, np.ndarray]], np.ndarray | float]
) -> tuple[np.ndarray, np.ndarray]:
    """Share of each of ``n`` lines covered on its left and on its right (NaN where not measured).

    Each of ``near`` is the distances of :func:`_beside` to one kind of target and how near that
    kind has to be: one limit, or one per line and side (an ``(n, 2)`` array). A point is covered
    when any kind is within its limit."""
    out = np.full((n, 2), np.nan)
    limits = [np.broadcast_to(np.asarray(limit, dtype=float), (n, 2)) for _, limit in near]
    for i in near[0][0]:
        for side in (0, 1):
            covered = np.zeros(len(near[0][0][i][side]), dtype=bool)
            for (dist, _), limit in zip(near, limits, strict=True):
                covered |= dist[i][side] <= limit[i, side]
            out[i, side] = covered.mean()
    return out[:, 0], out[:, 1]


def sidewalk_coverage(
    edges_gdf: gpd.GeoDataFrame,
    roads: Iterable[bool] | None = None,
    max_offset: float = SIDEWALK_MAX_OFFSET,
    max_angle: float = SIDEWALK_MAX_ANGLE,
    step: float = SIDEWALK_SAMPLE_STEP,
) -> pd.DataFrame:
    """Return the share of each road's length with a sidewalk line drawn on its left and right.

    Points are taken every ``step`` metres along the road (at least three). A
    point is covered on a side when a sidewalk line (one of
    :data:`SIDEWALK_HIGHWAYS`, or a cycleway with ``foot`` in
    :data:`SIDEWALK_CYCLEWAY_FOOT`, never a ``footway=crossing`` nor a plain
    path) lies on that side within ``max_offset`` and runs parallel to the road there, within
    ``max_angle`` degrees. Left and right follow the line's direction, as OSM's
    ``sidewalk:left`` / ``sidewalk:right``. Tags are not read.

    Parameters
    ----------
    edges_gdf
        Lines with a ``highway`` column and, where present, ``footway`` and
        ``foot``. A geographic CRS is projected to the local UTM zone.
    roads
        Which rows to measure, aligned with ``edges_gdf``; by default every
        row that is not a walkway.

    Returns
    -------
    pandas.DataFrame
        Indexed like ``edges_gdf``, with ``sidewalk_left`` and
        ``sidewalk_right`` in [0, 1], NaN on the rows not measured.
    """
    result = pd.DataFrame(
        np.nan, index=edges_gdf.index, columns=["sidewalk_left", "sidewalk_right"]
    )
    if edges_gdf.empty:
        return result
    walkway, line = _walkway_mask(edges_gdf)
    line = line & ~_plain_path_mask(edges_gdf)
    measured = np.flatnonzero(~walkway if roads is None else np.asarray(list(roads), dtype=bool))
    geometries = shapely.line_merge(np.asarray(_projected(edges_gdf).geometry.values))
    near = _beside_by_level(
        geometries, measured, np.flatnonzero(line), _levels(edges_gdf), max_offset, max_angle, step
    )
    left, right = _share(len(edges_gdf), (near, max_offset))
    result["sidewalk_left"] = left
    result["sidewalk_right"] = right
    return result


# ── how far a sidewalk is from its road ────────────────────────────────────────
def _limits_from(
    lines: np.ndarray,
    highways: list[str | None],
    sides: dict[int, tuple],
    sidewalk: np.ndarray,
    generic: np.ndarray,
) -> dict:
    """:func:`sidewalk_limits`, from the projected lines, their ``highway``, what the tags say of
    each side of the roads (``{row: (left, right)}``) and the masks of the sidewalk lines and of
    the generic walkways."""
    result = {
        "attached": SIDEWALK_ATTACHED_FALLBACK,
        "untagged": None,
        "walked": SIDEWALK_WALKED_FALLBACK,
        "method": "fallback",
        "km": 0.0,
        "share": 0.0,
        "generic_share": 0.0,
    }
    ok = np.array([g is not None and g.geom_type == "LineString" for g in lines], dtype=bool)
    kind = np.array([h or "" for h in highways], dtype=object)
    length = np.where(ok, shapely.length(lines), 0.0)
    rows = np.flatnonzero(ok & np.isin(kind, list(SIDEWALK_LIMITS_HIGHWAYS)) & (length >= 10.0))
    if not len(rows):
        return result
    count = np.clip((length[rows] // SIDEWALK_LIMITS_STEP).astype(int), 1, 60)
    of = np.repeat(np.arange(len(rows)), count)
    k = np.concatenate([np.arange(c) for c in count])
    at = (k + 0.5) * length[rows][of] / count[of]
    road = lines[rows][of]
    points = shapely.line_interpolate_point(road, at)
    tx, ty = _tangents(road, at)
    norm = np.hypot(tx, ty)
    norm[norm == 0] = 1.0
    tx, ty = tx / norm, ty / norm
    x, y = shapely.get_x(points), shapely.get_y(points)
    blocks = np.flatnonzero(ok & np.isin(kind, list(ROAD_HIGHWAYS)))

    def first(rays, targets, own=None):
        """Distance along each ray to the first target it crosses."""
        out = np.full(len(rays), np.inf)
        if not len(targets):
            return out
        r, t = shapely.STRtree(lines[targets]).query(rays, predicate="intersects")
        t = targets[t]
        if own is not None:
            r, t = r[own[r] != t], t[own[r] != t]
        d = shapely.distance(points[r], shapely.intersection(rays[r], lines[t]))
        np.minimum.at(out, r[d > 0.3], d[d > 0.3])
        return out

    frames = []
    for side, sign in ((0, 1.0), (1, -1.0)):
        reach = np.stack(
            [x - sign * ty * SIDEWALK_MAX_OFFSET, y + sign * tx * SIDEWALK_MAX_OFFSET], axis=1
        )
        rays = shapely.linestrings(np.stack([np.stack([x, y], axis=1), reach], axis=1))
        # A line beyond the next road is that road's.
        next_road = first(rays, blocks, rows[of])
        frames.append(
            pd.DataFrame(
                {
                    "tag": [sides.get(int(rows[j]), (None, None))[side] for j in of],
                    "sidewalk": first(rays, np.flatnonzero(sidewalk & ok)),
                    "generic": first(rays, np.flatnonzero(generic & ok)),
                    "road": next_road,
                    "w": length[rows][of] / count[of] / 1000,
                }
            )
        )
    seen = pd.concat(frames, ignore_index=True)
    near = seen["sidewalk"].where(seen["sidewalk"] < seen["road"], np.inf)
    other = seen["generic"].where(seen["generic"] < seen["road"], np.inf)
    drawn = np.isfinite(near)
    km, total = float(seen["w"][drawn].sum()), float(seen["w"].sum())
    separate = seen["tag"].eq("separate")
    separate_km = float(seen["w"][separate].sum())
    only_generic = float(seen["w"][separate & np.isfinite(other) & (other < near)].sum())
    result.update(
        km=round(km, 1),
        share=round(km / total, 3),
        generic_share=round(only_generic / separate_km, 3) if separate_km else 0.0,
    )
    untagged = SIDEWALK_UNTAGGED_FALLBACK
    if km >= SIDEWALK_LIMITS_MIN_KM and km / total >= SIDEWALK_LIMITS_MIN_SHARE:
        attached, untagged, walked = (
            float(np.percentile(near[drawn], q))
            for q in (
                SIDEWALK_ATTACHED_PERCENTILE,
                SIDEWALK_UNTAGGED_PERCENTILE,
                SIDEWALK_WALKED_PERCENTILE,
            )
        )
        result.update(attached=round(attached, 1), walked=round(walked, 1), method="city")
    else:
        log.warning(
            "sidewalk limits: a sidewalk drawn along %.1f km of road sides (%.1f %%); using %s m",
            km,
            100 * km / total,
            SIDEWALK_ATTACHED_FALLBACK,
        )
    if (
        separate_km >= SIDEWALK_LIMITS_MIN_KM
        and only_generic / separate_km >= SIDEWALK_GENERIC_MIN_SHARE
    ):
        result["untagged"] = round(untagged, 1)
    return result


def sidewalk_limits(features: gpd.GeoDataFrame) -> dict:
    """How far a generic walkway can be from a road and still be its sidewalk, read from the city.

    From points every :data:`SIDEWALK_LIMITS_STEP` metres along its roads
    (:data:`SIDEWALK_LIMITS_HIGHWAYS`), looking square to the road on each side up to
    :data:`SIDEWALK_MAX_OFFSET` or the next road: how far the first ``footway=sidewalk`` (or
    hybrid cycleway) is.

    Returns ``{"attached", "untagged", "walked", "method", "km", "share", "generic_share"}``: the limit on a
    side with a sidewalk tagged on the road (:data:`SIDEWALK_ATTACHED_PERCENTILE`) and on a side
    with no tag (:data:`SIDEWALK_UNTAGGED_PERCENTILE`; None where the city does not draw its
    sidewalks as generic walkways, :data:`SIDEWALK_GENERIC_MIN_SHARE`), the limit for a road walked
    on both sides (:data:`SIDEWALK_WALKED_PERCENTILE`, :func:`_walked_sides`), ``"city"`` or
    ``"fallback"``, the km of road sides with a sidewalk drawn along them and their share, and the
    share of the ``separate`` sides with only a generic walkway.
    """
    lines = shapely.line_merge(np.asarray(_projected(features).geometry.values))
    classes = _line_classes(features)
    return _limits_from(
        lines,
        _tag(features, "highway"),
        dict(enumerate(_all_sides(features))),
        classes["sidewalk_line"],
        classes["generic"],
    )


# ── the roads of a street ──────────────────────────────────────────────────────
class _Roads:
    """The roads of ``features`` and of ``carriageways`` in one array, with their nodes.

    Road ``k`` is row ``rows[k]`` of ``features``, or -1 for a road of ``carriageways``.
    """

    def __init__(self, features: gpd.GeoDataFrame, carriageways: gpd.GeoDataFrame | None) -> None:
        walkway, _ = _walkway_mask(features)
        rows = list(np.flatnonzero(~walkway))
        frames = [features.iloc[rows]]
        if carriageways is not None and not carriageways.empty:
            other = carriageways[carriageways.geometry.notna()]
            if other.crs is not None and features.crs is not None:
                other = other.to_crs(features.crs)
            other = other[~_walkway_mask(other)[0]]
            frames.append(other)
            rows += [-1] * len(other)
        self.rows = np.asarray(rows, dtype=int)
        lines, names, highways, service, access, foot = [], [], [], [], [], []
        levels = []
        for frame in frames:
            lines += list(shapely.line_merge(np.asarray(frame.geometry.values)))
            names += list(frame["name"]) if "name" in frame else [None] * len(frame)
            highways += list(frame["highway"])
            service += _tag(frame, "service")
            access += _tag(frame, "access")
            foot += _tag(frame, "foot")
            levels += list(_levels(frame))
        self.level = np.asarray(levels, dtype=int)
        tokens = [_first_token(h) or "" for h in highways]
        closed = [
            a in EXCLUDED_ACCESS_VALUES and f not in PEDESTRIAN_OK_FOOT_VALUES
            for a, f in zip(access, foot, strict=True)
        ]
        # A parking aisle open to the public; and what can be a side road (see
        # SIDE_ROAD_EXCLUDED_HIGHWAYS).
        self.parking = np.array(
            [
                h == "service" and s == PARKING_AISLE and not c
                for h, s, c in zip(tokens, service, closed, strict=True)
            ],
            dtype=bool,
        )
        self.parking_sidewalk = self.parking & np.array(
            [a not in PARKING_SIDEWALK_EXCLUDED_ACCESS for a in access], dtype=bool
        )
        # A service road with no type and no access: left out by the filter, but a side road
        # like any other, and then in the network (2026-12-14).
        self.plain_service = np.array(
            [
                h == "service" and s is None and a is None
                for h, s, a in zip(tokens, service, access, strict=True)
            ],
            dtype=bool,
        )
        self.side_ok = np.array(
            [
                h not in SIDE_ROAD_EXCLUDED_HIGHWAYS
                and not (h == "service" and (s in SIDE_ROAD_EXCLUDED_SERVICES or c))
                for h, s, c in zip(tokens, service, closed, strict=True)
            ],
            dtype=bool,
        )
        self.valid = np.array(
            [g is not None and g.geom_type == "LineString" and g.length > 0 for g in lines],
            dtype=bool,
        )
        stand_in = shapely.LineString([(0, 0), (1, 0)])
        self.lines = np.empty(len(lines), dtype=object)
        self.lines[:] = [g if ok else stand_in for g, ok in zip(lines, self.valid, strict=True)]
        self.length = np.where(self.valid, shapely.length(self.lines), 0.0)
        self.rank = np.array([_road_rank(h) for h in highways], dtype=int)
        self.key = np.array([_name_key(v) for v in names], dtype=object)
        self.inherited = np.zeros(len(lines), dtype=bool)
        self._nodes()
        self._inherit_names()

    def __len__(self) -> int:
        return len(self.lines)

    def _nodes(self) -> None:
        """Node ids of both ends, and the direction each road leaves each end in (degrees)."""
        n = len(self.lines)
        first, last = shapely.get_point(self.lines, 0), shapely.get_point(self.lines, -1)
        reach = np.minimum(SIDEWALK_SAMPLE_STEP, self.length / 2)
        inner_a = shapely.line_interpolate_point(self.lines, reach)
        inner_b = shapely.line_interpolate_point(self.lines, self.length - reach)

        def leave(end, inner):
            return (
                np.degrees(
                    np.arctan2(
                        shapely.get_y(inner) - shapely.get_y(end),
                        shapely.get_x(inner) - shapely.get_x(end),
                    )
                )
                % 360.0
            )

        self.leave = np.stack([leave(first, inner_a), leave(last, inner_b)], axis=1)
        ends = np.concatenate([first, last])
        a, b = shapely.STRtree(ends).query(ends, predicate="dwithin", distance=NODE_TOLERANCE)
        graph = nx.Graph()
        graph.add_nodes_from(range(2 * n))
        graph.add_edges_from(zip(a[a < b], b[a < b], strict=True))
        node = np.empty(2 * n, dtype=int)
        for k, members in enumerate(nx.connected_components(graph)):
            node[list(members)] = k
        self.node = np.stack([node[:n], node[n:]], axis=1)
        self.node[~self.valid] = -1
        self.at: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for k in np.flatnonzero(self.valid):
            for end in (0, 1):
                self.at[int(self.node[k, end])].append((int(k), end))

    def in_line(self, k: int, end: int) -> list[int]:
        """The roads that continue road ``k`` in line beyond its end ``end``."""
        out = []
        for j, other_end in self.at.get(int(self.node[k, end]), []):
            if j == k:
                continue
            gap = abs(((self.leave[k, end] - self.leave[j, other_end]) % 360.0) - 180.0)
            if gap <= SIDEWALK_MAX_ANGLE:
                out.append(j)
        return out

    def _inherit_names(self) -> None:
        """An unnamed road takes the name of the roads of its class it continues in line, where
        they are of one name. Repeated, so a run of unnamed pieces takes it too."""
        for _ in range(5):
            changed = False
            for k in np.flatnonzero(
                self.valid & np.array([v is None for v in self.key], dtype=bool)
            ):
                names = {
                    self.key[j]
                    for end in (0, 1)
                    for j in self.in_line(k, end)
                    if self.key[j] is not None and self.rank[j] == self.rank[k]
                }
                if len(names) == 1:
                    self.key[k] = names.pop()
                    self.inherited[k] = True
                    changed = True
            if not changed:
                break

    def continuation(self, k: int, end: int) -> int | None:
        """The one road of the same street and class that continues ``k`` in line beyond
        ``end``; None where there is none, or more than one (carriageways splitting)."""
        same = [
            j
            for j in self.in_line(k, end)
            if self.key[j] == self.key[k] and self.rank[j] == self.rank[k]
        ]
        return same[0] if len(same) == 1 else None


def _turn_back(line, window: float = TURN_BACK_WINDOW, step: float = 2.0) -> float:
    """The largest change of direction along a line within ``window`` metres, in degrees."""
    line = line.simplify(1.0)
    if line.length < 2 * step:
        return 0.0
    at = np.arange(0.0, line.length, step)
    tx, ty = _tangents(np.full(len(at), line, dtype=object), at)
    heading = np.arctan2(ty, tx)
    best = 0.0
    for lag in range(1, min(int(window / step), len(at) - 1) + 1):
        turn = np.abs((heading[lag:] - heading[:-lag] + np.pi) % (2 * np.pi) - np.pi)
        best = max(best, float(turn.max()))
    return float(np.degrees(best))


def _alongside(roads: _Roads, radius: float) -> tuple[pd.DataFrame, np.ndarray]:
    """Every point along a named road with a road of the same name parallel beside it.

    Points are taken every :data:`SIDEWALK_SAMPLE_STEP` metres (at least three). A point counts
    for road ``j`` when ``j`` runs parallel to the road there (within
    :data:`SIDEWALK_MAX_ANGLE`), within ``radius``, and the point's nearest place on ``j`` falls
    inside it, not at one of its ends: the next piece of the same carriageway, which only meets
    the road end to end, is not beside it. Returns the points (``i``, ``j``, ``p``, ``dist``, and
    ``gap``, the angle between the two) and the number of points taken on each road.
    """
    columns = ("i", "j", "p", "dist", "gap", "px", "py", "qx", "qy")
    named = np.flatnonzero(roads.valid & np.array([v is not None for v in roads.key], dtype=bool))
    counts = np.zeros(len(roads), dtype=int)
    frames = [
        pd.DataFrame({c: pd.Series(dtype=int if c in ("i", "j", "p") else float) for c in columns})
    ]
    if len(named):
        lines = roads.lines[named]
        taken, of, number, at = _sampled(lines, SIDEWALK_SAMPLE_STEP)
        counts[named] = taken
        name = pd.factorize(roads.key[named])[0]
        # The roads of one name near each other, then the points of the first beside the second.
        a, b = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=radius)
        same = (name[a] == name[b]) & (a != b)
        a, b = a[same], b[same]
        order = np.lexsort((b, a))
        a, b = a[order], b[order]
        first = np.cumsum(taken) - taken
        points = shapely.line_interpolate_point(lines[of], at)
        tx, ty = _tangents(lines[of], at)
        for start in range(0, len(a), _BLOCK):
            pair_a, pair_b = a[start : start + _BLOCK], b[start : start + _BLOCK]
            times = taken[pair_a]
            step = np.arange(times.sum()) - np.repeat(np.cumsum(times) - times, times)
            p, w = np.repeat(first[pair_a], times) + step, np.repeat(pair_b, times)
            near = shapely.dwithin(points[p], lines[w], radius)
            p, w = p[near], w[near]
            along = shapely.line_locate_point(lines[w], points[p])
            inside = (along > SIDEWALK_END_MARGIN) & (
                along < roads.length[named[w]] - SIDEWALK_END_MARGIN
            )
            p, w, along = p[inside], w[inside], along[inside]
            ux, uy = _tangents(lines[w], along)
            gap = _bearing_gap(
                np.degrees(np.arctan2(ty[p], tx[p])) % 180.0, np.degrees(np.arctan2(uy, ux)) % 180.0
            )
            parallel = gap <= SIDEWALK_MAX_ANGLE
            p, w, along, gap = p[parallel], w[parallel], along[parallel], gap[parallel]
            nearest = shapely.line_interpolate_point(lines[w], along)
            frames.append(
                pd.DataFrame(
                    {
                        "i": named[of[p]],
                        "j": named[w],
                        "p": number[p],
                        "dist": shapely.distance(points[p], nearest),
                        "gap": gap,
                        "px": shapely.get_x(points[p]),
                        "py": shapely.get_y(points[p]),
                        "qx": shapely.get_x(nearest),
                        "qy": shapely.get_y(nearest),
                    }
                )
            )
    found = pd.concat([f for f in frames if len(f)] or frames[:1], ignore_index=True)
    return found.sort_values(["i", "p", "j"], kind="stable", ignore_index=True), counts


def _on_the_left(roads: _Roads, near: pd.DataFrame, counts: np.ndarray) -> np.ndarray:
    """Whether the other road is on the left of the road's direction, at each row of ``near``."""
    i, p = near["i"].to_numpy(dtype=int), near["p"].to_numpy(dtype=int)
    tx, ty = _tangents(roads.lines[i], (p + 0.5) * roads.length[i] / counts[i])
    return (
        tx * (near["qy"] - near["py"]).to_numpy() - ty * (near["qx"] - near["px"]).to_numpy()
    ) > 0


def _street_beside(
    roads: _Roads, points: pd.DataFrame, counts: np.ndarray, offset: float
) -> np.ndarray:
    """Share of each road with another road of its street on its left and on its right, within
    ``offset`` (an ``(n, 2)`` array). ``points`` and ``counts`` come from :func:`_alongside`; a
    driveway, a busway or a closed service road (:attr:`_Roads.side_ok`) does not count."""
    out = np.zeros((len(roads), 2))
    near = points[
        (points["dist"] <= offset).to_numpy() & roads.side_ok[points["j"].to_numpy(dtype=int)]
    ]
    if near.empty:
        return out
    i, p = near["i"].to_numpy(dtype=int), near["p"].to_numpy(dtype=int)
    left = _on_the_left(roads, near, counts)
    for side, there in ((0, left), (1, ~left)):
        seen = np.unique(np.column_stack([i[there], p[there]]), axis=0)
        out[:, side] = np.bincount(seen[:, 0], minlength=len(roads)) / np.maximum(counts, 1)
    return out


def _offset_from(
    points: pd.DataFrame,
    counts: np.ndarray,
    lengths: np.ndarray,
    radius: float = STREET_SEARCH_RADIUS,
) -> dict:
    """How far apart the roads of a street are, from the same-name roads side by side."""
    bins = np.arange(0.0, radius + STREET_OFFSET_BIN, STREET_OFFSET_BIN)
    result = {
        "value": STREET_FALLBACK_OFFSET,
        "method": "fallback",
        "bins": bins.tolist(),
        "km": [0.0] * (len(bins) - 1),
    }
    pairs = points.groupby(["i", "j"]).agg(n=("p", "nunique"), dist=("dist", "median"))
    i = pairs.index.get_level_values("i").to_numpy()
    share = pairs["n"].to_numpy() / np.maximum(counts[i], 1)
    keep = share >= STREET_MIN_ALONGSIDE
    km, _ = np.histogram(
        pairs["dist"].to_numpy()[keep], bins=bins, weights=lengths[i[keep]] * share[keep] / 1000
    )
    result["km"] = km.round(2).tolist()
    smooth = np.convolve(km, np.ones(3) / 3, mode="same")
    outer = bins[:-1] >= radius * 2 / 3
    background = float(np.median(smooth[outer]))
    peak = int(np.argmax(smooth))
    drop = [
        k
        for k in range(peak + 1, len(smooth))
        if not outer[k] and smooth[k] <= STREET_BACKGROUND_FACTOR * background
    ]
    if km.sum() < STREET_MIN_EVIDENCE_KM or not drop:
        log.warning(
            "street width: %.1f km of same-name roads side by side%s; using %s m",
            km.sum(),
            "" if drop else ", no drop to background",
            STREET_FALLBACK_OFFSET,
        )
        return result
    result.update(value=float(bins[drop[0]]), method="drop_to_background")
    return result


def carriageway_offset(
    features: gpd.GeoDataFrame, carriageways: gpd.GeoDataFrame | None = None
) -> dict:
    """How far apart the roads of one street can be, read from the city.

    The distance between every pair of same-name roads running side by side (over
    :data:`STREET_MIN_ALONGSIDE` of one of them), looked for within
    :data:`STREET_SEARCH_RADIUS`, is binned by the length of road it holds. Close pairs are the
    carriageways and side roads of one street; past the street's width the histogram falls to
    a low background of different streets that happen to share a name. The width is where it
    first drops to :data:`STREET_BACKGROUND_FACTOR` times that background after its peak.

    Returns ``{"value", "method", "bins", "km"}``: the width in metres, ``"drop_to_background"``
    or ``"fallback"`` (:data:`STREET_FALLBACK_OFFSET`, with a warning, where the city has too
    few roads side by side), and the histogram it was read from (bin edges, km per bin).
    """
    roads = _Roads(_projected(features), carriageways)
    points, counts = _alongside(roads, STREET_SEARCH_RADIUS)
    return _offset_from(points, counts, roads.length)


def _separated(close: pd.DataFrame, separators: np.ndarray | None) -> pd.Series:
    """Share of the points where two roads are side by side with a walkway between them, by
    pair of roads (smaller index first)."""
    a = np.minimum(close["i"].to_numpy(), close["j"].to_numpy())
    b = np.maximum(close["i"].to_numpy(), close["j"].to_numpy())
    blocked = np.zeros(len(close), dtype=bool)
    if separators is not None and len(separators) and len(close):
        coords = np.stack([close[["px", "py"]].to_numpy(), close[["qx", "qy"]].to_numpy()], axis=1)
        across = shapely.linestrings(coords)
        hit, _ = shapely.STRtree(separators).query(across, predicate="crosses")
        blocked[np.unique(hit)] = True
    return pd.Series(blocked).groupby([a, b]).mean()


def _strands(roads: _Roads) -> np.ndarray:
    """The strand of each road: the roads of one name joined end to end in line, one after the
    other. Where a carriageway splits in two, or two join, the strand ends."""
    onward: dict[int, set[int]] = defaultdict(set)
    for k in np.flatnonzero(roads.valid):
        if roads.key[k] is None:
            continue
        for end in (0, 1):
            same = [j for j in roads.in_line(int(k), end) if roads.key[j] == roads.key[k]]
            if len(same) == 1:
                onward[int(k)].add(int(same[0]))
    graph = nx.Graph()
    graph.add_nodes_from(range(len(roads)))
    graph.add_edges_from((k, j) for k, js in onward.items() for j in js if k in onward.get(j, ()))
    strand = np.empty(len(roads), dtype=int)
    for number, members in enumerate(nx.connected_components(graph)):
        strand[list(members)] = number
    return strand


def _built_between(roads: _Roads, near: pd.DataFrame, buildings: np.ndarray) -> np.ndarray:
    """Which rows of ``near`` (points of a road with another beside it) belong to two strands
    with buildings between them, over :data:`STREET_MAX_SEPARATED` of the points where they are
    side by side. Measured on whole strands: in the gap between two houses the road in front
    and the road behind still are two streets (Via Plava, 2026-12-24)."""
    if near.empty or not len(buildings):
        return np.zeros(len(near), dtype=bool)
    across = shapely.linestrings(
        np.stack([near[["px", "py"]].to_numpy(), near[["qx", "qy"]].to_numpy()], axis=1)
    )
    line, building = shapely.STRtree(buildings).query(across, predicate="intersects")
    inside = shapely.length(shapely.intersection(across[line], buildings[building]))
    parted = np.bincount(line, inside, minlength=len(near)) > BUILDING_MIN_CROSSED
    strand = _strands(roads)
    a = strand[near["i"].to_numpy(dtype=int)]
    b = strand[near["j"].to_numpy(dtype=int)]
    share = pd.Series(parted).groupby([np.minimum(a, b), np.maximum(a, b)]).transform("mean")
    return share.to_numpy() >= STREET_MAX_SEPARATED


def _drifting(roads: _Roads, near: pd.DataFrame, counts: np.ndarray) -> np.ndarray:
    """Which rows of ``near`` (points of a road with another beside it) belong to two strands
    that drift apart (:data:`SIDE_ROAD_MAX_DIVERGENCE`: how far their distance spreads, over the
    length they share) or run at an angle (:data:`SIDE_ROAD_MAX_MEAN_ANGLE`): an access road, a
    slip road. Measured on whole strands: a short piece says little."""
    if near.empty:
        return np.zeros(0, dtype=bool)
    strand = _strands(roads)
    i = near["i"].to_numpy(dtype=int)
    a, b = strand[i], strand[near["j"].to_numpy(dtype=int)]
    rows = pd.DataFrame(
        {
            "a": np.minimum(a, b),
            "b": np.maximum(a, b),
            "first": a <= b,
            "i": i,
            "p": near["p"].to_numpy(),
            "dist": near["dist"].to_numpy(),
            "gap": near["gap"].to_numpy(),
            "metres": roads.length[i] / np.maximum(counts[i], 1),
        }
    )
    # At each point, the nearest road of the other strand.
    seen = rows.sort_values("dist", kind="stable").drop_duplicates(["a", "b", "i", "p"])
    pairs = seen.groupby(["a", "b"])
    spread = pairs["dist"].quantile(0.9) - pairs["dist"].quantile(0.1)
    shared = seen.groupby(["a", "b", "first"])["metres"].sum().groupby(["a", "b"]).max()
    angle = (seen["gap"] * seen["metres"]).groupby([seen["a"], seen["b"]]).sum() / pairs[
        "metres"
    ].sum()
    apart = (np.degrees(np.arctan2(spread, 0.8 * shared)) >= SIDE_ROAD_MAX_DIVERGENCE) | (
        angle >= SIDE_ROAD_MAX_MEAN_ANGLE
    )
    out = apart.reindex(pd.MultiIndex.from_arrays([rows["a"], rows["b"]])).to_numpy(dtype=bool)
    return out & (rows["a"] != rows["b"]).to_numpy()


def _between(
    roads: _Roads, near: pd.DataFrame, counts: np.ndarray, group: np.ndarray
) -> dict[int, int]:
    """The roads with a road of one same street (``group``) on each side, over
    :data:`STREET_MIN_ALONGSIDE` of their length, and that street."""
    street = group[near["j"].to_numpy(dtype=int)]
    near, street = near[street >= 0], street[street >= 0]
    if near.empty:
        return {}
    i, p = near["i"].to_numpy(dtype=int), near["p"].to_numpy(dtype=int)
    left = _on_the_left(roads, near, counts)
    seen = pd.DataFrame({"i": i, "p": p, "street": street, "left": left, "right": ~left})
    both = seen.groupby(["i", "p", "street"])[["left", "right"]].any().all(axis=1)
    share = both.groupby(["i", "street"]).sum()
    share = share / counts[share.index.get_level_values("i").to_numpy(dtype=int)]
    return {int(k): int(g) for k, g in share.index[share.to_numpy() >= STREET_MIN_ALONGSIDE]}


def _streets(
    roads: _Roads,
    points: pd.DataFrame,
    counts: np.ndarray,
    offset: float,
    separators: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """The streets, and each road's place across its street, read from the drawing alone.

    Roads of one name, parallel, within ``offset`` of each other are one street. A road with
    others of its street on both sides, over :data:`STREET_MIN_ALONGSIDE` of its length, is in the
    *middle*; with others on one side only it is an *outer* road, and that side is its inner one.
    The road class says nothing here (2026-12-23): in S - C - C - S the outer road may be a
    ``tertiary`` for a stretch (Corso Francia 1503878709).

    Two roads with a walkway (``separators``) between them over :data:`STREET_MAX_SEPARATED` of
    the points where they are side by side are not one street, unless the street has a road in
    the middle: S - F - C - C - S is S - C - C - S.

    ``points`` (:func:`_alongside`) come without the pairs of roads that have buildings between
    them (:func:`_built_between`): those are never one street.

    Never in a street: a busway, a driveway or a closed service road, a road in a tunnel, a road
    that turns back on itself. A road sharing both ends with another (a bus bay) is not beside
    it, nor are two that drift apart (:func:`_drifting`), but a road that drifts from one road of
    a street to another is in the middle of it (:func:`_between`).

    Returns, by road: ``group``, the street (-1 for none); ``role``, ``"middle"``, ``"outer"`` or
    None; ``inner``, the inner side of an outer road (0 left, 1 right); ``with_middle``, whether a
    road in the middle is beside it; ``turns_back``; and ``left_out``, ``"diverging"`` for a road
    in no street because it drifts away.
    """
    n = len(roads)
    group = np.full(n, -1, dtype=int)
    role = np.full(n, None, dtype=object)
    left_out = np.full(n, None, dtype=object)
    turns_back = np.zeros(n, dtype=bool)
    member = roads.side_ok & (roads.level != LEVEL_TUNNEL)
    i, j = points["i"].to_numpy(dtype=int), points["j"].to_numpy(dtype=int)
    ends = np.sort(roads.node, axis=1)
    near = points[
        (points["dist"].to_numpy() <= offset)
        & member[i]
        & member[j]
        & ~(ends[i] == ends[j]).all(axis=1)
    ]

    def side_by_side(rows: pd.DataFrame) -> pd.MultiIndex:
        """The pairs of roads beside each other over enough of one of them."""
        share = rows.groupby(["i", "j"])["p"].nunique()
        share = share / counts[share.index.get_level_values("i").to_numpy(dtype=int)]
        pairs = share.index[share.to_numpy() >= STREET_MIN_ALONGSIDE]
        a, b = (pairs.get_level_values(v).to_numpy(dtype=int) for v in ("i", "j"))
        return pd.MultiIndex.from_arrays([np.minimum(a, b), np.maximum(a, b)]).unique()

    for k in {int(k) for pair in side_by_side(near) for k in pair}:
        turns_back[k] = _turn_back(roads.lines[k]) > TURN_BACK_MAX_ANGLE
    near = near[
        ~turns_back[near["i"].to_numpy(dtype=int)] & ~turns_back[near["j"].to_numpy(dtype=int)]
    ]
    every = near
    drifting = _drifting(roads, near, counts)
    drifted = near["i"].to_numpy(dtype=int)[drifting]
    near = near[~drifting]

    beside = _street_beside(roads, near, counts, offset)
    middle = beside.min(axis=1) >= STREET_MIN_ALONGSIDE
    outer = ~middle & (beside.max(axis=1) >= STREET_MIN_ALONGSIDE)
    with_middle = np.zeros(n, dtype=bool)
    with_middle[near["i"].to_numpy(dtype=int)[middle[near["j"].to_numpy(dtype=int)]]] = True

    pairs = side_by_side(near)
    a, b = (pairs.get_level_values(v).to_numpy(dtype=int) for v in (0, 1))
    parted = _separated(near, separators).reindex(pairs).to_numpy(dtype=float)
    joined = (
        (parted < STREET_MAX_SEPARATED) | middle[a] | middle[b] | (with_middle[a] & with_middle[b])
    )
    graph = nx.Graph()
    graph.add_edges_from(zip(a[joined].tolist(), b[joined].tolist(), strict=True))
    for number, members in enumerate(nx.connected_components(graph)):
        group[list(members)] = number
    role[outer & (group >= 0)] = "outer"
    role[middle & (group >= 0)] = "middle"
    # A slip road between a carriageway and a controviale drifts away from both, and still is in
    # the middle of their street.
    for k, street in _between(roads, every, counts, group).items():
        if role[k] != "middle":
            role[k], group[k] = "middle", street
    left_out[drifted[group[drifted] < 0]] = "diverging"
    return {
        "group": group,
        "role": role,
        "inner": beside.argmax(axis=1),
        "with_middle": with_middle,
        "turns_back": turns_back,
        "left_out": left_out,
    }


def _bearings(lines: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Direction of each line at distance ``at`` along it, as an axis in [0, 180) degrees."""
    tx, ty = _tangents(lines, at)
    return np.degrees(np.arctan2(ty, tx)) % 180.0


def _chain_shape(
    roads: _Roads, chain: list[int], mains: np.ndarray, tree: shapely.STRtree, step: float = 5.0
) -> tuple[float, float] | None:
    """How a chain of side roads runs beside the main carriageways: its divergence (degrees: how
    far its distance from them spreads, over its length) and its mean angle to them, both taken
    only where it is beside a carriageway (not past its ends). None where it never is."""
    dist, angle, weight = [], [], []
    for k in chain:
        line = roads.lines[k]
        count = max(3, int(line.length // step))
        at = (np.arange(count) + 0.5) * line.length / count
        points = shapely.line_interpolate_point(line, at)
        near = roads.lines[mains[tree.nearest(points)]]
        along = shapely.line_locate_point(near, points)
        inside = (along > SIDEWALK_END_MARGIN) & (
            along < shapely.length(near) - SIDEWALK_END_MARGIN
        )
        if not inside.any():
            continue
        d = shapely.distance(points, shapely.line_interpolate_point(near, along))
        gap = _bearing_gap(
            _bearings(np.full(count, line, dtype=object), at), _bearings(near, along)
        )
        dist.append(d[inside])
        angle.append(gap[inside])
        weight.append(np.full(int(inside.sum()), line.length / count))
    if not dist:
        return None
    dist, angle, weight = np.concatenate(dist), np.concatenate(angle), np.concatenate(weight)
    if len(dist) < 2:
        return None
    spread = float(np.percentile(dist, 90) - np.percentile(dist, 10))
    divergence = float(np.degrees(np.arctan2(spread, 0.8 * weight.sum())))
    return divergence, float(np.average(angle, weights=weight))


def _parking_sidewalks(
    roads: _Roads, measured: Iterable[int], blockers: np.ndarray
) -> dict[int, tuple[float, float, set, set]]:
    """Parking aisles that stand for the sidewalk of a road, by road.

    A parking aisle (:attr:`_Roads.parking_sidewalk`: open to the public, not only to
    customers) is a road's sidewalk on a side where it runs
    beside the road like a side road: its chain (the parking aisles joined end to end) passes
    the side-road tests (:data:`SIDE_ROAD_MAX_DIVERGENCE`, :data:`SIDE_ROAD_MAX_MEAN_ANGLE`, so a
    car park's comb of aisles does not), it is parallel within :data:`SIDEWALK_MAX_OFFSET`, and
    nothing (``blockers``: roads and walkways) lies between the two. Only on the ground.

    Returns, for each road of ``measured`` with such an aisle: the share of its left and right
    with one, and the parking aisles (road indices) on each side.
    """
    out: dict[int, tuple[float, float, set, set]] = {}
    parks = np.flatnonzero(roads.parking_sidewalk & roads.valid & (roads.level == LEVEL_GROUND))
    measured = [int(k) for k in measured if roads.level[k] == LEVEL_GROUND]
    if not len(parks) or not measured:
        return out
    graph = nx.Graph()
    graph.add_nodes_from(int(p) for p in parks)
    ends: dict[int, list[int]] = defaultdict(list)
    for p in parks:
        for node in roads.node[p]:
            ends[int(node)].append(int(p))
    for touching in ends.values():
        graph.add_edges_from(zip(touching[:-1], touching[1:], strict=True))
    chains = [sorted(c) for c in nx.connected_components(graph)]
    chain_of = {p: c for c, chain in enumerate(chains) for p in chain}
    tree = shapely.STRtree(roads.lines[parks])
    block_tree = shapely.STRtree(blockers) if len(blockers) else None
    for k in measured:
        line = roads.lines[k]
        near = parks[tree.query(line, predicate="dwithin", distance=SIDEWALK_MAX_OFFSET)]
        near = near[near != k]
        if not len(near):
            continue
        good: list[int] = []
        for c in {chain_of[int(p)] for p in near}:
            shape = _chain_shape(roads, chains[c], np.array([k]), shapely.STRtree([line]))
            if shape is not None and (
                shape[0] < SIDE_ROAD_MAX_DIVERGENCE and shape[1] < SIDE_ROAD_MAX_MEAN_ANGLE
            ):
                good += chains[c]
        if not good:
            continue
        good_idx = np.array(good, dtype=int)
        targets = roads.lines[good_idx]
        at = _samples(line, SIDEWALK_SAMPLE_STEP)
        count = len(at)
        points = shapely.line_interpolate_point(line, at)
        tx, ty = _tangents(np.full(count, line, dtype=object), at)
        p, w = shapely.STRtree(targets).query(
            points, predicate="dwithin", distance=SIDEWALK_MAX_OFFSET
        )
        along = shapely.line_locate_point(targets[w], points[p])
        keep = (along > SIDEWALK_END_MARGIN) & (
            along < shapely.length(targets[w]) - SIDEWALK_END_MARGIN
        )
        ux, uy = _tangents(targets[w], along)
        keep &= (
            _bearing_gap(
                np.degrees(np.arctan2(ty[p], tx[p])) % 180.0, np.degrees(np.arctan2(uy, ux)) % 180.0
            )
            <= SIDEWALK_MAX_ANGLE
        )
        p, w, along = p[keep], w[keep], along[keep]
        if not len(p):
            continue
        nearest = shapely.line_interpolate_point(targets[w], along)
        if block_tree is not None:
            across = shapely.shortest_line(points[p], nearest)
            hit, _ = block_tree.query(across, predicate="crosses")
            clear = ~np.isin(np.arange(len(p)), hit)
            p, w, nearest = p[clear], w[clear], nearest[clear]
        cross = tx[p] * (shapely.get_y(nearest) - shapely.get_y(points[p])) - ty[p] * (
            shapely.get_x(nearest) - shapely.get_x(points[p])
        )
        left, right = cross > 0, cross < 0
        if left.any() or right.any():
            out[k] = (
                len(np.unique(p[left])) / count,
                len(np.unique(p[right])) / count,
                set(good_idx[w[left]].tolist()),
                set(good_idx[w[right]].tolist()),
            )
    return out


def _end_at(roads: _Roads, k: int, end: int, j: int) -> int:
    """Which end of road ``j`` meets end ``end`` of road ``k``."""
    for other, other_end in roads.at.get(int(roads.node[k, end]), []):
        if other == j:
            return other_end
    return 0


def _carry_sidewalks(
    roads: _Roads, tags: list[tuple], level: np.ndarray | None = None
) -> list[tuple | None]:
    """Carry the sidewalk tags of a road with a sidewalk on it along the same carriageway,
    forward and back, up to the first segment with sidewalk tags of its own, and never into or
    out of a tunnel or a bridge (``level``, by road). Left and right are swapped where the next
    segment runs the other way. None where nothing is carried."""
    carried: list[tuple | None] = [None] * len(roads)
    level = np.zeros(len(roads), dtype=int) if level is None else level
    frontier = [
        (int(k), tags[k]) for k in range(len(roads)) if roads.rows[k] >= 0 and "attached" in tags[k]
    ]
    while frontier:
        k, sides = frontier.pop()
        for end in (0, 1):
            j = roads.continuation(k, end)
            if j is None or roads.rows[j] < 0 or carried[j] is not None or level[j] != level[k]:
                continue
            if any(t is not None for t in tags[j]):
                continue
            same_way = _end_at(roads, k, end, j) != end
            carried[j] = sides if same_way else (sides[1], sides[0])
            frontier.append((j, carried[j]))
    return carried


def _end_nodes(lines: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
    """The nodes of every line's two ends (ends closer than :data:`NODE_TOLERANCE` are one node;
    -1 for a line that is not a LineString), the direction each line leaves each end in
    (degrees, over :data:`SIDEWALK_SAMPLE_STEP` metres or half the line), and the ends at each
    node (``{node: [(line, end), ...]}``)."""
    n = len(lines)
    valid = np.array(
        [g is not None and g.geom_type == "LineString" and g.length > 0 for g in lines], dtype=bool
    )
    node = np.full((n, 2), -1, dtype=int)
    leave = np.zeros((n, 2))
    at: dict[int, list[tuple[int, int]]] = defaultdict(list)
    idx = np.flatnonzero(valid)
    if not len(idx):
        return node, leave, at
    good = lines[idx]
    length = shapely.length(good)
    first, last = shapely.get_point(good, 0), shapely.get_point(good, -1)
    reach = np.minimum(SIDEWALK_SAMPLE_STEP, length / 2)
    inner_a = shapely.line_interpolate_point(good, reach)
    inner_b = shapely.line_interpolate_point(good, length - reach)

    def direction(end, inner):
        return (
            np.degrees(
                np.arctan2(
                    shapely.get_y(inner) - shapely.get_y(end),
                    shapely.get_x(inner) - shapely.get_x(end),
                )
            )
            % 360.0
        )

    leave[idx, 0], leave[idx, 1] = direction(first, inner_a), direction(last, inner_b)
    ends = np.concatenate([first, last])
    a, b = shapely.STRtree(ends).query(ends, predicate="dwithin", distance=NODE_TOLERANCE)
    graph = nx.Graph()
    graph.add_nodes_from(range(len(ends)))
    graph.add_edges_from(zip(a[a < b], b[a < b], strict=True))
    label = np.empty(len(ends), dtype=int)
    for k, members in enumerate(nx.connected_components(graph)):
        label[list(members)] = k
    m = len(idx)
    node[idx, 0], node[idx, 1] = label[:m], label[m:]
    for i in idx:
        for end in (0, 1):
            at[int(node[i, end])].append((int(i), end))
    return node, leave, at


def _in_line(leave_a: float, leave_b: float, max_angle: float) -> bool:
    """Whether two lines leaving one node in directions ``leave_a`` and ``leave_b`` continue each
    other: they leave it in opposite directions, within ``max_angle`` degrees."""
    return abs(((leave_a - leave_b) % 360.0) - 180.0) <= max_angle


def _continued_cycleways(
    node: np.ndarray,
    leave: np.ndarray,
    at: dict,
    plain: np.ndarray,
    pedestrian: np.ndarray,
    max_angle: float = CYCLEWAY_CONTINUATION_MAX_ANGLE,
) -> np.ndarray:
    """The plain cycleways that continue walkways at both ends (2026-12-13).

    Plain cycleways (``plain``, by line) joined in line, within ``max_angle`` degrees, make a
    chain; at a node where several meet, the pairs closest to a straight line are joined first.
    A chain is walkable when at each of its two ends a pedestrian line (``pedestrian``) carries
    on in line, within ``max_angle``: a walkway that only meets it across (a crossing) is no
    continuation. A chain that becomes walkable can carry on another; repeated until nothing
    changes. Returns a mask by line."""
    plain = np.asarray(plain, dtype=bool)
    pedestrian = np.asarray(pedestrian, dtype=bool).copy()
    out = np.zeros(len(plain), dtype=bool)
    cand = np.flatnonzero(plain & (node[:, 0] >= 0))
    if not len(cand):
        return out
    chains = nx.Graph()
    chains.add_nodes_from(int(i) for i in cand)
    paired: set[tuple[int, int]] = set()
    for members in at.values():
        ends = [(i, e) for i, e in members if plain[i]]
        if len(ends) < 2:
            continue
        pairs = sorted(
            (abs(((leave[i, e] - leave[j, f]) % 360.0) - 180.0), (i, e), (j, f))
            for x, (i, e) in enumerate(ends)
            for (j, f) in ends[x + 1 :]
            if i != j
        )
        for gap, u, v in pairs:
            if gap > max_angle or u in paired or v in paired:
                continue
            paired |= {u, v}
            chains.add_edge(u[0], v[0])
    groups = [sorted(c) for c in nx.connected_components(chains)]
    for _ in range(5):
        changed = False
        for chain in groups:
            if out[chain[0]]:
                continue
            terminals = [(i, e) for i in chain for e in (0, 1) if (i, e) not in paired]
            if len(terminals) != 2:
                continue  # a loop
            ok = all(
                any(
                    pedestrian[j] and j != i and _in_line(leave[i, e], leave[j, f], max_angle)
                    for j, f in at.get(int(node[i, e]), [])
                )
                for i, e in terminals
            )
            if ok:
                out[chain] = True
                pedestrian[chain] = True
                changed = True
        if not changed:
            break
    return out


def _doubled_cycleways(
    lines: np.ndarray, cycleways: np.ndarray, pedestrian: np.ndarray, level: np.ndarray
) -> np.ndarray:
    """The ``cycleways`` (a mask by line) that a pedestrian line already runs parallel to, within
    :data:`CYCLEWAY_DOUBLED_OFFSET` over :data:`CYCLEWAY_DOUBLED_SHARE` of their length."""
    out = np.zeros(len(lines), dtype=bool)
    near = _beside_by_level(
        lines, np.flatnonzero(cycleways), np.flatnonzero(pedestrian), level, CYCLEWAY_DOUBLED_OFFSET
    )
    for i, (left, right) in near.items():
        out[i] = np.isfinite(np.minimum(left, right)).mean() >= CYCLEWAY_DOUBLED_SHARE
    return out


def _short_gap(roads: _Roads, k: int, gone: np.ndarray) -> list[int]:
    """The pieces of road ``k``'s street in line with it, ``k`` included, between two removed
    pieces of the street (``gone``, by road); empty where they are longer than
    :data:`STREET_GAP_MAX_LENGTH` in all, or the street ends or forks before a removed piece."""
    chain, total = [k], roads.length[k]
    for end in (0, 1):
        at, side = k, end
        while True:
            if total > STREET_GAP_MAX_LENGTH:
                return []
            beyond = roads.continuation(at, side)
            if beyond is None or roads.rows[beyond] < 0 or beyond in chain:
                return []
            if gone[beyond]:
                break
            chain.append(beyond)
            total += roads.length[beyond]
            at, side = beyond, 1 - _end_at(roads, at, side, beyond)
    return chain


def _between_removed(roads: _Roads, removed_by: np.ndarray, kept: np.ndarray) -> None:
    """Removes, in ``removed_by`` (by row), the short pieces of a street between two removed pieces
    of it (:func:`_short_gap`); never a row in ``kept``."""
    row = roads.rows
    gone = np.array([r >= 0 and removed_by[r] is not None for r in row], dtype=bool)
    for k in np.flatnonzero(row >= 0):
        if gone[k] or roads.key[k] is None:
            continue
        gap = _short_gap(roads, int(k), gone)
        if any(kept[row[j]] for j in gap):
            continue
        for j in gap:
            gone[j] = True
            removed_by[row[j]] = "between_removed"


def _read_city(
    features: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    carriageways: gpd.GeoDataFrame | None,
    offset: float | None,
    square_name_patterns: Iterable[str],
    unevidenced: tuple[str, str],
    limits: dict | None = None,
) -> SimpleNamespace:
    """What the rules read from the city, the same however they are applied (:func:`_judge`)."""
    n = len(features)
    projected = _projected(features)
    standing = _building_polygons(buildings, projected.crs)
    if not len(standing):
        log.warning(
            "no buildings: a road behind the houses counts as part of the street in front of them"
        )
    geometries = shapely.line_merge(np.asarray(projected.geometry.values))
    classes = _line_classes(features)
    level = _levels(features)
    side_tags = _all_sides(features)
    if limits is None:
        limits = _limits_from(
            geometries,
            _tag(features, "highway"),
            dict(enumerate(side_tags)),
            classes["sidewalk_line"],
            classes["generic"],
        )
    foot, access = _tag(features, "foot"), _tag(features, "access")
    closed = np.array(
        [
            f in FOOT_NO_VALUES
            or (a in EXCLUDED_ACCESS_VALUES and f not in PEDESTRIAN_OK_FOOT_VALUES)
            for f, a in zip(foot, access, strict=True)
        ],
        dtype=bool,
    )

    roads = _Roads(projected, carriageways)
    patterns = [re.compile(p) for p in square_name_patterns]
    square = np.array(
        [k is not None and any(p.search(k) for p in patterns) for k in roads.key], dtype=bool
    )
    road_names = roads.key.copy()
    roads.key[square] = None
    mine = np.flatnonzero(roads.rows >= 0)
    row = roads.rows
    own_names = (
        np.array([_name_key(v) for v in features["name"]], dtype=object)
        if "name" in features
        else np.full(n, None, dtype=object)
    )
    # Names by row, for the rule that a named walkway is no sidewalk of a road of another name:
    # a road's own (or the one it took from the road it continues), a walkway's own. The name of a
    # cycleway is the name of the cycleway, not of another street, unless a street has it too.
    names = own_names.copy()
    names[row[mine]] = road_names[mine]
    highway = _tag(features, "highway")
    streets = {
        v
        for v, h in zip(names, highway, strict=True)
        if h is not None and h not in NAMELESS_HIGHWAYS
    }
    beside_names = names.copy()
    beside_names[
        [h == "cycleway" and v not in streets for v, h in zip(names, highway, strict=True)]
    ] = None

    points, counts = _alongside(roads, STREET_SEARCH_RADIUS)
    if offset is None:
        width = _offset_from(points, counts, roads.length)
    else:
        width = {"value": float(offset), "method": "given"}
    points = points[points["dist"].to_numpy() <= width["value"]]
    points = points[~_built_between(roads, points, standing)]
    tags = [side_tags[row[k]] if row[k] >= 0 else (None, None) for k in range(len(roads))]
    carried = _carry_sidewalks(roads, tags, roads.level)
    return SimpleNamespace(
        n=n,
        features=features,
        geometries=geometries,
        classes=classes,
        level=level,
        limits=limits,
        lengths=np.array([g.length if g is not None else 0.0 for g in geometries]),
        ends=_end_nodes(geometries),
        closed=closed,
        roads=roads,
        mine=mine,
        square=square,
        own_names=own_names,
        names=names,
        beside_names=beside_names,
        points=points,
        counts=counts,
        width=width,
        tags=tags,
        carried=carried,
        unevidenced=unevidenced,
        streets={},
        beside={},
        place=np.array(
            [v is not None and any(p.search(v) for p in patterns) for v in own_names], dtype=bool
        )
        | np.array([v in ROUNDABOUT_VALUES for v in _tag(features, "junction")], dtype=bool),
        read={"street_width": width, "sidewalk_limits": limits, "buildings": len(standing)},
    )


def _lines_beside(city: SimpleNamespace, kind: str, mask: np.ndarray) -> dict:
    """The lines in ``mask`` beside every road (:func:`_beside_by_level`). The second time for one
    ``kind`` it is measured again only near the lines that changed."""
    targets = np.flatnonzero(mask)
    rows = city.roads.rows[city.mine]

    def measured(rows):
        return _beside_by_level(city.geometries, rows, targets, city.level, names=city.beside_names)

    if kind not in city.beside:
        city.beside[kind] = targets, measured(rows)
        return city.beside[kind][1]
    first, found = city.beside[kind]
    changed = np.setxor1d(first, targets)
    if not len(changed):
        return found
    near = shapely.STRtree(city.geometries[rows]).query(
        city.geometries[changed], predicate="dwithin", distance=SIDEWALK_MAX_OFFSET + 1.0
    )[1]
    return {**found, **measured(rows[np.unique(near)])}


def _carrying_on(
    city: SimpleNamespace, classes: dict, closed: np.ndarray, usable: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The plain cycleways that carry walkways on in line at both ends: they are walkways too
    (2026-12-14), unless one is already drawn along them (2026-12-23); and the ones where it is."""
    pedestrian = classes["walkway"] & ~classes["plain_cycleway"] & usable
    continued = _continued_cycleways(*city.ends, classes["plain_cycleway"] & ~closed, pedestrian)
    doubled = _doubled_cycleways(city.geometries, continued, pedestrian, city.level)
    return continued & ~doubled, doubled


def _judge(
    city: SimpleNamespace,
    usable: np.ndarray,
    service_beside: bool = False,
    untagged: float | None = None,
) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """The rules that judge a road by itself and by its street, applied once.

    ``usable`` (a mask over the rows) are the walkways that can stand for a sidewalk. With
    ``service_beside``, a parking aisle or a service road with no type can be a side road of the
    others. ``untagged``, how far a generic walkway can be on a side with no tag, instead of the
    city's own limit.

    Returns the status of every row, the walkways that can be used (``usable``, with the cycleways
    that carry a walkway on), and the cycleways that would be but run beside a walkway."""
    n, geometries, limits, row, mine = (
        city.n,
        city.geometries,
        city.limits,
        city.roads.rows,
        city.mine,
    )
    classes, closed = dict(city.classes), city.closed
    if untagged is None:
        untagged = limits["untagged"]

    continued, doubled = _carrying_on(city, classes, closed, usable)
    classes["line"] = classes["line"] | continued
    classes["sidewalk_line"] = classes["sidewalk_line"] | continued
    classes["plain_cycleway"] = classes["plain_cycleway"] & ~continued
    usable = usable | continued

    # The street groups. A car park or a service road beside a road does not make it a street.
    roads = copy.copy(city.roads)
    if not service_beside:
        roads.side_ok = roads.side_ok & ~(roads.parking | roads.plain_service)
    key = service_beside, classes["line"].tobytes()
    if key not in city.streets:
        city.streets[key] = (
            _streets(
                roads,
                city.points,
                city.counts,
                city.width["value"],
                separators=geometries[np.flatnonzero(classes["line"])],
            ),
            _street_beside(roads, city.points, city.counts, city.width["value"]),
        )
    street, own_street = city.streets[key]
    role, with_middle = street["role"], street["with_middle"]

    # What each side has.
    tags, carried = city.tags, city.carried
    effective = [
        tags[k] if any(t is not None for t in tags[k]) or carried[k] is None else carried[k]
        for k in range(len(roads))
    ]
    # A drawn sidewalk is looked for up to SIDEWALK_MAX_OFFSET; a generic walkway beside a side
    # with a sidewalk on it only as far as the city's own sidewalks stand from their roads.
    on_lines = _lines_beside(city, "sidewalk_line", classes["sidewalk_line"] & usable)
    on_generic = _lines_beside(city, "generic", classes["generic"] & usable)
    reach = np.full((n, 2), SIDEWALK_MAX_OFFSET)
    reach_untagged = np.full((n, 2), -1.0)
    for k in mine:
        for s in (0, 1):
            if effective[k][s] == "attached":
                reach[row[k], s] = limits["attached"]
            elif effective[k][s] is None and untagged is not None:
                reach_untagged[row[k], s] = untagged
    any_left, any_right = _share(n, (on_lines, SIDEWALK_MAX_OFFSET), (on_generic, reach))
    # What stands for a sidewalk with no tag to say so.
    line_left, line_right = _share(n, (on_lines, SIDEWALK_MAX_OFFSET), (on_generic, reach_untagged))
    walkway = (np.nan_to_num(any_left), np.nan_to_num(any_right))
    line = (np.nan_to_num(line_left), np.nan_to_num(line_right))

    # A parking aisle beside a tagged side with no walkway can stand for its sidewalk.
    tagged_sides = {"attached", "separate"}
    need = [
        int(k)
        for k in mine
        if any(
            effective[k][s] in tagged_sides and walkway[s][row[k]] < SIDEWALK_TAGGED_COVERAGE
            for s in (0, 1)
        )
    ]
    walkway_lines = geometries[np.flatnonzero(classes["line"])]
    walkway_lines = walkway_lines[[g is not None for g in walkway_lines]]
    parking = _parking_sidewalks(
        roads, need, np.concatenate([roads.lines[roads.valid], walkway_lines])
    )

    removed_by = np.full(n, None, dtype=object)
    removed_by[classes["plain_cycleway"]] = "plain_cycleway"
    kept_by = np.full(n, None, dtype=object)
    kept_by[continued] = "continues_walkway"
    parking_used: set[int] = set()
    state: list[list[str | None]] = [[None, None] for _ in range(n)]

    def sides_rule(r: int, sides: tuple) -> str | None:
        covered = [line[s][r] >= SIDEWALK_MIN_COVERAGE or sides[s] == "no" for s in (0, 1)]
        if all(covered) and max(line[0][r], line[1][r]) >= SIDEWALK_MIN_COVERAGE:
            return "sides"
        return None

    for k in mine:
        r = row[k]
        sides = effective[k]
        park = parking.get(int(k))
        found = [
            walkway[s][r] >= SIDEWALK_TAGGED_COVERAGE
            or (park is not None and park[s] >= SIDEWALK_TAGGED_COVERAGE)
            for s in (0, 1)
        ]
        for s in (0, 1):
            if sides[s] in tagged_sides:
                state[r][s] = (
                    "walkway" if found[s] else "missing" if sides[s] == "separate" else "attached"
                )
            elif sides[s] == "no":
                state[r][s] = "no"
            else:
                state[r][s] = "walkway" if line[s][r] >= SIDEWALK_MIN_COVERAGE else "open"
        tagged = [s for s in (0, 1) if sides[s] in tagged_sides]
        # ``separate`` on one side and nothing on the other: the other is unknown, and the road
        # goes for its tag only with a walkway drawn there too (2026-12-23). Not where that side
        # faces another carriageway of the street: no sidewalk is expected there (Via Ala di
        # Stura 81633688, a side road), and only the drawn sidewalks stay.
        unknown = [
            s
            for s in (0, 1)
            if sides[s] is None
            and sides[1 - s] == "separate"
            and own_street[k, s] < SIDEWALK_TAGGED_COVERAGE
        ]
        if roads.level[k] == LEVEL_TUNNEL and all(t is None for t in tags[k]):
            # A road in a tunnel with no sidewalk tag of its own: nobody walks there.
            removed_by[r] = "tunnel"
        elif (
            tagged
            and all(found[s] for s in tagged)
            and all(walkway[s][r] >= SIDEWALK_TAGGED_COVERAGE for s in unknown)
        ):
            removed_by[r] = "tagged"
            for s in tagged:
                if walkway[s][r] < SIDEWALK_TAGGED_COVERAGE and park is not None:
                    parking_used |= park[2 + s]
        elif role[k] == "middle":
            removed_by[r] = "main_carriageway"
        elif role[k] == "outer":
            # Its inner side faces the rest of the street: it goes with a sidewalk line along its
            # outer side.
            if line[1 - street["inner"][k]][r] >= SIDEWALK_TAGGED_COVERAGE:
                removed_by[r] = "side_road" if with_middle[k] else "dual_carriageway"
        else:
            removed_by[r] = sides_rule(r, sides)
        rank = roads.rank[k]
        policy = (
            city.unevidenced[0]
            if rank <= _ROAD_RANKS["secondary"]
            else city.unevidenced[1]
            if rank == _ROAD_RANKS["tertiary"]
            else "keep"
        )
        if (
            removed_by[r] is None
            and policy == "remove"
            and all(t is None for t in sides)
            and max(line[0][r], line[1][r]) < SIDEWALK_TAGGED_COVERAGE
        ):
            removed_by[r] = "unevidenced"

    # A short piece of a street between two removed pieces of it (in front of a side street's
    # mouth, where its sidewalk turns the corner) goes with them; several in a row too, up to
    # STREET_GAP_MAX_LENGTH in all (the middle of a crossing, cut by the other street).
    _between_removed(roads, removed_by, np.zeros(n, dtype=bool))

    # Parking aisles and service roads with no type and no access that stay: the outer road of a
    # street with a road in the middle, with no walkway drawn along it; a parking aisle standing for the
    # sidewalk of a road that went.
    for k in mine:
        r = row[k]
        if (
            (roads.parking[k] or roads.plain_service[k])
            and role[k] == "outer"
            and with_middle[k]
            and removed_by[r] is None
            and max(walkway[0][r], walkway[1][r]) < SIDEWALK_TAGGED_COVERAGE
        ):
            kept_by[r] = "side_road_parking" if roads.parking[k] else "side_road_service"
    for p in parking_used:
        r = row[p]
        if r >= 0 and removed_by[r] is None and kept_by[r] is None:
            kept_by[r] = "parking_sidewalk"

    def per_row(values, fill=None):
        out = np.full(n, fill, dtype=object)
        out[row[mine]] = np.asarray(values, dtype=object)[mine]
        return out

    carried_mask = np.array(
        [
            carried[k] is not None and not any(t is not None for t in tags[k])
            for k in range(len(roads))
        ],
        dtype=bool,
    )
    result = pd.DataFrame(
        {
            "side_left": [s[0] for s in state],
            "side_right": [s[1] for s in state],
            "sidewalk_left": any_left,
            "sidewalk_right": any_right,
            "sidewalk_line_left": line_left,
            "sidewalk_line_right": line_right,
            "tag_left": per_row([t[0] for t in tags]),
            "tag_right": per_row([t[1] for t in tags]),
            "street": per_row(roads.key),
            "street_name_inherited": per_row(roads.inherited, False).astype(bool),
            "square": per_row(city.square, False).astype(bool),
            "street_group": per_row(street["group"], -1).astype(int),
            "street_role": per_row(role),
            "side_road_left_out": per_row(street["left_out"]),
            "turns_back": per_row(street["turns_back"], False).astype(bool),
            "sidewalk_carried": per_row(carried_mask, False).astype(bool),
            "removed_by": removed_by,
            "kept_by": kept_by,
            "drop": np.array([v is not None for v in removed_by], dtype=bool),
        },
    )
    return result, usable, doubled


def _short_tunnels(city: SimpleNamespace, removed_by: np.ndarray, usable: np.ndarray) -> np.ndarray:
    """The roads out as ``tunnel`` that are only an underpass: joined end to end no longer than
    :data:`TUNNEL_SHORT_LENGTH`, walkable, with a road that stays at two ends. Returns a mask."""
    out = np.zeros(city.n, dtype=bool)
    node, _, at = city.ends
    is_road = np.zeros(city.n, dtype=bool)
    is_road[city.roads.rows[city.mine]] = True
    graph = nx.MultiGraph()
    graph.add_edges_from(
        (int(node[i, 0]), int(node[i, 1]), int(i))
        for i in np.flatnonzero(removed_by == "tunnel")
        if node[i, 0] >= 0
    )
    for nodes in nx.connected_components(graph):
        own = [i for *_, i in graph.subgraph(nodes).edges(keys=True)]
        stays = sum(
            any(is_road[j] and removed_by[j] is None and usable[j] for j, _ in at[m]) for m in nodes
        )
        if city.lengths[own].sum() <= TUNNEL_SHORT_LENGTH and usable[own].all() and stays > 1:
            out[own] = True
    return out


def _rules(
    features: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    carriageways: gpd.GeoDataFrame | None,
    offset: float | None = None,
    unevidenced_major: str = "keep",
    unevidenced_tertiary: str = "keep",
    square_name_patterns: Iterable[str] = SQUARE_NAME_PATTERNS,
    evidence: np.ndarray | None = None,
    connectors: np.ndarray | None = None,
    limits: dict | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray, dict]:
    """The rules that judge a road by itself and by its street, on every row of ``features``
    (:func:`_as_judged`): its status so far, what :func:`_settle` needs to look at the network
    (``work``, row by row), its projected geometries, and what was read from the city:
    ``"street_width"`` (:func:`carriageway_offset`), ``"sidewalk_limits"``
    (:func:`sidewalk_limits`) and ``"buildings"``, how many of ``buildings`` could stand between
    two roads.

    ``evidence`` (a boolean mask over the rows) limits the walkways that can stand for a
    sidewalk: a walkway the pedestrian filter will drop is no reason to remove a road. Every
    walkway still separates two roads (a street ends at it).

    ``connectors`` (a mask) are lines the filter left out that may go back to join a part cut
    off. ``limits``, the distances of the city if they are known already.

    The rules (:func:`_judge`) are applied more than once, since a line does not count the same
    for every road: a ``service`` road is a side road only for the others of its kind, and an outer
    road goes for any walkway on its outer side, a path in the green too, up to the longest distance
    of the city."""
    for name, value in (
        ("unevidenced_major", unevidenced_major),
        ("unevidenced_tertiary", unevidenced_tertiary),
    ):
        if value not in UNEVIDENCED_POLICIES:
            raise ValueError(f"{name} must be one of {UNEVIDENCED_POLICIES}, not {value!r}")
    n = len(features)
    city = _read_city(
        features,
        buildings,
        carriageways,
        offset,
        square_name_patterns,
        (unevidenced_major, unevidenced_tertiary),
        limits,
    )
    walkable = np.ones(n, dtype=bool) if evidence is None else np.asarray(evidence, dtype=bool)
    outer_cycleway = (
        features["outer_cycleway"].fillna(False).to_numpy(dtype=bool, copy=True)
        if "outer_cycleway" in features
        else np.zeros(n, dtype=bool)
    )
    # One that carries a walkway on is a walkway wherever it runs, not only the side of a street.
    plain = {**city.classes, "plain_cycleway": city.classes["plain_cycleway"] | outer_cycleway}
    carries_on = outer_cycleway & _carrying_on(city, plain, city.closed, walkable)[0]
    outer_cycleway &= ~carries_on
    gone = lambda table: table["removed_by"].notna().to_numpy()  # noqa: E731
    outer = lambda table: (table["street_role"] == "outer").to_numpy()  # noqa: E731

    status, usable, doubled = _judge(city, walkable)

    def with_a_path(table: pd.DataFrame, walkways: np.ndarray) -> tuple[pd.DataFrame, np.ndarray]:
        """The outer roads that go for a walkway further than the untagged limit."""
        wide = _judge(city, walkways, untagged=city.limits["walked"])[0]
        return wide, (
            outer(table)
            & outer(wide)
            & ~gone(table)
            & wide["removed_by"].isin(["side_road", "dual_carriageway"]).to_numpy()
        )

    wide, more = with_a_path(status, walkable)
    status.loc[more] = wide.loc[more]
    # What is so only because of an outer cycleway, which stays as long as it is of use.
    by_outer = np.zeros(n, dtype=bool)
    if outer_cycleway.any():
        before = _judge(city, walkable & ~outer_cycleway)[0]
        gone_before = gone(before) | with_a_path(before, walkable & ~outer_cycleway)[1]
        continues, did = (
            (table["kept_by"] == "continues_walkway").to_numpy() for table in (status, before)
        )
        by_outer = (gone(status) & ~gone_before) | (continues & ~did)
    service = np.array([h == "service" for h in _tag(features, "highway")], dtype=bool)
    if service.any():
        status.loc[service] = _judge(city, walkable, service_beside=True)[0].loc[service]
    removed_by, kept_by = _objects(status["removed_by"]), _objects(status["kept_by"])
    short = _short_tunnels(city, removed_by, walkable)
    removed_by[short], kept_by[short] = None, "short_tunnel"
    kept_by[carries_on] = "continues_walkway"
    status = status.assign(
        removed_by=removed_by,
        kept_by=kept_by,
        drop=np.array([v is not None for v in removed_by], dtype=bool),
    )
    status.index = features.index

    is_road = np.zeros(n, dtype=bool)
    is_road[city.roads.rows[city.mine]] = True
    # A plain cycleway may join two parts only if the filter finds it walkable.
    plain = removed_by == "plain_cycleway"
    work = pd.DataFrame(
        {
            "name": city.names,
            "own_name": city.own_names,
            "way": features["id"].to_numpy(dtype=object) if "id" in features else None,
            "usable": usable,
            "is_road": is_road,
            "may_join": doubled if connectors is None else doubled | np.asarray(connectors, bool),
            "goes_back": usable & (~plain | (evidence is not None)),
            "crossing": np.array([v == "crossing" for v in _tag(features, "footway")], bool),
            "ground": (city.level == LEVEL_GROUND) & ~_off_street_level(features),
            "place": city.place,
            "outer_cycleway": outer_cycleway,
            "by_outer_cycleway": by_outer,
        },
        index=features.index,
    )
    return status, work, city.geometries, city.read


def _objects(column: pd.Series) -> np.ndarray:
    """A copy of ``column`` as objects, None where it is missing (pandas may hold None as NaN)."""
    values = column.to_numpy(dtype=object, copy=True)
    values[column.isna().to_numpy()] = None
    return values


def _with_stubs(
    work: pd.DataFrame,
    lengths: np.ndarray,
    ends: tuple,
    kept: np.ndarray,
    ruled: np.ndarray,
    back: np.ndarray,
) -> np.ndarray:
    """``ruled`` (``removed_by`` so far) with the stubs, the lines in ``back`` put back.

    A road whose end meets removed lines and nothing of the network (the stretch of a side
    street that led only to a carriageway that went) goes, piece by piece, up to
    STUB_MAX_LENGTH metres of each stub. A line the filter leaves out is neither. Where a piece
    of the same street (its name, or its OSM way) removed by another rule carries on in line,
    the end makes no stub if the street's stretch it belongs to is longer than that: Strada
    Castello di Mirafiori 112568282."""
    node, leave, node_at = ends
    names, way = _objects(work["name"]), _objects(work["way"])
    usable, is_road = work["usable"].to_numpy(bool), work["is_road"].to_numpy(bool)

    def same_street(r: int, j: int) -> bool:
        if names[r] is not None and names[r] == names[j]:
            return True
        return way[r] is not None and way[r] == way[j]

    def in_long_stretch(r: int, present: np.ndarray) -> bool:
        """Whether the roads of the network in line with ``r`` on its street, ``r`` included,
        are longer than STUB_MAX_LENGTH in all."""
        seen, frontier, total = {r}, [r], lengths[r]
        while frontier and total <= STUB_MAX_LENGTH:
            i = frontier.pop()
            for end in (0, 1):
                for j, f in node_at.get(int(node[i, end]), []):
                    if (
                        j not in seen
                        and present[j]
                        and is_road[j]
                        and same_street(i, j)
                        and _in_line(leave[i, end], leave[j, f], STUB_CONTINUATION_MAX_ANGLE)
                    ):
                        seen.add(j)
                        frontier.append(j)
                        total += lengths[j]
        return total > STUB_MAX_LENGTH

    out = ruled.copy()
    stub_length = np.zeros(len(work))
    for _ in range(100):
        gone = np.array([v is not None and v != "plain_cycleway" for v in out], dtype=bool) & ~back
        present = (np.array([v is None for v in out], dtype=bool) & (usable | kept)) | back
        changed = False
        open_ = is_road & (node[:, 0] >= 0) & ~kept & ~back
        open_ &= np.array([v is None for v in out], dtype=bool)
        open_ &= np.isin(node, node[gone]).any(axis=1)
        for r in np.flatnonzero(open_):
            for end in (0, 1):
                meets = [(j, f) for j, f in node_at.get(int(node[r, end]), []) if j != r]
                others = [j for j, _ in meets]
                if not others or present[others].any() or not gone[others].any():
                    continue
                total = lengths[r] + max(stub_length[j] for j in others if gone[j])
                if total > STUB_MAX_LENGTH:
                    continue
                if any(
                    gone[j]
                    and out[j] != "stub"
                    and same_street(r, j)
                    and _in_line(leave[r, end], leave[j, f], STUB_CONTINUATION_MAX_ANGLE)
                    for j, f in meets
                ) and in_long_stretch(r, present):
                    continue
                out[r] = "stub"
                stub_length[r] = total
                changed = True
                break
        if not changed:
            break
    return out


def _unfinished_crossings(
    work: pd.DataFrame,
    geometries: np.ndarray,
    node: np.ndarray,
    network: np.ndarray,
    max_length: float,
) -> list[tuple]:
    """The links that carry a crossing drawn only up to a carriageway on to the pedestrian line in
    front: ``(row of the crossing, row of the line reached, link, row of the crossing)``, for
    :func:`_cut_in`.

    The crossing's end lies on a road, in the network or not, and meets no other line of the
    network. The link goes straight on (:data:`CROSSING_TURNS`), up to ``max_length``."""
    ground = work["ground"].to_numpy(bool)
    is_road = work["is_road"].to_numpy(bool)
    on = network & (node[:, 0] >= 0)
    if not on.any():
        return []
    degree = np.bincount(node[on].ravel(), minlength=node.max() + 1)
    walk = np.flatnonzero(on & ~is_road & ground)
    roads = np.flatnonzero(is_road & ground)
    if not len(walk) or not len(roads):
        return []
    walk_tree, road_tree = shapely.STRtree(geometries[walk]), shapely.STRtree(geometries[roads])
    links = []
    for i in walk[work["crossing"].to_numpy(bool)[walk]]:
        line = geometries[i]
        for end in (0, 1):
            if degree[node[i, end]] != 1:
                continue
            tip = shapely.get_point(line, 0 if end == 0 else -1)
            if len(walk_tree.query(tip, predicate="dwithin", distance=0.05)) > 1 or not len(
                road_tree.query(tip, predicate="dwithin", distance=NODE_TOLERANCE)
            ):
                continue
            reach = min(3.0, line.length)
            before = line.interpolate(reach if end == 0 else line.length - reach)
            ahead = np.array([tip.x - before.x, tip.y - before.y])
            if not np.hypot(*ahead):
                continue
            ahead /= np.hypot(*ahead)
            for turn in np.radians(CROSSING_TURNS):
                way = np.array(
                    [
                        ahead[0] * np.cos(turn) - ahead[1] * np.sin(turn),
                        ahead[0] * np.sin(turn) + ahead[1] * np.cos(turn),
                    ]
                )
                here = np.array([tip.x, tip.y])
                ray = shapely.LineString([here + way * 0.1, here + way * max_length])
                hits = [
                    (shapely.shortest_line(tip, shapely.intersection(ray, geometries[j])), j)
                    for j in walk[walk_tree.query(ray, predicate="intersects")]
                    if j != i
                ]
                if hits:
                    link, j = min(hits, key=lambda hit: hit[0].length)
                    links.append((int(i), int(j), link, int(i)))
                    break
    return links


def _missing_sidewalks(
    lines: gpd.GeoDataFrame,
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    ends: tuple,
    network: np.ndarray,
    buildings: np.ndarray,
    reach: float,
    width: float,
) -> list[tuple]:
    """The missing ends of the drawn sidewalks, as links for :func:`_cut_in`: ``(row it starts
    from, row it reaches, line, row of the sidewalk)``.

    A sidewalk that ends beside a road and meets nothing there is carried on along the road, at the
    distance it had, up to the first walkway or street it meets; the service roads it crosses are
    joined to it. Only where the road

    - is one of :data:`FILL_HIGHWAYS`, in no street with other roads, and no square;
    - has a tag of its own that says there is a sidewalk on that side, piece by piece;

    and never through a building, nor across a road the network left out (that would be a crossing
    nobody has drawn), nor where another road runs parallel on the outer side, within ``width``
    and with no building before it: that is the middle of a street. ``reach`` is how far
    from its road a sidewalk can stand, ``buildings`` the ones that can stand between two roads."""
    node, leave, at = ends
    highway, footway = _tag(lines, "highway"), _tag(lines, "footway")
    ground, is_road = work["ground"].to_numpy(bool), work["is_road"].to_numpy(bool)
    on = network & (node[:, 0] >= 0)
    roads = np.flatnonzero(is_road & ground & (node[:, 0] >= 0))
    walk = np.flatnonzero(on & ~is_road & ground)
    if not len(roads) or not len(walk):
        return []
    degree = np.bincount(node[on].ravel(), minlength=node.max() + 1)
    service = np.array([h == "service" for h in highway], dtype=bool)
    alone = (
        np.array([h in FILL_HIGHWAYS for h in highway], dtype=bool)
        & is_road
        & ground
        & status["street_role"].isna().to_numpy()
        & ~status["square"].to_numpy(bool)
    )
    tagged = np.column_stack(
        [status[c].isin(["attached", "separate"]).to_numpy() for c in ("tag_left", "tag_right")]
    )
    street = _objects(status["street"])
    joined = np.flatnonzero(on & ground)
    wide = roads[~service[roads]]
    road_tree, walk_tree = shapely.STRtree(geometries[roads]), shapely.STRtree(geometries[walk])
    net_tree, wide_tree = shapely.STRtree(geometries[joined]), shapely.STRtree(geometries[wide])
    wall_tree = shapely.STRtree(buildings)

    def heading(row: int, along: float) -> np.ndarray:
        x, y = _tangents(geometries[[row]], np.array([along]))
        return np.array([x[0], y[0]]) / max(np.hypot(x[0], y[0]), 1e-9)

    def parallel(a: np.ndarray, b: np.ndarray) -> bool:
        return abs(float(a @ b)) >= np.cos(np.radians(SIDEWALK_MAX_ANGLE))

    def beside(tip, ahead: np.ndarray) -> tuple[int, bool] | None:
        """The road the sidewalk runs along where it ends, and whether it is drawn that way."""
        here = shapely.Point(tip.x - 3 * ahead[0], tip.y - 3 * ahead[1])
        best = None
        for j in roads[road_tree.query(here, predicate="dwithin", distance=reach)]:
            away = geometries[j].distance(here)
            along = heading(j, geometries[j].project(here))
            if away > 1.0 and parallel(along, ahead) and (best is None or away < best[0]):
                best = away, int(j), bool(along @ ahead > 0)
        return None if best is None else best[1:]

    def carried_on(j: int, forward: bool, left: bool, tip):
        """The road from beside ``tip`` on, as far as it can carry the sidewalk, and its rows."""

        def has_sidewalk(row: int, forward: bool) -> bool:
            return bool(alone[row] and tagged[row, 0 if left == forward else 1])

        line = geometries[j] if forward else shapely.reverse(geometries[j])
        start = line.project(tip)
        if start > line.length - 0.1:  # the road is cut here: what counts is the next piece
            start = line.length
        elif not has_sidewalk(j, forward):
            return None
        xy = [tuple(c) for c in shapely.get_coordinates(substring(line, start, line.length))]
        rows, end, length = [j], 1 if forward else 0, line.length - start
        while length < FILL_MAX_LENGTH:
            onward = [
                (k, e)
                for k, e in at[int(node[rows[-1], end])]
                if k not in rows
                and street[k] == street[j]
                and has_sidewalk(k, e == 0)
                and _in_line(leave[rows[-1], end], leave[k, e], FILL_MAX_ANGLE)
            ]
            if len(onward) != 1:
                break
            k, e = onward[0]
            piece = shapely.get_coordinates(geometries[k])
            xy += [tuple(c) for c in (piece if e == 0 else piece[::-1])[1:]]
            rows.append(k)
            end, length = 1 - e, length + geometries[k].length
        return (shapely.LineString(xy), rows) if len(xy) > 1 else None

    def in_the_middle(path, left: bool) -> bool:
        found = 0
        shares = np.linspace(0.1, 0.9, 7)
        for share in shares:
            here = path.interpolate(share, normalized=True)
            x, y = _tangents(np.array([path], dtype=object), np.array([share * path.length]))
            way = np.array([x[0], y[0]]) / max(np.hypot(x[0], y[0]), 1e-9)
            out = np.array([-way[1], way[0]]) * (1 if left else -1)
            ray = shapely.LineString(
                [(here.x, here.y), (here.x + width * out[0], here.y + width * out[1])]
            )
            wall = min(
                (
                    here.distance(ray.intersection(buildings[b]))
                    for b in wall_tree.query(ray, predicate="intersects")
                ),
                default=np.inf,
            )
            for k in wide[wide_tree.query(ray, predicate="intersects")]:
                hit = shapely.shortest_line(here, ray.intersection(geometries[k]))
                if hit.length < wall and parallel(
                    heading(k, geometries[k].project(shapely.get_point(hit, -1))), way
                ):
                    found += 1
                    break
        return found >= len(shares) / 2

    fills = []
    drawn = np.array(
        [h == "footway" and f in (None, "sidewalk") for h, f in zip(highway, footway, strict=True)],
        dtype=bool,
    )
    for i in walk[drawn[walk]]:
        for end in (0, 1):
            tip = shapely.get_point(geometries[i], 0 if end == 0 else -1)
            if (
                degree[node[i, end]] != 1
                or len(walk_tree.query(tip, predicate="dwithin", distance=0.05)) > 1
            ):
                continue
            back = min(5.0, geometries[i].length)
            before = geometries[i].interpolate(back if end == 0 else geometries[i].length - back)
            ahead = np.array([tip.x - before.x, tip.y - before.y])
            if not np.hypot(*ahead):
                continue
            ahead /= np.hypot(*ahead)
            road = beside(tip, ahead)
            if road is None:
                continue
            j, forward = road
            foot = geometries[j].interpolate(geometries[j].project(tip))
            away = np.array([tip.x - foot.x, tip.y - foot.y])
            left = bool(ahead[0] * away[1] - ahead[1] * away[0] > 0)
            onward = carried_on(j, forward, left, tip)
            if onward is None:
                continue
            axis, rows = onward
            path = shapely.offset_curve(
                axis, np.hypot(*away) * (1 if left else -1), join_style="mitre"
            )
            if path.geom_type != "LineString" or path.is_empty:
                continue
            xy = shapely.get_coordinates(path)
            if np.hypot(*(xy[0] - [tip.x, tip.y])) > np.hypot(*(xy[-1] - [tip.x, tip.y])):
                xy = xy[::-1]
            # A little past the end of the road, to touch the street it ends on.
            step = xy[-1] - xy[-2]
            xy = np.vstack(
                [[tip.x, tip.y], xy[1:], xy[-1] + step / max(np.hypot(*step), 1e-9) * FILL_REACH]
            )
            path = shapely.LineString(xy)

            meets = []  # how far along, the row met, where
            for k in joined[net_tree.query(path, predicate="intersects")]:
                if k == i or k in rows:
                    continue
                for part in shapely.get_parts(shapely.intersection(path, geometries[k])):
                    point = shapely.get_point(part, 0) if part.geom_type != "Point" else part
                    if path.project(point) > 0.05:
                        meets.append((path.project(point), int(k), point))
            for k in walk[walk_tree.query(path, predicate="dwithin", distance=FILL_REACH)]:
                if k == i:
                    continue
                near = shapely.get_parts(
                    shapely.intersection(path, shapely.buffer(geometries[k], FILL_REACH))
                )
                along = min(
                    (
                        path.project(shapely.get_point(part, 0))
                        for part in near
                        if part.geom_type == "LineString"
                    ),
                    default=None,
                )
                if along is not None and not any(m == k and a < along + 6 for a, m, _ in meets):
                    meets.append(
                        (
                            along,
                            int(k),
                            shapely.get_point(
                                shapely.shortest_line(path.interpolate(along), geometries[k]), -1
                            ),
                        )
                    )
            meets.sort(key=lambda m: m[0])
            stop = next((n for n, m in enumerate(meets) if not service[m[1]]), None)
            if stop is None:
                continue
            whole = substring(path, 0, meets[stop][0])
            if whole.geom_type != "LineString":  # it touches the walkway where it starts
                whole = shapely.LineString([tip, meets[stop][2]])
            walls = buildings[wall_tree.query(whole, predicate="intersects")]
            # Up to a metre before its end, where it meets a street of the network.
            across = wide[
                wide_tree.query(
                    substring(whole, 0, max(whole.length - 1.0, 0.0)),
                    predicate="dwithin",
                    distance=NODE_TOLERANCE,
                )
            ]
            if (
                any(shapely.length(shapely.intersection(whole, b)) > 1.0 for b in walls)
                or not set(across.tolist()) <= {*rows, meets[stop][1]}
                or in_the_middle(whole, left)
            ):
                continue
            fills.append((whole, int(i), tip, meets[: stop + 1], path))

    links, taken = [], []
    for whole, i, tip, meets, path in sorted(fills, key=lambda f: (f[0].length, f[1])):
        # The same gap, from its other end.
        if any(whole.hausdorff_distance(other) < 4.0 for other in taken):
            continue
        taken.append(whole)
        start, row, first = 0.0, i, tip
        for along, k, point in meets:
            inner = [
                c
                for c in shapely.get_coordinates(path)
                if start + 0.01 < path.project(shapely.Point(c)) < along - 0.01
            ]
            links.append(
                (
                    row,
                    k,
                    shapely.LineString(
                        [(first.x, first.y), *map(tuple, inner), (point.x, point.y)]
                    ),
                    i,
                )
            )
            start, row, first = along, k, point
    return links


def _area_surfaces(
    lines: gpd.GeoDataFrame, geometries: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """For each line the number of the pedestrian area whose outer outline it is part of, -1 for
    any other line, and the surfaces of the areas, holes filled."""
    number = np.full(len(lines), -1, dtype=int)
    outer = np.flatnonzero(
        np.array([r == "outer" for r in lines["area_ring"]], dtype=bool)
        if "area_ring" in lines and "id" in lines
        else []
    )
    if not len(outer):
        return number, np.array([], dtype=object)
    number[outer], _ = pd.factorize(lines["id"].to_numpy(dtype=object)[outer])
    surfaces = [
        shapely.unary_union(shapely.get_parts(shapely.polygonize(geometries[rows])))
        for rows in pd.Series(outer).groupby(number[outer]).agg(list)
    ]
    return number, np.array(surfaces, dtype=object)


def _across(
    points: np.ndarray,
    out: np.ndarray,
    heading: np.ndarray,
    of: np.ndarray,
    geometries: np.ndarray,
    targets: np.ndarray,
) -> pd.DataFrame:
    """The lines of ``targets`` (rows of ``geometries``) met going out from each point (``out``, one
    direction per point) up to :data:`SIDEWALK_MAX_OFFSET`, where they run parallel to ``heading``:
    the point, the row met and how far it is, nearest first. The line a point is on (``of``) is
    not met."""
    xy = shapely.get_coordinates(points)
    rays = shapely.linestrings(np.stack([xy + out * 0.2, xy + out * SIDEWALK_MAX_OFFSET], axis=1))
    p, k = shapely.STRtree(geometries[targets]).query(rays, predicate="intersects")
    k = targets[k]
    p, k = p[of[p] != k], k[of[p] != k]
    far = shapely.distance(points[p], shapely.intersection(rays[p], geometries[k]))
    met = shapely.points(xy[p] + out[p] * far[:, None])
    ux, uy = _tangents(geometries[k], shapely.line_locate_point(geometries[k], met))
    parallel = (
        _bearing_gap(
            np.degrees(np.arctan2(heading[p, 1], heading[p, 0])) % 180.0,
            np.degrees(np.arctan2(uy, ux)) % 180.0,
        )
        <= SIDEWALK_MAX_ANGLE
    )
    return pd.DataFrame(
        {"p": p[parallel], "row": k[parallel], "far": far[parallel], "met": met[parallel]}
    ).sort_values("far", kind="stable")


def _walked_sides(
    work: pd.DataFrame,
    geometries: np.ndarray,
    level: np.ndarray,
    ends: tuple,
    network: np.ndarray,
    candidates: np.ndarray,
    buildings: np.ndarray,
    reach: float,
    link_reach: float,
    areas: tuple[np.ndarray, np.ndarray],
) -> tuple[np.ndarray, list[tuple]]:
    """The roads of ``candidates`` walked from one end to the other on both sides, on the drawn
    walkways of the network, and the links that finish the sidewalks that stop short beside them,
    for :func:`_cut_in`.

    Tags are not read, nor the type and the name of a walkway. What a side needs:

    - a walkway along the road (:data:`WALKED_STEP`): the first one before the houses, not beyond
      another road parallel to it, within ``reach`` or along the houses, in the same connected
      part of the network as the road or in the main one; a crossing carries it over the mouth of
      a side street, but crossings alone are no side: the middle of a junction is judged as one
      (:func:`_junction_roads`);
    - that is not, past ``link_reach``, the outline of a square the road runs through
      (``areas``, :func:`_area_surfaces`): it goes round the square. Nearer than that the area
      is the street itself, drawn from front to front, and its outline the two sidewalks;
    - that keeps along it: it does not drift away at :data:`SIDE_ROAD_MAX_DIVERGENCE` degrees or
      more, like a path that leaves for the middle of a garden;
    - with no gap that cannot be walked round, and up to the ends of the road, but for the corners;
    - that does not end in nothing beside the road, unless the road is a dead end: one that does
      is carried on straight ahead to the first line of the network, within ``link_reach``, never
      through a building nor across a road the network left out; with nothing there, the road
      stays."""
    n = len(geometries)
    goes = np.zeros(n, dtype=bool)
    node, _, _ = ends
    is_road, crossing = work["is_road"].to_numpy(bool), work["crossing"].to_numpy(bool)
    on = network & (node[:, 0] >= 0)
    lengths = np.array([g.length if g is not None else 0.0 for g in geometries])
    walk = np.flatnonzero(on & ~is_road)
    rows = np.flatnonzero(candidates & on & is_road & (lengths >= 3 * WALKED_STEP))
    if not len(walk) or not len(rows):
        return goes, []
    near = shapely.STRtree(geometries[walk]).query(
        geometries[rows], predicate="dwithin", distance=SIDEWALK_MAX_OFFSET
    )[0]
    rows = rows[np.unique(near)]
    if not len(rows):
        return goes, []
    roads = np.flatnonzero(is_road & (node[:, 0] >= 0))
    part = _parts(geometries, network)
    counts, of, _, at = _sampled(geometries[rows], WALKED_STEP)
    own = geometries[rows][of]
    points = shapely.line_interpolate_point(own, at)
    heading = np.column_stack(_tangents(own, at))
    heading /= np.maximum(np.hypot(*heading.T), 1e-9)[:, None]
    xy = shapely.get_coordinates(points)
    wall_tree = shapely.STRtree(buildings)
    outline, surfaces = areas
    p, a = shapely.STRtree(surfaces).query(points, predicate="within")
    crossed_areas = p * max(len(surfaces), 1) + a
    sides = []
    for sign in (1.0, -1.0):
        out = sign * np.column_stack([-heading[:, 1], heading[:, 0]])
        rays = shapely.linestrings(
            np.stack([xy + out * 0.2, xy + out * (SIDEWALK_MAX_OFFSET + WALKED_FRONT)], axis=1)
        )
        wall = np.full(len(points), np.inf)
        p, b = wall_tree.query(rays, predicate="intersects")
        np.minimum.at(
            wall, p, shapely.distance(points[p], shapely.intersection(rays[p], buildings[b]))
        )
        beyond = _across(points, out, heading, rows[of], geometries, roads)
        beyond = beyond[level[beyond["row"]] == level[rows[of[beyond["p"]]]]]
        next_road = np.full(len(points), np.inf)
        np.minimum.at(next_road, beyond["p"], beyond["far"])
        found = _across(points, out, heading, rows[of], geometries, walk)
        p, k, far = (found[c].to_numpy() for c in ("p", "row", "far"))
        road = rows[of[p]]
        ok = (
            (far <= next_road[p] + 1.0)
            & ((part[k] == part[road]) | (part[k] == 0))
            & ((level[road] == LEVEL_GROUND) | (level[k] == level[road]))
        )
        round_square = (outline[k] >= 0) & (far > link_reach)
        ok &= ~(round_square & np.isin(p * max(len(surfaces), 1) + outline[k], crossed_areas))
        # Past the front of a building only under the building itself: an arcade.
        arcade = np.zeros(len(p), dtype=bool)
        arcade[wall_tree.query(found["met"].to_numpy(), predicate="dwithin", distance=1.0)[0]] = (
            True
        )
        ok &= (far <= wall[p] + 1.0) | (arcade & (far <= wall[p] + WALKED_ARCADE))
        first = found[ok].drop_duplicates("p")
        far, line = np.full(len(points), np.inf), np.full(len(points), -1)
        far[first["p"]], line[first["p"]] = first["far"], first["row"]
        sides.append((far, line, np.isfinite(wall) & (wall <= far + WALKED_FRONT)))

    # The walkways as a graph, to walk round a gap.
    steps: dict[int, list[tuple[int, float, int]]] = defaultdict(list)
    for i in walk:
        a, b = int(node[i, 0]), int(node[i, 1])
        steps[a].append((b, lengths[i], int(i)))
        steps[b].append((a, lengths[i], int(i)))
    degree = np.bincount(node[on].ravel(), minlength=node.max() + 1)
    drawn_at = np.bincount(node[node[:, 0] >= 0].ravel(), minlength=node.max() + 1)
    joined = np.flatnonzero(on)
    net_tree, road_tree = shapely.STRtree(geometries[joined]), shapely.STRtree(geometries[roads])

    def walked(line: int, here, limit: float):
        """The walkways reached on walkways from the point ``here`` of ``line`` in ``limit``
        metres."""
        along = geometries[line].project(here)
        heap = [(along, int(node[line, 0])), (lengths[line] - along, int(node[line, 1]))]
        heapq.heapify(heap)
        seen = set()
        while heap:
            far, x = heapq.heappop(heap)
            if x in seen or far > limit:
                continue
            seen.add(x)
            for y, length, i in steps[x]:
                yield i
                heapq.heappush(heap, (far + length, y))

    def carried_on(line: int, end: int, road: int):
        """The link from an end of ``line`` in nothing straight on to the line in front."""
        tip = shapely.get_point(geometries[line], 0 if end == 0 else -1)
        back = min(5.0, lengths[line])
        before = geometries[line].interpolate(back if end == 0 else lengths[line] - back)
        ahead = np.array([tip.x - before.x, tip.y - before.y])
        if not np.hypot(*ahead):
            return None
        ahead /= np.hypot(*ahead)
        here = np.array([tip.x, tip.y])
        ray = shapely.LineString([here + ahead * 0.1, here + ahead * link_reach])
        hits = [
            (shapely.shortest_line(tip, shapely.intersection(ray, geometries[j])), int(j))
            for j in joined[net_tree.query(ray, predicate="intersects")]
            if j not in (line, road)
        ]
        if not hits:
            return None
        link, j = min(hits, key=lambda hit: hit[0].length)
        walls = buildings[wall_tree.query(link, predicate="intersects")]
        crossed = roads[road_tree.query(link, predicate="intersects")]
        if any(shapely.length(shapely.intersection(link, b)) > 1.0 for b in walls) or len(
            np.setdiff1d(crossed, [j])
        ):
            return None
        return line, j, link, line

    def side(road: int, first: int, count: int, which: int) -> list[tuple] | None:
        """The links one side needs, none for a side walked as it is; None for one that is not."""
        far, line, front = (a[first : first + count] for a in sides[which])
        drawn = np.isfinite(far)
        front = front & drawn
        ok = drawn & ((far <= reach) | (front & (front.sum() >= 0.5 * drawn.sum())))
        length, where = lengths[road], at[first : first + count]
        if ok.sum() < 2 or (ok.mean() < 0.5 and length > 2 * WALKED_CORNER):
            return None
        if crossing[line[ok]].mean() > 0.5:
            return None
        spread = np.percentile(far[ok], 90) - np.percentile(far[ok], 10)
        if np.degrees(np.arctan2(spread, 0.8 * ok.mean() * length)) >= SIDE_ROAD_MAX_DIVERGENCE:
            return None
        found = np.flatnonzero(ok)
        for a, b in zip(found[:-1], found[1:], strict=True):
            if b - a > 2 and line[a] != line[b]:
                limit = WALKED_ROUND * (where[b] - where[a]) + WALKED_SLACK
                if line[b] not in walked(line[a], points[first + a], limit):
                    return None
        links = []
        for last, end in ((found[0], 0), (found[-1], 1)):
            gap = where[last] if end == 0 else length - where[last]
            tip = shapely.get_point(geometries[road], 0 if end == 0 else -1)
            if gap > reach + WALKED_STEP and (
                gap > WALKED_CORNER
                or not any(
                    shapely.distance(geometries[i], tip) <= reach
                    for i in walked(
                        line[last], points[first + last], WALKED_ROUND * gap + WALKED_SLACK
                    )
                )
            ):
                return None
            if drawn_at[node[road, end]] < 2:
                continue  # a dead-end road: its sidewalk may end there too
            i = int(line[last])
            here = points[first + last]
            here = geometries[i].interpolate(geometries[i].project(here))
            for e in (0, 1):
                stop = shapely.get_point(geometries[i], 0 if e == 0 else -1)
                if degree[node[i, e]] < 2 and here.distance(stop) < gap + WALKED_STEP:
                    link = carried_on(i, e, road)
                    if link is None:
                        return None
                    links.append(link)
                    break
        return links

    starts = np.cumsum(counts) - counts
    links: dict[tuple[int, int], tuple] = {}
    for road, first, count in zip(rows, starts, counts, strict=True):
        left = side(int(road), first, count, 0)
        right = None if left is None else side(int(road), first, count, 1)
        if right is not None:
            goes[road] = True
            links.update({(i, j): (i, j, link, own) for i, j, link, own in left + right})
    return goes, list(links.values())


def _closing_roads(
    work: pd.DataFrame, node: np.ndarray, lengths: np.ndarray, network: np.ndarray, walk: np.ndarray
) -> np.ndarray:
    """The roads of the network between two crossings that end on them, on one street and no
    longer than the widest ring: a side road whose sidewalk is not drawn, where the crossings of a
    corso stop. ``walk`` are the rows of the pedestrian lines."""
    degree = np.bincount(node[walk].ravel(), minlength=node.max() + 1)
    ends = np.unique(node[walk[work["crossing"].to_numpy(bool)[walk]]])
    ends = set(ends[degree[ends] == 1].tolist())
    own = _objects(work["own_name"])
    streets: dict[str, nx.Graph] = defaultdict(nx.Graph)
    for i in np.flatnonzero(
        network & work["is_road"].to_numpy(bool) & work["ground"].to_numpy(bool) & (node[:, 0] >= 0)
    ):
        if own[i] is not None:
            a, b = int(node[i, 0]), int(node[i, 1])
            graph = streets[own[i]]
            if not graph.has_edge(a, b) or graph.edges[a, b]["length"] > lengths[i]:
                graph.add_edge(a, b, length=float(lengths[i]), row=int(i))
    closing: set[int] = set()
    for graph in streets.values():
        stops = [x for x in graph if x in ends]
        if len(stops) < 2:
            continue
        for x in stops:
            _, path = nx.single_source_dijkstra(
                graph, x, cutoff=2 * JUNCTION_MAX_RADIUS, weight="length"
            )
            for y in stops:
                if y > x and y in path:
                    closing |= {
                        graph.edges[a, b]["row"]
                        for a, b in zip(path[y][:-1], path[y][1:], strict=True)
                    }
    return np.array(sorted(closing), dtype=int)


def _junction_roads(
    work: pd.DataFrame,
    geometries: np.ndarray,
    node: np.ndarray,
    lengths: np.ndarray,
    network: np.ndarray,
    lined: np.ndarray,
    kept: np.ndarray,
) -> np.ndarray:
    """The roads in the middle of a junction, walked round on the ring of walkways and crossings
    about it (:data:`JUNCTION_MAX_RADIUS`). ``lined`` are the roads with a walkway drawn beside
    them; a line in ``kept`` never goes. Returns a mask."""
    out = np.zeros(len(work), dtype=bool)
    ground = work["ground"].to_numpy(bool) & (node[:, 0] >= 0)
    is_road = work["is_road"].to_numpy(bool)
    crossing = work["crossing"].to_numpy(bool)
    walk = np.flatnonzero(network & ground & ~is_road)
    roads = np.flatnonzero(is_road & ground)
    if not crossing[walk].any() or not len(roads):
        return out
    closing = _closing_roads(work, node, lengths, network, walk)
    faces = np.array(
        shapely.get_parts(shapely.polygonize(geometries[np.r_[walk, closing]])), dtype=object
    )
    # The nodes where three pieces of road meet, in the network or not.
    ends, first, pieces = np.unique(node[roads].ravel(), return_index=True, return_counts=True)
    points = np.column_stack(
        [shapely.get_point(geometries[roads], 0), shapely.get_point(geometries[roads], -1)]
    ).ravel()
    meeting = points[first[pieces >= JUNCTION_MIN_ROADS]]
    if not len(faces) or not len(meeting):
        return out
    drawn = walk[crossing[walk]]
    f, _ = shapely.STRtree(geometries[drawn]).query(shapely.boundary(faces), predicate="contains")
    crossings = np.bincount(f, minlength=len(faces))
    f, _ = shapely.STRtree(meeting).query(faces, predicate="contains")
    ring = (crossings >= JUNCTION_MIN_CROSSINGS) & (np.bincount(f, minlength=len(faces)) > 0)
    ring[ring] = (
        shapely.length(shapely.maximum_inscribed_circle(faces[ring], tolerance=0.5))
        <= JUNCTION_MAX_RADIUS
    )
    faces = faces[ring]
    inside = np.setdiff1d(roads, closing)
    if not len(faces) or not len(inside):
        return out
    middle = shapely.line_interpolate_point(geometries[inside], 0.5, normalized=True)
    r, f = shapely.STRtree(faces).query(middle, predicate="within")
    whole = shapely.covered_by(geometries[inside[r]], shapely.buffer(faces[f], 0.3))
    found = pd.DataFrame({"row": inside[r[whole]], "face": f[whole]})
    found["area"] = shapely.area(faces)[found["face"]]
    found = found.sort_values("area").drop_duplicates("row")
    out[found["row"]] = True

    # A named street that lies mostly in there, with no walkway beside it, stays. It is looked at
    # whole, the pieces another rule has already removed too.
    own, place = _objects(work["own_name"]), work["place"].to_numpy(bool)
    named = found[[own[i] is not None and not place[i] for i in found["row"]]]
    for (_, name), rows in named.groupby(["face", own[named["row"]]])["row"]:
        rows = rows.to_numpy()
        length = lengths[rows].sum()
        if lengths[rows[lined[rows]]].sum() >= JUNCTION_STREET_LINED * length:
            continue
        street = np.flatnonzero(is_road & (own == name))
        a, b = shapely.STRtree(geometries[street]).query(
            geometries[street], predicate="dwithin", distance=JUNCTION_STREET_GAP
        )
        mine = set(np.flatnonzero(np.isin(street, rows)).tolist())
        near = [
            i
            for part in nx.connected_components(nx.Graph(zip(a, b, strict=True)))
            if part & mine
            for i in part
        ]
        if length >= JUNCTION_STREET_SHARE * lengths[street[near]].sum():
            out[rows] = False
    return out & network & ~kept


def _settle(
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    put_back: bool = True,
    ends: tuple | None = None,
) -> pd.DataFrame:
    """``status`` (:func:`_rules`) with the rules that look at the network: the roads in the middle
    of a junction (:func:`_junction_roads`) and the stubs (:func:`_with_stubs`) go.

    With ``put_back``, the removed lines the network needs go back (:func:`_reconnect`):
    ``removed_by`` still says which rule took them, ``kept_by`` why they are back, and ``drop``
    is False."""
    n = len(status)
    ends = _end_nodes(geometries) if ends is None else ends
    node = ends[0]
    lengths = np.array([g.length if g is not None else 0.0 for g in geometries])
    ruled, kept_by = _objects(status["removed_by"]), _objects(status["kept_by"])
    kept = np.array([v is not None for v in kept_by], dtype=bool)
    usable = work["usable"].to_numpy(bool)
    out_of = lambda by: np.array([v is not None for v in by], dtype=bool)  # noqa: E731

    back = np.zeros(n, dtype=bool)
    removed_by = _with_stubs(work, lengths, ends, kept, ruled, back)
    lined = ((status["side_left"] == "walkway") | (status["side_right"] == "walkway")).to_numpy()
    junction = _junction_roads(
        work, geometries, node, lengths, (usable | kept) & ~out_of(removed_by), lined, kept
    )
    if junction.any():
        ruled[junction] = "junction"
        removed_by = _with_stubs(work, lengths, ends, kept, ruled, back)

    # What the network needs goes back: the lines that join a part cut off. A line that goes back
    # can make a stub no stub: repeated until nothing changes. Only what is in the network without
    # the rules can be put back, and the connectors.
    if put_back:
        may_join = work["may_join"].to_numpy(bool)
        goes_back = work["goes_back"].to_numpy(bool)
        for _ in range(10):
            out_now = out_of(removed_by)
            network = ((usable | kept) & ~out_now) | back
            joins = _reconnect(geometries, network, may_join | (goes_back & out_now), lengths)
            if not joins.any():
                break
            back |= joins
            kept_by[joins] = "reconnects"
            removed_by = _with_stubs(work, lengths, ends, kept, ruled, back)
    return status.assign(removed_by=removed_by, kept_by=kept_by, drop=out_of(removed_by) & ~back)


# ── the tags as the rules read them ───────────────────────────────────────────
def _with_written_sidewalk(features: gpd.GeoDataFrame) -> np.ndarray:
    """True for a line whose tags put a sidewalk on it (``sidewalk=yes|both|left|right``)."""
    return np.array(["attached" in sides for sides in _all_sides(features)], dtype=bool)


def _tagged_cycleways(features: gpd.GeoDataFrame) -> np.ndarray:
    """The plain cycleways with a sidewalk in their own tags and no walkway drawn beside them: they
    stand for it. Returns a mask."""
    lines = shapely.line_merge(np.asarray(_projected(features).geometry.values))
    highway, foot, footway = (
        np.array(_tag(features, tag), dtype=object) for tag in ("highway", "foot", "footway")
    )
    hybrid = _hybrid_mask(features)
    out = (
        (highway == "cycleway")
        & ~hybrid
        & _with_written_sidewalk(features)
        & ~np.isin(foot.astype(str), list(FOOT_NO_VALUES))
    )
    if out.any():
        walkway = (
            (np.isin(highway.astype(str), ["footway", "path", "pedestrian", "steps"]) | hybrid)
            & (foot != "no")
            & (footway != "crossing")
        )
        out &= ~_doubled_cycleways(lines, out, walkway, _levels(features))
    return out


def _outer_cycleways(features: gpd.GeoDataFrame, reach: float) -> np.ndarray:
    """The plain cycleways that are the outer side of a street: going out from the road there is the
    cycleway, no walkway within ``reach`` on that side, and no other road. One nobody may walk on
    (``foot=no``) never is. Returns a mask."""
    lines = shapely.line_merge(np.asarray(_projected(features).geometry.values))
    n, length, level = len(lines), shapely.length(lines), _levels(features)
    out = np.zeros(n, dtype=bool)
    highway, foot, footway, access = (
        np.array(_tag(features, tag), dtype=object).astype(str)
        for tag in ("highway", "foot", "footway", "access")
    )
    hybrid = _hybrid_mask(features)
    bridge = np.array([b not in (None, "no") for b in _tag(features, "bridge")], dtype=bool)
    valid = (shapely.get_type_id(lines) == 1) & (length > 0)
    cycleways = np.flatnonzero(
        valid
        & (highway == "cycleway")
        & ~hybrid
        & ~np.isin(foot, ["no", "private", "use_sidepath"])
    )
    roads = np.flatnonzero(valid & np.isin(highway, list(OUTER_CYCLEWAY_ROADS)))
    walkways = np.flatnonzero(
        valid
        & (np.isin(highway, ["footway", "path", "pedestrian"]) | hybrid)
        & (foot != "no")
        & (footway != "crossing")
        & ~np.isin(access, list(EXCLUDED_ACCESS_VALUES))
    )
    if not len(cycleways) or not len(roads):
        return out

    def direction(rows: np.ndarray, at: np.ndarray) -> np.ndarray:
        a = shapely.line_interpolate_point(lines[rows], np.maximum(at - 2.0, 0.0))
        b = shapely.line_interpolate_point(lines[rows], np.minimum(at + 2.0, length[rows]))
        v = shapely.get_coordinates(b) - shapely.get_coordinates(a)
        return v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]

    def beside(
        points: np.ndarray, rows: np.ndarray, distance: np.ndarray | float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The lines of ``rows`` parallel to the cycleway at each point: point, line, and how far
        along the line."""
        p, k = shapely.STRtree(lines[rows]).query(points, predicate="dwithin", distance=distance)
        k = rows[k]
        at = shapely.line_locate_point(lines[k], points[p])
        same = np.abs((heading[p] * direction(k, at)).sum(axis=1)) > 0.94
        return p[same], k[same], at[same]

    count = np.maximum(1, (length[cycleways] // OUTER_CYCLEWAY_STEP).astype(int))
    of = np.repeat(np.arange(len(cycleways)), count)
    number = np.arange(len(of)) - np.repeat(np.cumsum(count) - count, count)
    own = cycleways[of]
    at = (number + 0.5) / count[of] * length[own]
    points, heading = shapely.line_interpolate_point(lines[own], at), direction(own, at)

    # The road beside each point: the nearest one.
    p, k, _ = beside(points, roads, reach)
    fine = level[k] == level[own[p]]
    p, k = p[fine], k[fine]
    order = np.lexsort((k, shapely.distance(points[p], lines[k]), p))
    p, first = np.unique(p[order], return_index=True)
    road = np.full(len(points), -1)
    road[p] = k[order][first]
    p = np.flatnonzero(road >= 0)
    # No other road further out.
    here = shapely.get_coordinates(points[p])
    away = here - shapely.get_coordinates(
        shapely.line_interpolate_point(
            lines[road[p]], shapely.line_locate_point(lines[road[p]], points[p])
        )
    )
    away /= np.maximum(np.hypot(*away.T), 1e-9)[:, None]
    outwards = shapely.linestrings(np.stack([here + 0.5 * away, here + reach * away], axis=1))
    beyond = np.unique(shapely.STRtree(lines[roads]).query(outwards, predicate="intersects")[0])
    p = np.delete(p, beyond)
    # No walkway on that side: from a bridge, one on another bridge counts wherever it is.
    if len(walkways) and len(p):
        q, k, _ = beside(points, walkways, np.where(bridge[own], 2 * reach, reach))
        mine = np.isin(q, p)
        q, k = q[mine], k[mine]
        far = shapely.distance(points[q], lines[k])
        counts = (far <= reach) | bridge[k]
        link = shapely.shortest_line(points[q], lines[k])
        counts &= (bridge[own[q]] & bridge[k]) | ~shapely.crosses(link, lines[road[q]])
        p = np.setdiff1d(p, q[counts])
    share = np.bincount(of[p], minlength=len(cycleways)) / count
    out[cycleways[share >= OUTER_CYCLEWAY_SHARE]] = True
    return out


def _as_judged(features: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, dict]:
    """``features`` with the tags as the rules read them (``docs/osm_manual.md``, sections 3.2 and
    8): without the ``access`` that says nothing of walkers (:data:`ACCESS_UNREAD_HIGHWAYS`), and
    with the plain cycleways that stand for a sidewalk open to them. The marks say which they are:
    ``tagged_cycleway`` (:func:`_tagged_cycleways`) and ``outer_cycleway``
    (:func:`_outer_cycleways`). And the distances of the city
    (:func:`sidewalk_limits`), read before a cycleway is taken for a sidewalk."""
    out = features.copy()
    for tag in ("access", "foot"):
        out[tag] = out[tag].astype(object) if tag in out else None
    highway = np.array(_tag(features, "highway"), dtype=object).astype(str)
    access = np.array(_tag(features, "access"), dtype=object).astype(str)
    unread = np.isin(highway, list(ACCESS_UNREAD_HIGHWAYS)) & np.isin(
        access, list(EXCLUDED_ACCESS_VALUES)
    )
    out["access"] = np.where(unread, None, out["access"].to_numpy(object))
    if "tagged_cycleway" not in out:
        out["tagged_cycleway"] = _tagged_cycleways(out)
    foot = out["foot"].to_numpy(object, copy=True)
    foot[out["tagged_cycleway"].to_numpy(bool)] = "designated"
    out["foot"] = foot
    limits = sidewalk_limits(out)
    outer = _outer_cycleways(out, limits["walked"])
    out["outer_cycleway"] = outer
    foot = foot.copy()
    foot[outer] = "designated"
    out["foot"] = foot
    return out, limits


def _status(
    features: gpd.GeoDataFrame, *args: Any, put_back: bool = True, **rules: Any
) -> tuple[pd.DataFrame, np.ndarray, dict]:
    """The status of every row of ``features`` (:func:`_rules`, then :func:`_settle`), its
    projected geometries, and what was read from the city."""
    features, limits = _as_judged(features)
    status, work, geometries, read = _rules(features, *args, limits=limits, **rules)
    return _settle(status, work, geometries, put_back), geometries, read


_STATUS_COLUMNS = [
    "side_left",
    "side_right",
    "sidewalk_left",
    "sidewalk_right",
    "sidewalk_line_left",
    "sidewalk_line_right",
    "tag_left",
    "tag_right",
    "street",
    "street_name_inherited",
    "square",
    "street_group",
    "street_role",
    "side_road_left_out",
    "turns_back",
    "sidewalk_carried",
    "removed_by",
    "kept_by",
    "drop",
]


def _line_ends(line) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """The two ends of a line, to the millimetre; None for anything but a LineString."""
    if line is None or line.geom_type != "LineString" or line.is_empty:
        return None
    a, b = line.coords[0], line.coords[-1]
    return (round(a[0], 3), round(a[1], 3)), (round(b[0], 3), round(b[1], 3))


def _reconnect(
    geometries: np.ndarray, network: np.ndarray, candidates: np.ndarray, lengths: np.ndarray
) -> np.ndarray:
    """The candidate lines to put back so that no part of the network is cut off.

    The network is the lines in ``network`` joined at their ends. A candidate (a line the rules
    removed, or one the filter left out that may still join two parts) goes back only where it
    joins two parts of the network that are not joined otherwise, alone or as a chain of
    candidates: the joins are taken cheapest first, by the length of candidate line they need,
    and one is taken only while its two parts are still apart (Kruskal, over the parts). Returns
    a mask over the rows.
    """
    ends = _line_ends
    out = np.zeros(len(geometries), dtype=bool)
    net = nx.Graph()
    for i in np.flatnonzero(network):
        e = ends(geometries[i])
        if e is not None:
            net.add_edge(*e)
    part = {node: c for c, nodes in enumerate(nx.connected_components(net)) for node in nodes}
    if len(set(part.values())) < 2:
        return out
    links = nx.Graph()
    for i in np.flatnonzero(candidates & ~network):
        e = ends(geometries[i])
        if e is None or e[0] == e[1]:
            continue
        if not links.has_edge(*e) or links.edges[e]["length"] > lengths[i]:
            links.add_edge(*e, length=float(lengths[i]), row=int(i))
    sources = [node for node in links.nodes if node in part]
    if not sources:
        return out
    dist, paths = nx.multi_source_dijkstra(links, sources, weight="length")
    joins = []
    for u, v, data in links.edges(data=True):
        if u in dist and v in dist:
            pu, pv = part[paths[u][0]], part[paths[v][0]]
            if pu != pv:
                joins.append((dist[u] + data["length"] + dist[v], u, v, pu, pv))
    joins.sort(key=lambda j: j[0])
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            x = parent[x]
        return x

    for _, u, v, pu, pv in joins:
        a, b = find(pu), find(pv)
        if a == b:
            continue
        parent[a] = b
        out[links.edges[u, v]["row"]] = True
        for node in (u, v):
            path = paths[node]
            for x, y in zip(path[:-1], path[1:], strict=True):
                out[links.edges[x, y]["row"]] = True
    return out


def sidewalk_side_status(
    features: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    carriageways: gpd.GeoDataFrame | None = None,
    offset: float | None = None,
    unevidenced_major: str = "keep",
    unevidenced_tertiary: str = "keep",
    square_name_patterns: Iterable[str] = SQUARE_NAME_PATTERNS,
) -> pd.DataFrame:
    """What each road is, which rule removes it, and what each side of it is.

    Parameters
    ----------
    features
        OSM highway lines (walkways and roads) with ``highway`` and, where present, ``name``,
        ``footway``, ``foot`` and the ``sidewalk*`` tags.
    buildings
        The OSM buildings of the same area
        (:func:`walkscape.from_osm._osm.buildings_from_osm`): two roads with buildings between
        them are not one street.
    carriageways
        Roads not in ``features`` that are still part of a street's cross-section: typically the
        ones a pedestrian filter left out (``foot=no``).
    offset
        How far apart the roads of a street can be, in metres; by default read from the data
        (:func:`carriageway_offset`).
    unevidenced_major, unevidenced_tertiary, square_name_patterns
        See :func:`drop_mapped_centrelines`.

    Returns
    -------
    pandas.DataFrame
        Indexed like ``features`` (None / NaN on walkways):

        - ``street``: the street's name, normalised; ``street_name_inherited`` where an unnamed
          road took it from the roads it continues; ``square``, a road named as a square;
        - ``street_group``: the street (-1 for none); ``street_role``, ``"middle"`` or
          ``"outer"``, the road's place across it; ``side_road_left_out``, ``"diverging"`` for a
          road in no street because it drifts away; ``turns_back``, a road in no street for its
          shape;
        - ``side_left`` / ``side_right``: one of :data:`SIDE_STATES`; ``sidewalk_left`` /
          ``sidewalk_right``, the share of the road with a walkway along that side;
          ``sidewalk_line_left`` / ``sidewalk_line_right``, with a sidewalk line;
          ``tag_left`` / ``tag_right``, what the ``sidewalk*`` tags say of each side
          (``separate``, ``no``, ``attached`` or None); ``sidewalk_carried``, sidewalk tags
          carried to an untagged segment (the sides then read the carried tags);
        - ``removed_by``: one of :data:`REMOVAL_STEPS`, or None; ``drop``, True for a
          centreline that goes.

        This is what the rules say of each road; the lines that then go back because the network
        needs them are in :func:`drop_mapped_centrelines` and :func:`pedestrian_osm_status`.
    """
    if features.empty:
        return pd.DataFrame(columns=_STATUS_COLUMNS, index=features.index)
    return _status(
        features,
        buildings,
        carriageways,
        offset,
        unevidenced_major,
        unevidenced_tertiary,
        square_name_patterns,
        put_back=False,
    )[0]


def centrelines_with_mapped_sidewalks(
    features: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    carriageways: gpd.GeoDataFrame | None = None,
    offset: float | None = None,
    unevidenced_major: str = "keep",
    unevidenced_tertiary: str = "keep",
    square_name_patterns: Iterable[str] = SQUARE_NAME_PATTERNS,
) -> pd.Series:
    """Return True for each line that goes (:func:`sidewalk_side_status`)."""
    if features.empty:
        return pd.Series(False, index=features.index)
    return sidewalk_side_status(
        features,
        buildings,
        carriageways,
        offset,
        unevidenced_major,
        unevidenced_tertiary,
        square_name_patterns,
    )["drop"]


def drop_mapped_centrelines(
    features: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    carriageways: gpd.GeoDataFrame | None = None,
    offset: float | None = None,
    unevidenced_major: str = "keep",
    unevidenced_tertiary: str = "keep",
    square_name_patterns: Iterable[str] = SQUARE_NAME_PATTERNS,
) -> gpd.GeoDataFrame:
    """``features`` without the centrelines of :func:`centrelines_with_mapped_sidewalks` (and
    without the plain cycleways, which are not walkable).

    A removal that would cut part of the network off is undone: the fewest, shortest removed
    lines go back that join it again (:func:`_reconnect`; their ``kept_by`` is
    ``"reconnects"``). ``attrs["sidewalk_report"]`` of
    the result counts what each step removed, the removed centrelines whose ends are left
    further apart than ``max(DETOUR_RATIO * L, L + DETOUR_SLACK)`` in the network the features
    make joined at their ends, the roads tagged ``separate`` on a side that are still there, and
    the street width used.

    Parameters
    ----------
    features, buildings, carriageways, offset
        See :func:`sidewalk_side_status`.
    unevidenced_major, unevidenced_tertiary
        ``"keep"`` (default) or ``"remove"``: what to do with a road with no evidence at all,
        neither a sidewalk tag (``no`` included) nor a sidewalk line beside it, of class
        ``secondary`` or higher (``unevidenced_major``) and of class ``tertiary``
        (``unevidenced_tertiary``). Lesser roads always stay.
    square_name_patterns
        Regular expressions on the normalised (lower-case) name that mark a square, whose roads
        are never grouped (:data:`SQUARE_NAME_PATTERNS`).
    """
    if features.empty:
        result = features.copy()
        result.attrs["sidewalk_report"] = {}
        return result
    status, geometries, read = _status(
        features,
        buildings,
        carriageways,
        offset,
        unevidenced_major,
        unevidenced_tertiary,
        square_name_patterns,
    )
    result = features[~status["drop"].to_numpy()].copy()
    result.attrs["sidewalk_report"] = _report(features, status, geometries, read)
    return result


def _report(features, status, geometries, read, scope=None) -> dict:
    """What the rules removed and what they left, counted over the rows in ``scope`` (all of
    them by default; the walkable ones in :func:`pedestrian_osm_status`). A line that went back
    is counted in ``kept_by``, not in ``removed``. ``read`` is what :func:`_status` read from the
    city."""
    scope = np.ones(len(features), dtype=bool) if scope is None else np.asarray(scope, dtype=bool)
    lengths = np.array([g.length if g is not None else 0.0 for g in geometries])
    rules_drop = status["drop"].to_numpy()
    drop = rules_drop & scope
    kept_too = scope | status["kept_by"].notna().to_numpy()
    detoured = (
        _detours(features[kept_too], lengths[kept_too], rules_drop[kept_too]) if drop.any() else 0
    )
    road = status["side_left"].notna().to_numpy() & scope
    separate = _tagged_separate(features) & road
    both_separate = (
        (status["tag_left"] == "separate") & (status["tag_right"] == "separate")
    ).to_numpy() & scope
    left = ~rules_drop
    km = lambda mask: round(float(lengths[mask].sum()) / 1000, 1)  # noqa: E731
    by = np.where(drop, status["removed_by"].to_numpy(), None)
    kept = status["kept_by"].to_numpy() if "kept_by" in status else np.full(len(status), None)
    report = {
        "removed": {"edges": int(drop.sum()), "km": km(drop)},
        "removed_by": {
            step: {"edges": int((by == step).sum()), "km": km(by == step)} for step in REMOVAL_STEPS
        },
        # Kept although a rule or the filter would leave it out, over every row.
        "kept_by": {
            why: {"edges": int((kept == why).sum()), "km": km(kept == why)} for why in KEPT_BY
        },
        "removed_detoured": detoured,
        "separate_left": {"edges": int((separate & left).sum()), "km": km(separate & left)},
        "separate_both_sides_left": int((both_separate & left).sum()),
        "separate_left_by_side": pd.Series(
            [
                f"{a}/{b}"
                for a, b in zip(
                    status["side_left"][separate & left],
                    status["side_right"][separate & left],
                    strict=True,
                )
            ]
        )
        .value_counts()
        .to_dict(),
        **read,
    }
    log.info("sidewalk centrelines: %s", {k: v for k, v in report.items() if k not in read})
    return report


def _detours(features, lengths, drop) -> int:
    """How many removed centrelines leave their ends further apart than the detour limit, in the
    network the features make joined at their ends, with all of them removed."""
    original = shapely.line_merge(np.asarray(features.geometry.values))
    graph = nx.MultiGraph()
    ends: list[tuple[tuple, tuple] | None] = []
    for i, line in enumerate(original):
        if line is None or line.geom_type != "LineString" or line.is_empty:
            ends.append(None)
            continue
        a, b = tuple(line.coords[0]), tuple(line.coords[-1])
        ends.append((a, b))
        if not drop[i]:
            graph.add_edge(a, b, key=i, length=float(lengths[i]))
    detoured = 0
    for i in np.flatnonzero(drop):
        if ends[i] is None or ends[i][0] == ends[i][1]:
            continue
        a, b = ends[i]
        # An end nothing else reaches (a dead-end road) needs no way to it.
        if a not in graph or b not in graph:
            continue
        limit = max(DETOUR_RATIO * lengths[i], lengths[i] + DETOUR_SLACK)
        near = nx.single_source_dijkstra_path_length(graph, a, cutoff=limit, weight="length")
        detoured += b not in near
    return detoured


SIDEWALK_POLICIES = ("sidewalks", "centrelines")

# The tag columns the network edges keep (as cityImage's pedestrian network did), with every
# ``sidewalk*`` column; all-empty ones are left out.
NETWORK_COLUMNS = (
    "element",
    "id",
    "name",
    "highway",
    "ped",
    "lit",
    "foot",
    "footway",
    "cycleway",
    "access",
    "service",
    "surface",
    "width",
    "removed_by",
    "kept_by",
)


def split_at_junctions(lines: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Cut OSM ways at every vertex they share with another way.

    An OSM way runs through junctions; the rules judge a road stretch by stretch (what is beside
    it, the road it continues in line), as on a network. Ways that cross without a shared
    vertex (a bridge over a road) are not cut. Nothing is merged and nothing is removed.

    Parameters
    ----------
    lines
        OSM lines with their tags.

    Returns
    -------
    geopandas.GeoDataFrame
        One row per stretch from junction to junction, with the tags of its way.
    """
    lines = lines[lines.geometry.notna()].explode(index_parts=False)
    lines = lines[lines.geometry.geom_type.eq("LineString") & ~lines.geometry.is_empty]
    if lines.empty:
        return lines.reset_index(drop=True)
    geoms = np.asarray(lines.geometry.values)
    coords, owner = shapely.get_coordinates(geoms, return_index=True)
    _, vertex = np.unique(coords, axis=0, return_inverse=True)
    vertex = vertex.ravel()
    pairs = np.unique(np.column_stack([vertex, owner]), axis=0)
    shared = np.bincount(pairs[:, 0], minlength=vertex.max() + 1) > 1
    starts = np.r_[0, np.flatnonzero(np.diff(owner)) + 1]
    ends = np.r_[starts[1:], len(owner)]
    pieces, rows = [], []
    for a, b in zip(starts, ends, strict=True):
        cuts = [a + j for j in np.flatnonzero(shared[vertex[a + 1 : b - 1]]) + 1]
        bounds = [a, *cuts, b - 1]
        for s, e in zip(bounds[:-1], bounds[1:], strict=True):
            if e > s:
                pieces.append(shapely.LineString(coords[s : e + 1]))
                rows.append(owner[a])
    out = lines.iloc[rows].copy()
    out = out.set_geometry(gpd.GeoSeries(pieces, index=out.index, crs=lines.crs))
    return out.reset_index(drop=True)


# ── pedestrian areas ──────────────────────────────────────────────────────────
def _with_area_rings(lines: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """``lines`` one row per part, with ``area_ring``: ``"outer"`` or ``"inner"`` for the outline
    of a pedestrian area (:func:`walkscape.from_osm._osm._area_outlines`), the edge of the area or of a
    hole in it (a flower bed, a building); None for any other line."""
    lines = lines[lines.geometry.notna()].reset_index(drop=True)
    highway, area = _tag(lines, "highway"), _tag(lines, "area")
    element = _tag(lines, "element")
    is_area = np.array(
        [
            h in AREA_WALKWAY_HIGHWAYS and (a in OSM_YES_VALUES or e == "relation")
            for h, a, e in zip(highway, area, element, strict=True)
        ],
        dtype=bool,
    )
    parts = lines.explode(index_parts=False)
    of = parts.index.to_numpy()
    geoms = np.asarray(parts.geometry.values)
    ring = np.full(len(parts), None, dtype=object)
    outline = np.flatnonzero(is_area[of])
    ring[outline] = "outer"
    for members in pd.Series(outline).groupby(of[outline]).agg(list):
        closed = [i for i in members if geoms[i].is_ring]
        if len(closed) < 2:
            continue
        faces = np.array([shapely.Polygon(geoms[i]) for i in closed], dtype=object)
        inside = shapely.point_on_surface(faces)
        for i, point, own in zip(closed, inside, range(len(closed)), strict=True):
            around = shapely.contains(faces, point) & (
                shapely.area(faces) > shapely.area(faces[own])
            )
            if around.sum() % 2:
                ring[i] = "inner"
    return parts.assign(area_ring=ring).reset_index(drop=True)


def _parts(geometries: np.ndarray, network: np.ndarray) -> np.ndarray:
    """The connected part of the network each line in ``network`` belongs to, 0 for the longest;
    -1 for the other lines."""
    out = np.full(len(geometries), -1, dtype=int)
    graph = nx.Graph()
    ends = {}
    for i in np.flatnonzero(network):
        e = _line_ends(geometries[i])
        if e is not None:
            ends[int(i)] = e
            graph.add_edge(*e)
    label = {node: c for c, nodes in enumerate(nx.connected_components(graph)) for node in nodes}
    if not ends:
        return out
    rows = np.array(list(ends))
    part = np.array([label[ends[i][0]] for i in rows])
    length = np.bincount(part, shapely.length(geometries[rows]))
    rank = np.empty(len(length), dtype=int)
    rank[np.argsort(-length, kind="stable")] = np.arange(len(length))
    out[rows] = rank[part]
    return out


def _off_street_level(features: gpd.GeoDataFrame) -> np.ndarray:
    """True for a line OSM puts on another level than the street (``layer`` other than 0)."""
    return np.array([v not in (None, "0", "0.0") for v in _tag(features, "layer")], dtype=bool)


def _loose_outlines(status: gpd.GeoDataFrame, geometries: np.ndarray) -> np.ndarray:
    """The outlines of pedestrian areas that lead nowhere (2026-12-23): the edge of a hole in an
    area, or the outline of an area on another level, in a part of the network made of nothing
    else. Returns a mask."""
    network = status["in_network"].to_numpy(dtype=bool)
    ring = status["area_ring"].to_numpy(dtype=object)
    loose = np.array([v is not None and pd.notna(v) for v in ring], dtype=bool)
    loose &= (ring == "inner") | _off_street_level(status)
    part = _parts(geometries, network)
    tied = np.unique(part[network & ~loose])
    return network & loose & (part >= 0) & ~np.isin(part, tied)


def _link_areas(
    status: gpd.GeoDataFrame, geometries: np.ndarray, max_length: float
) -> tuple[gpd.GeoDataFrame, int]:
    """``status`` with one short link from each part of the network that holds the outline of a
    street-level pedestrian area, cut off from the rest, to the nearest line of the rest
    (2026-12-23), and how many parts were linked.

    The link is no longer than ``max_length`` and crosses no other road, in the network or not; an
    area with none stays as it is. Both lines it touches are cut there, so that it joins them. It
    is a ``footway`` with the element and id of its area and ``kept_by="area_link"``."""
    network = status["in_network"].to_numpy(dtype=bool)
    street = (_levels(status) == LEVEL_GROUND) & ~_off_street_level(status)
    outer = (status["area_ring"] == "outer").to_numpy() & street
    part = _parts(geometries, network)
    targets = np.flatnonzero((part == 0) & street)
    roads = np.flatnonzero(
        (status["line_class"] == "road").to_numpy() & street & shapely.is_valid(geometries)
    )
    if not len(targets):
        return status, 0
    tree, road_tree = shapely.STRtree(geometries[targets]), shapely.STRtree(geometries[roads])
    links = []
    for c in np.unique(part[network & outer & (part > 0)]):
        members = np.flatnonzero((part == c) & street)
        (m, t), dist = tree.query_nearest(
            geometries[members], max_distance=max_length, return_distance=True, all_matches=False
        )
        if not len(dist):
            continue
        best = int(np.argmin(dist))
        i, j = int(members[m[best]]), int(targets[t[best]])
        link = shapely.shortest_line(geometries[i], geometries[j])
        if link.length > 0.2:
            # Up to just short of the line it reaches: a road meeting it there is not crossed.
            short = shapely.LineString(
                [link.coords[0], link.interpolate(link.length - 0.1).coords[0]]
            )
            crossed = roads[road_tree.query(short, predicate="intersects")]
            if len(np.setdiff1d(crossed, [i, j])):
                continue
        area = i if outer[i] else int(np.flatnonzero((part == c) & outer)[0])
        links.append((i, j, link, area))
    if not links:
        return status, 0
    out, _, _ = _cut_in(
        status,
        geometries,
        links,
        {
            "highway": "footway",
            "line_class": "walkway",
            "in_network": True,
            "ped": PED_NO_EVIDENCE,
            "kept_by": "area_link",
        },
    )
    return out, len(links)


def _cut_in(
    status: gpd.GeoDataFrame, geometries: np.ndarray, links: list[tuple], values: dict
) -> tuple[gpd.GeoDataFrame, np.ndarray, np.ndarray]:
    """``status`` with the ``links`` (row at one end, row at the other, line, row it takes its
    element and id from) as new rows, the two lines each one touches cut there so that it joins
    them. Of the other columns a link has only the ``values`` given.

    Returns the table (the rows as they were, then the other pieces of the lines cut, then the
    links), the row of ``status`` each row comes from, and which rows are links."""
    original = np.asarray(status.geometry.values)
    projected = _projected(
        status.iloc[:0] if status.crs is None or status.crs.is_projected else status
    ).crs
    cuts: dict[int, list[tuple]] = defaultdict(list)

    def contact(row: int, point) -> tuple[float, float]:
        """The point of the original line where ``point`` touches the projected one; the line is
        to be cut there, unless it is one of its ends."""
        xy = shapely.get_coordinates(geometries[row])
        own = shapely.get_coordinates(original[row])
        step = np.hypot(*np.diff(xy, axis=0).T)
        start = np.r_[0.0, np.cumsum(step)]
        along = shapely.line_locate_point(geometries[row], point)
        k = int(np.clip(np.searchsorted(start, along, side="right") - 1, 0, len(step) - 1))
        t = 0.0 if step[k] == 0 else float(np.clip((along - start[k]) / step[k], 0.0, 1.0))
        if t * step[k] < 0.01:
            t = 0.0
        elif (1 - t) * step[k] < 0.01:
            k, t = k + 1, 0.0
        if t == 0.0:
            if 0 < k < len(own) - 1:
                cuts[row].append((k, 0.0, tuple(own[k])))
            return tuple(own[k])
        here = tuple(own[k] + t * (own[k + 1] - own[k]))
        cuts[row].append((k, t, here))
        return here

    added = []
    for i, j, link, area in links:
        a = contact(i, shapely.Point(link.coords[0]))
        b = contact(j, shapely.Point(link.coords[-1]))
        if a != b:
            inner = [tuple(c) for c in shapely.get_coordinates(link)[1:-1]]
            if inner and projected != status.crs:
                bends = gpd.GeoSeries(gpd.points_from_xy(*zip(*inner, strict=True)), crs=projected)
                inner = [(p.x, p.y) for p in bends.to_crs(status.crs)]
            added.append((area, shapely.LineString([a, *inner, b])))
    geometry = original.copy()
    rest_rows, rest = [], []
    for row, at in cuts.items():
        own = [tuple(c) for c in shapely.get_coordinates(original[row])]
        bounds = [(0, 0.0, own[0]), *sorted(set(at)), (len(own) - 1, 0.0, own[-1])]
        pieces = []
        for (k0, _, p0), (k1, t1, p1) in zip(bounds[:-1], bounds[1:], strict=True):
            inner = own[k0 + 1 : k1 + 1] if t1 > 0 else own[k0 + 1 : k1]
            pieces.append(shapely.LineString([p0, *inner, p1]))
        geometry[row] = pieces[0]
        rest_rows += [row] * (len(pieces) - 1)
        rest += pieces[1:]
    out = status.set_geometry(gpd.GeoSeries(geometry, index=status.index, crs=status.crs))
    more = status.iloc[rest_rows + [area for area, _ in added]].copy()
    more = more.set_geometry(
        gpd.GeoSeries(rest + [g for _, g in added], index=more.index, crs=status.crs)
    )
    new = np.arange(len(more)) >= len(rest_rows)
    for column in more.columns:
        if (
            column in ("element", "id", more.geometry.name)
            or not new.any()
            or (column in _STATUS_COLUMNS and column not in values)
        ):
            continue
        column_values = more[column].to_numpy(dtype=object, copy=True)
        column_values[new] = values.get(column)
        more[column] = (
            column_values.astype(more[column].dtype)
            if more[column].dtype != object and column == "in_network"
            else column_values
        )
    source = np.r_[np.arange(len(status)), rest_rows, [area for area, _ in added]].astype(int)
    return (
        pd.concat([out, more], ignore_index=True),
        source,
        np.r_[np.zeros(len(status), dtype=bool), new],
    )


def _network_so_far(
    status: pd.DataFrame, work: pd.DataFrame, geometries: np.ndarray
) -> tuple[tuple, np.ndarray]:
    """The nodes of the lines (:func:`_end_nodes`) and the network the rules leave (a mask), stubs
    out."""
    ends = _end_nodes(geometries)
    kept = status["kept_by"].notna().to_numpy()
    lengths = np.array([g.length if g is not None else 0.0 for g in geometries])
    removed = _with_stubs(
        work, lengths, ends, kept, _objects(status["removed_by"]), np.zeros(len(status), dtype=bool)
    )
    return ends, (
        (work["usable"].to_numpy(bool) | kept) & np.array([v is None for v in removed], dtype=bool)
    )


def _with_links(
    lines: gpd.GeoDataFrame,
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    links: list[tuple],
    footway: str,
    kept_by: str,
) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray, gpd.GeoDataFrame, np.ndarray, np.ndarray]:
    """The tables with ``links`` (:func:`_cut_in`) added, each a ``footway=<footway>`` with the
    element and id of the line it carries on and ``kept_by`` as given.

    Returns ``status``, ``work``, the projected geometries and ``lines`` with the lines cut and the
    links added, the row of the old ``lines`` each row comes from, and which rows are links."""
    if not links:
        return (
            status,
            work,
            geometries,
            lines,
            np.arange(len(lines)),
            np.zeros(len(lines), dtype=bool),
        )
    lines, source, new = _cut_in(
        lines, geometries, links, {"highway": "footway", "footway": footway}
    )
    status, work = (table.iloc[source].reset_index(drop=True) for table in (status, work))
    status.loc[new, "removed_by"] = None
    status.loc[new, "kept_by"] = kept_by
    status.loc[new, "drop"] = False
    work.loc[new, "usable"] = True
    for column in ("may_join", "goes_back", "place", "outer_cycleway", "by_outer_cycleway"):
        work.loc[new, column] = False
    return (
        status,
        work,
        shapely.line_merge(np.asarray(_projected(lines).geometry.values)),
        lines,
        source,
        new,
    )


def _finish_crossings(
    lines: gpd.GeoDataFrame,
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    max_length: float,
) -> tuple:
    """The crossings drawn only up to a carriageway carried on to the pedestrian line in front
    (:func:`_unfinished_crossings`), in the network the rules leave: ``footway=crossing``,
    ``kept_by="crossing_link"``. Returns what :func:`_with_links` does."""
    ends, network = _network_so_far(status, work, geometries)
    links = _unfinished_crossings(work, geometries, ends[0], network, max_length)
    return _with_links(lines, status, work, geometries, links, "crossing", "crossing_link")


def _fill_sidewalks(
    lines: gpd.GeoDataFrame,
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    buildings: gpd.GeoDataFrame,
    read: dict,
) -> tuple:
    """The drawn sidewalks that stop short carried on along their road
    (:func:`_missing_sidewalks`), in the network the rules leave: ``footway=sidewalk``,
    ``kept_by="sidewalk_fill"``. Returns what :func:`_with_links` does."""
    ends, network = _network_so_far(status, work, geometries)
    standing = _building_polygons(buildings, _projected(lines).crs)
    links = _missing_sidewalks(
        lines,
        status,
        work,
        geometries,
        ends,
        network,
        standing,
        read["sidewalk_limits"]["attached"],
        read["street_width"]["value"],
    )
    return _with_links(lines, status, work, geometries, links, "sidewalk", "sidewalk_fill")


def _walk_both_sides(
    lines: gpd.GeoDataFrame,
    status: pd.DataFrame,
    work: pd.DataFrame,
    geometries: np.ndarray,
    buildings: gpd.GeoDataFrame,
    read: dict,
) -> tuple:
    """The roads walked on both sides (:func:`_walked_sides`), in the network the rules leave, out
    (``removed_by="walked_sides"``), and the sidewalks that stop short beside them carried on:
    ``footway=sidewalk``, ``kept_by="sidewalk_link"``. Returns what :func:`_with_links` does."""
    ends, network = _network_so_far(status, work, geometries)
    candidates = (
        status["kept_by"].isna() & status["removed_by"].isna() & ~status["turns_back"].astype(bool)
    ).to_numpy()
    projected = _projected(lines)
    limits = read["sidewalk_limits"]
    goes, links = _walked_sides(
        work,
        geometries,
        _levels(lines),
        ends,
        network,
        candidates,
        _building_polygons(buildings, projected.crs),
        limits["walked"],
        limits["attached"],
        _area_surfaces(lines, geometries),
    )
    removed_by = _objects(status["removed_by"])
    removed_by[goes] = "walked_sides"
    # What is left of a street between two pieces of it that went, now that more went.
    roads = _Roads(projected, None)
    roads.key = _objects(status["street"])[roads.rows]
    _between_removed(roads, removed_by, status["kept_by"].notna().to_numpy())
    status = status.assign(
        removed_by=removed_by, drop=np.array([v is not None for v in removed_by], dtype=bool)
    )
    return _with_links(lines, status, work, geometries, links, "sidewalk", "sidewalk_link")


def _line_class_labels(features: gpd.GeoDataFrame) -> np.ndarray:
    classes = _line_classes(features)
    cycleway = np.array(
        [(_first_token(h) or "") == "cycleway" for h in features["highway"]], dtype=bool
    )
    label = np.full(len(features), "road", dtype=object)
    label[classes["walkway"]] = "other"
    label[[_first_token(h) in WALKWAY_HIGHWAYS for h in features["highway"]]] = "walkway"
    label[classes["sidewalk_line"]] = "sidewalk_line"
    label[classes["sidewalk_line"] & cycleway] = "hybrid_cycleway"
    label[classes["plain_cycleway"]] = "plain_cycleway"
    return label


def pedestrian_osm_status(
    highways_gdf: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    sidewalk_policy: str = "sidewalks",
    carriageways: gpd.GeoDataFrame | None = None,
    offset: float | None = None,
    unevidenced_major: str = "keep",
    unevidenced_tertiary: str = "keep",
    square_name_patterns: Iterable[str] = SQUARE_NAME_PATTERNS,
    fill_sidewalks: bool = False,
    draw_sidewalks: bool = False,
    crossings: gpd.GeoDataFrame | gpd.GeoSeries | None = None,
    area: Any = None,
) -> gpd.GeoDataFrame:
    """Say for every OSM highway line whether it is in the pedestrian network, and why.

    The lines are cut where they meet, and the links that are added have a row too. In order
    (``docs/osm_manual.md``):

    1. the ways are cut at the vertices they share
       (:func:`~walkscape.from_osm.split_at_junctions`);
    2. with ``sidewalk_policy="sidewalks"``, every road that is not a walkway, walkable or not, is
       grouped into streets and judged by the rules. Only a walkway that passes the filter can
       stand for a road's sidewalk. The crossings drawn only up to a carriageway are carried on to
       the walkway in front, then the middle of the junctions goes;
    3. the pedestrian filter (:func:`~walkscape.from_osm.pedestrian_status`) says what is walkable;
    4. the outlines of pedestrian areas that lead nowhere go, and an area cut off from the network
       is linked to the line beside it;
    5. the lines are cut where they touch, and the network is cleaned a step at a time: lines drawn
       twice, roads that lead only to motor traffic, roundabouts, what is left in the junctions,
       links between what is loose.

    With ``sidewalk_policy="centrelines"`` there are no rules and the filter drops the
    ``footway=sidewalk`` ways instead: one line per street, the road centreline.

    Parameters
    ----------
    highways_gdf
        Every OSM highway line of the area with its tags, in a projected CRS, as from
        :func:`~walkscape.from_osm.highways_from_osm`.
    buildings
        The OSM buildings of the same area, as from :func:`~walkscape.from_osm.buildings_from_osm`.
        The rules need them to tell the street from the road behind the houses.
    sidewalk_policy
        ``"sidewalks"`` puts the drawn sidewalks in the place of the road; ``"centrelines"`` leaves
        them out, one line per street.
    carriageways
        Roads missing from ``highways_gdf`` that still shape a street, such as the ones a download
        of walkable lines leaves out.
    offset
        How wide a street can be, in metres. ``None`` reads it from the city.
    unevidenced_major
        What to do with a ``secondary`` road or above with no sidewalk tag and no sidewalk drawn:
        ``"keep"`` or ``"remove"``.
    unevidenced_tertiary
        The same for a ``tertiary`` road.
    square_name_patterns
        Regular expressions that recognise the name of a square, which is not a street.
    fill_sidewalks
        If True, a drawn sidewalk that stops short is carried on along a residential road whose own
        tags say there is a sidewalk on that side (``kept_by="sidewalk_fill"``). The lines added
        are deduced, not in OSM.
    draw_sidewalks
        If True, a residential street tagged as having a sidewalk on both sides, with nothing drawn
        beside it, gives way to a line on each side: ``removed_by="drawn_sidewalks"`` for the
        street, ``kept_by="drawn_sidewalk"`` and ``"drawn_crossing"`` for the lines. They are
        deduced too.
    crossings
        The crossings OSM marks as points, as from
        :func:`~walkscape.from_osm.crossings_from_osm`: they say where people cross where no line
        is drawn. Without them the usual distance of the city from a junction is used.
    area
        The area the lines were asked for: a polygon in the CRS of ``highways_gdf``, or a GeoSeries
        or GeoDataFrame. Outside it a line may go on in what was not downloaded, so nothing there
        is a dead end. ``None`` takes the ground the lines cover less a margin.

    Returns
    -------
    geopandas.GeoDataFrame
        The cut lines with their tags; ``ped``, the filter's answer; ``line_class``;
        ``in_network``, True for a line of the pedestrian network; and with ``"sidewalks"``
        ``removed_by``, ``kept_by``, what was found on each side of a road and ``area_ring``
        (``"outer"`` or ``"inner"`` for the outline of a pedestrian area).
        ``attrs["sidewalk_report"]`` counts what the rules removed from the walkable lines and what
        the filter left out.
    """
    if sidewalk_policy not in SIDEWALK_POLICIES:
        raise ValueError(
            f"sidewalk_policy must be one of {SIDEWALK_POLICIES}, not {sidewalk_policy!r}"
        )
    if fill_sidewalks and sidewalk_policy != "sidewalks":
        raise ValueError('fill_sidewalks needs sidewalk_policy="sidewalks"')
    if draw_sidewalks and sidewalk_policy != "sidewalks":
        raise ValueError('draw_sidewalks needs sidewalk_policy="sidewalks"')
    lines = _with_area_rings(highways_gdf)
    if sidewalk_policy == "sidewalks" and not lines.empty:
        lines["tagged_cycleway"] = _tagged_cycleways(lines)
    lines = split_at_junctions(lines)
    if lines.empty:
        lines["ped"] = pd.Series(dtype=object)
        lines["in_network"] = pd.Series(dtype=bool)
        lines.attrs["sidewalk_report"] = {}
        return lines
    if sidewalk_policy == "sidewalks":
        # The rules read some tags in their own way: the ones of OSM go back at the end. Cut again,
        # where a way meets itself.
        as_drawn = {tag: f"{tag} in OSM" for tag in ("access", "foot") if tag in lines}
        lines = lines.assign(**{own: lines[tag] for tag, own in as_drawn.items()})
        lines, limits = _as_judged(lines)
        lines = split_at_junctions(lines)
    ped = pedestrian_status(lines, drop_sidewalks=sidewalk_policy == "centrelines")
    walkable = ped.notna().to_numpy()
    out = lines.copy()
    out["ped"] = ped
    out["line_class"] = _line_class_labels(lines)
    lengths = _projected(lines).geometry.length.to_numpy()
    km = lambda mask: round(float(lengths[mask].sum()) / 1000, 1)  # noqa: E731
    if sidewalk_policy == "centrelines":
        out["in_network"] = walkable
        report: dict = {}
    else:
        # What may go back to join a part cut off, besides what the rules removed: a service road
        # with no type and no access, a private alley (2026-12-10).
        service = np.array([h == "service" for h in _tag(lines, "highway")], dtype=bool)
        kind, access = _tag(lines, "service"), _tag(lines, "access")
        foot_no = np.array([f in FOOT_NO_VALUES for f in _tag(lines, "foot")], dtype=bool)
        plain_service = service & np.array(
            [s is None and a is None for s, a in zip(kind, access, strict=True)]
        )
        private_alley = service & np.array(
            [
                s == "alley" and a in EXCLUDED_ACCESS_VALUES
                for s, a in zip(kind, access, strict=True)
            ]
        )
        status, work, geometries, read = _rules(
            lines,
            buildings,
            carriageways,
            offset,
            unevidenced_major,
            unevidenced_tertiary,
            square_name_patterns,
            evidence=walkable,
            connectors=(plain_service | private_alley) & ~foot_no,
            limits=limits,
        )
        added_any = False
        steps = [lambda *t: _finish_crossings(*t, read["sidewalk_limits"]["attached"])]
        if fill_sidewalks:
            steps.append(lambda *t: _fill_sidewalks(*t, buildings, read))
        steps.append(lambda *t: _walk_both_sides(*t, buildings, read))
        for step in steps:
            status, work, geometries, lines, source, new = step(lines, status, work, geometries)
            if new.any():
                added_any = True
                ped = ped.iloc[source].reset_index(drop=True)
                ped[new] = PED_NO_EVIDENCE
        if added_any:
            walkable = ped.notna().to_numpy()
            out = lines.copy()
            out["ped"] = ped
            out["line_class"] = _line_class_labels(lines)
            lengths = np.array([g.length if g is not None else 0.0 for g in geometries])
        status = _settle(status, work, geometries)
        for column in status.columns:
            out[column] = status[column].to_numpy()
        out["in_network"] = (walkable | status["kept_by"].notna().to_numpy()) & ~status[
            "drop"
        ].to_numpy()
        out.loc[out["in_network"].to_numpy() & out["ped"].isna().to_numpy(), "ped"] = (
            PED_NO_EVIDENCE
        )
        loose = _loose_outlines(out, geometries)
        for table in (out, status):
            table.loc[loose, "removed_by"] = "detached_outline"
            table.loc[loose, "drop"] = True
        out.loc[loose, "in_network"] = False
        out["walkable"] = walkable
        for mark in ("outer_cycleway", "by_outer_cycleway"):
            out[mark] = work[mark].to_numpy()
        out, _ = _link_areas(out, geometries, read["sidewalk_limits"]["attached"])
        from ._cleaning import finish  # it needs this module

        out, geometries = finish(
            out, buildings, read["sidewalk_limits"]["walked"], crossings, area, draw_sidewalks
        )
        link = np.isin(out["kept_by"].to_numpy(object).astype(str), LINKS)
        walkable = out["walkable"].fillna(False).to_numpy(dtype=bool) | link
        lengths = shapely.length(geometries)
        report = _report(out, out, geometries, read, scope=walkable)
        for tag in ("access", "foot"):
            if tag in as_drawn:
                out[tag] = out[as_drawn[tag]]
            else:
                out = out.drop(columns=tag)
        out = out.drop(
            columns=[
                *as_drawn.values(),
                "walkable",
                "by_outer_cycleway",
                "tagged_cycleway",
                "outer_cycleway",
            ]
        )
    left_out = ~walkable
    highway = np.array([_first_token(h) or "" for h in out["highway"]], dtype=object)
    report["filtered_out"] = {"edges": int(left_out.sum()), "km": km(left_out)}
    report["filtered_out_by_highway"] = (
        pd.Series(lengths[left_out] / 1000)
        .groupby(highway[left_out])
        .sum()
        .round(1)
        .sort_values(ascending=False)
        .to_dict()
    )
    network = out["in_network"].to_numpy()
    in_network = _projected(out).geometry.length.to_numpy()[network].sum()
    report["network"] = {"edges": int(network.sum()), "km": round(float(in_network) / 1000, 1)}
    out.attrs["sidewalk_report"] = report
    return out


def pedestrian_osm_features(
    highways_gdf: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    sidewalk_policy: str = "sidewalks",
    **rules: Any,
) -> gpd.GeoDataFrame:
    """Keep the OSM lines that make the pedestrian network, with their tags.

    Parameters
    ----------
    highways_gdf
        Every OSM highway line of the area with its tags, in a projected CRS, as from
        :func:`~walkscape.from_osm.highways_from_osm`.
    buildings
        The OSM buildings of the same area, as from :func:`~walkscape.from_osm.buildings_from_osm`.
        The rules need them to tell the street from the road behind the houses.
    sidewalk_policy
        ``"sidewalks"`` puts the drawn sidewalks in the place of the road; ``"centrelines"`` leaves
        them out, one line per street.
    **rules
        Options of :func:`~walkscape.from_osm.pedestrian_osm_status`: ``carriageways``, ``offset``,
        ``unevidenced_major``, ``unevidenced_tertiary``, ``square_name_patterns``,
        ``fill_sidewalks``, ``draw_sidewalks``, ``crossings`` and ``area``.

    Returns
    -------
    geopandas.GeoDataFrame
        The rows of :func:`~walkscape.from_osm.pedestrian_osm_status` that are in the network, with
        their tags, ``ped``, ``removed_by`` and ``kept_by``.
    """
    status = pedestrian_osm_status(highways_gdf, buildings, sidewalk_policy, **rules)
    drop = (set(_STATUS_COLUMNS) - {"removed_by", "kept_by"}) | {
        "line_class",
        "in_network",
        "area_ring",
    }
    keep = [c for c in status.columns if c not in drop]
    result = status.loc[status["in_network"].to_numpy(), keep].copy()
    result.attrs["sidewalk_report"] = status.attrs.get("sidewalk_report", {})
    return result


def pedestrian_network_from_osm_features(
    highways_gdf: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    crs: Any = None,
    sidewalk_policy: str = "sidewalks",
    **rules: Any,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Build the pedestrian network from OSM lines and buildings you already have.

    The lines of :func:`~walkscape.from_osm.pedestrian_osm_features` are joined at their ends by
    cityImage's ``network_from_lines``. The network is not cleaned: pseudo-nodes, islands and dead
    ends are left to the caller (cityImage's ``clean_network``).

    Parameters
    ----------
    highways_gdf
        Every OSM highway line of the area with its tags, in a projected CRS, as from
        :func:`~walkscape.from_osm.highways_from_osm`.
    buildings
        The OSM buildings of the same area, as from :func:`~walkscape.from_osm.buildings_from_osm`.
        The rules need them to tell the street from the road behind the houses.
    crs
        Projected CRS of the result, in metres. ``None`` keeps the CRS of ``highways_gdf``.
    sidewalk_policy
        ``"sidewalks"`` puts the drawn sidewalks in the place of the road; ``"centrelines"`` leaves
        them out, one line per street.
    **rules
        Options of :func:`~walkscape.from_osm.pedestrian_osm_status`: ``carriageways``, ``offset``,
        ``unevidenced_major``, ``unevidenced_tertiary``, ``square_name_patterns``,
        ``fill_sidewalks``, ``draw_sidewalks``, ``crossings`` and ``area``.

    Returns
    -------
    tuple of geopandas.GeoDataFrame
        ``(nodes, edges)``. The edges have ``u``, ``v`` and ``length``, the OSM tags, ``ped``,
        ``removed_by`` and ``kept_by``, and carry the report of the rules in
        ``attrs["sidewalk_report"]``.
    """
    ci = _require_cityimage("pedestrian_network_from_osm_features")
    features = pedestrian_osm_features(highways_gdf, buildings, sidewalk_policy, **rules)
    crs = features.crs if crs is None else crs
    columns = [
        c
        for c in features.columns
        if (c in NETWORK_COLUMNS or str(c).startswith("sidewalk")) and features[c].notna().any()
    ]
    nodes, edges = ci.network_from_lines(features, crs, other_columns=columns)
    edges.attrs["sidewalk_report"] = features.attrs.get("sidewalk_report", {})
    return nodes, edges


def pedestrian_network_from_osm(
    query: Any,
    download_method: str = "OSMplace",
    distance: float | None = None,
    crs: Any = None,
    sidewalk_policy: str = "sidewalks",
    **rules: Any,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Download an area from OpenStreetMap and build its pedestrian network.

    Every OSM highway, building and marked crossing of the area is downloaded, and the network is
    made by :func:`~walkscape.from_osm.pedestrian_network_from_osm_features`.

    Parameters
    ----------
    query
        What to download: a place name, an address, a ``(lat, lon)`` point or a polygon, as
        ``download_method`` says.
    download_method
        ``"OSMplace"`` (a place name), ``"distance_from_address"``, ``"distance_from_point"`` or
        ``"polygon"``.
    distance
        How far from the address or the point, in metres.
    crs
        Projected CRS of the result, in metres. ``None`` takes the local UTM zone.
    sidewalk_policy
        ``"sidewalks"`` puts the drawn sidewalks in the place of the road; ``"centrelines"`` leaves
        them out, one line per street.
    **rules
        Options of :func:`~walkscape.from_osm.pedestrian_osm_status`: ``carriageways``, ``offset``,
        ``unevidenced_major``, ``unevidenced_tertiary``, ``square_name_patterns``,
        ``fill_sidewalks``, ``draw_sidewalks``, ``crossings`` and ``area``.

    Returns
    -------
    tuple of geopandas.GeoDataFrame
        ``(nodes, edges)``. The edges have ``u``, ``v`` and ``length``, the OSM tags, ``ped``,
        ``removed_by`` and ``kept_by``, and carry the report of the rules in
        ``attrs["sidewalk_report"]``.
    """
    highways = highways_from_osm(query, download_method, distance, crs)
    buildings = buildings_from_osm(query, download_method, distance, crs)
    if sidewalk_policy == "sidewalks":
        rules.setdefault("crossings", crossings_from_osm(query, download_method, distance, crs))
        if download_method == "polygon":
            rules.setdefault("area", gpd.GeoSeries([query], crs=4326))
    if buildings.empty and not highways.empty:
        # cityImage gives an empty answer when Overpass fails.
        raise ValueError(
            "no buildings downloaded: Overpass may have failed. If the area has "
            "none, pass an empty GeoDataFrame to "
            "pedestrian_network_from_osm_features"
        )
    return pedestrian_network_from_osm_features(highways, buildings, crs, sidewalk_policy, **rules)
