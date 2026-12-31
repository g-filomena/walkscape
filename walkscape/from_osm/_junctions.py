"""What is left in the middle of the junctions, and the stubs (``docs/osm_manual.md``, sections 6.2
and 6.3). Everything is told from the drawing: what is joined to what, and what runs straight on."""

from __future__ import annotations

from collections import defaultdict

import networkx as nx
import numpy as np
import shapely

from ._doubles import STRAIGHT, road_to_junction
from ._lines import Lines, heading, turn
from .sidewalks import (
    JUNCTION_MAX_RADIUS,
    JUNCTION_STREET_SHARE,
    LEVEL_GROUND,
    STUB_MAX_LENGTH,
)

# A ring of walkways is a junction up to this radius, and compact when it is no more than
# ``RING_MAX_RATIO`` times longer than wide.
RING_MAX_RADIUS = 60.0
RING_MAX_RATIO = 3.0
# Two walkways are joined nearby when the way from one to the other is no longer than ``ROUND`` times
# the way over the road, and ``ROUND_SLACK`` metres.
ROUND, ROUND_SLACK = 1.5, 10.0
# The roads of a junction leave it in ``MOUTHS`` directions at least, ``MOUTH_ANGLE`` degrees apart.
MOUTHS, MOUTH_ANGLE = 3, 45.0
# A road that passes closes a ring with walkways over at least this share of it.
RING_WALKED_SHARE = 0.4


def _end(net: Lines, i: int, node: int) -> int:
    return 0 if net.node[i, 0] == node else 1


def _straight(net: Lines, i: int, node: int, j: int) -> bool:
    """Line ``j`` carries on line ``i`` at ``node``, within 30 degrees."""
    return turn(net.leave[i, _end(net, i, node)], net.leave[j, _end(net, j, node)]) <= STRAIGHT


def _graph(net: Lines, rows) -> nx.Graph:
    graph = nx.Graph()
    for i in rows:
        a, b = int(net.node[i, 0]), int(net.node[i, 1])
        if not graph.has_edge(a, b) or graph[a][b]["w"] > net.length[i]:
            graph.add_edge(a, b, w=float(net.length[i]))
    return graph


def _joined_nearby(over: nx.Graph, walkways: nx.Graph, contacts: list[int], total: float) -> bool:
    """The contacts of a group of road pieces (``over``) are already joined there on foot."""
    for x, a in enumerate(contacts):
        if a not in over:
            continue
        road = nx.single_source_dijkstra_path_length(over, a, weight="w")
        foot = (
            nx.single_source_dijkstra_path_length(
                walkways, a, cutoff=ROUND * total + ROUND_SLACK, weight="w"
            )
            if a in walkways
            else {}
        )
        if not all(
            foot.get(b, np.inf) <= ROUND * road[b] + ROUND_SLACK
            for b in contacts[x + 1 :]
            if b in road
        ):
            return False
    return True


def _most_of_street(net: Lines, rows: np.ndarray, by_name: dict, total: float) -> bool:
    """The group is most of what there is of its street within 200 m."""
    middle = shapely.union_all(net.line[rows]).centroid
    for name in {net.name[i] for i in rows}:
        own = net.length[[i for i in rows if net.name[i] == name]].sum()
        if name == "":
            if own > 0.5 * total and total > 30:
                return True
            continue
        street = [j for j in by_name[name] if net.line[j].distance(middle) < 200]
        if own >= JUNCTION_STREET_SHARE * net.length[street].sum():
            return True
    return False


def _through(
    net: Lines, inside: set, contacts: list[int], on_foot: np.ndarray, alive: np.ndarray
) -> set[int]:
    """The rows of a group where a road that stays runs straight through and goes on at both
    ends."""

    def goes_on(i: int, n: int) -> bool:
        return any(
            alive[j] and net.road[j] and j not in inside and _straight(net, i, n, j)
            for j, _ in net.at[n]
        )

    stay: set[int] = set()
    for first in contacts:
        for start in [i for i, _ in net.at[first] if i in inside]:
            if not goes_on(start, first):
                continue
            stack = [(int(net.node[start, 1 - _end(net, start, first)]), [start])]
            while stack:
                n, way = stack.pop()
                last = way[-1]
                if on_foot[n]:
                    if goes_on(last, n):
                        stay |= set(way)
                    continue
                stack += [
                    (int(net.node[j, 1 - _end(net, j, n)]), [*way, j])
                    for j, _ in net.at[n]
                    if j in inside and j not in way and _straight(net, last, n, j)
                ]
    return stay


