"""The links that join what the removed roads left ending in nothing, what goes back, and the last
cleaning (``docs/osm_manual.md``, section 7).

A link runs straight on or at a right angle, never through a building or over a road that is not in
the network. Where OSM has a crossing, it is there."""

from __future__ import annotations

import heapq
from collections import defaultdict

import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

from . import sidewalks as rules
from ._doubles import road_to_junction
from ._lines import ROUNDABOUT_TAGS, Lines, heading, text, walk
from .sidewalks import LEVEL_GROUND, STUB_MAX_LENGTH

COS30, COS45, COS70 = (np.cos(np.radians(a)) for a in (30.0, 45.0, 70.0))
# Two lines are joined nearby, and need no link, when the way from one to the other is no longer.
JOINED_WITHIN = 50.0
# A walkway end beside another walkway; a loose walkway end; a loose part of the network. Metres.
END_BESIDE = 3.0
LOOSE_END = 5.0
LOOSE_PART = 300.0
# A walkway that already touches the street this close to where a link would land makes it useless.
TOUCHED_WITHIN = 12.0
# A piece of road that can only be joined at its side is a stub up to ``STUB_MAX_LENGTH``, and up to
# this with no houses in front and no sidewalk in its tags (a turning lane).
STUB_NO_HOUSES = 60.0
# A removed road goes back with houses in front along ``HOUSES_SHARE`` of it, and a walkway along no
# more than ``HOUSES_WALKED``; ways up to ``HOUSES_MAX_LENGTH`` metres are looked at.
HOUSES_SHARE, HOUSES_WALKED, HOUSES_MAX_LENGTH = 0.7, 0.5, 80.0


def _leaving(p: np.ndarray, line, reach: float) -> np.ndarray:
    """The direction in which ``line`` arrives at its end ``p``, over its last ``reach`` metres."""
    first, last = (np.hypot(*(np.array(line.coords[k][:2]) - p)) for k in (0, -1))
    q = line.interpolate(min(reach, line.length) if first < last else max(line.length - reach, 0))
    v = p - np.array([q.x, q.y])
    return v / max(np.hypot(*v), 1e-9)


