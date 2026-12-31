"""The last steps in the junctions: rings of crossings that an arcade or a missing side leaves open,
roads whose sidewalks are drawn apart, and what the roads that went leave to be joined
(``docs/osm_manual.md``, section 7.4)."""

from __future__ import annotations

import heapq
from collections import defaultdict
from collections.abc import Iterator

import networkx as nx
import numpy as np
import shapely

from . import _junctions, _links
from . import sidewalks as rules
from ._cycleways import ACROSS, OFFSET, carriageways, cycleways, tails, walkways
from ._doubles import road_to_junction
from ._lines import Lines, heading, walk

# The largest area a road can be walked round: a circle of 60 m of radius.
ROUND_MAX_AREA = np.pi * _junctions.RING_MAX_RADIUS**2


def _streets(net: Lines) -> np.ndarray:
    """Every road at street level but the service ones, in the network or not."""
    return net.road & net.ok & net.ground & (net.highway != "service")


def _ahead(net: Lines, p: np.ndarray, v: np.ndarray, targets: np.ndarray, but=()):
    """:func:`_links._straight_to`, also to a walkway under an arcade."""
    ray, start, hits = shapely.LineString([p + v * 0.05, p + v * net.reach]), shapely.Point(p), []
    for j in net.touching(ray, targets):
        if j not in but:
            met = shapely.intersection(ray, net.line[j]).centroid
            hits.append((start.distance(met), int(j), met))
    if not hits:
        return None
    far, _, met = min(hits, key=lambda hit: hit[:2])
    link = shapely.LineString([p, (met.x, met.y)])
    return None if far < 0.05 or net.through_other_houses(link) else link


# ── squares ───────────────────────────────────────────────────────────────────
def areas_over_the_crossing(net: Lines) -> None:
    """A pedestrian area left out because nothing reached it comes back where the crossings marked as
    points lead straight to it from a walkway, over one carriageway or two."""
    away = (
        net.ok
        & ~net.road
        & ~net.on
        & net.ground
        & (net.outline == "outer")
        & np.isin(net.gone_for, ["detached", "detached_outline"])
    )
    if not away.any() or not len(net.crossings):
        return
    walkway, beside = net.on & net.ok & ~net.road & net.ground, walkways(net)
    points = net.crossings[shapely.contains(net.area, net.crossings)]
    tree, links, back = shapely.STRtree(points), [], []

    def way_over(point, ring):
        """From the ring through the point, on through the next points, to the first walkway."""
        tie = shapely.shortest_line(point, ring)
        if tie.length < 0.5:
            return None
        at, end = np.array(tie.coords[0]), np.array(tie.coords[-1])
        v, way = (at - end) / np.hypot(*(at - end)), [end, at]
        for _ in range(4):
            link = _links._straight_to(net, at, v, walkway)
            if link is not None:
                return shapely.LineString([*way, link.coords[-1]])
            ahead = []
            for m in tree.query(shapely.Point(at), predicate="dwithin", distance=1.6 * net.reach):
                w = np.array([points[m].x, points[m].y]) - at
                far = np.hypot(*w)
                if far > 1 and w @ v / far > np.cos(np.radians(15)):
                    ahead.append((far, int(m)))
            if not ahead:
                return None
            nearest = points[min(ahead)[1]]
            at = np.array([nearest.x, nearest.y])
            way.append(at)
        return None

    part = net.parts(away)[net.node[:, 0]]
    for own in np.unique(part[away]):
        rows = np.flatnonzero(away & (part == own))
        if net.share_of(rows, beside, OFFSET) >= 0.5:
            continue
        ring = shapely.union_all(net.line[rows])
        ways = [
            way_over(points[k], ring)
            for k in tree.query(ring, predicate="dwithin", distance=net.reach)
        ]
        ways = [way for way in ways if way is not None and not net.through_building(way, 0.5)]
        if ways:
            back += rows.tolist()
            links.append(min(ways, key=shapely.length))
    net.put_back(back, "joins_network")
    net.add(links, "crossing_point_link")