def _groups(net: Lines, rows, on_foot: np.ndarray) -> list[np.ndarray]:
    """The roads that are left in groups, parted where a walkway meets them."""
    graph = nx.Graph()
    graph.add_nodes_from(rows)
    at = defaultdict(list)
    for i in rows:
        for n in net.node[i]:
            if not on_foot[n]:
                at[int(n)].append(int(i))
    for q in at.values():
        graph.add_edges_from(zip(q, q[1:], strict=False))
    return [np.array(sorted(c)) for c in nx.connected_components(graph)]


def _wide(net: Lines, rows: np.ndarray) -> bool:
    return shapely.minimum_bounding_radius(shapely.union_all(net.line[rows])) > JUNCTION_MAX_RADIUS


def leftovers(net: Lines) -> None:
    """What is left in the middle of a junction with no closed ring, where the walkways it touches
    are already joined there."""
    on, road, length, node, ground = net.on & net.ok, net.road, net.length, net.node, net.ground
    degree, roads = net.degree(on), net.degree(on & road, False)
    on_foot = net.degree(on & ~road, False)
    gone_roads = net.degree(~net.on & road, False)
    reason = np.full(len(length), "", dtype=object)
    # A walkway that runs past its last contact and dies in the centre.
    for i in np.flatnonzero(on & ~road & ground & (length <= 2**0.5 * net.reach)):
        for e in (0, 1):
            n, a = node[i, e], node[i, 1 - e]
            if degree[n] == 1 and roads[n] == 0 and gone_roads[n] >= 3 and degree[a] >= 3:
                reason[i] = "centre_line"
    by_name = defaultdict(list)
    for i in np.flatnonzero(road & net.ok):
        if net.name[i] != "":
            by_name[net.name[i]].append(int(i))
    walkways = _graph(net, np.flatnonzero(on & ~road & (reason == "")))

    # Short groups that touch only walkways and removed roads.
    part = net.parts(on & road)
    groups = defaultdict(list)
    for i in np.flatnonzero(on & road):
        groups[part[node[i, 0]]].append(int(i))
    for rows in groups.values():
        rows = np.array(rows)
        total = length[rows].sum()
        if (
            total > 2 * JUNCTION_MAX_RADIUS
            or not ground[rows].all()
            or net.border[node[rows]].any()
        ):
            continue
        nodes = np.unique(node[rows])
        contacts = [int(n) for n in nodes if on_foot[n]]
        if (
            len(contacts) < 2
            or (gone_roads[nodes] > 0).sum() < 2
            or _most_of_street(net, rows, by_name, total)
        ):
            continue
        if _joined_nearby(_graph(net, rows), walkways, contacts, total):
            reason[rows] = "leftover"

    # The pieces left between the walkways, in the middle.
    alive = on & (reason == "")
    for rows in _groups(net, np.flatnonzero(alive & road).tolist(), on_foot):
        total = length[rows].sum()
        if (
            len(rows) < 2
            or not ground[rows].all()
            or total > 8 * JUNCTION_MAX_RADIUS
            or net.border[node[rows]].any()
            or _wide(net, rows)
        ):
            continue
        nodes = np.unique(node[rows])
        contacts = [int(n) for n in nodes if on_foot[n]]
        if len(contacts) < 2 or (gone_roads[nodes] > 0).sum() < 2:
            continue
        stay = _through(net, set(rows.tolist()), contacts, on_foot, alive)
        rows = np.array([i for i in rows if i not in stay], dtype=int)
        if not len(rows):
            continue
        total = length[rows].sum()
        nodes = np.unique(node[rows])
        kept = {int(n) for i in stay for n in node[i]}
        contacts = [int(n) for n in nodes if on_foot[n] or int(n) in kept]
        if not contacts or not (gone_roads[nodes] > 0).any():
            continue
        # One that starts and ends on the same crossing leads to nothing, whatever its street.
        apart = max(np.hypot(*(net.point[a] - net.point[b])) for a in contacts for b in contacts)
        if apart > net.reach and _most_of_street(net, rows, by_name, total):
            continue
        more = [
            (int(node[i, 0]), int(node[i, 1]), {"w": float(length[i])})
            for i in stay
            if not walkways.has_edge(int(node[i, 0]), int(node[i, 1]))
        ]
        walkways.add_edges_from(more)
        if _joined_nearby(_graph(net, rows), walkways, contacts, total):
            reason[rows] = "middle"
        walkways.remove_edges_from(more)

    _forks(net, on & (reason == ""), reason)
    for why in ("centre_line", "leftover", "middle", "fork"):
        net.take_out(reason == why, why)