def _aside(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.array([-v[1], v[0]]), np.array([v[1], -v[0]])


def _shoot(
    net: Lines, p: np.ndarray, v: np.ndarray, targets: np.ndarray, own: int, barriers: np.ndarray
):
    """The link from ``p`` in direction ``v`` to the first line of ``targets`` and that line, or
    None: nothing within reach, a building or one of the ``barriers`` in between, or a line met at
    less than 45 degrees."""
    ray = shapely.LineString([p + v * 0.1, p + v * net.reach])
    start = shapely.Point(p)
    hits = [
        (start.distance(shapely.intersection(ray, net.line[k])), int(k))
        for k in net.touching(ray, targets)
        if k != own
    ]
    if not hits:
        return None
    far, k = min(hits)
    end = shapely.Point(p + v * far)
    link = shapely.LineString([p, p + v * far])
    if (
        net.through_building(link)
        or abs(v @ heading(net.line[k], net.line[k].project(end))) > COS45
        or any(
            net.line[z].distance(start) > 0.3 and net.line[z].distance(end) > 0.3
            for z in net.touching(link, barriers)
        )
    ):
        return None
    return link, k


def _straight_to(net: Lines, p: np.ndarray, v: np.ndarray, targets: np.ndarray, but=()):
    """The link from ``p`` in direction ``v`` to the first line of ``targets`` within reach, at
    whatever angle, through no building; or None."""
    ray, start, hits = shapely.LineString([p + v * 0.05, p + v * net.reach]), shapely.Point(p), []
    for j in net.touching(ray, targets):
        if j not in but:
            met = shapely.intersection(ray, net.line[j]).centroid
            hits.append((start.distance(met), int(j), met))
    if not hits:
        return None
    far, _, met = min(hits, key=lambda hit: hit[:2])
    link = shapely.LineString([p, (met.x, met.y)])
    return None if far < 0.05 or net.through_building(link) else link


def _stopped(net: Lines, p: np.ndarray, within: float = 2.0) -> bool:
    """A street stops here on purpose: the side of a roundabout it reached is not walked."""
    return any(np.hypot(p[0] - s.x, p[1] - s.y) < within for s in net.stopped)


def _road_between(net: Lines, link, but=()) -> bool:
    """A carriageway, in the network or not, is crossed on the way (past the first half metre)."""
    past = substring(link, 0.5, link.length)
    return any(
        net.road[j] and net.ok[j] and net.highway[j] != "service" and j not in but
        for j in net.tree.query(past, predicate="intersects")
    )


def _walkway_beside(net: Lines, p: np.ndarray) -> bool:
    point = shapely.Point(p)
    near = net.near(point, net.reach, net.on & net.ok & ~net.road & (net.deck == LEVEL_GROUND))
    if not len(near):
        return False
    link = shapely.shortest_line(
        point, net.line[near[shapely.distance(net.line[near], point).argmin()]]
    )
    return link.length > 0.5 and not _road_between(net, link)


def _loose_ends(net: Lines, mask: np.ndarray) -> list[tuple[int, int, np.ndarray]]:
    """The ends of the lines in ``mask`` that lead to nothing: line, end, point. Not where a street
    stops at a roundabout on purpose, unless a walkway runs right beside."""
    ends = net.degree(net.on)
    rows = np.flatnonzero(mask & net.on & net.ok)
    return [
        (int(i), e, net.ends[i, e])
        for e in (0, 1)
        for i in rows[ends[net.node[rows, e]] == 1]
        if net.node[i, 0] != net.node[i, 1]
        and not (
            net.road[i]
            and _stopped(net, net.ends[i, e])
            and not _walkway_beside(net, net.ends[i, e])
        )
    ]


def _crumbs(net: Lines) -> np.ndarray:
    """The lines of loose parts shorter than the city's longest distance (steps, bits): two crumbs
    are not joined to each other, or a line would be born that is not there."""
    on = net.on & net.ok
    part, rows = net.parts(on), np.flatnonzero(on)
    own = part[net.node[rows, 0]]
    total = np.bincount(own, weights=net.length[rows], minlength=part.max() + 1)
    out = np.zeros(len(net.line), dtype=bool)
    out[rows] = (total[own] <= net.reach) & ~net.border[net.node[rows]].any(axis=1)
    return out


def _onto(net: Lines, j: int, point) -> dict[int, float]:
    """How far each end of line ``j`` is from the point of it nearest to ``point``."""
    along = net.line[j].project(point)
    a, b = map(int, net.node[j])
    if a == b:
        return {a: min(along, net.length[j] - along)}
    return {a: along, b: net.length[j] - along}


def _joined(graph: dict, start: dict, goal: dict, limit: float = JOINED_WITHIN) -> bool:
    return walk(graph, start, goal, limit) < np.inf


def _touched(net: Lines, point, streets, walkway: np.ndarray, but=()) -> bool:
    """A walkway already touches one of the ``streets`` near ``point``."""
    return any(
        net.line[k].distance(net.line[s]) < 0.05
        and shapely.intersection(net.line[k], net.line[s].buffer(0.05)).distance(point)
        < TOUCHED_WITHIN
        for k in net.near(point, TOUCHED_WITHIN, walkway)
        if k not in but
        for s in streets
    )


def _remember(graph: dict, start: dict, goal: dict, length: float) -> None:
    """A link just drawn counts in ``graph`` for the next ones."""
    for a, x in start.items():
        for b, y in goal.items():
            graph[a].append((b, x + y + length, -1))
            graph[b].append((a, x + y + length, -1))


# ── the links ─────────────────────────────────────────────────────────────────
def corners(net: Lines) -> None:
    """Where a removed road met a street that stays, the sidewalk beside it turns the corner: it is
    carried straight on to the street."""
    on, road, line, length, node = net.on & net.ok, net.road, net.line, net.length, net.node
    ends, streets = net.degree(on, False), net.degree(on & road, False)
    ground = net.deck == LEVEL_GROUND
    gone = np.flatnonzero(
        road
        & ~net.on
        & net.ok
        & (length >= 12)
        & ground
        & ((net.removed_by != "") | (net.out_by != ""))
    )
    walkways = np.flatnonzero(on & ~road)
    points, own, which = [], [], []
    for e in (0, 1):
        at = gone[(ends[node[gone, e]] > 0) & (streets[node[gone, e]] > 0)]
        for d in (3.0, 8.0, 14.0, 22.0):
            rows = at[length[at] > d]
            points.append(
                shapely.line_interpolate_point(line[rows], d if e == 0 else length[rows] - d)
            )
            own.append(rows)
            which.append(np.full(len(rows), e))
    points, own, which = map(np.concatenate, (points, own, which))
    if not len(points) or not len(walkways):
        return
    along = np.column_stack(
        rules._tangents(line[own], shapely.line_locate_point(line[own], points))
    )
    along /= np.maximum(np.hypot(*along.T), 1e-9)[:, None]
    found = []
    for side in (1, -1):
        met = rules._across(
            points, side * np.column_stack([-along[:, 1], along[:, 0]]), along, own, line, walkways
        )
        met = met[met["far"] <= 20].drop_duplicates("p")
        found.append(met.assign(side=side))
    met = pd.concat(found)
    met["road"], met["end"] = own[met["p"]], which[met["p"]]
    met["corner"] = node[met["road"], met["end"]]
    met["gap"] = shapely.distance(
        met["met"].to_numpy(),
        shapely.get_point(line[met["road"]], np.where(met["end"] == 0, 0, -1)),
    )
    met = met.sort_values("gap").drop_duplicates(["road", "end", "side"])
    graph = net.graph()
    at = defaultdict(list)
    for i in walkways:
        for e in (0, 1):
            at[int(node[i, e])].append((int(i), e))
    network, barriers = on & ground, road & ~net.on & net.ok & ground
    walkway = on & ~road

    def carried_on(k: int, point, v: np.ndarray) -> list[np.ndarray]:
        """The way along sidewalk ``k`` from ``point``, as long as it goes on in direction ``v``."""
        way = [np.array([point.x, point.y])]
        xy = shapely.get_coordinates(line[k])
        here = line[k].project(point)
        far = shapely.line_locate_point(line[k], shapely.points(xy))
        ahead = heading(line[k], here, 1.0) @ v > 0
        rest = xy[far > here + 0.05] if ahead else xy[far < here - 0.05][::-1]
        end, seen, total = node[k, 1 if ahead else 0], {k}, 0.0
        while total < 60:
            for x in rest:
                step = x - way[-1]
                d = np.hypot(*step)
                if d < 1e-6:
                    continue
                if step @ v / d < COS30:
                    return way
                way.append(x)
                total += d
            options = []
            for i, e in at[int(end)]:
                if i in seen:
                    continue
                xy = shapely.get_coordinates(line[i])
                xy = xy if e == 0 else xy[::-1]
                step = xy[1] - xy[0]
                options.append((step @ v / max(np.hypot(*step), 1e-9), i, e))
            if not options or max(options)[0] < COS30:
                return way
            _, k, e = max(options)
            seen.add(k)
            xy = shapely.get_coordinates(line[k])
            rest = (xy if e == 0 else xy[::-1])[1:]
            end = node[k, 1 - e]
        return way

    links = []
    for f in met.itertuples():
        corner = net.ends[f.road, f.end]
        q = line[f.road].interpolate(
            min(8.0, length[f.road]) if f.end == 0 else max(length[f.road] - 8, 0.0)
        )
        v = corner - np.array([q.x, q.y])
        v = v / max(np.hypot(*v), 1e-9)
        way = carried_on(int(f.row), f.met, v)
        tip, path = way[-1], shapely.LineString(way) if len(way) > 1 else None
        u = v
        if path is not None and path.length >= 3:
            u = tip - shapely.get_coordinates(path.interpolate(max(path.length - 6, 0)))[0]
        u = u / max(np.hypot(*u), 1e-9)
        u = u if u @ v > COS30 else v
        if (tip - corner) @ v > 1.0:
            continue
        ray = shapely.LineString([tip + u * 0.15, tip + u * net.reach])
        start = shapely.Point(tip)
        hits = [
            (start.distance(shapely.intersection(ray, line[i])), int(i))
            for i in net.touching(ray, network)
            if line[i].distance(start) > 0.1
        ]
        if not hits:
            continue
        far, i = min(hits)
        end, link = shapely.Point(tip + u * far), shapely.LineString([tip, tip + u * far])
        if (
            not road[i]
            or net.through_building(link)
            or abs(u @ heading(line[i], line[i].project(end))) > COS45
            or any(end.distance(line[k]) > 0.3 for k in net.touching(link, barriers))
        ):
            continue
        street = [i] + [
            int(k) for k in net.near(end, 25, network & road) if line[k].distance(line[i]) < 0.05
        ]
        here = shapely.Point(corner)
        at_corner = [int(k) for k in net.near(here, 12, network & road) if f.corner in node[k]]
        if (
            _touched(net, end, street, walkway)
            or _touched(net, here, at_corner, walkway)
            or not _joined(
                graph, _onto(net, i, end), {int(f.corner): 0.0}, 1.5 * f.gap + JOINED_WITHIN
            )
        ):
            continue
        links.append(link)
    net.add(links, "corner_link")


def loose_walkways(net: Lines) -> None:
    """Walkways that end in nothing: straight on to a road that stays or, from the middle of a
    removed road, to the sidewalk in front. One loose at both ends only if both are joined."""
    on, road = net.on & net.ok, net.road
    network, walkway = on & net.ground, on & net.ground & ~road
    barriers = road & ~net.on & net.ok & net.ground
    all_ends, road_ends = net.degree(net.ok, False), net.degree(road, False)
    loose = _loose_ends(net, ~road & net.ground)
    times = pd.Series([i for i, _, _ in loose], dtype=int).value_counts()
    crumb = _crumbs(net)
    links = defaultdict(list)
    for i, e, p in loose:
        n = net.node[i, e]
        found = _shoot(net, p, _leaving(p, net.line[i], 5.0), network, i, barriers)
        if found is None or (crumb[i] and crumb[found[1]]):
            continue
        link, k = found
        if road[k] and _touched(net, shapely.Point(link.coords[-1]), [k], walkway, (i, k)):
            continue
        if road[k] or (all_ends[n] > 1 and road_ends[n] < 3):
            links[i].append(link)
    net.add([link for i, own in links.items() if len(own) == times[i] for link in own], "end_link")


def loose_roads(net: Lines) -> None:
    """Roads that stay and end where a removed one began: straight on to the first line; else
    across the crossing marked just before the end; else at a right angle to the sidewalks beside.
    A short piece that could only be joined at its side, where people already get, goes."""
    on, road, line, length = net.on & net.ok, net.road, net.line, net.length
    network = on & net.ground
    walkway = network & ~road
    gone = net.degree(~net.on & road, False)
    roads = road & net.ground & net.ok
    graph = net.graph()
    crossings = shapely.STRtree(net.crossings)
    # At the head of a bridge the walkway may already be on the level of the bridge.
    heads = net.degree(net.ok & (net.out_by == "bridge"), False)
    on_bridge = on & ~road & (network | ~np.isin(net.bridge, ["", "no"]))
    links, out, doubles = [], [], []
    cuts, shorter = defaultdict(list), {}

    def houses(i: int) -> bool:
        return any(
            len(
                net.building_tree.query(
                    line[i].interpolate(x, normalized=True), predicate="dwithin", distance=net.reach
                )
            )
            for x in (0.2, 0.5, 0.8)
        )

    def beside(p, v, targets, i):
        return [
            f for f in (_shoot(net, p, u, targets, i, roads) for u in _aside(v)) if f is not None
        ]

    for i, e, p in _loose_ends(net, road & net.ground):
        n = int(net.node[i, e])
        if not gone[n]:
            continue
        here = shapely.Point(p)
        if _stopped(net, p, net.reach):
            # Beside a roundabout, with a walkway along it up to the first one it meets: a double.
            chain, m = road_to_junction(net, i, n)
            if any(walkway[j] for j, _ in net.at[m]) and lined(net, chain, walkway) >= 0.8:
                doubles += chain
                continue
        if _touched(net, here, [i], walkway):
            continue
        v = _leaving(p, line[i], 6.0)
        stopped = _stopped(net, p)
        # Where a side of the roundabout is not walked, never straight on over the carriageway.
        found = None if stopped else _shoot(net, p, v, network, i, roads)
        if found is not None:
            links.append(found[0])
            continue
        end = 0.0 if e == 0 else length[i]
        marked = [
            z
            for z in net.crossings[crossings.query(here, predicate="dwithin", distance=net.reach)]
            if z.distance(line[i]) <= 1.0
            and z.distance(here) > 0.5
            and abs(line[i].project(z) - end) < length[i] - 2
        ]
        if marked:
            at = line[i].project(min(marked, key=here.distance))
            sides = beside(
                np.array(line[i].interpolate(at).coords[0]), heading(line[i], at), walkway, i
            )
            if sides:
                links += [link for link, _ in sides]
                shorter[i] = (
                    substring(line[i], at, length[i]) if e == 0 else substring(line[i], 0, at)
                )
                continue
        sides = beside(p, v, walkway, i)
        if not sides and stopped:
            # The walkway beside bends: at a right angle to it, if that is still to the side.
            near = net.near(here, net.reach, walkway)
            if len(near):
                k = int(near[shapely.distance(line[near], here).argmin()])
                link = shapely.shortest_line(here, line[k])
                if link.length > 0.5:
                    w = np.diff(shapely.get_coordinates(link), axis=0)[0] / link.length
                    t = heading(line[k], line[k].project(shapely.Point(link.coords[-1])))
                    if (
                        abs(w @ v) <= 0.5
                        and abs(w @ t) <= 0.35
                        and not net.through_building(link)
                        and not any(line[z].distance(here) > 0.3 for z in net.touching(link, roads))
                    ):
                        sides = [(link, k)]
        if not sides and heads[n]:
            for link, k in beside(p, v, on_bridge, i):
                links.append(link)
                cuts[k].append(line[k].project(shapely.Point(link.coords[-1])))
            continue
        if not sides:
            continue
        if length[i] <= STUB_MAX_LENGTH or (
            length[i] <= STUB_NO_HOUSES and net.paved[i] != "yes" and not houses(i)
        ):
            limit = length[i] + np.mean([link.length for link, _ in sides]) + 20
            back = {int(net.node[i, 1 - e]): 0.0}
            if all(
                walk(graph, back, _onto(net, k, shapely.Point(link.coords[-1])), limit, {i})
                < np.inf
                for link, k in sides
            ):
                out.append(i)
                continue
        links += [link for link, _ in sides]
    net.take_out(out, "short_piece")
    net.take_out(doubles, "beside_walkway")
    net.cut(cuts)
    net.shorten({i: rest for i, rest in shorter.items() if i not in cuts}, "past_crossing")
    net.add(links, "road_link")


def lined(net: Lines, chain: list[int], walkway: np.ndarray) -> float:
    """The share of a road with a parallel walkway beside it, with no other carriageway in
    between."""
    k = n = 0
    for i in chain:
        for at in np.arange(2.5, max(net.length[i], 2.6), 5.0):
            at = min(at, net.length[i])
            q, u = net.line[i].interpolate(at), heading(net.line[i], at)
            n += 1
            for j in net.near(q, net.reach, walkway):
                link = shapely.shortest_line(q, net.line[j])
                if (
                    abs(u @ heading(net.line[j], net.line[j].project(q))) > 0.9
                    and link.length > 0.5
                    and not _road_between(net, link, chain)
                ):
                    k += 1
                    break
    return k / max(n, 1)


def gaps(net: Lines) -> None:
    """Broken paths: two walkway ends facing each other, up to twice the longest distance. Along
    the removed line that led from one to the other, else straight."""
    on, line, node = net.on & net.ok, net.line, net.node
    carriageway = ~net.on & net.road & net.ok & (net.highway != "service")
    loose = [
        (i, e, p)
        for i, e, p in _loose_ends(net, ~net.road)
        if not len(net.near(shapely.Point(p), 0.05, carriageway))
    ]
    if len(loose) < 2:
        return
    xy = np.array([p for _, _, p in loose])
    angle = np.array([np.arctan2(*_leaving(p, line[i], 8.0)[::-1]) for i, e, p in loose])
    points = shapely.points(xy)
    a, b = shapely.STRtree(points).query(points, predicate="dwithin", distance=2 * net.reach)
    graph, crumb = net.graph(), _crumbs(net)

    def apart(u: float, w: float) -> float:
        return abs(np.degrees((u - w + np.pi) % (2 * np.pi) - np.pi))

    pairs = []
    for x, y in zip(a[a < b], b[a < b], strict=True):
        i, j = loose[x][0], loose[y][0]
        v = xy[y] - xy[x]
        far, way = np.hypot(*v), np.arctan2(v[1], v[0])
        if (
            i == j
            or (crumb[i] and crumb[j])
            or net.deck[i] != net.deck[j]
            or far < 0.05
            or (far > 3 and max(apart(angle[x], way), apart(angle[y], way + np.pi)) > 30)
        ):
            continue
        link = shapely.LineString([xy[x], xy[y]])
        if (
            any(
                on[k] or carriageway[k]
                for k in net.tree.query(link, predicate="crosses")
                if k not in (i, j)
            )
            or len(net.building_tree.query(link, predicate="intersects"))
            or _joined(
                graph, {int(node[i, loose[x][1]]): 0.0}, {int(node[j, loose[y][1]]): 0.0}, 100.0
            )
        ):
            continue
        pairs.append((far, x, y, link))
    nearest: dict[int, int] = {}
    for _, x, y, _ in sorted(pairs, key=lambda t: t[0]):
        nearest.setdefault(x, y)
        nearest.setdefault(y, x)
    left_out = (
        ~net.on
        & net.ok
        & (net.foot != "no")
        & (net.deck == LEVEL_GROUND)
        & np.isin(
            net.highway, ["service", "cycleway", "footway", "path", "track", "pedestrian", "steps"]
        )
    )
    net.add(
        [
            _along_left_out(net, link, far, loose[x], loose[y], left_out)
            for far, x, y, link in pairs
            if nearest[x] == y and nearest[y] == x
        ],
        "gap_link",
    )


def _along_left_out(net: Lines, straight, far: float, a: tuple, b: tuple, left_out: np.ndarray):
    """The way from one loose end to the other along the lines left out, or ``straight``."""
    zone = straight.buffer(far / 2 + 10)
    rows = net.touching(zone, left_out)
    if not len(rows):
        return straight
    body = shapely.union_all(shapely.intersection(net.line[rows], zone))
    pieces = [
        x
        for x in shapely.get_parts(
            shapely.line_merge(body) if body.geom_type == "MultiLineString" else body
        )
        if x.geom_type == "LineString"
    ]

    def onto(i: int, p: np.ndarray):
        """The link that takes the end straight on to the lines left out, and where it lands."""
        here = shapely.Point(p)
        if body.distance(here) < 0.05:
            return None, here
        v = _leaving(p, net.line[i], 8.0)
        met = shapely.LineString([p, p + v * net.reach]).intersection(body)
        hits = [] if met.is_empty else [min(shapely.get_parts(met), key=here.distance)]
        hits = [q if q.geom_type == "Point" else shapely.Point(q.coords[0]) for q in hits]
        for piece in pieces:
            for q in (piece.coords[0], piece.coords[-1]):
                u, tip = np.array(q[:2]) - p, shapely.Point(q)
                d = np.hypot(*u)
                if (
                    0 < d <= net.reach
                    and u @ v / d >= COS30
                    and sum(other.distance(tip) < 0.05 for other in pieces) == 1
                ):
                    hits.append(tip)
        if not hits:
            return None, None
        hit = min(hits, key=here.distance)
        return shapely.LineString([p, (hit.x, hit.y)]), hit

    (link_a, from_), (link_b, to) = onto(a[0], a[2]), onto(b[0], b[2])
    if from_ is None or to is None:
        return straight
    graph = nx.Graph()
    key = lambda xy: (round(xy[0], 1), round(xy[1], 1))  # noqa: E731
    for piece in pieces:
        at = sorted(
            {0.0, piece.length, *[piece.project(h) for h in (from_, to) if piece.distance(h) < 0.1]}
        )
        for u, w in zip(at, at[1:], strict=False):
            if w - u > 1e-6:
                part = substring(piece, u, w)
                graph.add_edge(key(part.coords[0]), key(part.coords[-1]), w=part.length, line=part)
    try:
        nodes = nx.dijkstra_path(graph, key(from_.coords[0]), key(to.coords[0]), weight="w")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return straight
    way = shapely.union_all(
        [graph[u][v]["line"] for u, v in zip(nodes, nodes[1:], strict=False)]
        + [x for x in (link_a, link_b) if x is not None and x.length > 0]
    )
    fine = (
        not way.is_empty
        and way.length <= 1.5 * far
        and not len(net.building_tree.query(way, predicate="crosses"))
    )
    return way if fine else straight


def ends_beside(net: Lines) -> None:
    """A walkway end within :data:`END_BESIDE` of another walkway, nearest first."""
    line = net.line
    walkway = net.on & net.ok & ~net.road
    carriageway = ~net.on & net.road & net.ok & (net.highway != "service")
    graph, crumb = net.graph(), _crumbs(net)
    found = []
    for i, e, p in _loose_ends(net, ~net.road):
        here = shapely.Point(p)
        found += [
            (here.distance(line[j]), i, e, int(j), shapely.shortest_line(here, line[j]))
            for j in net.near(here, END_BESIDE, walkway)
            if j != i and net.deck[i] == net.deck[j] and not (crumb[i] and crumb[j])
        ]
    links = []
    for far, i, e, j, link in sorted(found, key=lambda t: t[0]):
        start, goal = {int(net.node[i, e]): 0.0}, _onto(net, j, shapely.Point(link.coords[-1]))
        if (
            far < 0.05
            or _joined(graph, start, goal)
            or len(net.building_tree.query(link, predicate="crosses"))
            or carriageway[net.tree.query(link, predicate="crosses")].any()
        ):
            continue
        links.append(link)
        _remember(graph, start, goal, far)
    net.add(links, "gap_link")


def ends_across(net: Lines) -> None:
    """A walkway end that, straight on, meets another walkway across its way (70 degrees or
    more)."""
    on, line = net.on & net.ok, net.line
    carriageway = ~net.on & net.road & net.ok & (net.highway != "service")
    graph, crumb, short = net.graph(), _crumbs(net), _walkway_stubs(net)
    links = []
    for i, e, p in _loose_ends(net, ~net.road):
        if i in short:
            continue
        v, here = _leaving(p, line[i], 8.0), shapely.Point(p)
        ray = shapely.LineString([p + v * 0.05, p + v * net.reach])
        hits = []
        for j in net.touching(ray, on):
            if j == i:
                continue
            met = ray.intersection(line[j])
            if met.geom_type != "Point":
                met = shapely.get_parts(met)[0].representative_point()
            hits.append((here.distance(met), int(j), met))
        if not hits:
            continue
        _, j, met = min(hits, key=lambda t: t[0])
        link = shapely.LineString([p, (met.x, met.y)])
        if (
            net.road[j]
            or (crumb[i] and crumb[j])
            or net.deck[i] != net.deck[j]
            or net.through_building(link, 1.5)
            or carriageway[net.tree.query(link, predicate="crosses")].any()
            or abs(v @ heading(line[j], line[j].project(met), 1.0)) > COS70
            or _joined(graph, {int(net.node[i, e]): 0.0}, _onto(net, j, met))
        ):
            continue
        links.append(link)
    net.add(links, "end_link")


def at_crossing_points(net: Lines) -> None:
    """At the crossings OSM marks as points: a road that stays and the parallel sidewalk on the
    other side, at a right angle, where they are not joined nearby."""
    on, line, reach = net.on & net.ok, net.line, net.reach
    highway = text(net.highway)
    crossed = (
        net.road
        & net.ok
        & net.ground
        & ~np.char.startswith(highway, "motorway")
        & ~np.char.endswith(highway, "_link")
    )
    network, zebra = on & net.ground, net.footway == "crossing"
    graph = net.graph()
    points = net.crossings[shapely.contains(net.area, net.crossings)]
    if not len(points):
        return
    a, b = net.tree.query(points, predicate="dwithin", distance=0.5)
    first = pd.Series(b[crossed[b]]).groupby(a[crossed[b]]).first()
    links = []
    for x, i in first.items():
        p = points[x]
        v = heading(line[i], line[i].project(p), 3.0)
        u, c = _aside(v)[0], np.array([p.x, p.y])
        ray = shapely.LineString([c - u * 2 * reach, c + u * 2 * reach])
        roads, walkways = [], []
        for j in net.touching(ray, network):
            met = ray.intersection(line[j])
            met = met if met.geom_type == "Point" else met.centroid
            if zebra[j] or abs(heading(line[j], line[j].project(met), 3.0) @ v) < COS30:
                continue
            (roads if net.road[j] else walkways).append((ray.project(met) - 2 * reach, int(j), met))
        pairs = [
            (abs(r[0] - w[0]), r, w)
            for r in roads
            for w in walkways
            if min(r[0], w[0]) <= 0.5 and max(r[0], w[0]) >= -0.5
        ]
        if not pairs:
            continue
        far, r, w = min(pairs, key=lambda t: t[0])
        if not 1.5 <= far <= reach:
            continue
        link = shapely.LineString([r[2], w[2]])
        start, goal = _onto(net, r[1], r[2]), _onto(net, w[1], w[2])
        if net.through_building(link, 0.5) or _joined(graph, start, goal):
            continue
        links.append(link)
        _remember(graph, start, goal, far)
    net.add(links, "crossing_point_link")


# ── what goes back ────────────────────────────────────────────────────────────
def short_of_a_walkway(net: Lines) -> None:
    """A street that stops short of a walkway goes on along the removed lines, never ``foot=no``,
    to the first one, up to twice the longest distance. Only a real street, not a stub."""
    on, road, length = net.on & net.ok, net.road, net.length
    highway = text(net.highway)
    may = (
        ~net.on
        & net.ok
        & (net.deck == LEVEL_GROUND)
        & (net.foot != "no")
        & ~np.isin(net.access, ["no", "private"])
        & ~np.char.startswith(highway, "motorway")
        & ~np.char.startswith(highway, "trunk")
        & ~np.isin(net.junction, ROUNDABOUT_TAGS)
    )
    walkways, roads = net.degree(on & ~road, False), net.degree(on & road, False)
    graph, back = net.graph(may), set()
    for i, e, _ in _loose_ends(net, road):
        a = int(net.node[i, e])
        if not any(road[j] and net.highway[j] != "service" and not net.on[j] for j, _ in net.at[a]):
            continue
        dist, before, heap, seen, best = {a: 0.0}, {}, [(0.0, a)], set(), None
        while heap:
            d, u = heapq.heappop(heap)
            if u in seen:
                continue
            seen.add(u)
            if u != a and walkways[u]:
                best = u
                break
            if u != a and roads[u]:
                continue
            for v, own, j in graph.get(u, ()):
                if d + own <= 2 * net.reach and d + own < dist.get(v, np.inf):
                    dist[v], before[v] = d + own, (u, j)
                    heapq.heappush(heap, (d + own, v))
        if best is None or length[road_to_junction(net, i, a)[0]].sum() <= STUB_MAX_LENGTH:
            continue
        while best != a:
            best, j = before[best]
            back.add(j)
    net.put_back(back, "reaches_walkway")


def in_front_of_houses(net: Lines) -> None:
    """In a junction, a removed road with houses in front and no walkway or cycleway along it goes
    back: that side would be left with no line."""
    on, line = net.on & net.ok, net.line
    gone = (
        ~net.on
        & net.ok
        & net.road
        & (net.deck == LEVEL_GROUND)
        & (net.foot != "no")
        & (net.highway != "service")
        & ((net.removed_by == "junction") | np.isin(net.out_by, ["middle", "leftover", "triangle"]))
    )
    walkway = on & ~net.road
    alive = net.degree(on, False) > 0
    graph = net.graph(gone)
    memo: dict[int, tuple[float, float]] = {}

    def front(i: int) -> tuple[float, float]:
        """The share of road ``i`` with a house on one side and no line before it, and with a
        walkway beside."""
        if i not in memo:
            n = max(2, int(net.length[i] // 5))
            houses, walked = [0, 0], 0
            for m in range(n):
                at = (m + 0.5) / n * net.length[i]
                p, u = line[i].interpolate(at), heading(line[i], at)
                for s, w in enumerate(_aside(u)):
                    ray = shapely.LineString(
                        [(p.x, p.y), (p.x + w[0] * net.reach, p.y + w[1] * net.reach)]
                    )
                    house = min(
                        (
                            p.distance(shapely.intersection(ray, net.buildings[k]))
                            for k in net.building_tree.query(ray, predicate="intersects")
                        ),
                        default=np.inf,
                    )
                    houses[s] += house < np.inf and not any(
                        0.5 < p.distance(shapely.intersection(ray, line[k])) < house
                        for k in net.touching(ray, on | gone)
                        if k != i
                    )
                walked += any(
                    abs(u @ heading(line[j], line[j].project(p))) > 0.9
                    for j in net.near(p, net.reach, walkway)
                )
            memo[i] = (max(houses) / n, walked / n)
        return memo[i]

    back, done = set(), set()
    for a in [n for n in graph if alive[n]]:
        dist, before, heap, seen = {a: 0.0}, {}, [(0.0, a)], set()
        while heap:
            d, u = heapq.heappop(heap)
            if u in seen:
                continue
            seen.add(u)
            if u != a and alive[u]:
                if d < net.reach or (u, a) in done:
                    continue
                done.add((a, u))
                way, x = [], u
                while x != a:
                    x, j = before[x]
                    way.append(j)
                share = net.length[way] / net.length[way].sum()
                houses, walked = share @ np.array([front(j) for j in way])
                if houses >= HOUSES_SHARE and walked <= HOUSES_WALKED:
                    back |= set(way)
                continue
            for v, own, j in graph.get(u, ()):
                if d + own <= HOUSES_MAX_LENGTH and d + own < dist.get(v, np.inf):
                    dist[v], before[v] = d + own, (u, j)
                    heapq.heappush(heap, (d + own, v))
    net.put_back(back, "houses")


# ── the last cleaning ─────────────────────────────────────────────────────────
def _walkway_stubs(net: Lines) -> set[int]:
    """The rows of the short loose ends of walkways (:data:`LOOSE_END`) that touch no road."""
    on = net.on & net.ok
    ends, out = net.degree(on), set()
    for i, e, _ in _loose_ends(net, ~net.road):
        chain, a = [i], int(net.node[i, 1 - e])
        while ends[a] == 2:
            ahead = [j for j, _ in net.at[a] if on[j] and j not in chain]
            if len(ahead) != 1 or net.road[ahead[0]]:
                break
            chain.append(ahead[0])
            a = net.other_end(ahead[0], a)
        if (
            ends[a] >= 3
            and net.length[chain].sum() <= LOOSE_END
            and not any(on[j] and net.road[j] for j, _ in net.at[a] if j not in chain)
        ):
            out |= set(chain)
    return out


def _useless_links(net: Lines) -> list[int]:
    """The added links that join two points already joined on foot in twice their length; not what
    stands for the sidewalks of a street (``draw_sidewalks``)."""
    walkway = net.on & net.ok & ~net.road
    graph = nx.MultiGraph()
    graph.add_edges_from(
        (int(net.node[i, 0]), int(net.node[i, 1]), int(i), {"w": float(net.length[i])})
        for i in np.flatnonzero(walkway)
    )
    out = []
    links = (net.link != "") & ~np.isin(net.link, ("drawn_sidewalk", "drawn_crossing"))
    for i in sorted(
        np.flatnonzero(walkway & links & (net.length <= net.reach) & (net.length > 3)),
        key=lambda i: -net.length[i],
    ):
        a, b = map(int, net.node[i])
        if a == b:
            continue
        graph.remove_edge(a, b, int(i))
        if b in nx.single_source_dijkstra_path_length(
            graph, a, cutoff=2 * net.length[i], weight="w"
        ):
            out.append(i)
        else:
            graph.add_edge(a, b, int(i), w=float(net.length[i]))
    return out


def last_cleaning(net: Lines) -> None:
    """What is still loose at the end: useless links, loose ends, islands."""
    net.take_out(_useless_links(net), "useless_link")
    for _ in range(8):
        changed = net.take_out(_walkway_stubs(net), "walkway_stub")
        roads = net.degree(net.on & net.ok & net.road, False)
        changed += net.take_out(
            [
                i
                for i, e, _ in _loose_ends(net, (net.footway == "crossing") & ~net.road)
                if net.length[i] <= STUB_MAX_LENGTH
                and roads[net.node[i, 1 - e]]
                and not net.link[i]
            ],
            "crossing_to_nothing",
        )
        links = (net.link != "") & (net.link != "drawn_sidewalk")
        changed += net.take_out([i for i, _, _ in _loose_ends(net, links)], "loose_link")
        if not changed:
            break
    on = net.on & net.ok
    part, rows = net.parts(on), np.flatnonzero(on)
    own = part[net.node[rows, 0]]
    total = np.bincount(own, weights=net.length[rows], minlength=part.max() + 1)
    edge = np.zeros(part.max() + 1, dtype=bool)
    edge[part[net.border]] = True
    net.take_out(rows[(total[own] <= LOOSE_PART) & ~edge[own]], "detached")
