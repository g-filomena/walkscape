"""What the crossings of the map settle, once the network is in one piece (``docs/osm_manual.md``,
section 7.4): people cross where OpenStreetMap says so, from walkway to walkway, and what is left of
the streets in between is not needed any more.

Lines are only cut and added at the end of a step: each one reads the network the previous left."""

from __future__ import annotations

import numpy as np
import shapely
from shapely import LineString, Point
from shapely.ops import nearest_points

from . import _junctions, _links
from ._lines import Lines, heading, text
from .sidewalks import LINKS

COS20, COS30, COS45 = (float(np.cos(np.radians(a))) for a in (20.0, 30.0, 45.0))
# A service road is the double of a walkway that runs beside it over this share of its length; the
# short pieces that hung from it go too. Metres.
SERVICE_BESIDE = 0.9
SERVICE_LEAST, SERVICE_CRUMB = 15.0, 20.0
# How far along the road from a crossing the street that is crossed with it may be.
CROSSING_STREET = 25.0
# Two crossings closer than this are one.
SAME_CROSSING = 5.0
# A walkway drawn over a road this close to a marked crossing goes over it at the crossing.
MOVED_WITHIN = 6.0


def _unit(v) -> np.ndarray:
    return v / max(np.hypot(*v), 1e-9)


def _left(v) -> np.ndarray:
    return np.array([-v[1], v[0]])


def _xy(point) -> np.ndarray:
    return np.array([point.x, point.y])


def _one(shape):
    """The point where two lines meet, from their intersection."""
    return shape if shape.geom_type == "Point" else shape.centroid


def _along(net: Lines, j: int, point) -> np.ndarray:
    return heading(net.line[j], net.line[j].project(point), 3.0)


def _middle(net: Lines, i: int):
    return net.line[i].interpolate(0.5, normalized=True)


def _marked(net: Lines) -> np.ndarray:
    """The crossings marked as points, where the data is complete."""
    return (
        net.crossings[shapely.contains(net.area, net.crossings)]
        if len(net.crossings)
        else net.crossings
    )


def _of_the_map(net: Lines) -> np.ndarray:
    """The walkways of the network that a crossing may join: of OSM, and no crossing."""
    return (
        net.on
        & net.ok
        & net.ground
        & ~net.road
        & (net.source >= 0)
        & (net.link == "")
        & ~np.isin(net.footway, ["crossing", "traffic_island"])
    )


def links_of_the_rules(net: Lines) -> None:
    """The links that came with the road rules are links like those of the steps."""
    ours = np.isin(net.stays_for, LINKS) & (net.source >= 0)
    net.link[ours] = net.stays_for[ours]


# ── what hangs from a line that goes ──────────────────────────────────────────
def _drop_hanging(net: Lines, nodes: set[int], mask: np.ndarray) -> None:
    """The lines in ``mask`` left with a loose end at ``nodes``, piece by piece."""
    while True:
        ends = net.degree(net.on & net.ok)
        more = [
            i
            for i in np.flatnonzero(net.on & net.ok & mask)
            if any(int(n) in nodes and ends[n] == 1 for n in net.node[i])
        ]
        if not more:
            return
        nodes |= set(net.node[more].ravel().tolist())
        net.take_out(more, "stub")


def _drop_links(net: Lines, nodes: set[int]) -> None:
    """The added links left with a loose end by a line that ended at ``nodes``."""
    ends = net.degree(net.on & net.ok)
    net.take_out(
        [
            i
            for i in np.flatnonzero(net.on & net.ok & (net.link != ""))
            if nodes & set(net.node[i].tolist()) and ends[net.node[i]].min() <= 1
        ],
        "loose_link",
    )