def _forks(net: Lines, alive: np.ndarray, reason: np.ndarray) -> None:
    """Of a street that splits in two just before the walkways, one arm goes: the slip road or, if
    neither is one, the less straight."""
    road, length, node = net.road, net.length, net.node
    roads = net.degree(alive & road)
    walkways = _graph(net, np.flatnonzero(alive & ~road))
    slip = lambda i: net.highway[i].endswith("_link")  # noqa: E731
    for n in np.flatnonzero(roads >= 3):
        arms = []
        for i, e in net.at[n]:
            m = int(node[i, 1 - e])
            if (
                alive[i]
                and road[i]
                and not net.hold[i]
                and length[i] <= STUB_MAX_LENGTH
                and net.ground[i]
                and node[i, 0] != node[i, 1]
                and roads[m] == 1
                and m in walkways
            ):
                arms.append((i, e, m))
        for x, (a, ea, ma) in enumerate(arms):
            for b, eb, mb in arms[x + 1 :]:
                if (
                    reason[a]
                    or reason[b]
                    or (
                        net.name[a] != net.name[b]
                        and "" not in (net.name[a], net.name[b])
                        and not (slip(a) or slip(b))
                    )
                    or turn(net.leave[a, ea], net.leave[b, eb]) < 0.5
                ):
                    continue
                try:
                    foot = (
                        nx.dijkstra_path_length(walkways, ma, mb, weight="w") if ma != mb else 0.0
                    )
                except nx.NetworkXNoPath:
                    continue
                if foot > length[a] + length[b]:
                    continue
                others = [(j, k) for j, k in net.at[n] if alive[j] and road[j] and j not in (a, b)]

                def straight(i: int, e: int, others=others) -> float:
                    return max(
                        (-turn(net.leave[i, e], net.leave[j, k]) for j, k in others), default=-1
                    )

                first = (slip(a), -straight(a, ea)) > (slip(b), -straight(b, eb))
                reason[a if first else b] = "fork"


def triangles(net: Lines) -> None:
    """The small triangles where a street splits before the crossing: pieces between two or more
    walkways already joined there, through which no road runs straight, no longer than the city's
    longest distance for each side."""
    on, road, length, node = net.on & net.ok, net.road, net.length, net.node
    on_foot = net.degree(on & ~road, False)
    gone_roads = net.degree(~net.on & road & (net.highway != "service"), False)
    walkways = _graph(net, np.flatnonzero(on & ~road))
    out = []
    for rows in _groups(net, np.flatnonzero(on & road).tolist(), on_foot):
        total = length[rows].sum()
        if (
            not net.ground[rows].all()
            or net.border[node[rows]].any()
            or total > 4 * JUNCTION_MAX_RADIUS
            or _wide(net, rows)
        ):
            continue
        nodes = np.unique(node[rows])
        contacts = [int(n) for n in nodes if on_foot[n]]
        if (
            len(contacts) < 2
            or not any(gone_roads[n] and not on_foot[n] for n in nodes)
            or total > len(contacts) * net.reach
            or _through(net, set(rows.tolist()), contacts, on_foot, on)
        ):
            continue
        if _joined_nearby(_graph(net, rows), walkways, contacts, total):
            out += rows.tolist()
    net.take_out(out, "triangle")