# ── rings ─────────────────────────────────────────────────────────────────────
def _arcades(net: Lines) -> np.ndarray:
    """Covered walkways at the foot of the houses."""
    rows = np.flatnonzero(
        walkways(net) & ~net.ground & np.isin(net.tunnel, ["yes", "building_passage", "covered"])
    )
    out = np.zeros(len(net.line), dtype=bool)
    out[[i for i in rows if net.footway[i] == "sidewalk" or net.through_building(net.line[i])]] = (
        True
    )
    return out


def rings_with_arcades(net: Lines) -> None:
    """:func:`_junctions.closed_rings`, where an arcade closes the ring as well (the houses over it are
    not in the junction); and a cycleway with no word on walking goes with the roads inside."""
    arcade, arcaded = _arcades(net), np.zeros(len(net.buildings), dtype=bool)
    if arcade.any():
        arcaded[net.building_tree.query(net.line[arcade], predicate="intersects")[1]] = True
    on, roads = net.on & net.ok, _streets(net)
    silent = cycleways(net) & on & (net.foot_tag == "")
    out: set[int] = set()
    for face in _junctions._faces(net.line[on & ~net.road & (net.ground | arcade) & ~silent]):
        rows = net.touching(face, silent)
        rows = rows[
            shapely.covered_by(net.line[rows], face.buffer(0.1))
            & ~shapely.covered_by(net.line[rows], face.exterior.buffer(0.5))
        ]
        if (
            len(rows)
            and _junctions._of_junction(net, face, on, roads, arcaded)
            and _one_part(net, rows)
        ):
            out |= set(rows.tolist())
    net.take_out(out, "middle_cycleway")
    tails(net, out)
    _junctions.closed_rings(net, arcade & net.on, arcaded)


def _one_part(net: Lines, rows: np.ndarray) -> bool:
    """Without ``rows``, all they joined is still in one part."""
    left = net.on & net.ok
    left[rows] = False
    ends, part = net.degree(left), net.parts(left)
    return len({part[n] for n in np.unique(net.node[rows]) if ends[n]}) == 1


def close_the_ring(net: Lines) -> None:
    """A junction whose crossings are drawn on every side but do not meet: they are joined straight,
    end to end, and the roads inside go. At least half of the ring is drawn already."""
    on, roads = net.on & net.ok, _streets(net)
    foot = on & ~net.road & (net.ground | _arcades(net))
    on_foot = net.degree(foot, False)
    new, out = [], set()
    for rows in _junctions._groups(net, np.flatnonzero(on & roads).tolist(), on_foot):
        contacts = [int(n) for n in np.unique(net.node[rows]) if on_foot[n]]
        if len(rows) < 4 or len(contacts) < 4 or net.border[net.node[rows]].any():
            continue
        body = shapely.union_all(net.line[rows])
        hull = shapely.union_all(shapely.points(net.point[contacts])).convex_hull
        if (
            shapely.minimum_bounding_radius(body) > _junctions.RING_MAX_RADIUS
            or hull.geom_type != "Polygon"
        ):
            continue
        near = net.touching(hull.buffer(8.0), foot)
        links = _missing_sides(net, near, set(contacts), hull, foot)
        if not links:
            continue
        faces = _junctions._faces(np.r_[net.line[near], np.array(links, dtype=object)])
        faces = [f for f in faces if f.intersection(body).length > 0.5]
        face = shapely.union_all(faces) if faces else shapely.Point()
        if face.geom_type != "Polygon" or face.area > ROUND_MAX_AREA:
            continue
        face = shapely.Polygon(face.exterior)
        inside = [int(i) for i in rows if net.line[i].within(face.buffer(0.3))]
        if (
            net.length[inside].sum() < 0.8 * net.length[rows].sum()
            or sum(link.length for link in links) > 0.5 * face.exterior.length
            or _junctions._built(net, face)
            or not _junctions._of_junction(net, face, on, roads)
        ):
            continue
        new += links
        out |= set(inside)
    net.add(new, "crossing_link")
    net.take_out(out, "closed_ring")