def reconnecting_nothing(net: Lines) -> None:
    """A line put back to join a part cut off goes again when one of its ends is loose: what it led
    to is gone."""
    back = net.stays_for == "reconnects"
    for _ in range(8):
        ends = net.degree(net.on & net.ok)
        rows = np.flatnonzero(net.on & net.ok & back)
        if not net.take_out(rows[(ends[net.node[rows]] == 1).any(axis=1)], "stub"):
            return


# ── roads nobody walks on ─────────────────────────────────────────────────────
def slip_roads(net: Lines) -> None:
    """Slip roads with no sidewalk in their tags and elevators go, and so does a service road with a
    walkway beside it. What hung from them follows; what they joined is joined again."""
    own = (net.left == "attached") | (net.right == "attached")
    highway = text(net.highway)
    rows = np.flatnonzero(net.on & net.ok & net.road & np.char.endswith(highway, "_link") & ~own)
    net.take_out(rows, "slip_road")
    net.take_out(net.on & (highway == "elevator"), "elevator")
    out = rows.tolist() + _doubled_services(net)
    if not out:
        return
    nodes = set(net.node[out].ravel().tolist())
    separate = (net.left == "separate") | (net.right == "separate")
    _drop_hanging(net, nodes, net.road & (separate | (net.stays_for == "reconnects")))
    _drop_links(net, nodes)
    _junctions.stubs(net)
    _links.loose_walkways(net)
    _links.loose_roads(net)
    _junctions.stubs(net)
    _links.gaps(net)
    _links.ends_beside(net)
    _links.ends_across(net)
    _links.at_crossing_points(net)


def _doubled_services(net: Lines) -> list[int]:
    on, service = net.on & net.ok, net.highway == "service"
    walkway = on & ~net.road & (net.footway != "crossing") & (net.link == "")
    out = [
        int(i)
        for i in np.flatnonzero(on & service & (net.length > SERVICE_LEAST))
        if np.mean([s is not None for s in net.beside(i, walkway)]) >= SERVICE_BESIDE
    ]
    while out:
        nodes = set(net.node[out].ravel().tolist())
        on[out] = False
        ends = net.degree(on & (net.link == ""))
        more = [
            int(i)
            for i in np.flatnonzero(on & service & (net.length <= SERVICE_CRUMB))
            if any(int(n) in nodes and ends[n] == 1 for n in net.node[i])
        ]
        if not more:
            break
        out += more
    net.take_out(out, "walked_sides")
    return out


def streets_that_stop(net: Lines) -> None:
    """A road whose sidewalk is drawn apart (``separate``) goes, however long, where the road it went
    on into is gone."""
    ends = net.degree(net.on & net.ok)
    gone = net.road & net.ok & ~net.on & (net.gone_for != "")
    nodes = {int(n) for n in np.flatnonzero(ends == 1) if any(gone[j] for j, _ in net.at[int(n)])}
    _drop_hanging(net, nodes, net.road & ((net.left == "separate") | (net.right == "separate")))