def stubs(net: Lines, facing: bool = False) -> None:
    """The end of a street that led only to a removed road, back to the first junction, up to
    :data:`walkscape.from_osm.sidewalks.STUB_MAX_LENGTH`.

    The last stretch of a street that arrives from the side stays: longer than the city's longest
    distance, straight on from a road that stays, where no other road runs through and no walkway
    touches it, and not carried on by the removed road. With ``facing`` (before the links) so does a
    stub that ends in front of a sidewalk that stops short: the two are to be joined."""
    on = net.on & net.ok
    ends = net.degree(on)
    walkway = on & ~net.road & net.ground
    short = np.flatnonzero((net.degree(walkway, False) == 1) & (ends == 1))
    tips = shapely.STRtree(shapely.points(net.point[short]))

    def sidewalk_in_front(n: int, chain: list[int]) -> bool:
        p = shapely.Point(net.point[n])
        for m in tips.query(p, predicate="dwithin", distance=net.reach):
            if short[m] in net.node[chain]:
                continue
            tip = shapely.Point(net.point[short[m]])
            if p.distance(tip) <= 0.5:
                return True
            link = shapely.LineString([p, tip])
            if not net.through_building(link) and not any(
                z not in chain and net.line[z].distance(p) > 0.3 and net.line[z].distance(tip) > 0.3
                for z in net.touching(link, on)
            ):
                return True
        return False

    out: set[int] = set()
    for i in map(int, np.flatnonzero(on & net.road & net.ground)):
        for e in (0, 1):
            n = int(net.node[i, e])
            beyond = [j for j, _ in net.at[n] if not on[j] and net.road[j]]
            if (
                ends[n] != 1
                or i in out
                or net.hold[i]
                or net.node[i, 0] == net.node[i, 1]
                or not any(net.highway[j] != "service" for j in beyond)
            ):
                continue
            chain, a = road_to_junction(net, i, n)
            total = net.length[chain].sum()
            if total > STUB_MAX_LENGTH or ends[a] == 1:
                continue
            last = chain[-1]
            met = [j for j, _ in net.at[a] if on[j] and j != last]
            roads = [j for j in met if net.road[j]]
            stays = (
                total > net.reach
                and len(met) == len(roads)
                and any(_straight(net, last, a, j) for j in roads)
                and not any(
                    _straight(net, p, a, q) for x, p in enumerate(roads) for q in roads[x + 1 :]
                )
                and not any(_straight(net, i, n, j) for j in beyond)
            )
            if not stays and not (facing and sidewalk_in_front(n, chain)):
                out |= set(chain)
    net.take_out(out, "stub")


def last_pieces(net: Lines) -> None:
    """The last piece of a removed street, between the sidewalk drawn across it and the road that
    stays, where that sidewalk already reaches the same road nearby."""
    node, length, road = net.node, net.length, net.road
    for _ in range(4):
        on = net.on & net.ok
        walkway = on & ~road & net.ground
        on_foot, roads = net.degree(walkway, False), net.degree(on & road, False)
        walkways = _graph(net, np.flatnonzero(walkway))
        streets = _graph(net, np.flatnonzero(on & road & net.ground))
        cut = []
        for i in map(int, np.flatnonzero(on & road & net.ground & ~net.hold)):
            for e in (0, 1):
                n = int(node[i, e])
                if (
                    on_foot[n]
                    and roads[n] == 1
                    and any(
                        not on[j]
                        and road[j]
                        and net.highway[j] != "service"
                        and _straight(net, i, n, j)
                        for j, _ in net.at[n]
                    )
                ):
                    cut.append((i, n))
        ends = {n for _, n in cut}
        out: set[int] = set()
        for i, n in cut:
            chain, a = road_to_junction(net, i, n)
            total = length[chain].sum()
            # It must leave a real road, that goes on there, and not another piece like it.
            if (
                out & set(chain)
                or total > STUB_MAX_LENGTH
                or a == n
                or roads[a] < 3
                or on_foot[a]
                or net.hold[chain].any()
            ):
                continue
            rest = nx.restricted_view(streets, [], [tuple(node[j]) for j in chain])
            over = nx.single_source_dijkstra_path_length(rest, a, cutoff=60.0, weight="w")
            foot = (
                nx.single_source_dijkstra_path_length(
                    walkways, n, cutoff=ROUND * (total + 60) + ROUND_SLACK, weight="w"
                )
                if n in walkways
                else {}
            )
            if any(
                m not in ends
                and on_foot[m]
                and foot.get(m, np.inf) <= ROUND * (total + d) + ROUND_SLACK
                for m, d in over.items()
            ):
                out |= set(chain)
                roads[a] -= 1
        if not net.take_out(out, "at_sidewalk"):
            return