def _missing_sides(
    net: Lines, near: np.ndarray, contacts: set[int], hull, foot: np.ndarray
) -> list:
    """The links that close the ring of the crossings ``near`` a junction: each group of them, going
    round, to the next one. Empty if one is missing."""
    graph = nx.MultiGraph()
    graph.add_edges_from((int(net.node[j, 0]), int(net.node[j, 1]), int(j)) for j in near)
    parts = [part for part in nx.connected_components(graph) if part & contacts]
    if not 2 <= len(parts) <= 8:
        return []
    centre = np.array(hull.centroid.coords[0])

    def bearing(part) -> float:
        v = net.point[sorted(part & contacts)] - centre
        v = (v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]).mean(axis=0)
        return float(np.arctan2(v[1], v[0]))

    parts.sort(key=bearing)
    links: list = []
    for a, b in zip(parts, parts[1:] + parts[:1], strict=True):
        link = _end_to_end(net, graph, a, b, hull, foot, links)
        if link is None:
            return []
        links.append(link)
    return links


def _end_to_end(
    net: Lines, graph: nx.MultiGraph, a: set, b: set, hull, foot: np.ndarray, others: list
):
    """The straight link between two groups of crossings: from the end of one to the end of the other,
    best where it carries one of them on."""

    def carried_on(n: int, v: np.ndarray) -> float:
        """How straight a line that ends at ``n`` goes on in direction ``v``: 1, or 0 at an angle."""
        return max(
            (max(0.0, float(-_leaving(net, i, n) @ v)) for _, _, i in graph.edges(n, keys=True)),
            default=0.0,
        )

    found = []
    for n in a:
        for m in b:
            p, q = net.point[n], net.point[m]
            far = np.hypot(*(q - p))
            if (
                1.0 < far <= ACROSS * net.reach
                and shapely.Point(p).distance(hull) <= 16
                and shapely.Point(q).distance(hull) <= 16
            ):
                v = (q - p) / far
                straight = max(carried_on(n, v), carried_on(m, -v))
                found.append((far * (1 + 2 * np.sqrt(max(0.0, 1 - straight**2))), n, m))
    for _, n, m in sorted(found):
        line = _round_a_house(net, net.point[n], net.point[m])
        if line is None or any(line.crosses(other) for other in others):
            continue
        ends = shapely.points(net.point[[n, m]])
        if all(shapely.distance(net.line[j], ends).min() <= 0.3 for j in net.touching(line, foot)):
            return line
    return None


def _round_a_house(net: Lines, p: np.ndarray, q: np.ndarray):
    """The straight line between two points or, if it cuts the corner of a house, the one that goes
    round it, hardly longer."""
    line = shapely.LineString([p, q])
    if not net.through_other_houses(line):
        return line
    houses = net.buildings[net.building_tree.query(line, predicate="intersects")]
    around = shapely.buffer(shapely.convex_hull(houses), 1.0, join_style="mitre")
    ways = [shapely.LineString([p, corner, q]) for corner in shapely.get_coordinates(around)]
    ways = [
        way for way in ways if way.length <= 1.2 * line.length and not net.through_other_houses(way)
    ]
    return min(ways, key=shapely.length, default=None)


def _leaving(net: Lines, i: int, n: int) -> np.ndarray:
    """The direction in which line ``i`` leaves node ``n``."""
    t = np.radians(net.leave[i, 0 if net.node[i, 0] == n else 1])
    return np.array([np.cos(t), np.sin(t)])


# ── roads that are not needed ─────────────────────────────────────────────────
def separate_roads(net: Lines) -> None:
    """A road whose tags say that its sidewalks are drawn apart goes where they are, even further than
    usual: on each side that has one a walkway runs along it, or the other carriageway of the street.
    A plain path is no sidewalk (:func:`sidewalks._plain_path_mask`)."""
    path = (
        (net.highway == "path")
        & (net.footway != "sidewalk")
        & (net.foot_tag != "designated")
        & (net.bicycle != "designated")
    )
    foot, roads = walkways(net) & (net.footway != "crossing") & ~path, carriageways(net)
    tags = {1: net.left, -1: net.right}
    apart = (
        np.isin(net.left, ["separate", "no"])
        & np.isin(net.right, ["separate", "no"])
        & ((net.left == "separate") | (net.right == "separate"))
    )
    far, rows = rules.STREET_FALLBACK_OFFSET, []
    for i in np.flatnonzero(net.on & net.ok & net.road & net.ground & apart & (net.length > 5)):
        drawn = {
            s: net.share(i, foot, far, side=s) >= 0.7 for s in (1, -1) if tags[s][i] == "separate"
        }
        street = roads & (net.name == net.name[i]) & (net.name != "")
        if any(drawn.values()) and all(
            there or net.share(i, street, far, side=s) >= 0.5 for s, there in drawn.items()
        ):
            rows.append(int(i))
    # One at a time, where all that the road joined is still joined.
    graph = nx.MultiGraph()
    graph.add_edges_from(
        (int(net.node[k, 0]), int(net.node[k, 1]), int(k)) for k in np.flatnonzero(net.on & net.ok)
    )
    out = []
    for i in rows:
        a, b = map(int, net.node[i])
        graph.remove_edge(a, b, i)
        if graph.degree(a) and graph.degree(b) and not nx.has_path(graph, a, b):
            graph.add_edge(a, b, i)
        else:
            out.append(i)
    net.take_out(out, "drawn_apart")
    tails(net, out)