# ── traffic islands ───────────────────────────────────────────────────────────
def islands(net: Lines) -> None:
    """The outline of a traffic island, reached by nothing but crossings: they are joined across it.
    One that only an added link touches goes with the link."""
    outlines: dict = {}
    for i in np.flatnonzero(net.on & net.ok & ~net.road & (net.outline == "outer")):
        if net.id[i] != "":
            outlines.setdefault(net.id[i], []).append(int(i))
    links = []
    for rows in outlines.values():
        ring = shapely.line_merge(shapely.union_all(net.line[rows]))
        if ring.geom_type != "LineString" or not ring.is_closed:
            continue
        box = np.array(shapely.Polygon(ring).minimum_rotated_rectangle.exterior.coords)
        short, long = sorted(np.hypot(*(box[k + 1] - box[k])) for k in (0, 1))
        island = all(net.footway[rows] == "traffic_island")
        if short > net.reach or (long > 2 * net.reach and not island):
            continue
        nodes = set(net.node[rows].ravel().tolist())
        there = [j for n in nodes for j, _ in net.at[n] if net.on[j] and j not in rows]
        over = {j for j in there if net.footway[j] in ("crossing", "traffic_island") or net.link[j]}
        if island and there and all(net.link[j] for j in there):
            net.take_out(rows + there, "junction")
            continue
        # The link that tied the area to the nearest line goes with it, if crossings reach it.
        tied = [j for j in there if net.link[j] == "area_link"]
        if len(over) - len(set(tied)) >= 2:
            rows, there, over = rows + tied, [j for j in there if j not in tied], over - set(tied)
        left = net.on & net.ok
        left[rows] = False
        ends = net.degree(left)
        loose = [n for n in nodes if ends[n] == 1]
        only_crossings = there and len(over) == len(set(there))
        if (
            not there
            or not (only_crossings or (island and not loose))
            or (not island and len(over) < 2)
            or len(loose) == 1
        ):
            continue
        net.take_out(rows, "junction")
        if len(loose) == 2:
            links.append(LineString(net.point[loose]))
        elif loose:
            centre = net.point[loose].mean(axis=0)
            links += [LineString([net.point[n], centre]) for n in loose]
    net.add(links, "crossing_link")


# ── cycleways and walkway ends ────────────────────────────────────────────────
def facing_ends(net: Lines) -> None:
    """The loose end of a walkway and that of a road, one in front of the other: a link at a right
    angle to the road."""
    on = net.on & net.ok
    walkways, roads = (_links._loose_ends(net, mask) for mask in (~net.road, net.road))
    if not walkways or not roads:
        return
    tree, links = shapely.STRtree([Point(q) for _, _, q in roads]), []
    for i, _, p in walkways:
        for k in tree.query(Point(p), predicate="dwithin", distance=net.reach):
            j, _, q = roads[k]
            link = LineString([p, q])
            if (
                link.length > 1
                and not net.through_building(link)
                and _links._leaving(p, net.line[i], 8.0) @ _links._leaving(q, net.line[j], 8.0)
                < -0.8
                and not set(net.touching(link, on).tolist()) - {i, j}
            ):
                near = nearest_points(net.line[j], Point(p))[0]
                links.append(LineString([p, _xy(near)]))
    net.add(links, "end_link")


def cycleways_back(net: Lines) -> None:
    """A short cycleway that was left out goes back where an added link runs over it, and where it
    takes a road that ends to a walkway. A walkway whose own next piece is gone goes straight on."""
    spare = (
        (net.highway == "cycleway")
        & (net.foot != "no")
        & ~net.on
        & net.ok
        & net.ground
        & (net.length <= net.reach)
    )
    for i in np.flatnonzero(net.on & net.ok & (net.link != "")):
        for j in net.near(net.line[i], 0.5, spare):
            if net.line[j].hausdorff_distance(net.line[i]) < 1:
                net.take_out([i], "useless_link")
                net.put_back([j], "reaches_walkway")
                break
    on_foot = net.degree(net.on & net.ok & ~net.road, False)
    for i, e, _ in _links._loose_ends(net, net.road):
        n = int(net.node[i, e])
        for j, _ in net.at[n]:
            if spare[j] and not net.on[j] and on_foot[net.other_end(j, n)]:
                net.put_back([j], "reaches_walkway")
                break
    on, links = net.on & net.ok, []
    walkway = on & ~net.road & net.ground
    for i, e, p in _links._loose_ends(net, walkway & (net.link == "")):
        if any(
            net.source[j] >= 0
            and not net.on[j]
            and not net.road[j]
            and net.footway[j] != "crossing"
            for j, _ in net.at[int(net.node[i, e])]
        ):
            ahead = _links._leaving(p, net.line[i], 3.0)
            link = _links._straight_to(net, p, ahead, on & net.ground, (i,))
            if link is not None and len(net.near(Point(link.coords[-1]), 0.05, walkway)):
                links.append(link)
    net.add(links, "end_link")