# ── closed rings ──────────────────────────────────────────────────────────────
def _faces(lines: np.ndarray, least: float = 150.0) -> np.ndarray:
    """The areas closed by ``lines``, larger than ``least`` square metres and no larger than a
    junction can be."""
    if not len(lines):
        return np.zeros(0, dtype=object)
    faces = np.array(
        shapely.get_parts(
            shapely.polygonize(shapely.get_parts(shapely.unary_union(lines, grid_size=0.05)))
        ),
        dtype=object,
    )
    if not len(faces):
        return faces
    area = shapely.area(faces)
    return faces[(area > least) & (area <= np.pi * RING_MAX_RADIUS**2)]


def _compact(face) -> bool:
    sides = np.hypot(*np.diff(shapely.get_coordinates(face.minimum_rotated_rectangle), axis=0).T)[
        :2
    ]
    return (
        shapely.minimum_bounding_radius(face) <= RING_MAX_RADIUS
        and RING_MAX_RATIO * sides.min() >= sides.max()
    )


def _built(net: Lines, face, arcaded: np.ndarray | None = None) -> bool:
    """There are houses inside. Of the ones on the edge, not inside for more than a half, more has to
    be there where the edge may be an arcade; the ones over it (``arcaded``, a mask) never count."""
    found = net.building_tree.query(face, predicate="intersects")
    inside = net.buildings[found if arcaded is None else found[~arcaded[found]]]
    if not len(inside):
        return False
    part = shapely.area(shapely.intersection(inside, face))
    if arcaded is None:
        return bool(part.sum() > 0.05 * face.area)
    whole = part > 0.5 * shapely.area(inside)
    return bool(part[whole].sum() > 0.05 * face.area or part.sum() > 0.25 * face.area)


def _is_junction(net: Lines, face, roads: np.ndarray) -> bool:
    """The roads leave the face in three directions or more, and it is full of them: no point is
    further from a road than twice the city's longest distance. Otherwise it is a garden, a building
    site, or a block with a road around it."""
    rows = net.touching(face.buffer(0.3), roads)
    if len(rows):
        rows = rows[shapely.length(shapely.intersection(net.line[rows], face)) > 3]
    if not len(rows):
        return False
    edge = face.exterior.buffer(0.3)
    shapely.prepare(face)
    leaving = []
    for line in net.line[rows]:
        for part in shapely.get_parts(shapely.intersection(line, edge)):
            if not 0 < part.length < 5:
                continue
            at = line.project(part.centroid)
            u, p = heading(line, at), line.interpolate(at)
            ahead, behind = (
                face.contains_properly(shapely.Point(p.x + k * u[0], p.y + k * u[1]))
                for k in (2.0, -2.0)
            )
            if ahead != behind:
                leaving.append(np.degrees(np.arctan2(u[1], u[0])) + (180.0 if ahead else 0.0))
    leaving = np.sort(np.array(leaving) % 360)
    mouths = 0
    for start in leaving:
        found, last = 1, 0.0
        for d in np.sort((leaving - start) % 360):
            if d - last >= MOUTH_ANGLE and d <= 360 - MOUTH_ANGLE:
                found, last = found + 1, d
        mouths = max(mouths, found)
    return (
        mouths >= MOUTHS
        and face.difference(shapely.unary_union(shapely.buffer(net.line[rows], 2 * net.reach))).area
        < 1
    )


def _of_junction(
    net: Lines, face, on: np.ndarray, roads: np.ndarray, arcaded: np.ndarray | None = None
) -> bool:
    """The face is a junction, of two streets or more, with a removed road in it (``arcaded``:
    :func:`_built`)."""
    if _built(net, face, arcaded):
        return False
    gone = net.touching(face, ~net.on & roads)
    if len(gone):
        gone = gone[shapely.length(shapely.intersection(net.line[gone], face)) > 5]
    names = {net.name[i] for i in np.r_[gone, net.touching(face, on & roads)]} - {""}
    return len(gone) > 0 and len(names) >= 2 and _is_junction(net, face, roads)


