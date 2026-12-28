"""Two lines for one path, and roads that lead nowhere on foot: the first steps on the network the
road rules leave (``docs/osm_manual.md``, sections 3.2 and 4.3)."""
from __future__ import annotations

import itertools
from collections import defaultdict

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

from . import sidewalks as rules
from ._lines import ROUNDABOUT_TAGS, Lines, heading, text, turn
from ._osm import ROAD_HIGHWAYS

# Another line runs beside an underpass ramp within ``RAMP_BESIDE`` metres.
RAMP_BESIDE = 20.0
STRAIGHT = -np.cos(np.radians(30))
# Neither carriageways nor lines that can stand for one.
_NO_CARRIAGEWAY = {"service", "busway", "raceway", "construction"}
_ONE_WAY = ("yes", "true", "1")


def _parallel(net: Lines, i: int, at: float, j: int, point, least: float = 0.9) -> bool:
    """Line ``j`` runs along line ``i``, which is at ``point`` ``at`` metres from its start."""
    along = heading(net.line[j], net.line[j].project(point))
    return abs(heading(net.line[i], at) @ along) > least


def useful_cycleways(net: Lines, circles: list) -> None:
    """A cycleway on the outer side of a street stays only where, thanks to it, the road beside it
    went; and never inside a roundabout (``circles``)."""
    mine = np.flatnonzero((net.outer_cycleway | net.by_outer_cycleway) & net.on & ~net.road)
    roads = np.flatnonzero(net.ok & net.road
                           & np.isin(net.highway, list(ROAD_HIGHWAYS - _NO_CARRIAGEWAY)))
    if not len(mine):
        return
    tree = shapely.STRtree(net.line[roads])
    out = []
    for i in mine:
        line = net.line[i]
        n = max(1, int(line.length // 5))
        useful = []
        for k in range(n):
            at = (k + 0.5) / n * line.length
            point = line.interpolate(at)
            beside = [(point.distance(net.line[j]), j) for j in
                      roads[tree.query(point, predicate="dwithin", distance=net.reach)]
                      if net.deck[j] == net.deck[i] and _parallel(net, i, at, j, point)]
            if beside:
                # A road walked on both sides needs a side on this one too: there is only this.
                j = min(beside)[1]
                useful.append(not net.on[j] and (net.by_outer_cycleway[j]
                                                 or net.removed_by[j] == "walked_sides"))
        if not useful or np.mean(useful) < 0.3:
            out.append(int(i))
    # A short piece between two that stay, stays.
    left = net.on & ~net.road
    left[out] = False
    ends = net.degree(left)
    out = [i for i in out if not (net.length[i] <= 2 * net.reach and ends[net.node[i]].all())]
    net.take_out(out, "plain_cycleway")
    circles = np.array([c.buffer(1) for c in circles], dtype=object)
    if len(circles):
        net.take_out([i for i in mine if net.on[i] and (
            shapely.length(shapely.intersection(net.line[i], circles))
            > 0.8 * net.length[i]).any()], "plain_cycleway")


def doubled_cycleways(net: Lines) -> None:
    """Of a cycleway that stands for a sidewalk and a walkway beside it, over half of either, one
    stays (:data:`walkscape.from_osm.sidewalks.CYCLEWAY_DOUBLED_OFFSET`): the walkway, unless it leads
    nowhere."""
    on, ok, line, length, node = net.on, net.ok, net.line, net.length, net.node
    cycle = (net.tagged_cycleway | net.outer_cycleway) & on & ok
    if not cycle.any():
        return
    offset, share = rules.CYCLEWAY_DOUBLED_OFFSET, rules.CYCLEWAY_DOUBLED_SHARE
    slack = 2 * offset
    edge = lambda i: (int(node[i, 0]), int(node[i, 1]), int(i))  # noqa: E731
    graph = nx.MultiGraph()

    def put(rows):
        graph.add_edges_from((*edge(i), {"w": float(length[i])}) for i in rows)

    put(np.flatnonzero(on & ok))

    # Whole ways, walkways first: one with a loose end, or a square, that the cycleway doubles.
    walkways = np.flatnonzero(on & ok & ~cycle & ~net.road)
    if len(walkways):
        walkways = walkways[np.unique(shapely.STRtree(line[cycle]).query(
            line[walkways], predicate="dwithin", distance=offset)[0])]
    beside = {i: np.isfinite(np.minimum(left, right)).mean() for i, (left, right) in
              rules._beside_by_level(line, walkways, np.flatnonzero(cycle), net.deck, offset).items()}
    ids = text(net.id)
    out: list[int] = []
    for way in pd.unique(ids[walkways]):
        rows = np.flatnonzero((ids == way) & on & ok & ~net.road)
        doubled = sum(beside.get(int(i), 0.0) * length[i] for i in rows) / length[rows].sum()
        own = nx.MultiGraph([edge(i) for i in rows])
        square = (net.highway[rows[0]] == "pedestrian"
                  and all(own.degree(n) == 2 for n in own))
        loose = any(own.degree(n) == 1 and graph.degree(n) == 1 and not net.border[n] for n in own)
        if doubled < share or not (loose or square):
            continue
        before = {n: graph.degree(n) for n in own}
        graph.remove_edges_from([edge(i) for i in rows])
        ends = [n for n in own if graph.degree(n)]
        fine = bool(ends) and not any(graph.degree(n) == 1 and before[n] > 1 for n in ends)
        if fine and len(ends) > 1:
            reached = nx.single_source_dijkstra_path_length(
                graph, ends[0], cutoff=length[rows].sum() + slack, weight="w")
            fine = all(n in reached for n in ends)
        if fine:
            out += rows.tolist()
        else:
            put(rows)
    net.take_out(out, "doubled_line")

    def spare(rows) -> bool:
        """Without ``rows`` the lines they joined are still joined, hardly further apart."""
        own = nx.MultiGraph()
        own.add_edges_from((*edge(i), {"w": float(length[i])}) for i in rows)
        graph.remove_edges_from([edge(i) for i in rows])
        ends = [n for n in own if graph.degree(n)]
        fine = len(ends) >= 2 and all(own.degree(n) != 1 or graph.degree(n) for n in own)
        for a, b in itertools.combinations(ends, 2):
            if not fine:
                break
            d = nx.shortest_path_length(own, a, b, weight="w") if nx.has_path(own, a, b) else 0.0
            fine = b in nx.single_source_dijkstra_path_length(graph, a, cutoff=d + slack, weight="w")
        if not fine:
            put(rows)
        return fine

    # Then the cycleways with a walkway along them, a chain at a time, else a piece at a time.
    r = np.flatnonzero(ok & net.on)
    doubled = np.zeros(len(line), dtype=bool)
    doubled[r] = rules._doubled_cycleways(line[r], cycle[r], (net.on & ~cycle & ~net.road)[r],
                                          net.deck[r])
    chains = nx.Graph()
    chains.add_nodes_from(int(i) for i in np.flatnonzero(doubled))
    at = defaultdict(list)
    for i in np.flatnonzero(doubled):
        for n in node[i]:
            at[int(n)].append(int(i))
    for rows in at.values():
        chains.add_edges_from(itertools.combinations(rows, 2))
    out = []
    for chain in nx.connected_components(chains):
        if spare(sorted(chain)):
            out += sorted(chain)
        else:
            out += [i for i in sorted(chain, key=lambda i: -length[i]) if spare([i])]
    net.take_out(out, "doubled_line")


def bridges(net: Lines) -> None:
    """On a bridge with a walkway drawn beside the carriageway, only the walkway stays."""
    bridge = ~np.isin(net.bridge, ["", "no"])
    walkway = bridge & net.on & ~net.road & (net.highway != "cycleway")
    out = []
    for i in np.flatnonzero(bridge & net.on & net.ok & net.road & (net.highway != "service")):
        n = max(3, int(net.length[i] // 8))
        k = 0
        for m in range(n):
            at = (m + 0.5) / n * net.length[i]
            point = net.line[i].interpolate(at)
            k += any(net.deck[j] == net.deck[i] and _parallel(net, i, at, j, point)
                     for j in net.near(point, net.reach, walkway))
        if k / n >= 0.5:
            out.append(i)
    net.take_out(out, "bridge")


def _long_tunnels(net: Lines) -> np.ndarray:
    """The roads in a tunnel longer than an underpass, all its pieces together
    (:data:`walkscape.from_osm.sidewalks.TUNNEL_SHORT_LENGTH`)."""
    tunnel = net.road & net.ok & np.isin(net.tunnel, ["yes", "covered"])
    out = np.zeros(len(net.line), dtype=bool)
    if tunnel.any():
        part = net.parts(tunnel)[net.node[tunnel, 0]]
        out[tunnel] = np.bincount(part, weights=net.length[tunnel])[part] > rules.TUNNEL_SHORT_LENGTH
    return out


def road_to_junction(net: Lines, i: int, node: int) -> tuple[list[int], int]:
    """The road pieces from the end of road ``i`` at ``node`` to the first node where the network
    forks or a walkway joins, and that node."""
    chain, n = [i], net.other_end(i, node)
    while not net.border[n]:
        ahead = [j for j, _ in net.at[n] if net.on[j] and j not in chain]
        if len(ahead) != 1 or not net.road[ahead[0]]:
            break
        chain.append(ahead[0])
        n = net.other_end(ahead[0], n)
    return chain, n


def _lined(net: Lines, chain: list[int]) -> float:
    """The share of a chain with another line of the network along it (:data:`RAMP_BESIDE`)."""
    k = n = 0
    for i in chain:
        for at in np.arange(2.5, max(net.length[i], 2.6), 5.0):
            at = min(at, net.length[i])
            point = net.line[i].interpolate(at)
            n += 1
            k += any(j not in chain and _parallel(net, i, at, j, point)
                     for j in net.near(point, RAMP_BESIDE, net.on))
    return k / max(n, 1)


def underpass_ramps(net: Lines) -> None:
    """The ramps of the underpasses: from the mouth of a long tunnel to the first junction, where
    another line of the network runs beside them."""
    tunnel = _long_tunnels(net)
    mouths = np.unique(net.node[tunnel])
    while True:
        ends = net.degree(net.on)
        out: set[int] = set()
        for i in sorted({j for n in mouths if ends[n] == 1 for j, _ in net.at[int(n)]
                         if net.on[j] and net.road[j]}):
            if net.node[i, 0] == net.node[i, 1]:
                continue
            for n in map(int, net.node[i]):
                if ends[n] == 1 and any(tunnel[j] and not net.on[j] and net.road[j]
                                        for j, _ in net.at[n]):
                    chain, _ = road_to_junction(net, i, n)
                    if _lined(net, chain) >= 0.5:
                        out |= set(chain)
        if not net.take_out(out, "underpass_ramp"):
            return


def motor_only(net: Lines) -> None:
    """The roads that lead only to slip roads, motorways or tunnels: the ones that touch nothing
    else at both ends, and the half of a dual carriageway that goes on only into those past one end
    (or straight into a ``foot=no`` road), back to the first junction. Never those that end at a
    ``trunk``, along which people do walk."""
    highway = text(net.highway)
    link = np.char.endswith(highway, "_link")
    motor = net.road & (np.char.startswith(highway, "motorway") | link | _long_tunnels(net))
    forbidden = net.foot == "no"
    ring = np.isin(net.junction, ROUNDABOUT_TAGS)
    one_way = np.isin(net.oneway, _ONE_WAY)
    carriageway = net.ok & net.road & (highway != "service") & ~link & ~ring
    out = []
    for i in np.flatnonzero(net.on & net.road):
        met = [[j for j, _ in net.at[int(n)] if j != i] for n in set(net.node[i].tolist())]
        if (len(met) == 2 and not net.border[net.node[i]].any()
                and all(rows and all(motor[j] and not net.on[j] for j in rows) for rows in met)):
            out.append(i)
    net.take_out(out, "motor_only")

    def bearing(line, at: float) -> float:
        return np.degrees(np.arctan2(*heading(line, at, 3.0)[::-1]))

    halves: dict[int, float] = {}

    def half(i: int) -> float:
        """The share of road ``i`` with one other carriageway beside it, going the other way."""
        if i not in halves:
            n = max(1, int(net.length[i] // 30))
            found = 0
            for k in range(n):
                at = (k + 0.5) / n * net.length[i]
                p, own = net.line[i].interpolate(at), bearing(net.line[i], at)
                u = 30 * np.array([-np.sin(np.radians(own)), np.cos(np.radians(own))])
                ray = shapely.LineString([(p.x - u[0], p.y - u[1]), (p.x + u[0], p.y + u[1])])
                beside = []
                for j in net.touching(ray, carriageway):
                    if j == i:
                        continue
                    met = ray.intersection(net.line[j])
                    met = met if met.geom_type == "Point" else met.centroid
                    gap = (bearing(net.line[j], net.line[j].project(met)) - own) % 360
                    off = ray.project(met) - 30
                    if abs(off) > 2 and (abs(gap - 180) <= 20 or gap <= 20 or gap >= 340):
                        beside.append((off, abs(gap - 180) <= 20))
                beside.sort()
                beside = [b for m, b in enumerate(beside) if m == 0 or b[0] - beside[m - 1][0] > 2]
                found += len(beside) == 1 and beside[0][1] and one_way[i]
            halves[i] = found / n
        return halves[i]

    for _ in range(12):
        ends = net.degree(net.on)
        gone: set[int] = set()
        for i in np.flatnonzero(net.on & net.road):
            for e in (0, 1):
                n = int(net.node[i, e])
                if ends[n] != 1 or i in gone:
                    continue
                ahead = [(j, f) for j, f in net.at[n] if not net.on[j] and j != i]
                if not ahead or not all(motor[j] or (forbidden[j] and not ring[j])
                                        for j, _ in ahead):
                    continue
                if not any(motor[j] or turn(net.leave[i, e], net.leave[j, f]) <= STRAIGHT
                           for j, f in ahead):
                    continue
                chain, _ = road_to_junction(net, int(i), n)
                if (sum(half(j) * net.length[j] for j in chain)
                        >= 0.5 * net.length[chain].sum()):
                    gone |= set(chain)
        if not net.take_out(gone, "motor_only"):
            return


def between_removed(net: Lines) -> None:
    """The short pieces of a street between two removed pieces of it, now that more went
    (:func:`walkscape.from_osm.sidewalks._between_removed`)."""
    k = np.flatnonzero(net.ok & net.road)
    tags = {tag: [v or None for v in net.columns[tag][k]]
            for tag in ("highway", "name", "service", "access", "foot", "footway", "tunnel",
                        "bridge", "layer")}
    roads = rules._Roads(gpd.GeoDataFrame(tags, geometry=net.line[k], crs=net.crs), None)
    roads.key = np.array([v or None for v in net.street[k][roads.rows]], dtype=object)
    gone = np.full(len(k), None, dtype=object)
    gone[(~net.on & ((net.removed_by != "") | (net.out_by != "")))[k]] = "gone"
    before = np.array([v is not None for v in gone], dtype=bool)
    rules._between_removed(roads, gone, (net.kept_by != "")[k])
    net.take_out(k[np.array([v is not None for v in gone], dtype=bool) & ~before],
                 "between_removed")


def on_the_other_side(net: Lines) -> None:
    """A ``foot=no`` cycleway takes a road's place too where the tags of the road put its only
    sidewalk on the other side, with no walkway beyond the cycleway. The road goes as far as the same
    cycleway runs along it; where a walkway runs beside the two, that one stands for them. A cycleway
    between two carriageways of a street takes the place of neither: people walk on the outer sides.
    What the road leaves loose is carried on to the cycleway, or goes."""
    on, cycleway = net.on & net.ok, (net.highway == "cycleway") & (net.foot == "no")
    streets = on & net.road & np.isin(net.highway, list(ROAD_HIGHWAYS - _NO_CARRIAGEWAY))
    walkway = on & ~net.road & (net.footway != "crossing")
    left_out = np.flatnonzero(~net.on & net.ok & net.ground & cycleway)
    back: list[int] = []
    along: dict[int, set[int]] = {}
    for i in map(int, left_out):
        beside = net.beside(i, streets)
        if not any(beside) or _between_carriageways(net, i, {b[1] for b in beside if b}):
            continue
        near, alone, same = net.beside(i, walkway), 0, 0
        middle = net.line[i].interpolate(0.5, normalized=True)
        for road, walk in zip(beside, near, strict=True):
            if not road:
                continue
            j = road[1]
            at = net.line[j].project(middle)
            foot, u = net.line[j].interpolate(at), heading(net.line[j], at, 3.0)
            on_left = u[0] * (middle.y - foot.y) - u[1] * (middle.x - foot.x) > 0
            here, there = (net.left[j], net.right[j]) if on_left else (net.right[j], net.left[j])
            if here == "attached" or there != "attached":
                continue
            same += 1
            along.setdefault(i, set()).add(j)
            alone += not (walk and walk[2] == -road[2])
        if alone / len(beside) >= 0.5:
            back.append(i)
        elif same / len(beside) < 0.5:
            along.pop(i, None)
    if not back:
        return
    more = [i for i in along if i not in back]
    short = [int(i) for i in left_out if net.length[i] <= 2 * net.reach]
    while True:
        nodes = set(net.node[back].ravel().tolist())
        paths = on & (net.highway == "cycleway")
        paths[back] = True
        ends = net.degree(paths, False)
        new = [i for i in more if i not in back and nodes & set(net.node[i].tolist())]
        new += [i for i in short if i not in back and i not in new
                and nodes & set(net.node[i].tolist()) and (ends[net.node[i]] > 0).all()]
        if not new:
            break
        back += new
    net.put_back(back, "outer_cycleway")
    paths = np.zeros(len(net.line), dtype=bool)
    paths[back] = True
    out = [j for j in sorted({j for i in back for j in along.get(i, ())})
           if np.mean([b is not None for b in net.beside(j, paths)]) >= 0.6]
    loose = net.point[np.unique(net.node[out])] if out else np.empty((0, 2))
    net.take_out(out, "side_road")
    _leave_to_walkways(net, back, walkway)
    if len(loose):
        _tie_to(net, loose)


def _between_carriageways(net: Lines, i: int, beside: set[int]) -> bool:
    """Carriageways of one street, one of them in ``beside``, run on both sides of line ``i`` over half
    of its length, with no houses in between."""
    carriageway = net.road & net.ok & net.ground & np.isin(
        net.highway, list(ROAD_HIGHWAYS - _NO_CARRIAGEWAY))
    for name in {net.name[j] for j in beside} - {""}:
        same = carriageway & (net.name == name)
        sides = [net.beside(i, same, rules.STREET_FALLBACK_OFFSET, side=s) for s in (1, -1)]
        both = [a is not None and b is not None and not net.through_building(
                    shapely.shortest_line(net.line[a[1]], net.line[b[1]]))
                for a, b in zip(*sides, strict=True)]
        if np.mean(both) >= 0.5:
            return True
    return False


def _leave_to_walkways(net: Lines, rows: list[int], walkway: np.ndarray) -> None:
    """The cycleways ``rows`` go where a walkway runs beside them
    (:data:`walkscape.from_osm.sidewalks.CYCLEWAY_DOUBLED_OFFSET`), and what stays of them is joined to
    it at a right angle. A gap between two walkways that are joined nearby goes too."""
    from ._links import _joined, _onto  # it needs this module
    walkway = np.r_[walkway, np.zeros(len(net.line) - len(walkway), dtype=bool)] & net.on
    step, reach = 3.0, net.reach
    links, rest, out = [], {}, []
    graph = net.graph(walkway | (net.on & net.ok & net.road))
    for whole in shapely.get_parts(shapely.line_merge(shapely.union_all(net.line[rows]))):
        own = [i for i in rows if whole.distance(net.line[i].interpolate(0.5, normalized=True)) < 0.01]
        samples = []
        for i in own:
            found = net.beside(i, walkway, rules.CYCLEWAY_DOUBLED_OFFSET, step)
            for k, near in enumerate(found):
                at = min(step / 2 + k * step, net.length[i])
                samples.append((whole.project(net.line[i].interpolate(at)), near[1] if near else -1))
        samples.sort()
        # Runs of points with and without a walkway; one shorter than the offset is no run.
        runs: list[list] = []
        for at, j in samples:
            if runs and (runs[-1][0] >= 0) == (j >= 0):
                runs[-1][2], runs[-1][4] = at, j
            else:
                runs.append([j, at, at, j, j])
        k = 0
        while len(runs) > 1 and k < len(runs):
            if runs[k][2] - runs[k][1] + step >= rules.CYCLEWAY_DOUBLED_OFFSET:
                k += 1
                continue
            near = runs[k - 1:k] + runs[k + 1:k + 2] if k else runs[1:2]
            first, last = min(near[0][1], runs[k][1]), max(near[-1][2], runs[k][2])
            runs[max(k - 1, 0):k + 2] = [[near[0][0], first, last, near[0][3], near[-1][4]]]
            k = 0
        stays = []
        for k, (j, a, b, _, _) in enumerate(runs):
            if j >= 0:
                continue
            before = runs[k - 1] if k else None
            after = runs[k + 1] if k + 1 < len(runs) else None
            a = 0.0 if before is None else before[2]
            b = whole.length if after is None else after[1]
            ends = [(whole.interpolate(at), run[c]) for at, run, c in
                    ((a, before, 4), (b, after, 3)) if run is not None]
            ties = [shapely.shortest_line(p, net.line[j]) for p, j in ends]
            if len(ties) == 2 and b - a <= 2 * reach:
                one, other = (_onto(net, j, shapely.get_point(tie, -1))
                              for (_, j), tie in zip(ends, ties, strict=True))
                if _joined(graph, one, other):
                    continue
            stays.append(substring(whole, a, b))
            links += ties
        left = shapely.union_all(stays) if stays else None
        for i in own:
            part = [] if left is None else [s for s in shapely.get_parts(shapely.intersection(
                net.line[i], left.buffer(0.01))) if s.length > 0.5]
            if not part:
                out.append(i)
            elif sum(s.length for s in part) < net.length[i] - 0.5:
                rest[i] = shapely.MultiLineString(part)
    net.take_out(out, "doubled_line")
    net.shorten(rest, "doubled_line")
    net.add([link for link in links if link.length > 0.05], "end_link")


def _tie_to(net: Lines, loose: np.ndarray) -> None:
    """What ends at the points ``loose``, where a road went: straight on to a walkway, or out."""
    from ._junctions import stubs  # it needs this module
    from ._links import _leaving, _loose_ends, _straight_to
    before = net.on.copy()
    stubs(net)
    gone = np.flatnonzero(before & ~net.on)
    if len(gone):
        loose = np.r_[loose, net.point[np.unique(net.node[gone])]]
    tree = shapely.STRtree(shapely.points(loose))

    def there(p) -> bool:
        return len(tree.query(shapely.Point(p), predicate="dwithin", distance=0.1)) > 0

    everything = np.ones(len(net.line), dtype=bool)
    net.take_out([i for i, _, p in _loose_ends(net, net.link != "") if there(p)], "loose_link")
    links, walkway = [], net.on & net.ok & ~net.road
    for i, _, p in _loose_ends(net, everything):
        if there(p):
            link = _straight_to(net, p, _leaving(p, net.line[i], 5.0), walkway, (i,))
            if link is not None:
                links.append(link)
            elif net.road[i] and net.length[i] < rules.STUB_MAX_LENGTH:
                net.take_out([i], "stub")
    net.add(links, "end_link")
