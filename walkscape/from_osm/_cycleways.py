"""Cycleways with the network in one piece: the ones people need to walk on come back, the ones that
only repeat a walkway or run in the middle of a street go (``docs/osm_manual.md``, section 7.4)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator

import networkx as nx
import numpy as np
import shapely

from . import _links
from . import sidewalks as rules
from ._doubles import _NO_CARRIAGEWAY
from ._lines import Lines, walk
from ._osm import FOOT_NO_VALUES, ROAD_HIGHWAYS

# A cycleway and a walkway this close are one path (:data:`sidewalks.CYCLEWAY_DOUBLED_OFFSET`).
OFFSET = rules.CYCLEWAY_DOUBLED_OFFSET
# Over a road and its two edges: up to this many times the longest distance of a sidewalk.
ACROSS = 2.2


def cycleways(net: Lines) -> np.ndarray:
    return net.ok & net.ground & ~net.road & (net.highway == "cycleway")


def walkways(net: Lines) -> np.ndarray:
    """The lines of the map people walk on in the network, but for the cycleways."""
    return net.on & net.ok & ~net.road & (net.highway != "cycleway") & (net.link == "")


def carriageways(net: Lines) -> np.ndarray:
    return (
        net.road & net.ok & net.ground & np.isin(net.highway, list(ROAD_HIGHWAYS - _NO_CARRIAGEWAY))
    )


def _closed(net: Lines) -> np.ndarray:
    """Tagged as closed to walkers."""
    return np.isin(net.foot_tag, list(FOOT_NO_VALUES))


def _in_the_middle(net: Lines, i: int, roads: np.ndarray) -> bool:
    """Carriageways of one street run on both sides of line ``i`` over half of its length, with no
    houses in between (a point every 15 m is enough)."""
    far, step = rules.STREET_FALLBACK_OFFSET, 15.0
    first = net.beside(int(i), roads, far, step)
    if np.mean([b is not None for b in first]) < 0.5:
        return False
    for name in {net.name[b[1]] for b in first if b} - {""}:
        same = roads & (net.name == name)
        sides = [net.beside(int(i), same, far, step, side=s) for s in (1, -1)]
        if (
            np.mean(
                [
                    a is not None
                    and b is not None
                    and not net.through_building(
                        shapely.shortest_line(net.line[a[1]], net.line[b[1]])
                    )
                    for a, b in zip(*sides, strict=True)
                ]
            )
            >= 0.5
        ):
            return True
    return False


def services_with_sidewalks(net: Lines) -> None:
    """A service road with sidewalks in its tags that went because of a cycleway between it and the
    carriageway comes back, and the cycleway goes: it is the side of neither."""
    roads, foot, cycle = carriageways(net), walkways(net), cycleways(net) & net.on
    away = (
        net.ok
        & net.ground
        & ~net.on
        & (net.highway == "service")
        & ((net.left == "attached") | (net.right == "attached"))
    )
    back, out = [], set()
    for i in map(int, np.flatnonzero(away & (net.gone_for == "walked_sides"))):
        near = net.beside(i, cycle)
        if np.mean([b is not None for b in near]) < 0.5 or net.share(i, foot) >= 0.5:
            continue
        side = 1 if sum(b[2] for b in near if b) > 0 else -1
        if net.share(i, roads, side=side) >= 0.5:
            back.append(i)
            out |= {b[1] for b in near if b}
    # The piece after it that went as a stub, once the others had gone, is the same road.
    stubs, nodes = away & (net.gone_for == "stub"), set(net.node[back].ravel().tolist())
    more = back
    while more:
        more = [
            int(i)
            for i in np.flatnonzero(stubs)
            if nodes & set(net.node[i].tolist())
            and net.share(i, cycle) >= 0.5
            and net.share(i, foot) < 0.5
        ]
        stubs[more] = False
        back = back + more
        nodes |= set(net.node[more].ravel().tolist())
        out |= {b[1] for i in more for b in net.beside(i, cycle) if b}
    if not back:
        return
    mine = np.zeros(len(net.line), dtype=bool)
    mine[back] = True
    net.put_back(back, "side_road_service")
    net.take_out([j for j in out if net.share(j, mine) >= 0.5], "middle_cycleway")
    net.tie(np.array(back))


def _chains(
    net: Lines, spare: np.ndarray, ends: np.ndarray
) -> Iterator[tuple[list[int], list[int]]]:
    """The lines in ``spare`` in chains between two places where the network touches them (``ends``, by
    node) or they fork: the lines, and the nodes at the tips."""
    many = net.degree(spare, False)
    graph = nx.MultiGraph()
    for i in map(int, np.flatnonzero(spare)):
        # There the chain ends: a node of its own for each line.
        graph.add_edge(
            *[(int(n), i) if ends[n] or many[n] != 2 else (int(n), -1) for n in net.node[i]], row=i
        )
    for part in nx.connected_components(graph):
        own = graph.subgraph(part)
        yield (
            sorted({d["row"] for *_, d in own.edges(data=True)}),
            [n[0] for n in own if own.degree(n) == 1],
        )


def cycleways_that_join(net: Lines) -> None:
    """A cycleway left out comes back, unless closed to walkers, where both its ends are in the network
    and nothing does the same beside it: a short one over a road, or one away from the roads."""
    spare = cycleways(net) & ~net.on & ~_closed(net) & (net.out_by != "middle_cycleway")
    roads, foot = carriageways(net), walkways(net)
    ours = net.on & net.ok & (net.link != "")
    other = net.on & net.ok & ((net.link == "") | net.road) & (net.highway != "cycleway")
    graph, ends = net.graph(net.on & net.ok & ~ours), net.degree(net.on & net.ok, False)
    back, links = [], []
    for rows, tips in _chains(net, spare, ends):
        if len(tips) != 2 or tips[0] == tips[1] or not ends[tips].all():
            continue
        if net.share_of(rows, foot, OFFSET, step=3.0) >= 0.5:
            continue
        length = net.length[rows].sum()
        if length > ACROSS * net.reach:
            if net.share_of(rows, other) >= 0.3 or any(_in_the_middle(net, i, roads) for i in rows):
                continue
        else:
            whole = shapely.union_all(net.line[rows])
            marked = len(net.crossings) and shapely.dwithin(net.crossings, whole, 1.0).any()
            if (
                not marked
                and walk(graph, {tips[0]: 0.0}, {tips[1]: 0.0}, 2 * length + OFFSET) < np.inf
            ):
                continue
            links += [
                int(j)
                for j in net.near(whole, OFFSET, ours)
                if net.line[j].hausdorff_distance(whole) < OFFSET
            ]
        back += rows
    net.put_back(back, "joins_network")
    net.take_out(links, "useless_link")


def loose_cycleways(net: Lines) -> None:
    """A cycleway that ends in nothing goes on along the piece of it that was left out, to the first
    walkway beside it."""
    walkway = net.on & net.ok & ~net.road & net.ground
    spare = cycleways(net) & ~net.on & ~_closed(net) & (net.out_by != "middle_cycleway")
    most = ACROSS * net.reach
    back, cuts, links = [], {}, []

    def first_walkway(line, i: int, gone: float):
        """Where a walkway is nearest beside ``line``, the first time there is one: how far from it,
        how far along, which, and the point."""
        found = None
        for at in np.arange(0.0, line.length + 0.5, 0.5):
            point = line.interpolate(min(at, line.length))
            near = [
                (net.line[k].distance(point), int(k))
                for k in net.near(point, _links.END_BESIDE + 1.5, walkway)
                if k != i
            ]
            if not near or gone + at > most:
                if found:
                    break
                continue
            far, k = min(near)
            if found and far >= found[0] - 0.05:
                break
            found = far, min(at, line.length), k, point
        return found

    for i, e, _ in _links._loose_ends(net, ~net.road & (net.highway == "cycleway")):
        node, seen, gone, own = int(net.node[i, e]), {i}, 0.0, []
        while gone < most:
            ahead = [(j, f) for j, f in net.at[node] if spare[j] and j not in seen]
            if len(ahead) != 1:
                break
            j, f = ahead[0]
            seen.add(j)
            line = net.line[j] if f == 0 else shapely.reverse(net.line[j])
            found = first_walkway(line, i, gone)
            if found:
                far, at, k, point = found
                cuts[j] = f, at
                back += own
                if far > 0.05:
                    links.append(shapely.shortest_line(point, net.line[k]))
                break
            own.append(j)
            gone += line.length
            node = net.other_end(j, node)
    length = net.length.copy()
    pieces = net.cut({j: [at if f == 0 else length[j] - at] for j, (f, at) in cuts.items()})
    back += [pieces.get(j, [j])[0 if f == 0 else -1] for j, (f, at) in cuts.items() if at > 0.1]
    net.put_back(back, "reaches_walkway")
    net.add(links, "end_link")


def middle_cycleways(net: Lines) -> None:
    """A cycleway with no word on walking, between two carriageways of a street, goes where both sides
    of the street have a line of their own."""
    roads = carriageways(net)
    # ``segregated`` is only on ways shared with walkers: a word on walking too.
    silent = (net.foot_tag == "") & ~np.isin(net.segregated, ["yes", "no"])
    rows = [
        int(i)
        for i in np.flatnonzero(cycleways(net) & net.on & silent & (net.length > 5))
        if _in_the_middle(net, i, roads)
    ]
    side = net.on & net.ok & (net.link == "")
    side[rows] = False
    out = []
    for i in rows:
        sides = (net.beside(i, side, rules.STREET_FALLBACK_OFFSET, 15.0, side=s) for s in (1, -1))
        if np.mean([a is not None and b is not None for a, b in zip(*sides, strict=True)]) >= 0.5:
            out.append(i)
    _spare(net, out, "middle_cycleway", loose=True)


def doubled_by_walkways(net: Lines) -> None:
    """A cycleway goes where a walkway runs along it over half of its length. Not one open to walkers
    in its tags with no carriageway beside it: that is a path of a park, unless it is there to cross
    a street, where the crossing beside it is enough."""
    foot, roads = walkways(net), carriageways(net)
    rows = [
        int(i)
        for i in np.flatnonzero(cycleways(net) & net.on)
        if net.share(i, foot, OFFSET, step=3.0) >= 0.5
    ]
    park = np.zeros(len(net.line), dtype=bool)
    park[
        [
            i
            for i in rows
            if net.foot_tag[i] in ("yes", "designated", "permissive") and net.share(i, roads) < 0.5
        ]
    ] = True
    part = net.parts(park)[net.node[:, 0]]
    for own in np.unique(part[park]):
        run = np.flatnonzero(park & (part == own))
        if _across(net, run, roads):
            park[run] = False
    _spare(net, [i for i in rows if not park[i]], "doubled_line")


def _across(net: Lines, run: np.ndarray, roads: np.ndarray) -> bool:
    """Over half of a run of lines is a step from the carriageways it meets."""
    whole = shapely.union_all(net.line[run])
    met = shapely.intersection(net.line[net.touching(whole, roads)], whole)
    near = shapely.union_all(shapely.buffer(met, net.reach))
    return shapely.intersection(whole, near).length > whole.length / 2


def _spare(net: Lines, rows: list[int], reason: str, loose: bool = False) -> None:
    """Takes ``rows`` out, a chain at a time or else a line at a time, where all they joined is still
    joined, not much longer. A loose end of theirs is a reason to stay only if no walkway is beside it
    (never, with ``loose``)."""
    if not rows:
        return
    foot = walkways(net)
    edge = lambda i: (int(net.node[i, 0]), int(net.node[i, 1]), int(i))  # noqa: E731
    graph = nx.MultiGraph()

    def put(group) -> None:
        graph.add_edges_from((*edge(i), {"w": float(net.length[i])}) for i in group)

    put(np.flatnonzero(net.on & net.ok))

    def can_go(group) -> bool:
        own = nx.MultiGraph([edge(i) for i in group])
        graph.remove_edges_from([edge(i) for i in group])
        ends = [n for n in own if graph.degree(n)]
        fine = bool(ends) and (
            loose
            or all(
                len(net.near(shapely.Point(net.point[n]), OFFSET, foot))
                for n in own
                if own.degree(n) == 1 and not graph.degree(n)
            )
        )
        most = 2 * net.length[group].sum() + 4 * net.reach
        fine = fine and set(ends) <= set(
            nx.single_source_dijkstra_path_length(graph, ends[0], cutoff=most, weight="w")
        )
        if not fine:
            put(group)
        return fine

    chains, at = nx.Graph(), defaultdict(list)
    chains.add_nodes_from(rows)
    for i in rows:
        for n in net.node[i]:
            at[int(n)].append(i)
    for group in at.values():
        chains.add_edges_from((group[0], j) for j in group[1:])
    out = []
    for chain in map(sorted, nx.connected_components(chains)):
        if can_go(chain):
            out += chain
        else:
            out += [i for i in sorted(chain, key=lambda i: -net.length[i]) if can_go([i])]
    net.take_out(out, reason)
    tails(net, out)


def tails(net: Lines, out) -> None:
    """What is left hanging where the lines ``out`` went: links, and bits of walkway and cycleway."""
    nodes = set(net.node[list(out)].ravel().tolist())
    for _ in range(6):
        ends = net.degree(net.on & net.ok)
        more = [
            int(i)
            for i in np.flatnonzero(net.on & net.ok & ~net.road)
            if any(int(n) in nodes and ends[n] == 1 for n in net.node[i])
            and (
                net.link[i] != ""
                or net.length[i] <= net.reach
                or (net.footway[i] == "crossing" and net.length[i] <= rules.STUB_MAX_LENGTH)
            )
        ]
        if not more:
            return
        nodes |= set(net.node[more].ravel().tolist())
        net.take_out(more, "walkway_stub")