def _still_joined(net: Lines, rows, face, on: np.ndarray) -> bool:
    """Without ``rows``, all they touched is still joined to the edge of the face: the sidewalk of
    an island may be joined only by those roads."""
    rows = list(rows)
    left = on.copy()
    left[rows] = False
    ends = net.degree(left)
    nodes = [int(n) for n in np.unique(net.node[rows]) if ends[n]]
    if not nodes:
        return False
    edge = shapely.distance(shapely.points(net.point[nodes]), face.exterior) <= 0.3
    if edge.all():
        return True
    part = net.parts(left)
    home = {part[n] for n, e in zip(nodes, edge, strict=True) if e}
    return bool(home) and all(part[n] in home for n, e in zip(nodes, edge, strict=True) if not e)


def closed_rings(
    net: Lines, arcade: np.ndarray | None = None, arcaded: np.ndarray | None = None
) -> None:
    """The roads inside a closed ring of walkways go: all of them where it is compact, else all but
    one that runs straight through. Then the same where a side of the ring is a road that runs
    straight through, or a short stretch of road between two walkways. The walkways in ``arcade``
    count as if they were at street level, whatever houses are over them (``arcaded``)."""
    ground = net.ground if arcade is None else net.ground | arcade
    roads = net.road & net.ok & (net.deck == LEVEL_GROUND) & (net.highway != "service")
    on = net.on & net.ok
    on_foot = net.degree(on & ~net.road, False)
    faces = _faces(net.line[on & ~net.road & ground])
    rows = np.flatnonzero(on & roads)
    out: set[int] = set()
    if len(faces) and len(rows):
        f, r = shapely.STRtree(net.line[rows]).query(faces, predicate="intersects")
        for k in np.unique(f):
            inside = rows[r[f == k]]
            inside = inside[shapely.covered_by(net.line[inside], faces[k].buffer(0.1))]
            if not len(inside) or not _of_junction(net, faces[k], on, roads, arcaded):
                continue
            go = set(inside.tolist())
            if not _compact(faces[k]):
                contacts = [int(n) for n in np.unique(net.node[inside]) if on_foot[n]]
                go -= _through(net, go, contacts, on_foot, on)
            if go and _still_joined(net, go, faces[k], on):
                out |= go
    net.take_out(out, "closed_ring")

    on = net.on & net.ok
    walkway = on & ~net.road & ground
    on_foot = net.degree(on & ~net.road, False)
    short = on & roads & (net.length <= 2 * net.reach) & on_foot[net.node].all(axis=1)
    out = set()
    for rows in _groups(net, np.flatnonzero(on & roads).tolist(), on_foot):
        if len(rows) < 3 or net.border[net.node[rows]].any():
            continue
        body = shapely.union_all(net.line[rows])
        if shapely.minimum_bounding_radius(body) > RING_MAX_RADIUS:
            continue
        inside = set(rows.tolist())
        contacts = [int(n) for n in np.unique(net.node[rows]) if on_foot[n]]
        through = _through(net, inside, contacts, on_foot, on)
        graph, row_of = _graph(net, rows), {}
        for i in sorted(rows, key=lambda i: -net.length[i]):
            row_of[frozenset(net.node[i].tolist())] = int(i)
        between = set()
        for n in contacts:
            if n not in graph:
                continue
            reached, way = nx.single_source_dijkstra(graph, n, cutoff=2 * net.reach, weight="w")
            for m in contacts:
                if m != n and m in reached:
                    between |= {row_of[frozenset(e)] for e in zip(way[m], way[m][1:], strict=False)}
        around = net.touching(body.convex_hull.buffer(2 * net.reach), walkway | short)
        faces = _faces(np.r_[net.line[around], net.line[sorted(through | between)]], 0.0)
        if len(faces):
            faces = faces[shapely.length(shapely.intersection(faces, body)) > 0.5]
        others = np.array(sorted(inside - through), dtype=int)
        if not len(faces) or not len(others):
            continue
        for face in shapely.get_parts(shapely.union_all(faces)):
            face = shapely.Polygon(face.exterior)  # the short stretches inside go with the rest
            go = others[
                shapely.covered_by(net.line[others], face.buffer(0.1))
                & ~shapely.covered_by(net.line[others], face.exterior.buffer(0.2))
            ]
            if (
                len(go)
                and 150 < face.area <= np.pi * RING_MAX_RADIUS**2
                and _of_junction(net, face, on, roads, arcaded)
                and _still_joined(net, go, face, on)
            ):
                out |= set(go.tolist())
    net.take_out(out, "closed_ring")