# ── crossings drawn too short ─────────────────────────────────────────────────
def short_crossings(net: Lines) -> None:
    """A drawn crossing that stops in the carriageway is carried on straight to the walkway in front,
    or to the next marked crossing and over it, if one of its ends reaches a walkway."""
    rows = np.flatnonzero(
        (net.gone_for == "crossing_to_nothing") & (net.footway == "crossing") & ~net.on & net.ok
    )
    on, seen, back, links = net.on & net.ok, set(), [], []
    walkway = on & ~net.road & net.ground
    short = np.zeros(len(net.line), dtype=bool)
    short[rows] = True
    for first in rows:
        if first in seen:
            continue
        chain, ahead = [int(first)], [int(first)]
        while ahead:
            i = ahead.pop()
            for n in net.node[i]:
                more = [j for j, _ in net.at[int(n)] if short[j] and j not in chain]
                chain += more
                ahead += more
        seen |= set(chain)
        whole = shapely.line_merge(shapely.union_all(net.line[chain]))
        if whole.geom_type != "LineString":
            continue
        own, on_foot = [], False
        for k in (0, -1):
            p = np.array(whole.coords[k][:2])
            if len(net.near(Point(p), 0.6, on)):
                continue
            v = _links._leaving(p, whole, 8.0)
            link = _links._straight_to(net, p, v, walkway)
            on_foot |= link is not None
            link = link if link is not None else _to_a_marked_crossing(net, p, v, on, walkway)
            if link is None:
                own = None
                break
            own.append(link)
        if own and on_foot:
            back += chain
            links += own
    net.put_back(back, "crossing_link")
    net.add(links, "crossing_link")
    _needless_services(net, links)
    carry_on(net)


def _to_a_marked_crossing(net: Lines, p, v, on, walkway):
    """Straight on to the line of a crossing marked as a point, and along it to the other side."""
    start, best, far = Point(p), None, 1.05 * net.reach
    ahead = LineString([p, p + v * far])
    roads = net.ok & (net.source >= 0) & net.road & (net.highway != "service")
    for x in net.crossings[shapely.dwithin(net.crossings, start, 2 * net.reach)]:
        o = _xy(x)
        for j in net.near(x, 0.5, roads):
            across = _left(_along(net, j, x)) * far
            met = shapely.intersection(LineString([o - across, o + across]), ahead)
            if met.is_empty or (best is not None and start.distance(met) >= best[0]):
                continue
            met, end = _one(met), o
            if not on[j]:
                other = _links._straight_to(net, o, _unit(o - _xy(met)), walkway)
                if other is None:
                    continue
                end = np.array(other.coords[-1])
            best = start.distance(met), LineString([p, _xy(met), end])
    return best[1] if best else None


def _needless_services(net: Lines, links: list) -> None:
    """A service road put back to reach a marked crossing goes, with the crossing, where one drawn
    beside it does the same."""
    if not links:
        return
    tree = shapely.STRtree(links)
    for i in np.flatnonzero(
        net.on & net.ok & (net.highway == "service") & (net.stays_for == "reconnects")
    ):
        if not len(tree.query(_middle(net, i), predicate="dwithin", distance=30.0)):
            continue
        own = [
            j
            for n in net.node[i]
            for j, _ in net.at[int(n)]
            if net.on[j] and net.link[j] == "crossing_point_link"
        ]
        if own:
            before = net.parts().max()
            left = net.on.copy()
            left[[i, own[0]]] = False
            # The ends of the two are parts of their own once nothing reaches them.
            alone = sum(
                net.degree(left)[n] == 0 for n in set(net.node[[i, own[0]]].ravel().tolist())
            )
            if net.parts(left).max() - alone <= before:
                net.take_out([i, own[0]], "stub")