def round_the_corner(net: Lines) -> None:
    """A short piece of road left in a junction, with no sidewalk in its tags, goes where people walk
    round it: the way between its ends without it is mostly on walkways, not much longer, and there are
    no houses in between."""
    for _ in range(3):
        on, streets, longest = net.on & net.ok, _streets(net), ACROSS * net.reach
        foot, gone = on & ~net.road, streets & ~net.on
        touch, ends, graph = net.degree(foot, False), net.degree(on), net.graph(on)
        mine = on & streets & (net.paved != "yes") & (net.length <= longest)
        out, used = [], set()
        for run, a, b in sorted(_runs(net, mine, ends), key=lambda run: -net.length[run[0]].sum()):
            total = net.length[run].sum()
            if a == b or not 1 < total <= longest or not (touch[a] or touch[b]) or used & {a, b}:
                continue
            way = _way(graph, a, b, 2 * total + net.reach, set(run))
            if (
                way is None
                or net.length[[k for k in way if foot[k]]].sum() < 0.6 * net.length[way].sum()
            ):
                continue
            # Over the street and back is no way round: this side of it would be left without a line.
            if len(way) > 1 and all(
                net.footway[k] == "crossing" or "cross" in net.link[k] for k in (way[0], way[-1])
            ):
                continue
            face = _closed_by(net, [*run, *way], a)
            if (
                face.is_empty
                or face.area > ROUND_MAX_AREA
                or not len(net.touching(face, gone))
                or _junctions._built(net, face)
            ):
                continue
            out += run
            used |= {a, b}
        if not net.take_out(out, "junction"):
            return
        _junctions.stubs(net)


def _runs(net: Lines, mask: np.ndarray, ends: np.ndarray) -> Iterator[tuple[list[int], int, int]]:
    """The lines in ``mask`` in runs, through the nodes where only two lines of the network meet
    (``ends``), with the nodes at the two ends."""
    seen: set[int] = set()
    for i in map(int, np.flatnonzero(mask)):
        if i in seen:
            continue
        run, tips = [i], []
        for e in (0, 1):
            n = int(net.node[i, e])
            while ends[n] == 2:
                more = [k for k, _ in net.at[n] if mask[k] and k not in run]
                if len(more) != 1:
                    break
                run = [more[0], *run] if e == 0 else [*run, more[0]]
                n = net.other_end(more[0], n)
            tips.append(n)
        seen |= set(run)
        yield run, tips[0], tips[1]


def _way(graph: dict, a: int, b: int, limit: float, but: set[int]) -> list[int] | None:
    """The lines of the shortest way between two nodes, from ``b`` back to ``a`` and never on the ones
    in ``but``; None beyond ``limit``."""
    heap, seen, back, best = [(0.0, a)], set(), {}, {a: 0.0}
    while heap:
        d, n = heapq.heappop(heap)
        if n == b:
            way = []
            while n != a:
                n, i = back[n]
                way.append(i)
            return way
        if n in seen:
            continue
        seen.add(n)
        for m, length, i in graph.get(n, ()):
            if i not in but and d + length <= limit and d + length < best.get(m, np.inf):
                best[m], back[m] = d + length, (n, i)
                heapq.heappush(heap, (d + length, m))
    return None