def _carried_on(net: Lines, rows: np.ndarray) -> dict[tuple[int, int], tuple[int, int]]:
    """For each end of a road the end that carries it on: at every node the straightest pairs
    first, within 30 degrees; two roads alone at a node are always one."""
    at = defaultdict(list)
    for i in rows:
        for e in (0, 1):
            at[int(net.node[i, e])].append((int(i), e))
    out = {}
    for ends in at.values():
        if len(ends) == 2:
            out[ends[0]], out[ends[1]] = ends[1], ends[0]
            continue
        pairs = sorted(
            (turn(net.leave[a], net.leave[b]), a, b)
            for x, a in enumerate(ends)
            for b in ends[x + 1 :]
            if a[0] != b[0]
        )
        taken: set[tuple[int, int]] = set()
        for cosine, a, b in pairs:
            if cosine <= STRAIGHT and not {a, b} & taken:
                out[a], out[b] = b, a
                taken |= {a, b}
    return out


def beside_a_road(net: Lines) -> None:
    """A junction closed by walkways on one side and on the other by a road that passes and stays:
    the other roads inside go, but for one that runs straight through."""
    roads = net.road & net.ok & (net.deck == LEVEL_GROUND) & (net.highway != "service")
    on = net.on & net.ok
    walkway = on & ~net.road & net.ground
    street = on & roads & net.ground
    rows = np.flatnonzero(street)
    on_foot, gone = net.degree(walkway, False), net.degree(~on & roads, False)
    next_to = _carried_on(net, rows)
    passes = np.zeros(len(net.line), dtype=bool)
    passes[[i for i in rows if (int(i), 0) in next_to and (int(i), 1) in next_to]] = True
    faces = _faces(net.line[walkway | street], 0.0)
    others = rows[~passes[rows]]
    if not len(faces) or not len(others):
        return
    # The faces on the two sides of a road that does not pass are one.
    middle = shapely.line_interpolate_point(net.line[others], 0.5, normalized=True)
    a, b = shapely.STRtree(faces).query(middle, predicate="dwithin", distance=0.1)
    sides = defaultdict(list)
    for x, y in zip(a, b, strict=True):
        sides[int(x)].append(int(y))
    graph = nx.Graph()
    for q in sides.values():
        graph.add_edges_from((q[0], z) for z in q)
    out: set[int] = set()
    for members in nx.connected_components(graph):
        face = shapely.unary_union(faces[sorted(members)])
        if face.geom_type != "Polygon":
            face = face.buffer(0.1).buffer(-0.1)
        if (
            face.geom_type != "Polygon"
            or face.area <= 150
            or shapely.minimum_bounding_radius(face) > RING_MAX_RADIUS
        ):
            continue
        face = shapely.Polygon(face.exterior)
        edge = face.exterior.buffer(0.2)
        met = net.touching(face, street)
        along = met[
            shapely.length(shapely.intersection(net.line[met], edge)) > 0.5 * net.length[met]
        ]
        inside = np.setdiff1d(met[shapely.covered_by(net.line[met], face.buffer(0.1))], along)
        foot = net.touching(face.exterior, walkway)
        if not len(inside) or not len(along) or not passes[along].all() or not len(foot):
            continue
        walked = shapely.length(shapely.intersection(shapely.union_all(net.line[foot]), edge))
        if walked < RING_WALKED_SHARE * face.exterior.length or _built(net, face):
            continue
        group = set(inside.tolist())
        through = set()
        for i in group:
            leaves = []
            for e in (0, 1):
                end, seen = (i, e), {i}
                while end in next_to and next_to[end][0] in group and next_to[end][0] not in seen:
                    j, f = next_to[end]
                    seen.add(j)
                    end = (j, 1 - f)
                leaves.append(end in next_to and next_to[end][0] not in group)
            if all(leaves):
                through.add(i)
        go = np.array(sorted(group - through), dtype=int)
        if (
            not len(go)
            or not any(on_foot[n] and gone[n] for n in np.unique(net.node[go]))
            or len({net.name[i] for i in met} - {""}) < 2
            or not _is_junction(net, face, roads)
            or not _still_joined(net, go, face, on)
        ):
            continue
        out |= set(go.tolist())
    net.take_out(out, "closed_ring")