def carry_on(net: Lines) -> None:
    """The loose end of a drawn crossing goes straight on to the first walkway."""
    walkway = net.on & net.ok & ~net.road & net.ground
    links = [
        _links._straight_to(net, p, _links._leaving(p, net.line[i], 8.0), walkway, (i,))
        for i, _, p in _links._loose_ends(net, (net.footway == "crossing") & (net.link == ""))
    ]
    net.add([link for link in links if link is not None], "crossing_link")


# ── crossings between two walkways ────────────────────────────────────────────
def _in_front(net: Lines, p, out: np.ndarray, along: np.ndarray, walkway: np.ndarray):
    """The walkway on one side of a road that goes ``along`` (``out`` leads there from ``p``), within
    reach: distance, line, point; or None."""
    o = _xy(p)
    ray = LineString([o + out * 0.3, o + out * net.reach])
    found = []
    for j in net.touching(ray, walkway):
        met = _one(shapely.intersection(ray, net.line[j]))
        if abs(_along(net, j, met) @ along) >= 0.82:
            found.append((p.distance(met), int(j), met))
    if not found:
        for j in net.near(p, net.reach, walkway):
            met = nearest_points(net.line[j], p)[0]
            if _unit(_xy(met) - _xy(p)) @ out > COS20:
                found.append((p.distance(met), int(j), met))
    return min(found, key=lambda f: f[:2], default=None)


def _street_across(net: Lines, p, along: np.ndarray, streets: np.ndarray):
    """The street of the network that meets the road of ``p`` nearby: how far along it, and its
    direction; or None."""
    o, best = _xy(p), None
    strip = LineString([o - along * CROSSING_STREET, o + along * CROSSING_STREET]).buffer(1.5)
    for j in net.near(p, 40.0, streets):
        if abs(_along(net, j, p) @ along) > COS30:
            continue
        shared = shapely.intersection(net.line[j], strip)
        if not shared.is_empty:
            met = nearest_points(shared, p)[0]
            if best is None or p.distance(met) < best[0] - 1:
                best = p.distance(met), _along(net, j, met)
    return best


def _drawn_over(net: Lines, p, out: np.ndarray, walkway: np.ndarray, sides: tuple):
    """The crossing through ``p`` in direction ``out``, to the first walkway on each side, or to
    ``sides`` where there is none. It may turn a little there, never more than 30 degrees."""
    o, ends = _xy(p), []
    for sign in (1, -1):
        ray, found = LineString([o, o + out * sign * 2.2 * net.reach]), []
        for j in net.touching(ray, walkway):
            met = nearest_points(p, shapely.intersection(ray, net.line[j]))[1]
            found.append((p.distance(met), int(j), met))
        ends.append(
            min(found, key=lambda f: f[:2])
            if found
            else max(sides, key=lambda s: (_xy(s[2]) - o) @ (out * sign))
        )
    line = LineString([ends[0][2], ends[1][2]])
    return LineString([ends[0][2], p, ends[1][2]]) if line.distance(p) > 0.5 else line