def _closed_by(net: Lines, rows: list[int], node: int):
    """The area inside lines that follow one another from ``node`` and back to it."""
    xy: list = []
    for i in rows:
        own = np.asarray(net.line[i].coords)[:, :2]
        xy += (own if net.node[i, 0] == node else own[::-1]).tolist()
        node = net.other_end(i, node)
    return shapely.make_valid(shapely.Polygon(xy)) if len(xy) > 3 else shapely.Polygon()


def tails_beside(net: Lines) -> None:
    """A road that ends in nothing, back to the first junction, goes however long where a walkway runs
    beside it: it leads nowhere the walkway does not."""
    for _ in range(5):
        on, streets, foot = net.on & net.ok, _streets(net), walkways(net)
        ends, gone, out = net.degree(on), net.degree(streets & ~net.on, False), set()
        for i in map(int, np.flatnonzero(on & streets)):
            for n in map(int, net.node[i]):
                if ends[n] != 1 or not gone[n] or i in out or net.node[i, 0] == net.node[i, 1]:
                    continue
                chain, first = road_to_junction(net, i, n)
                if ends[first] != 1 and net.share_of(chain, foot) >= 0.7:
                    out |= set(chain)
        if not net.take_out(out, "stub"):
            return


# ── what the roads that went leave ────────────────────────────────────────────
def streets_that_arrive(net: Lines) -> None:
    """The last piece of a street, up to the road it ends on, stays where only the outline of an area
    runs beside it (a garden is not its sidewalk) and no other line goes from one to the other."""
    on, foot = net.on & net.ok, walkways(net)
    outline = foot & ((net.outline != "") | (net.highway == "pedestrian"))
    spare = (
        net.ok
        & net.road
        & net.ground
        & ~net.on
        & (net.foot != "no")
        & (net.name != "")
        & np.isin(net.highway, ["tertiary", "residential", "unclassified", "living_street"])
        & ~np.isin(net.junction, ["roundabout", "circular"])
    )
    here = defaultdict(list)
    for i in np.flatnonzero(on & net.road & net.ground):
        for n in net.node[i]:
            here[int(n)].append(int(i))
    graph, longest, back = net.graph(on), ACROSS * net.reach, []
    for i in map(int, np.flatnonzero(spare)):
        same = lambda j: net.name[j] == net.name[i]  # noqa: B023, E731
        for a, n in (net.node[i].tolist(), net.node[i].tolist()[::-1]):
            if not any(map(same, here[a])):
                continue
            chain = [i]
            while not here[n] and net.length[chain].sum() <= longest:
                ahead = [j for j, _ in net.at[n] if spare[j] and same(j) and j not in chain]
                if len(ahead) != 1:
                    break
                chain.append(ahead[0])
                n = net.other_end(ahead[0], n)
            total = net.length[chain].sum()
            if (
                not here[n]
                or n == a
                or total > longest
                or any(map(same, here[n]))
                or all(net.highway[j] == "service" for j in here[n])
            ):
                continue
            if (
                net.share_of(chain, foot & ~outline) < 0.5
                and net.share_of(chain, outline) >= 0.3
                and walk(graph, {a: 0.0}, {n: 0.0}, 2 * total + 2 * OFFSET) == np.inf
            ):
                back += chain
    if net.put_back(back, "last_piece"):
        net.tie(np.array(sorted(set(back))))