def _between(net: Lines, walkway: np.ndarray) -> tuple[list, list[int]]:
    """The crossings to draw, and the pieces of street they make useless."""
    on = net.on & net.ok
    roads, every = on & net.road & net.ground, net.road & net.ok & net.ground
    drawn = net.ok & (net.source >= 0) & (net.footway == "crossing")
    on_foot = net.degree(walkway, False)
    graph = net.graph()
    new: list = []
    middle: set[int] = set()
    for p in _marked(net):
        if len(net.near(p, 0.5, on & ~net.road)) or len(net.near(p, 0.5, drawn)):
            continue
        here = net.near(p, 0.5, every)
        # The walkway drawn over the road a step from the point is that crossing.
        if any(
            net.line[j].crosses(net.line[k]) or net.line[j].distance(net.line[k]) < 0.05
            for j in net.near(p, 2.0, on & ~net.road & (net.link == ""))
            for k in here
            if abs(_along(net, j, p) @ _along(net, k, p)) < COS45
        ):
            continue
        if not len(here):
            line = _over_nothing(net, p, walkway, graph)
            if line is not None:
                new.append(line)
            continue
        i = max(here, key=lambda j: (not on[j], net.length[j]))
        if on[i]:
            continue
        along = _along(net, i, p)
        out = _left(along)
        a, b = (_in_front(net, p, v, along, walkway) for v in (out, -out))
        if a is None or b is None or a[1] == b[1]:
            continue
        street = _street_across(net, p, along, roads)
        if street and street[0] >= 1.5 and abs(street[1] @ along) <= COS45 + 0.01:
            way = street[1]
        else:
            # At a right angle to the two walkways.
            u, v = (_along(net, s[1], s[2]) for s in (a, b))
            way = _left(_unit(u * np.sign(u @ along) + v * np.sign(v @ along)))
        line = _drawn_over(net, p, way, walkway, (a, b))
        ends = [_unit(np.array(line.coords[k]) - _xy(p)) for k in (0, -1)]
        if (
            ends[0] @ ends[1] > -COS30
            or net.through_other_houses(line)
            or len(net.near(p, SAME_CROSSING, on & drawn))
            or any(p.distance(other) < SAME_CROSSING for other in new)
        ):
            continue
        new.append(line)
        if street:
            middle |= _in_the_middle(net, p, along, walkway, roads, on_foot)
    return new, sorted(middle)


def _over_nothing(net: Lines, p, walkway: np.ndarray, graph: dict):
    """A crossing on a road that is not in the data, between two walkways that face each other across
    it and are not joined nearby."""
    near = []
    for j in net.near(p, net.reach, walkway):
        q = nearest_points(net.line[j], p)[0]
        if p.distance(q) > 1 and abs(_along(net, j, q) @ _unit(_xy(q) - _xy(p))) <= COS45:
            near.append((p.distance(q), int(j), q))
    near.sort(key=lambda s: s[:2])
    for k, a in enumerate(near):
        for b in near[k + 1 :]:
            if _unit(_xy(a[2]) - _xy(p)) @ _unit(_xy(b[2]) - _xy(p)) < -0.9:
                line = LineString([a[2], p, b[2]])
                joined = _links._joined(
                    graph, _links._onto(net, a[1], a[2]), _links._onto(net, b[1], b[2])
                )
                return None if joined or net.through_building(line, 0.5) else line
    return None


def _in_the_middle(net: Lines, p, along, walkway, roads, on_foot) -> set[int]:
    """The pieces of street between the walkways that the crossing at ``p`` joins, and that lie no
    further than :data:`CROSSING_STREET` from it."""
    o, out, reach, found = _xy(p), _left(along), net.reach, set()
    near = LineString(
        [o - along * (CROSSING_STREET + 2), o + along * (CROSSING_STREET + 2)]
    ).buffer(1.5)
    for s in net.near(p, 40 + 2.2 * reach, roads):
        middle = _middle(net, s)
        w = _xy(middle) - o
        if (
            net.length[s] > 2.2 * reach
            or abs(_along(net, s, middle) @ along) > COS30
            or abs(w @ along) > 40
            or not net.line[s].intersects(near)
        ):
            continue
        c = o + along * (w @ along)
        ray = LineString([c + out * 2 * reach, c - out * 2 * reach])
        met = [
            (_xy(_one(shapely.intersection(ray, net.line[j]))) - o) @ out
            for j in net.touching(ray, walkway)
        ]
        up, down = [x for x in met if x > 0], [x for x in met if x < 0]
        if not up or not down:
            continue
        low, high = max(down), min(up)
        if low - 2 < w @ out < high + 2 and all(
            on_foot[n] or low - 1 < (net.point[n] - o) @ out < high + 1 for n in net.node[s]
        ):
            found.add(int(s))
    return found


def between_walkways(net: Lines) -> None:
    """At a crossing marked as a point on a road that went, with a walkway of the map on both sides,
    the crossing is drawn: along the street crossed with it, or at a right angle. What is left of
    that street between the same two walkways goes, and so does a walkway left hanging there."""
    if not len(net.crossings):
        return
    walkway = _of_the_map(net)
    new, middle = _between(net, walkway)
    hanging = np.zeros(0, dtype=int)
    if middle:
        left = net.on & net.ok
        left[middle] = False
        ends, nodes = net.degree(left), set(net.node[middle].ravel().tolist())
        hanging = np.array(
            [
                i
                for i in np.flatnonzero(left & ~net.road & net.ground)
                if net.length[i] <= 2 * net.reach
                and any(int(n) in nodes and ends[n] == 1 for n in net.node[i])
            ],
            dtype=int,
        )
        if len(hanging):
            walkway[hanging] = False
            new, middle = _between(net, walkway)
    left_at = net.point[np.unique(net.node[middle])] if middle else np.empty((0, 2))
    net.take_out(hanging, "middle")
    net.take_out(middle, "middle")
    net.add(new, "crossing_point_link")
    _hanging_walkways(net, left_at)


def _hanging_walkways(net: Lines, points: np.ndarray) -> None:
    """Short walkways left with a loose end where a piece of street went."""
    if not len(points):
        return
    tree = shapely.STRtree(shapely.points(points))
    for _ in range(3):
        ends = [
            (i, p)
            for i, _, p in _links._loose_ends(net, ~net.road)
            if net.length[i] <= 2 * net.reach
        ]
        out = [i for i, p in ends if len(tree.query(Point(p), predicate="dwithin", distance=0.1))]
        if not net.take_out(out, "walkway_stub"):
            return


# ── the last piece of a street ────────────────────────────────────────────────
def last_piece_of_a_street(net: Lines) -> None:
    """The piece of a street between the walkway across it and a road that stays goes where that road
    has marked crossings: they are drawn, up to the walkway. At a T they are at a right angle; where
    the street goes on beyond, they run along it, and there must be one on each side of it."""
    if not len(net.crossings):
        return
    on, reach = net.on & net.ok, net.reach
    roads, walkway = on & net.road, _of_the_map(net)
    by_road, on_foot = net.degree(roads, False), net.degree(on & ~net.road, False)
    points = shapely.STRtree(net.crossings)
    out, new, used = [], [], set()
    for s in np.flatnonzero(
        roads & net.ground & (net.highway != "service") & (net.length <= 1.5 * reach)
    ):
        for e in (0, 1):
            a, z = int(net.node[s, e]), int(net.node[s, 1 - e])
            if not on_foot[a] or on_foot[z] or by_road[z] < 3:
                continue
            q = Point(net.point[z])
            there = [j for j, _ in net.at[z] if roads[j] and j != s]
            pair = next(
                (
                    (x, y)
                    for x in there
                    for y in there
                    if x < y
                    and abs(_along(net, x, q) @ _along(net, y, q)) > COS20
                    and abs(_along(net, x, q) @ _along(net, s, q)) < 0.77
                ),
                None,
            )
            if pair is None:
                continue
            crossed = any(
                net.road[j]
                and net.ground[j]
                and (on[j] or net.highway[j] != "service")
                and j != s
                and j not in pair
                for j, _ in net.at[z]
            )
            along = _along(net, pair[0], q)
            if not any(
                on[j] and not net.road[j] and abs(_along(net, j, Point(net.point[a])) @ along) > 0.8
                for j, _ in net.at[a]
            ):
                continue
            towards = net.point[a] - net.point[z]
            way = _left(along) * np.sign(_left(along) @ towards)
            street = _along(net, s, q)
            street = street * np.sign(street @ towards)
            if crossed and abs(street @ along) <= COS45 + 0.01:
                way = street
            links, sides, already = [], set(), 0
            for k in points.query(q, predicate="dwithin", distance=CROSSING_STREET):
                p = net.crossings[k]
                if not any(abs(_along(net, j, p) @ along) > COS20 for j in net.near(p, 0.6, roads)):
                    continue
                if k in used or (net.link[net.near(p, 0.6, on)] != "").any():
                    already += 1
                    continue
                o = _xy(p)
                ray = LineString([o, o + way * 1.6 * reach])
                met = [
                    _one(shapely.intersection(ray, net.line[j]))
                    for j in net.touching(ray, walkway)
                    if abs(_along(net, j, _one(shapely.intersection(ray, net.line[j]))) @ along)
                    > 0.7
                ]
                if met:
                    links.append((k, LineString([p, min(met, key=p.distance)])))
                    sides.add((o - net.point[z]) @ along > 0)
            if (crossed and len(sides) < 2) or not (links or already):
                continue
            out.append(int(s))
            used |= {k for k, _ in links}
            new += [link for _, link in links]
            break
    left_at = net.point[np.unique(net.node[out])] if out else np.empty((0, 2))
    net.take_out(out, "at_sidewalk")
    net.add(new, "crossing_point_link")
    _hanging_walkways(net, left_at)