def over_to_the_corner(net: Lines) -> None:
    """Where the road inside a junction went, the road that stays is joined to the walkway beside it:
    on the crossings of the map if there are any, straight."""
    on, streets = net.on & net.ok, _streets(net)
    went = net.went() & streets & np.isin(net.out_by, ["drawn_apart", "junction", "closed_ring"])
    walkway, roads = on & ~net.road & net.ground & (net.link == ""), on & streets
    here, touch = net.degree(roads, False), net.degree(on & ~net.road, False)
    graph, links = net.graph(on), []

    def straight_over(n: int, point):
        """The shortest link from a point of the road to a walkway it is not joined to nearby."""
        ways = []
        for k in net.near(point, net.reach, walkway):
            way = shapely.shortest_line(point, net.line[k])
            if way.length < 0.05 or net.through_other_houses(way):
                continue
            tips = _links._onto(net, k, shapely.Point(way.coords[-1]))
            if walk(graph, {n: 0.0}, tips, 3 * way.length + net.reach) == np.inf:
                ways.append(way)
        return min(ways, key=shapely.length, default=None)

    for n in map(int, np.unique(net.node[went])):
        if not here[n] or touch[n]:
            continue
        point = shapely.Point(net.point[n])
        own = [j for j, _ in net.at[n] if roads[j]]
        marked = [
            c
            for c in net.crossings[shapely.dwithin(net.crossings, point, net.reach)]
            if shapely.dwithin(net.line[own], c, 0.6).any()
            and not len(net.near(c, 0.6, on & ~net.road))
        ]
        for start in [*sorted(marked, key=point.distance), point]:
            link = straight_over(n, start)
            if link is not None:
                links.append(link)
                break
    net.add(links, "crossing_point_link")


def halfway_over(net: Lines) -> None:
    """A walkway that stops in the middle of a road that went goes straight on to the walkway in
    front."""
    gone, walkway = _streets(net) & ~net.on, net.on & net.ok & ~net.road & net.ground
    links = []
    for i, _, p in _links._loose_ends(net, ~net.road & (net.link == "")):
        point, v = shapely.Point(p), _links._leaving(p, net.line[i], 5.0)
        if any(
            abs(heading(net.line[j], net.line[j].project(point), 3.0) @ v) < 0.8
            for j in net.near(point, 0.5, gone)
        ):
            links.append(_ahead(net, p, v, walkway, (i,)))
    net.add([link for link in links if link is not None], "crossing_link")


def crossings_that_led_there(net: Lines) -> None:
    """A crossing that only led to a line that went goes too, back to the first junction."""
    on = net.on & net.ok
    went, ends = net.degree(net.went(), False), net.degree(on)
    crossing = on & ~net.road & (net.footway == "crossing") & (net.link == "")
    out: set[int] = set()
    for i, e, _ in _links._loose_ends(net, crossing):
        n = int(net.node[i, e])
        chain, nodes, m = [i], [n], net.other_end(i, n)
        while ends[m] == 2:
            ahead = [j for j, _ in net.at[m] if on[j] and j not in chain]
            if len(ahead) != 1 or not crossing[ahead[0]]:
                break
            nodes.append(m)
            chain.append(ahead[0])
            m = net.other_end(ahead[0], m)
        if went[nodes].any():
            out |= set(chain)
    net.take_out(out, "crossing_to_nothing")


def join_again(net: Lines) -> None:
    """Where a line went because another beside it does the same, what went on from it is joined to that
    one; a short piece with nothing to be joined to goes."""
    for _ in range(4):
        on = net.on & net.ok
        ends, graph, links, out = net.degree(on), net.graph(on), [], []
        for n in map(int, np.flatnonzero(ends == 1)):
            if net.was_loose(n):
                continue
            i = next(j for j, _ in net.at[n] if on[j])
            link = _to_the_nearest(net, graph, n, i)
            if (
                net.link[i]
                or (net.length[i] <= net.reach and (link is None or net.length[i] <= 5))
                or (link is None and not net.road[i] and net.length[i] <= ACROSS * net.reach)
            ):
                out.append(i)
            elif link is not None:
                links.append(link)
        if not out and not links:
            return
        net.take_out(out, "walkway_stub")
        net.add(links, "end_link")


def _to_the_nearest(net: Lines, graph: dict, n: int, i: int):
    """The link from the loose end of line ``i`` at node ``n`` to the nearest line, walkways first, that
    it is not joined to nearby; or None."""
    point = shapely.Point(net.point[n])
    near = [
        k
        for k in net.near(point, net.reach, net.on & net.ok & net.ground & (net.link == ""))
        if k != i
    ]
    for k in sorted(near, key=lambda k: (bool(net.road[k]), net.line[k].distance(point))):
        way = shapely.shortest_line(point, net.line[k])
        if way.length < 0.05 or net.through_other_houses(way):
            continue
        tips = _links._onto(net, k, shapely.Point(way.coords[-1]))
        if walk(graph, {n: 0.0}, tips, 3 * way.length + net.reach) == np.inf:
            return way
    return None