def through_the_crossing(net: Lines) -> None:
    """A walkway drawn over a road a few metres from a marked crossing goes over it at the crossing."""
    for _ in range(3):
        on = net.on & net.ok
        roads, walkway = on & net.road & net.ground, _of_the_map(net)
        used, cuts, links, tails = set(), {}, [], []
        for p in _marked(net):
            here = net.near(p, 0.6, roads)
            if not len(here) or len(net.near(p, 0.6, on & ~net.road)):
                continue
            along, best = _along(net, here[0], p), None
            for n in {int(n) for j in net.near(p, MOVED_WITHIN, walkway) for n in net.node[j]}:
                q = Point(net.point[n])
                far = p.distance(q)
                arms = [
                    (j, e) for j, e in net.at[n] if on[j] and not net.road[j] and not net.link[j]
                ]
                if (
                    0.8 < far <= MOVED_WITHIN
                    and len(arms) == 2
                    and arms[0][0] != arms[1][0]
                    and not all(net.highway[j] == "cycleway" for j, _ in arms)
                    and any(roads[j] for j, _ in net.at[n])
                    and not shapely.dwithin(net.crossings, q, 0.8).any()
                    and abs(along @ _unit(net.point[n] - _xy(p))) >= 0.9
                    and (best is None or far < best[0])
                ):
                    best = far, arms
            if best is None or used & {j for j, _ in best[1]}:
                continue
            far, arms = best
            ends = []
            for j, e in arms:
                at = min(3 * far, net.length[j])
                at = at if net.length[j] - at > 0.5 else net.length[j]
                point = net.line[j].interpolate(at if e == 0 else net.length[j] - at)
                cuts[j] = (e, at)
                ends.append(_xy(point))
                used.add(j)
            links.append(LineString([ends[0], _xy(p), ends[1]]))
            tails.append((_xy(shapely.get_point(net.line[arms[0][0]], -arms[0][1])), far + 1))
        if not links:
            return
        length = net.length.copy()
        pieces = net.cut(
            {j: [at if e == 0 else length[j] - at] for j, (e, at) in cuts.items() if at < length[j]}
        )
        net.take_out(
            [pieces.get(j, [j])[0 if e == 0 else -1] for j, (e, _) in cuts.items()], "middle"
        )
        net.add(links, "crossing_point_link")
        # The bit of road from where the walkway was to the crossing.
        ends = net.degree(net.on & net.ok)
        net.take_out(
            [
                j
                for q, far in tails
                for j in net.near(Point(q), 0.1, net.on & net.ok & net.road)
                if net.length[j] < far and ends[net.node[j]].min() == 1
            ],
            "stub",
        )
