"""Nobody walks on the ring of a roundabout: it goes, with its mouths, and people walk round it
(``docs/osm_manual.md``, section 6.1).

The way round is the one drawn in OSM, first of all. What is missing is added, along an outline that
keeps as far from the carriageways as the sidewalks do there and crosses every arm where its
crossing is: drawn as a line, else marked as a point, else at the usual distance from the ring."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace

import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

from ._lines import ROUNDABOUT_TAGS, Lines, components, heading, points_of
from ._links import lined
from .sidewalks import LEVEL_GROUND

RING_MAX_RADIUS = 60.0
# A circle of road without the tag: how round (1 for a circle), and how open it may be, in metres.
CIRCLE_ROUNDNESS, CIRCLE_MAX_GAP = 0.93, 40.0
# Lines of the map that may close the way round, at most, in metres.
CLOSING_MAX_LENGTH = 120.0
# An arm leads somewhere with this much of lines beyond the ring, in metres.
ARM_LEADS = 100.0
# Where the crossing of an arm is looked for, from the ring: drawn as a line, marked as a point.
CROSSING_WITHIN, POINT_WITHIN = 40.0, 30.0
# How far the sidewalks stand from the carriageways and the crossings from the ring, where the city
# does not say; and how far a drawn line may be from the outline and still be the way round.
WIDTH_FALLBACK, CROSSING_FALLBACK = 6.0, 14.0
DRAWN_WITHIN = 12.0
STEP = 1.0
# A part of the network larger than this is not cut off for want of a side, in metres.
HELD_PART = 300.0
_CLOSED = (
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "busway",
    "construction",
    "proposed",
    "raceway",
)


@dataclass
class Site:
    """A roundabout and the lines within 80 m of it. ``rows`` are the lines, in :class:`Lines`; the
    other arrays go with them. ``kept``, in the network; ``goes_on``, the nodes where the network
    goes on at another level; ``points``, the crossings marked as points."""

    face: object
    radius: float
    tagged: bool
    rows: np.ndarray
    line: np.ndarray
    node: np.ndarray
    ring: np.ndarray
    road: np.ndarray
    open: np.ndarray
    kept: np.ndarray
    crossing: np.ndarray
    forbidden: np.ndarray
    highway: np.ndarray
    goes_on: set
    points: np.ndarray
    buildings: np.ndarray
    reach: float
    # The roads of the network that touch the ring; the closed way round, once there is one; the
    # sides that were left out, with the reason.
    touching: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=int))
    way_round: object = None
    left_out: list = field(default_factory=list)


@dataclass
class Arm:
    """A street that leaves the ring: its lanes, each a line from the ring outwards with its rows."""

    lanes: list
    rows: list
    angle: float
    alive: bool = True
    dead: set = field(default_factory=set)
    drawn: bool = False

    @property
    def lines(self) -> list:
        return [line for line, _ in self.lanes]


@dataclass
class Way:
    """The way round a roundabout: the rows that go, the new pieces, the rows cut short, and the
    outline (``area``, its surface). ``used``, the walkways it runs on."""

    gone: np.ndarray
    new: list
    shorter: dict
    outline: object
    area: object
    arms: list
    used: np.ndarray


def _unit(v) -> np.ndarray:
    return v / max(np.hypot(*v), 1e-9)


def _union(lines):
    return shapely.unary_union(lines) if len(lines) else shapely.Point(1e12, 1e12)


def _lines_in(shape) -> list:
    return [x for x in shapely.get_parts(shape) if x.geom_type == "LineString"]


# ── which are roundabouts ─────────────────────────────────────────────────────
def circles(net: Lines) -> list[tuple]:
    """The roundabouts: the surface inside, the rows of the ring, and whether OSM tags it. Without
    the tag, a circle of road told by its shape, closed or nearly; never one of ``service`` roads
    only (a cemetery, a yard)."""
    road = net.road & net.ground & net.ok
    line = net.line
    out = []
    tagged = road & np.isin(net.junction, ROUNDABOUT_TAGS)
    rows = np.flatnonzero(tagged)
    part = net.parts(tagged)[net.node[rows, 0]]
    for k in np.unique(part):
        own = rows[part == k]
        faces = shapely.get_parts(shapely.polygonize(line[own]))
        if len(faces):
            face = shapely.unary_union(faces)
            face = face if face.geom_type == "Polygon" else max(faces, key=lambda f: f.area)
            out.append((shapely.Polygon(face.exterior), own, True))
    left = road.copy()
    left[[i for _, own, _ in out for i in own]] = False
    faces = np.array(shapely.get_parts(shapely.polygonize(line[left])), dtype=object)
    found = []
    if len(faces):
        area, length = shapely.area(faces), shapely.length(faces)
        radius = np.sqrt(area / np.pi)
        found = list(faces[(4 * np.pi * area / length**2 >= 0.9) & (radius >= 3) & (radius <= 40)])
    # A circle of one street, by class and name, open for less than CIRCLE_MAX_GAP.
    street = left & ~np.isin(net.highway, ["service", "track", "construction"])
    key = np.array([f"{a}|{b}" for a, b in zip(net.highway, net.name, strict=True)], dtype=object)
    rows = np.flatnonzero(street)
    for _, own in pd.Series(rows).groupby(key[rows]):
        own = own.to_numpy()
        if net.length[own].sum() < 50:
            continue
        nodes, times = np.unique(net.node[own], return_counts=True)
        tips = shapely.points(net.point[nodes[times == 1]])
        closing = np.array([], dtype=object)
        if len(tips) > 1:
            a, b = shapely.STRtree(tips).query(tips, predicate="dwithin", distance=CIRCLE_MAX_GAP)
            xy = shapely.get_coordinates(tips)
            if (a < b).any():
                closing = shapely.linestrings(np.stack([xy[a[a < b]], xy[b[a < b]]], axis=1))
        for face in shapely.get_parts(
            shapely.polygonize(shapely.get_parts(shapely.unary_union(np.r_[line[own], closing])))
        ):
            face = shapely.Polygon(face.exterior)
            if (
                4 * np.pi * face.area / face.length**2 > CIRCLE_ROUNDNESS
                and 8 <= face.length / 2 / np.pi <= RING_MAX_RADIUS
                and not any(
                    f.intersects(face) and f.symmetric_difference(face).area < 0.1 * face.area
                    for f in found
                )
            ):
                found.append(face)
    may = street | (road & (net.highway == "service"))
    for face in found:
        near = net.touching(face.exterior, may)
        own = near[shapely.covered_by(line[near], face.exterior.buffer(0.3))]
        if len(own) and not np.isin(net.highway[own], ["service", "track"]).all():
            out.append((face, own, False))
    return out


def _sites(net: Lines) -> list[Site]:
    ground = net.ground & net.ok
    goes_on = set(net.node[net.on & net.ok & ~net.ground].ravel().tolist())
    points = shapely.STRtree(net.crossings)
    out = []
    for face, ring, tagged in circles(net):
        radius = np.sqrt(face.area / np.pi)
        inside = net.buildings[net.building_tree.query(face, predicate="intersects")]
        built = shapely.area(shapely.intersection(inside, face)).sum() if len(inside) else 0.0
        if built > 0.15 * face.area or radius > RING_MAX_RADIUS or not face.within(net.area):
            continue
        around = face.centroid.buffer(radius + 80)
        k = net.touching(around, ground)
        site = Site(
            face=face,
            radius=radius,
            tagged=tagged,
            rows=k,
            line=net.line[k],
            node=net.node[k],
            ring=np.isin(k, ring),
            road=(net.road & net.ok)[k],
            open=net.open[k],
            kept=net.on[k].copy(),
            crossing=(net.footway == "crossing")[k],
            forbidden=(net.foot == "no")[k],
            highway=net.highway[k],
            goes_on=goes_on,
            points=net.crossings[points.query(around, predicate="intersects")],
            buildings=net.buildings[net.building_tree.query(around, predicate="intersects")],
            reach=net.reach,
        )
        site.touching = k[site.road & shapely.dwithin(site.line, face, 1.0)]
        out.append(site)
    return out


# ── the arms ──────────────────────────────────────────────────────────────────
def _lanes(site: Site) -> list[tuple]:
    """The lanes that leave the ring, each followed straight for 60 m: line and rows."""
    line, node = site.line, site.node
    may = (
        site.road
        & ~site.ring
        & (~np.isin(site.highway, ["service", "track", "busway", "raceway"]) | site.kept)
    )
    at = defaultdict(list)
    for i in np.flatnonzero(may):
        for e in (0, 1):
            at[node[i, e]].append((i, e))
    ring = set(node[site.ring].ravel())
    out = []
    for n in ring:
        for i, e in at.get(n, []):
            if (
                node[i, 1 - e] in ring
                and line[i].length < 2 * np.pi * site.radius
                and site.face.buffer(1).covers(line[i])
            ):
                continue
            xy, rows, k, start = None, [], i, e
            while True:
                own = shapely.get_coordinates(line[k])
                own = own if start == 0 else own[::-1]
                xy = own if xy is None else np.vstack([xy, own[1:]])
                rows.append(k)
                m = node[k, 1 - start]
                if np.hypot(*np.diff(xy, axis=0).T).sum() >= 60 or m in ring:
                    break
                ahead, best = _unit(xy[-1] - xy[max(-3, -len(xy))]), None
                for j, f in at.get(m, []):
                    if j in rows:
                        continue
                    own = shapely.get_coordinates(line[j])
                    own = own if f == 0 else own[::-1]
                    straight = ahead @ _unit(own[1] - own[0])
                    if straight > 0.5 and (best is None or straight > best[0]):
                        best = (straight, j, f)
                if best is None:
                    break
                _, k, start = best
            out.append((shapely.LineString(xy), rows))
    return out


def _arms(site: Site) -> list[Arm]:
    """The lanes joined by street: the ones that share a row, or are less than 16 m apart 28 m from
    the ring."""
    lanes = _lanes(site)
    centre = np.array([site.face.centroid.x, site.face.centroid.y])
    out28 = [line.interpolate(min(28.0, line.length)) for line, _ in lanes]
    angle = [np.arctan2(p.y - centre[1], p.x - centre[0]) for p in out28]
    graph = nx.Graph()
    graph.add_nodes_from(range(len(lanes)))
    for a in range(len(lanes)):
        for b in range(a):
            apart = abs((angle[a] - angle[b] + np.pi) % (2 * np.pi) - np.pi)
            if apart < np.radians(50) and (
                set(lanes[a][1]) & set(lanes[b][1]) or out28[a].distance(out28[b]) < 16
            ):
                graph.add_edge(a, b)
    out = []
    for members in nx.connected_components(graph):
        members = sorted(members)
        p = np.mean([shapely.get_coordinates(out28[i])[0] for i in members], axis=0)
        out.append(
            Arm(
                lanes=[lanes[i] for i in members],
                rows=sorted({r for i in members for r in lanes[i][1]}),
                angle=np.arctan2(*(p - centre)[::-1]),
            )
        )
    return sorted(out, key=lambda arm: arm.angle)


def _alive(site: Site, arm: Arm, at: dict) -> tuple[bool, set]:
    """Whether an arm stays (a lane of the network gets 40 m from the ring, or meets other lines
    before), and its rows that lead to nothing."""
    node, kept, ring = site.node, site.kept, set(site.node[site.ring].ravel())
    mine, lead, dead = set(arm.rows), set(), set()
    for first in arm.rows:
        for e in (0, 1):
            if node[first, e] not in ring or not kept[first] or site.ring[first]:
                continue
            stack, seen, fine = [(first, node[first, e])], set(), False
            while stack:
                r, n = stack.pop()
                seen.add(r)
                end = 1 if node[r, 0] == n else 0
                n = node[r, end]
                if n in ring:
                    continue
                others = [k for k in at.get(n, []) if k not in seen and kept[k]]
                tip = shapely.get_point(site.line[r], 0 if node[r, 0] == n else -1)
                if (
                    site.face.distance(tip) >= 40
                    or n in site.goes_on
                    or any(k not in mine for k in others)
                ):
                    fine = True
                    break
                stack += [(k, n) for k in others]
            (lead if fine else dead).update(seen)
    return bool(lead), dead - lead


def _opens_at(site: Site, arm: Arm, at: dict) -> float:
    """A street of the network closed to walkers only at the mouth: how far from the ring it opens,
    if it leads somewhere from there; 0 otherwise."""
    best = 0.0
    for _, rows in arm.lanes:
        far, k = 0.0, 0
        while k < len(rows) and not site.kept[rows[k]] and site.forbidden[rows[k]]:
            far += site.line[rows[k]].length
            k += 1
        if not k or k == len(rows) or far > 30 or not site.kept[rows[k]]:
            continue
        r, before = rows[k], set(site.node[rows[k - 1]])
        joint = next((n for n in site.node[r] if n in before), None)
        seen, total = set(rows[: k + 1]), site.line[r].length
        stack = [n for n in site.node[r] if n != joint]
        while stack and total < 100:
            for j in at.get(stack.pop(), []):
                if j not in seen and site.kept[j] and not site.ring[j]:
                    seen.add(j)
                    total += site.line[j].length
                    stack += list(site.node[j])
        if total >= 40:
            best = max(best, far)
    return best


def _drawn(
    site: Site, arms: list[Arm], walkway: np.ndarray
) -> tuple[list[list[float]], np.ndarray]:
    """Where each arm is already crossed, in metres from the ring, and how far the sidewalks around
    stand from the nearest carriageway."""
    crossed: list[list[float]] = [[] for _ in arms]
    foot = site.line[walkway]
    if not len(foot):
        return crossed, np.zeros(0)
    tree = shapely.STRtree(foot)
    for arm, found in zip(arms, crossed, strict=True):
        for line in arm.lines:
            for k in tree.query(line, predicate="intersects"):
                for p in shapely.get_parts(shapely.intersection(line, foot[k])):
                    if p.geom_type != "Point":
                        continue
                    d = line.project(p)
                    if (
                        3 < d <= CROSSING_WITHIN
                        and abs(heading(line, d, 1.5) @ heading(foot[k], foot[k].project(p), 1.5))
                        < 0.64
                    ):
                        found.append(d)
    beside = foot[~site.crossing[walkway]]
    beside = shapely.difference(
        shapely.intersection(beside, site.face.buffer(22)), site.face.buffer(1)
    )
    beside = beside[shapely.length(beside) > 2]
    if not len(beside):
        return crossed, np.zeros(0)
    points = shapely.points(shapely.get_coordinates(shapely.segmentize(beside, 2.0)))
    far = shapely.distance(
        points, shapely.unary_union([site.face] + [line for arm in arms for line in arm.lines])
    )
    return crossed, far[(far > 2) & (far < 18)]


def _usual(sites: list[Site]) -> tuple[float, float]:
    """How far the sidewalks stand from the carriageways, and the crossings from the ring, at the
    roundabouts of the city."""
    widths, crossings = [], []
    for site in sites:
        crossed, beside = _drawn(site, _arms(site), ~site.road & site.open)
        widths += list(beside)
        crossings += [min(x) for x in crossed if x and min(x) <= 30]
    return (
        float(np.clip(np.median(widths), 3, 12)) if len(widths) > 30 else WIDTH_FALLBACK,
        float(np.median(crossings)) if len(crossings) > 10 else CROSSING_FALLBACK,
    )


# ── the way round ─────────────────────────────────────────────────────────────
def _outline(site: Site, parts: list):
    """The surface within the way round, smoothed, never inside a building."""
    area = shapely.unary_union(parts)
    if area.geom_type != "Polygon":
        area = max(area.geoms, key=lambda x: x.area)
    area = shapely.Polygon(area.exterior).buffer(8).buffer(-8)
    if len(site.buildings):
        walls = shapely.unary_union(site.buildings)
        if walls.intersects(area):
            free = area.difference(walls.buffer(1.0))
            free = area if free.is_empty else max(shapely.get_parts(free), key=lambda x: x.area)
            if free.contains(site.face.centroid):
                area = shapely.Polygon(free.exterior)
    return area.buffer(-1.5).buffer(3).buffer(-1.5).simplify(0.6)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """The runs of true samples round a circle: where each starts, and how many they are."""
    n = len(mask)
    first = int(np.flatnonzero(~mask)[0])
    turned, out, i = np.roll(mask, -first), [], 0
    while i < n:
        j = i
        while j < n and turned[j]:
            j += 1
        if j > i:
            out.append((i + first, j - i))
        i = max(j, i + 1)
    return out


def _without_short(mask: np.ndarray, least: int) -> np.ndarray:
    """``mask`` without the runs of fewer than ``least`` true samples."""
    if mask.all() or not mask.any():
        return mask
    out = mask.copy()
    for start, count in _runs(mask):
        if count < least:
            out[np.arange(start, start + count) % len(mask)] = False
    return out


def _way_round(site: Site, width: float, across: float, walkway: np.ndarray) -> Way:
    """The way round a roundabout, on the walkways in ``walkway`` (a mask) and on new pieces where
    there is none; never through a building or over a road that is not in the network."""
    line, node, face, road = site.line, site.node, site.face, site.road
    foot, foot_rows = line[walkway], np.flatnonzero(walkway)
    foot_tree = shapely.STRtree(foot) if len(foot) else None
    arms = _arms(site)
    at = defaultdict(list)
    for r in range(len(line)):
        for n in set(node[r]):
            at[n].append(r)
    crossed, beside = _drawn(site, arms, walkway)
    if len(beside) >= 15:
        width = float(np.clip(np.median(beside), 3, 12))
    nearest = [min(x) for x in crossed if x and min(x) <= 30]
    if nearest:
        across = float(np.median(nearest))
    parts = [face.buffer(width)]
    for arm, drawn in zip(arms, crossed, strict=True):
        arm.alive, arm.dead = _alive(site, arm, at)
        far = min(across, 0.6 * max(x.length for x in arm.lines))
        opens = 0.0 if arm.alive else _opens_at(site, arm, at)
        if opens:
            arm.alive, arm.dead, far = True, set(), opens + 1.0
        marked = [
            x
            for x in (
                own.project(p) for own in arm.lines for p in site.points if own.distance(p) <= 1.0
            )
            if max(3.0, opens) < x <= POINT_WITHIN
        ]
        far = min(drawn) if drawn else min(marked) if marked else far
        arm.drawn = bool(drawn)
        parts += [
            substring(x, 0, min(far, x.length)).buffer(width, cap_style="flat") for x in arm.lines
        ]
    walls = shapely.unary_union(site.buildings).buffer(-0.5) if len(site.buildings) else None
    if walls is not None:
        shapely.prepare(walls)
    area = _outline(site, parts)
    outline = area.exterior
    n = max(int(outline.length / STEP), 12)
    points = np.array(
        [outline.interpolate(x) for x in np.arange(n) * outline.length / n], dtype=object
    )
    xy = shapely.get_coordinates(points)
    along = np.roll(xy, -1, 0) - np.roll(xy, 1, 0)
    along /= np.maximum(np.hypot(*along.T), 1e-9)[:, None]

    # Over an arm that is not in the network no crossing is invented.
    alive = [x for arm in arms if arm.alive for x in arm.lines]
    dead = [x for arm in arms if not arm.alive for x in arm.lines]
    to_dead = shapely.distance(points, _union(dead))
    barred = (to_dead < width - 0.4) & (to_dead <= shapely.distance(points, _union(alive)))

    # Where a drawn walkway runs along the outline, that is the way.
    roads = _union(list(line[road & ~site.ring]))
    covered, touch, by = np.zeros(n, dtype=bool), np.full(n, None, dtype=object), np.full(n, -1)
    if foot_tree is not None:
        i, k = foot_tree.query(points, predicate="dwithin", distance=DRAWN_WITHIN)
        link = shapely.shortest_line(points[i], foot[k])
        q, far = shapely.get_point(link, -1), shapely.length(link)
        fine = np.array(
            [
                abs(along[a] @ heading(foot[b], foot[b].project(c), 1.5)) > 0.77
                for a, b, c in zip(i, k, q, strict=True)
            ],
            dtype=bool,
        )
        fine &= ~shapely.covered_by(q, face.buffer(0.5))
        fine &= ~shapely.crosses(link, roads) | (far < 1)
        if walls is not None:
            fine &= ~shapely.intersects(link, walls)
        # Past the last end of a drawn line the outline is not covered: a piece is missing there.
        v = shapely.get_coordinates(q) - xy[i]
        for j in np.flatnonzero(fine & (far > 1.5)):
            own = foot[k[j]]
            at_end = any(q[j].distance(shapely.get_point(own, e)) < 0.1 for e in (0, -1))
            if at_end and abs(v[j] @ along[i[j]]) / far[j] > 0.5:
                fine[j] = False
        for j in np.argsort(-far):
            if fine[j]:
                covered[i[j]], touch[i[j]], by[i[j]] = True, link[j], k[j]
    # A road of the network with no crossing drawn: the piece is needed there.
    uncrossed = [x for arm in arms if arm.alive and not arm.drawn for x in arm.lines]
    needed = np.zeros(n, dtype=bool)
    if uncrossed:
        needed = (shapely.distance(points, _union(uncrossed)) < width - 0.4) & ~barred
    covered &= ~needed
    covered = ~_without_short(~covered & ~barred, 5) & ~barred
    covered = _without_short(covered, 6) & ~needed
    used = (
        np.unique(foot_rows[by[covered & (by >= 0)]]) if foot_tree is not None else np.zeros(0, int)
    )
    missing = ~covered & ~barred
    new = _new_pieces(
        site,
        arms,
        foot,
        foot_rows,
        foot_tree,
        walls,
        roads,
        outline,
        points,
        xy,
        missing,
        touch,
        by,
    )
    return _fit(site, arms, foot, walkway, area, outline, width, walls, new, used)


def _new_pieces(
    site: Site,
    arms: list[Arm],
    foot,
    foot_rows,
    foot_tree,
    walls,
    roads,
    outline,
    points,
    xy,
    missing,
    touch,
    by,
) -> list:
    """The pieces of the outline to be drawn, each tied to the drawn lines at its ends."""
    n = len(points)
    if missing.all():
        return [shapely.LineString(np.vstack([xy, xy[:1]]))]
    house_tree = shapely.STRtree(site.buildings) if len(site.buildings) else None
    crossed = [x for arm in arms if arm.alive for x in arm.lines]
    walkways = None

    def before_houses(piece) -> bool:
        """It runs in front of houses, with no walkway in between: that side needs a line."""
        if house_tree is None or not site.reach or piece.length < site.reach:
            return False
        q = shapely.line_interpolate_point(piece, np.arange(2.5, piece.length, 5.0))
        i, k = house_tree.query_nearest(q, max_distance=site.reach, all_matches=False)
        fine = np.zeros(len(q), dtype=bool)
        fine[i] = True
        if foot_tree is not None and len(i):
            a, _ = foot_tree.query(
                shapely.shortest_line(q[i], site.buildings[k]), predicate="intersects"
            )
            fine[i[np.unique(a)]] = False
        return fine.mean() >= 0.7

    def drawn_beside(idx: np.ndarray, side: int) -> int:
        """The drawn line a piece goes on from: at the point next to its start (``side`` 0) or end
        (1), else, where the line stops at a corner of the outline, at its first points."""
        q = (idx[0] - 1) % n if side == 0 else (idx[-1] + 1) % n
        found = [by[j] for j in (q, *(idx[:4] if side == 0 else idx[::-1][:4])) if by[j] >= 0]
        return int(found[0]) if found else -1

    def tied(idx: np.ndarray, side: int):
        """Where a piece leaves the outline to touch the drawn line beyond its start (``side`` 0) or
        end (1): the point, in its last 20 m, that makes the shortest way."""
        m = len(idx)
        q = (idx[0] - 1) % n if side == 0 else (idx[-1] + 1) % n
        drawn = drawn_beside(idx, side)
        if drawn < 0:
            return None
        best = None
        for u in range(min(m, 20)):
            j = u if side == 0 else m - 1 - u
            link = shapely.shortest_line(points[idx[j]], foot[drawn])
            if (
                link.length > DRAWN_WITHIN + 6
                or (walls is not None and link.intersects(walls))
                or (link.length > 1 and link.crosses(roads))
            ):
                continue
            cost = 1.4 * link.length - u * STEP * outline.length / n
            if best is None or cost < best[0]:
                best = (cost, j, [tuple(shapely.get_coordinates(link)[-1])])
        if (
            best is None
            and touch[q] is not None
            and touch[q].length > 0.05
            and not (walls is not None and touch[q].intersects(walls))
        ):
            # A building in between: along the outline.
            best = (
                0.0,
                0 if side == 0 else m - 1,
                [tuple(shapely.get_coordinates(touch[q])[-1]), tuple(xy[q])],
            )
        return best

    out = []
    for start, m in _runs(missing):
        idx = np.arange(start, start + m) % n
        first, last = tied(idx, 0), tied(idx, 1)
        i0, i1 = first[1] if first else 0, last[1] if last else m - 1
        if i1 < i0:
            i0 = i1
        xy_ = ([*first[2]] if first else []) + [tuple(p) for p in xy[idx[i0 : i1 + 1]]]
        xy_ += last[2][::-1] if last else []
        if len(xy_) < 2:
            continue
        piece = shapely.LineString(shapely.get_coordinates(shapely.LineString(xy_).simplify(1.0)))
        met = [
            piece.project(p)
            for road in crossed
            for p in shapely.get_parts(shapely.intersection(piece, road))
            if p.geom_type == "Point"
        ]
        a = 0.0 if first else min(met) if met else None
        b = piece.length if last else max(met) if met else None
        houses = before_houses(piece)
        if houses:  # its ends are joined in the next steps
            a, b = 0.0 if a is None else a, piece.length if b is None else b
        if a is None or b is None or b - a < 0.5:
            continue
        if not houses and first and last and not met:
            p, q = shapely.Point(piece.coords[0]), shapely.Point(piece.coords[-1])
            before, after = drawn_beside(idx, 0), drawn_beside(idx, 1)
            if before >= 0 and after >= 0:
                if walkways is None:
                    walkways = nx.Graph()
                    for k in foot_rows:
                        ends = site.node[k]
                        known = walkways.get_edge_data(*ends, {"w": np.inf})["w"]
                        walkways.add_edge(*ends, w=min(site.line[k].length, known))
                ra, rb = foot_rows[before], foot_rows[after]
                ways = []
                for i in (0, 1):
                    for j in (0, 1):
                        if nx.has_path(walkways, site.node[ra, i], site.node[rb, j]):
                            da, db = site.line[ra].project(p), site.line[rb].project(q)
                            ways.append(
                                (da if i == 0 else site.line[ra].length - da)
                                + (db if j == 0 else site.line[rb].length - db)
                                + nx.dijkstra_path_length(
                                    walkways, site.node[ra, i], site.node[rb, j], weight="w"
                                )
                            )
                if ways and min(ways) < 2 * piece.length + 10:
                    continue
            # It leaves and comes back to the same drawn line, and touches no road.
            if foot_tree is not None and any(
                foot[j].distance(q) < 0.1
                and abs(foot[j].project(p) - foot[j].project(q)) < 1.5 * piece.length + 10
                for j in foot_tree.query(p, predicate="dwithin", distance=0.1)
            ):
                continue
        out.append(substring(piece, a, b))
    return [x for x in out if x.length > 0.5]


def _fit(
    site: Site,
    arms: list[Arm],
    foot,
    walkway,
    area,
    outline,
    width,
    walls,
    new: list,
    used: np.ndarray,
) -> Way:
    """The ring and the mouths go, the roads that stay stop at the way round, and the walkways that
    reached the ring are joined to it."""
    line, node, face, kept, road = site.line, site.node, site.face, site.kept, site.road
    gone = np.zeros(len(line), dtype=bool)
    gone[[r for arm in arms for r in arm.dead]] = True
    of_arms = {r for arm in arms for _, rows in arm.lanes for r in rows}
    others = np.array([i not in of_arms for i in range(len(line))])
    gone |= road & kept & (site.ring | (others & shapely.covered_by(line, area.buffer(0.05))))
    round_ = np.array([*new, *foot], dtype=object)
    tree = shapely.STRtree(round_) if len(round_) else None
    shorter, joints = {}, []
    for arm in arms:
        for lane, rows in arm.lanes:
            if not any(kept[r] for r in rows):
                continue
            a = np.arange(0, lane.length, 1.0)
            outside = ~shapely.covers(area, shapely.line_interpolate_point(lane, a))
            stop = a[np.argmax(outside)] if outside.any() else lane.length
            if tree is not None and arm.alive:
                # The road ends where it meets the way round: the new piece or the drawn crossing.
                met = [
                    lane.project(p)
                    for k in tree.query(lane, predicate="intersects")
                    for p in shapely.get_parts(shapely.intersection(lane, round_[k]))
                    if p.geom_type == "Point"
                ]
                met = [x for x in met if 2 < x < stop + 20]
                if met:
                    stop = min(met, key=lambda x: abs(x - stop))
                else:
                    p = lane.interpolate(stop)
                    link = shapely.shortest_line(p, round_[tree.nearest(p)])
                    if 0.05 < link.length <= 10:
                        joints.append(link)
            far = 0.0
            for r in rows:
                own = line[r].length
                outwards = (
                    np.hypot(*np.subtract(line[r].coords[0], lane.interpolate(far).coords[0])) < 0.1
                )
                if kept[r] and far + own <= stop + 0.3:
                    gone[r] = True
                elif kept[r] and far < stop - 0.05 and not gone[r]:
                    rest = (
                        substring(line[r], stop - far, own)
                        if outwards
                        else substring(line[r], 0, own - (stop - far))
                    )
                    if rest.geom_type == "LineString":
                        shorter[int(r)] = shapely.MultiLineString([rest])
                if far + own > stop:
                    break
                far += own
    shorter = {r: rest for r, rest in shorter.items() if not gone[r]}
    new = new + joints
    out = np.flatnonzero(gone & kept)
    lost = set(node[out].ravel())
    left = ~np.isin(np.arange(len(line)), out) & (walkway | (road & kept))
    ends = np.bincount(node[left].ravel(), minlength=node.max() + 1)
    goal = shapely.unary_union([*new, *foot]) if new or len(foot) else None
    centre = np.array(face.centroid.coords[0])
    feet = np.flatnonzero(walkway)
    for k in feet:
        for e in (0, 1):
            n = node[k, e]
            if n not in lost or ends[n] != 1 or line[k].length <= 1 or goal is None:
                continue
            if not shapely.covered_by(line[k], face.buffer(1)):
                met = [
                    line[k].project(q)
                    for x in new
                    for q in shapely.get_parts(shapely.intersection(line[k], x))
                    if q.geom_type == "Point"
                ]
                if met:
                    rest = (
                        substring(line[k], min(met), line[k].length)
                        if e == 0
                        else substring(line[k], 0, max(met))
                    )
                    if rest.geom_type == "LineString":
                        shorter[int(k)] = shapely.MultiLineString([rest])
                    continue
            p = shapely.get_point(line[k], 0 if e == 0 else -1)
            u = heading(line[k], 0 if e == 0 else line[k].length, 1.5) * (-1 if e == 0 else 1)
            xy = np.array(p.coords[0])
            hit = shapely.intersection(
                shapely.LineString([xy + u * 0.2, xy + u * (width + 20)]), goal
            )
            if u @ (xy - centre) < 0:
                # It comes from outside: not across the roundabout, to the way round beside it.
                others = [
                    x for x in new + [line[j] for j in feet if j != k] if x.distance(p) <= width + 4
                ]
                hit = shapely.unary_union(others) if others else shapely.LineString()
            if not hit.is_empty:
                link = shapely.shortest_line(p, hit)
                if link.length > 0.3 and not (walls is not None and link.intersects(walls)):
                    new.append(link)
    return Way(
        gone=out.astype(int),
        new=[x for x in new if x.length > 0.5],
        shorter=shorter,
        outline=outline,
        area=area,
        arms=arms,
        used=used,
    )


# ── which sides stay ──────────────────────────────────────────────────────────
@dataclass
class Lane:
    """A lane that reaches the way round. ``street``, its arm, or its own row for a road that is no
    arm (``side_road``); ``closed``, a mouth forbidden to walkers; ``paved``, what the tags say of
    its sidewalks past the mouth."""

    street: tuple
    line: object
    rows: list
    alive: bool
    closed: bool
    paved: str
    side_road: int = -1


def _lanes_met(net: Lines, site: Site, way: Way) -> list[Lane]:
    paved = net.paved[site.rows]
    out = []
    for k, arm in enumerate(way.arms):
        for line, rows in arm.lanes:
            far, closed = 0.0, False
            for r in rows:
                closed |= bool(far < 25 and site.forbidden[r])
                far += site.line[r].length
            said = [paved[r] for r in rows if not site.forbidden[r]]
            out.append(
                Lane(
                    ("arm", k),
                    line,
                    list(rows),
                    arm.alive and any(site.kept[r] for r in rows),
                    closed,
                    "yes" if "yes" in said else "no" if said and set(said) == {"no"} else "",
                )
            )
    mine, new = {r for lane in out for r in lane.rows}, shapely.union_all(way.new)
    for r in np.flatnonzero(site.road & site.kept & ~site.ring):
        if r not in mine and site.line[r].distance(new) < 0.3:
            out.append(Lane(("road", int(r)), site.line[r], [], True, False, paved[r], int(r)))
    return out


def _sides(piece, lanes: list[Lane]) -> list:
    """A new piece parted where it meets the lanes; a closed one starts from a lane."""

    def met(line) -> list[float]:
        return sorted(
            {
                round(line.project(p), 2)
                for lane in lanes
                for p in shapely.get_parts(shapely.intersection(line, lane.line))
                if p.geom_type == "Point"
            }
        )

    at = met(piece)
    if piece.is_ring and at:
        if at[0] > 0.05:
            piece = shapely.LineString(
                np.vstack(
                    [
                        shapely.get_coordinates(substring(piece, at[0], piece.length)),
                        shapely.get_coordinates(substring(piece, 0, at[0]))[1:],
                    ]
                )
            )
        at = met(piece)
    bounds = [0.0] + [x for x in at if 0.3 < x < piece.length - 0.3] + [piece.length]
    bounds = [x for i, x in enumerate(bounds) if i == 0 or x - bounds[i - 1] > 0.3]
    bounds[-1] = piece.length
    return [substring(piece, a, b) for a, b in zip(bounds, bounds[1:], strict=False)]


def _choose_sides(net: Lines, site: Site, way: Way) -> tuple[list, set]:
    """Of the pieces added round a roundabout leaves only the sides that are there for a reason
    (``docs/osm_manual.md``, section 6.1), as straight as they can be. A side joins two streets; a
    mouth, two lanes of one. Returns the points where a street stops on purpose (no link starts
    there), and the rows to leave alone even if they end in nothing."""
    if not way.new:
        return [], set()
    line, reach, buildings = site.line, site.reach, site.buildings
    lanes = _lanes_met(net, site, way)
    mine = {r for lane in lanes for r in lane.rows}
    gone = set(way.gone.tolist())
    number = np.arange(len(line))
    foot = line[~site.road & (site.kept | np.isin(number, way.used))]
    foot_tree = shapely.STRtree(foot) if len(foot) else None
    around = np.r_[foot, line[site.road & site.kept & ~site.ring]]
    around = _lines_in(shapely.difference(around, way.area.buffer(-0.1)))
    around = [x for x in around if x.length > 0.1]
    around_tree = shapely.STRtree(around) if around else None
    near = way.area.buffer(1)
    open_ = line[
        [
            r
            for r in np.flatnonzero(site.road & site.open & ~site.forbidden & ~site.ring)
            if r not in mine and near.intersects(line[r])
        ]
    ]
    open_tree = shapely.STRtree(open_) if len(open_) else None
    house_tree = shapely.STRtree(buildings) if len(buildings) else None
    faces = (
        shapely.get_parts(
            shapely.polygonize(
                shapely.get_parts(shapely.unary_union([*around, way.outline], grid_size=0.05))
            )
        )
        if around
        else []
    )
    inner = way.area.buffer(-0.5)

    sides = [side for piece in way.new for side in _sides(piece, lanes)]
    ends = [[shapely.Point(s.coords[0]), shapely.Point(s.coords[-1])] for s in sides]

    def lane_at(p, side) -> int:
        """The lane an end of a side is on: where two run together, the one nearer to the side."""
        found = [k for k, lane in enumerate(lanes) if lane.line.distance(p) < 0.4]
        return (
            min(
                found,
                key=lambda k: (
                    lanes[k].line.interpolate(min(6.0, lanes[k].line.length)).distance(side)
                ),
            )
            if found
            else -1
        )

    on_lane = [[lane_at(p, s) for p in own] for s, own in zip(sides, ends, strict=True)]

    def in_network(k: int, p) -> bool:
        lane = lanes[k]
        return lane.side_road >= 0 or bool(
            site.kept[min(lane.rows, key=lambda r: line[r].distance(p))]
        )

    def on_foot(p) -> bool:
        return (
            foot_tree is not None and len(foot_tree.query(p, predicate="dwithin", distance=0.4)) > 0
        )

    def stays(side, own: list, joined: list[int]) -> tuple[bool, str]:
        n = max(3, int(side.length // 4))
        houses, beside = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
        for i in range(n):
            p = side.interpolate((i + 0.5) / n, normalized=True)
            if house_tree is not None:
                j = house_tree.query_nearest(p, max_distance=reach, all_matches=False)
                if len(j):
                    link = shapely.shortest_line(p, buildings[j[0]])
                    houses[i] = around_tree is None or not len(
                        around_tree.query(link, predicate="intersects")
                    )
            if open_tree is not None:
                u = heading(side, side.project(p))
                beside[i] = any(
                    abs(u @ heading(open_[j], open_[j].project(p))) > 0.7
                    for j in open_tree.query(p, predicate="dwithin", distance=12.0)
                )
        met = [lanes[k] for k in joined if k >= 0]
        if houses.mean() >= 0.5:
            return True, "houses"
        if side.length <= 2 * reach and all(
            any(z.distance(p) <= 4 for z in site.points) for p in own
        ):
            return True, "crossings"
        if side.length <= reach and not any(lane.paved == "no" or lane.closed for lane in met):
            return True, "short"
        if only_green(side, own, joined):
            return False, "road beside"
        if beside.mean() >= 0.5:
            return True, "open road"
        said = {lane.paved for lane in met}
        if any(lane.paved == "no" and lane.side_road < 0 for lane in met) and "yes" not in said:
            return False, "no sidewalk"
        if any(lane.closed for lane in met):
            return False, "closed"
        if not site.tagged and "yes" not in said:
            return False, "no evidence"
        return True, ""

    def only_green(side, own: list, joined: list[int]) -> bool:
        """A road or walkway of the network already runs beside, with only green in between."""
        middle, u = side.interpolate(0.5, normalized=True), heading(side, side.length / 2)
        face = None
        for s in (1, -1):
            p = shapely.Point(middle.x - s * u[1] * 2, middle.y + s * u[0] * 2)
            if not inner.contains(p):
                face = next((f for f in faces if f.contains(p)), face)
        if face is None or not all(k >= 0 or on_foot(p) for k, p in zip(joined, own, strict=True)):
            return False
        corners = [shapely.Point(p) for p in face.exterior.coords]
        if (
            shapely.hausdorff_distance(shapely.LineString(corners), side) > 2.5 * reach
            or max(p.distance(side) for p in corners) > 2.5 * reach
        ):
            return False
        built = (
            buildings[house_tree.query(face, predicate="intersects")]
            if house_tree is not None
            else []
        )
        return not len(built) or bool(
            shapely.area(shapely.intersection(built, face)).sum() <= 0.05 * face.area
        )

    mouth = [a >= 0 and b >= 0 and lanes[a].street == lanes[b].street for a, b in on_lane]
    joint = [s.length <= 10.5 and min(k) < 0 for s, k in zip(sides, on_lane, strict=True)]
    verdict = [
        (True, "") if m or j else stays(s, own, k)
        for s, own, k, m, j in zip(sides, ends, on_lane, mouth, joint, strict=True)
    ]
    stay = np.array([v[0] for v in verdict], dtype=bool)
    if stay.all() and not any(mouth):
        _straighten(site, way, sides, stay, lanes)
        return [], set()

    def reached(lane: Lane, by: list) -> bool:
        return any(s.distance(lane.line) < 0.4 for s in by)

    # A street that goes on at the other side of the same node of the ring stays whole, where the
    # sides beside it are gone.
    whole: list[int] = []
    real = [sides[i] for i in np.flatnonzero(stay) if verdict[i][1] != "short" and not joint[i]]
    if not stay.all():
        whole = _whole_streets(site, lanes, real, reached, gone)
        for i in np.flatnonzero(stay):
            if any(k in whole for k in on_lane[i]):
                stay[i], verdict[i] = False, (False, "whole street")
    # A mouth, or a side that ends on a lane out of the network, needs the way to go on from there.
    while True:
        now = stay.copy()
        for i in np.flatnonzero(stay):
            foot_there = [on_foot(p) for p in ends[i]]
            goes_on = [
                any(j != i and stay[j] and sides[j].distance(p) < 0.4 for j in range(len(sides)))
                for p in ends[i]
            ]
            fine = [a or b for a, b in zip(foot_there, goes_on, strict=True)]
            if mouth[i] and not joint[i]:
                now[i] = all(fine)
            else:
                road_there = [
                    k >= 0 and in_network(k, p) for k, p in zip(on_lane[i], ends[i], strict=True)
                ]
                now[i] = all(a or b for a, b in zip(fine, road_there, strict=True)) or (
                    sides[i].length > reach and not any(foot_there)
                )
        if (now == stay).all():
            break
        stay = now
    if stay.all():
        _straighten(site, way, sides, stay, lanes)
        return [], set()
    site.left_out = [(sides[i], verdict[i][1] or "mouth") for i in np.flatnonzero(~stay)]
    kept = [sides[i] for i in np.flatnonzero(stay)]
    # A side that ends a step from the road is joined to it.
    stopped = [
        p
        for i in np.flatnonzero(~stay)
        for p, k in zip(ends[i], on_lane[i], strict=True)
        if k >= 0
        and in_network(k, p)
        and k not in whole
        and not any(s.distance(p) < 2.0 for s in kept)
    ]
    for k in whole:
        for r in lanes[k].rows:
            gone.discard(r)
            way.shorter.pop(int(r), None)
    # Of the two lanes of one street, if one gets to the way round the other stays too.
    hold = set()
    fit = lambda lane: lane.alive and not lane.closed  # noqa: E731
    for k, lane in enumerate(lanes):
        own = [x for j, x in enumerate(lanes) if x.street == lane.street]
        if (
            fit(lane)
            and not reached(lane, kept)
            and any(
                x is not lanes[k] and set(x.rows) & set(lane.rows) and fit(x) and reached(x, kept)
                for x in own
            )
        ):
            hold |= {int(site.rows[r]) for x in own for r in x.rows}
    way.gone = np.array(sorted(gone), dtype=int)
    _straighten(site, way, sides, stay, lanes)
    return stopped, hold


def _whole_streets(site: Site, lanes: list[Lane], real: list, reached, gone: set) -> list[int]:
    """The lanes of the streets that go straight through where the sides beside them are gone: over
    a node of the ring, or past the roundabout without entering it."""
    out: list[int] = []
    at = defaultdict(list)
    for k, lane in enumerate(lanes):
        if lane.alive and not lane.closed and lane.side_road < 0 and not reached(lane, real):
            at[shapely.get_point(lane.line, 0).wkb].append(k)
    for own in at.values():
        out += [
            k
            for k in own
            if any(
                lanes[k].street != lanes[j].street
                and abs(heading(lanes[k].line, 0.0) @ heading(lanes[j].line, 0.0)) > 0.866
                for j in own
                if j != k
            )
        ]
    of_arms = {r for lane in lanes for r in lane.rows}
    graph = nx.Graph(
        [
            (*site.node[r], {"row": int(r)})
            for r in gone
            if site.road[r] and not site.ring[r] and not site.forbidden[r] and r not in of_arms
        ]
    )
    side_roads = [
        k for k, lane in enumerate(lanes) if lane.side_road >= 0 and not reached(lane, real)
    ]
    for a in side_roads:
        for b in side_roads:
            if a >= b:
                continue
            node_a, node_b = (site.node[lanes[k].side_road] for k in (a, b))
            pair = next(
                (
                    (m, n)
                    for m in node_a
                    if m in graph
                    for n in node_b
                    if n in graph and nx.has_path(graph, m, n)
                ),
                None,
            )
            if pair is not None:
                way = nx.shortest_path(graph, *pair)
                rows = [graph[u][v]["row"] for u, v in zip(way, way[1:], strict=False)]
            elif set(node_a) & set(node_b):
                rows = []
            else:
                continue
            line_a, line_b = lanes[a].line, lanes[b].line
            if abs(heading(line_a, line_a.length / 2) @ heading(line_b, line_b.length / 2)) > 0.866:
                out += [a, b]
                for k in (a, b):
                    lanes[k].rows += [lanes[k].side_road, *rows]
    return out


def _straighten(site: Site, way: Way, sides: list, stay: np.ndarray, lanes: list[Lane]) -> None:
    """Every side that stays, with its ends where they are, as straight as it can be: never into a
    building, nor more than 2 m nearer to the carriageways than it was."""
    walls = shapely.unary_union(site.buildings).buffer(-0.3) if len(site.buildings) else None
    roads = shapely.unary_union([site.face] + [lane.line for lane in lanes])

    def clear(side) -> float:
        points = shapely.line_interpolate_point(side, np.linspace(0.2, 0.8, 13), normalized=True)
        return shapely.distance(points, roads).min()

    out = []
    for i in np.flatnonzero(stay):
        side = sides[i]
        for tolerance in (3.0, 2.0, 1.0):
            straight = side.simplify(tolerance)
            if (
                straight.length > 0.3
                and (walls is None or not straight.intersects(walls) or side.intersects(walls))
                and clear(straight) >= clear(side) - 2.0
            ):
                side = straight
                break
        out.append(side)
    way.new = _lines_in(shapely.line_merge(shapely.union_all(out))) if out else []


# ── the step ──────────────────────────────────────────────────────────────────
def _spare_lines(net: Lines) -> np.ndarray:
    """The walkways and cycleways of OSM left out of the network and open to walkers: they may
    close a way round."""
    return (
        net.ok
        & ~net.on
        & ~net.road
        & net.ground
        & np.isin(net.highway, ["cycleway", "footway", "path", "pedestrian"])
        & ~np.isin(net.foot, ["no", "private"])
        & ~np.isin(net.access, ["no", "private"])
    )


def _not_doubled(net: Lines, rows: np.ndarray, walkway: np.ndarray) -> np.ndarray:
    """Which of the spare lines have no walkway beside them over half of their length; the short
    ones between two nodes always count."""
    out = np.zeros(len(rows), dtype=bool)
    for x, i in enumerate(rows):
        if net.length[i] <= net.reach:
            out[x] = True
            continue
        n = max(1, int(net.length[i] // 5))
        k = 0
        for y in range(n):
            at = (y + 0.5) / n * net.length[i]
            p, u = net.line[i].interpolate(at), heading(net.line[i], at)
            k += any(_at_the_side(p, u, net.line[j]) for j in net.near(p, net.reach, walkway))
        out[x] = k / n <= 0.5
    return out


def _at_the_side(p, u: np.ndarray, line) -> bool:
    """``line`` runs parallel beside the point, and is not the same path carried on."""
    along = line.project(p)
    q = line.interpolate(along)
    w = np.array([q.x - p.x, q.y - p.y])
    far = np.hypot(*w)
    return far > 0.05 and abs(u @ w) <= 0.7 * far and abs(u @ heading(line, along)) > 0.94


def _ring_face(lines, face, limit: float):
    """The surface closed by ``lines`` around the roundabout, if there is one."""
    if not len(lines):
        return None
    faces = np.array(
        shapely.get_parts(
            shapely.polygonize(shapely.get_parts(shapely.unary_union(lines, grid_size=0.05)))
        ),
        dtype=object,
    )
    if len(faces):
        faces = faces[shapely.area(shapely.intersection(faces, face)) > 1]
    if not len(faces):
        return None
    out = shapely.unary_union(faces)
    out = out if out.geom_type == "Polygon" else max(out.geoms, key=lambda x: x.area)
    out = shapely.Polygon(out.exterior)
    return out if out.buffer(1).covers(face) and out.area <= limit else None


def close_rings(net: Lines, sites: list[Site], but: set[int] = frozenset()) -> set[int]:
    """Inside a closed ring of walkways around a roundabout no road stays. If a piece of the ring is
    missing it is closed, in this order, by: a line of OSM left out (no longer than
    :data:`CLOSING_MAX_LENGTH`, unless it is a cycleway on the outer side); a road that is no arm;
    round a circle without the tag, one piece of it, that stays. Returns the ones that are closed."""
    on, road = net.on & net.ok, net.road
    walkway = on & ~road & net.ground
    spare = _spare_lines(net)
    outer = net.outer_cycleway | net.by_outer_cycleway
    out, back, done = set(), set(), set()
    none = np.zeros(0, dtype=int)
    for k, site in enumerate(sites):
        if k in but or not on[site.touching].any():
            continue
        limit = np.pi * (site.radius + 60) ** 2
        around = site.face.centroid.buffer(site.radius + 80)
        walked = net.touching(around, walkway)

        def closed(more, roads, site=site, limit=limit, walked=walked):
            face = _ring_face(
                np.r_[net.line[walked], net.line[more], net.line[roads]], site.face, limit
            )
            if face is None:
                return None
            if len(site.buildings) and (
                shapely.area(shapely.intersection(site.buildings, face)).sum() > 0.15 * face.area
            ):
                return None
            edge = face.exterior
            if len(roads) and (
                shapely.length(
                    shapely.intersection(edge, shapely.union_all(net.line[roads]).buffer(0.2))
                )
                > 0.4 * edge.length
            ):
                return None
            used = more[shapely.covered_by(net.line[more], edge.buffer(0.2))] if len(more) else more
            if len(used):
                mask = np.zeros(len(net.line), dtype=bool)
                mask[used] = True
                part = net.parts(mask)[net.node[used, 0]]
                if np.bincount(part, net.length[used] * ~outer[used]).max() > CLOSING_MAX_LENGTH:
                    return None
            return face, used, len(roads) > 0

        found, more = closed(none, none), none
        if found is None:
            more = net.touching(around, spare)
            more = more[_not_doubled(net, more, walkway)]
            found = closed(more, none) if len(more) else None
        if found is None:
            roads = np.setdiff1d(net.touching(around, on & road & net.ground), site.touching)
            found = closed(more, roads) if len(roads) else None
        if found is None and not site.tagged:
            alive = site.touching[on[site.touching]]
            alive = alive[net.deck[alive] == LEVEL_GROUND]
            ring = site.rows[site.ring]
            arms = np.setdiff1d(alive, ring)
            for i in sorted(alive, key=lambda i: net.length[i]):
                found = closed(more, np.r_[arms, i] if i in ring else np.array([i]))
                if found is not None:
                    break
        if found is None:
            continue
        face, used, with_road = found
        inside = net.touching(face, on & road & net.ground)
        inside = inside[shapely.covered_by(net.line[inside], face.buffer(0.05))]
        if with_road:
            inside = inside[~shapely.covered_by(net.line[inside], face.exterior.buffer(0.2))]
        site.way_round = face.exterior
        out |= set(inside.tolist())
        back |= set(used.tolist())
        done.add(k)
    net.take_out(out, "in_ring")
    net.put_back(back, "closes_ring")
    return done


def _empty_side(site: Site, lines: np.ndarray) -> np.ndarray:
    """The directions round the roundabout, every 5 degrees, with no line within 30 m (over 30
    degrees or more)."""
    centre, angle = site.face.centroid, np.radians(np.arange(0, 360, 5))
    u = np.column_stack([np.cos(angle), np.sin(angle)])
    xy = np.array([centre.x, centre.y])
    rays = shapely.linestrings(
        np.stack([xy + u * (site.radius + 1), xy + u * (site.radius + 30)], axis=1)
    )
    empty = np.ones(72, dtype=bool)
    if len(lines):
        empty[np.unique(shapely.STRtree(lines).query(rays, predicate="intersects")[0])] = False
    return _without_short(empty, 6)


def _side_streets(net: Lines, site: Site, on: np.ndarray, alive: np.ndarray) -> list[list[int]]:
    """The removed roads open to walkers, ``service`` too, that lead from the ring straight to the
    network within 200 m."""
    may = (
        net.ok
        & net.road
        & net.ground
        & ~on
        & (net.foot != "no")
        & ~np.isin(net.access, ["no", "private"])
        & ~np.isin(net.highway, _CLOSED)
        & (net.tunnel != "yes")
        & ~np.isin(net.junction, ROUNDABOUT_TAGS)
    )
    ring, out = set(net.node[site.rows[site.ring]].ravel().tolist()), []
    for n in ring:
        for i, e in net.at[n]:
            if not may[i]:
                continue
            rows, m, total = [i], int(net.node[i, 1 - e]), net.length[i]
            while not alive[m] and m not in ring and total < 200:
                ahead = [(j, f) for j, f in net.at[m] if may[j] and j not in rows]
                if len(ahead) != 1:
                    break
                j, f = ahead[0]
                rows.append(j)
                total += net.length[j]
                m = int(net.node[j, 1 - f])
            if alive[m] and m not in ring:
                out.append(rows)
    return out


def _parts_a_place(site: Site, way: Way, walkway: np.ndarray, within: float) -> bool:
    """The way round does not join again the arms that the roundabout joined."""
    zone = site.face.buffer(45)
    line, gone = site.line, set(way.gone.tolist())
    now = sorted(set(np.flatnonzero(walkway).tolist()) | set(way.used.tolist()))
    before = list(line[site.kept])
    after = [way.shorter.get(i, line[i]) for i in now if i not in gone] + list(way.new)
    after += [
        way.shorter.get(i, line[i]) for i in np.flatnonzero(site.kept & site.road) if i not in gone
    ]
    after = [x for shape in after for x in shapely.get_parts(shape) if not x.is_empty]
    if not before or not after:
        return False

    def leaving(lines: list, tolerance: float) -> tuple[int, int]:
        """In how many groups are the lines that leave the zone, and how many they are."""
        lines = np.array(lines, dtype=object)
        a, b = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=tolerance)
        part, out = components(len(lines), a, b), shapely.crosses(lines, zone.exterior)
        return len(np.unique(part[out])), int(out.sum())

    (a, n), (b, m) = leaving(before, 0.3), leaving(after, within)
    return b > max(a, 1) or (n > 0 and m == 0)


def _dead_end(net: Lines, site: Site, arms: list[Arm]) -> bool:
    """Fewer than two arms lead anywhere, and the street that gets there is in the network: the
    turning circle of a dead end."""
    if not any(site.kept[i] and not site.ring[i] for arm in arms for i in arm.rows):
        return False
    ring = set(site.rows[site.ring].tolist())
    ring_nodes = set(net.node[list(ring)].ravel().tolist())
    leading = 0
    for arm in arms:
        seen = {int(site.rows[i]) for i in arm.rows} - ring
        stack = [int(n) for i in seen for n in net.node[i] if n not in ring_nodes]
        total, nodes = sum(net.length[i] for i in seen), set(stack)
        while stack and total < ARM_LEADS:
            for j, e in net.at[stack.pop()]:
                if j in seen or j in ring or not (net.open[j] or net.on[j]):
                    continue
                seen.add(j)
                total += net.length[j]
                m = int(net.node[j, 1 - e])
                if m not in nodes and m not in ring_nodes:
                    nodes.add(m)
                    stack.append(m)
        leading += total >= ARM_LEADS
    return leading < 2


def _car_park(site: Site) -> np.ndarray | None:
    """A ring of ``service`` roads that only bits of road reach (40 m in all) is a car park, and
    needs no way round: the rows that go, or None."""
    if (site.highway[site.ring] != "service").any():
        return None
    mine = site.road & site.kept
    graph = nx.Graph([(*site.node[i], {"row": int(i)}) for i in np.flatnonzero(mine & ~site.ring)])
    out = set(np.flatnonzero(mine & site.ring).tolist())
    near = shapely.dwithin(site.line, site.face, 30.0)
    for part in nx.connected_components(graph):
        rows = {d["row"] for *_, d in graph.subgraph(part).edges(data=True)}
        if any(near[i] for i in rows):
            if sum(site.line[i].length for i in rows) > 40:
                return None
            out |= rows
    return site.rows[sorted(out)]


def _roads_beside(site: Site, way: Way) -> np.ndarray:
    """The roads of the network, no arms, that run beside a new piece (8 m): they are that side of
    the way round already."""
    out = np.zeros(len(site.line), dtype=bool)
    mine = {i for arm in way.arms for i in arm.rows}
    rows = [i for i in np.flatnonzero(site.road & site.kept & ~site.ring) if i not in mine]
    if not rows or not way.new:
        return out
    tree = shapely.STRtree(np.array(way.new, dtype=object))
    beside = []
    for i in rows:
        own = site.line[i]
        points = [own.interpolate(x) for x in np.arange(min(1.5, own.length / 2), own.length, 3.0)]
        if (
            np.mean(
                [
                    any(
                        abs(
                            heading(own, own.project(p))
                            @ heading(way.new[k], way.new[k].project(p))
                        )
                        > 0.85
                        for k in tree.query(p, predicate="dwithin", distance=8.0)
                    )
                    for p in points
                ]
            )
            >= 0.5
        ):
            beside.append(i)
    if not beside:
        return out
    rows = np.array(beside)
    part = components(site.node.max() + 1, *site.node[rows].T)[site.node[rows, 0]]
    total = np.bincount(part, [site.line[i].length for i in rows])[part]
    out[rows[total >= 2 * site.reach]] = True
    return out


def _one_outline(new: dict[int, list], area: dict[int, object]) -> list:
    """The new pieces, where the rings of two roundabouts overlap only along the outline of the
    two together."""
    keys = list(area)
    if not keys:
        return []
    areas = np.array([area[k] for k in keys], dtype=object)
    tree, out = shapely.STRtree(areas), []
    for k in keys:
        others = [
            areas[j].buffer(-1.5)
            for j in tree.query(area[k], predicate="intersects")
            if keys[j] != k
        ]
        inside = shapely.unary_union(others) if others else None
        for piece in new[k]:
            left = piece if inside is None else shapely.difference(piece, inside)
            out += [x for x in _lines_in(left) if x.length > 0.5]
    return out


def _cut_spare_lines(net: Lines) -> None:
    """The spare lines are cut where they touch the network, so that only the stretch that is needed
    comes in."""
    spare = _spare_lines(net)
    net.columns["spare"] = spare
    net.on[spare] = True
    net.tie()
    net.on[net.spare] = False
    del net.columns["spare"]


def _drop_tails(net: Lines, rings: list) -> None:
    """Of a line that came in to close a way round only the stretch along it stays, cut at the
    nearest contact."""
    if not rings:
        return
    tree = shapely.STRtree(rings)

    def near(points) -> np.ndarray:
        return tree.query_nearest(points, return_distance=True, all_matches=False)[1] <= 12

    def came_in(least: float) -> np.ndarray:
        return np.flatnonzero(
            net.on & net.ok & (net.back_by == "closes_ring") & ~net.road & (net.length > least)
        )

    cuts = {}
    for i in came_in(net.reach):
        at = np.arange(1.0, net.length[i], 2.0)
        close = near(shapely.line_interpolate_point(net.line[i], at))
        if close.all() or not close.any():
            continue
        met = np.array(
            sorted(
                {
                    net.line[i].project(p)
                    for k in net.touching(net.line[i], net.on & net.ok)
                    if k != i
                    for p in points_of(shapely.intersection(net.line[i], net.line[k]))
                }
            )
        )
        cuts[i] = [
            met[np.argmin(abs(met - x))] if len(met) and abs(met - x).min() <= 20 else x
            for x in (at[close].min(), at[close].max())
        ]
    net.cut(cuts)
    net.take_out(
        [
            i
            for i in came_in(1.0)
            if near(
                shapely.line_interpolate_point(
                    net.line[i], np.linspace(0.1, 0.9, 9), normalized=True
                )
            ).mean()
            < 0.5
        ],
        "ring_tail",
    )


def roundabouts(net: Lines) -> None:
    """Every roundabout of the area: the ring goes, and the way round is the one drawn, completed."""
    _cut_spare_lines(net)
    sites = _sites(net)
    width, across = _usual([site for site in sites if site.tagged])
    closed = close_rings(net, sites)
    on = net.on.copy()
    alive, spare = net.degree(on, False) > 0, _spare_lines(net)
    out, back, shorter, rings = set(), set(), {}, []
    new, area = {}, {}
    for k, site in enumerate(sites):
        if k in closed:
            continue
        # The ring is already out, and no two streets of the network get there.
        if (
            not on[site.rows[site.ring]].any()
            and len(np.unique(net.node[site.touching[on[site.touching]]])) < 4
        ):
            continue
        site.kept = on[site.rows]
        walkway = ~site.road & site.kept
        more = np.flatnonzero(spare[site.rows])
        more = more[_not_doubled(net, site.rows[more], on & ~net.road)]
        parked = _car_park(site)
        if parked is not None:
            out |= set(parked.tolist())
            continue

        def way_round(site: Site, walkway: np.ndarray, more=more) -> tuple[Way, np.ndarray]:
            """The way round, and the lines of OSM left out that it runs on."""
            if not len(more):
                return _way_round(site, width, across, walkway), more
            wider = walkway.copy()
            wider[more] = True
            used = np.intersect1d(_way_round(site, width, across, wider).used, more)
            wider = walkway.copy()
            wider[used] = True
            return _way_round(site, width, across, wider), used

        way, used = way_round(site, walkway)
        beside = _roads_beside(site, way)
        if beside.any():
            walkway, site.road = walkway | beside, site.road & ~beside
            way, used = way_round(site, walkway)

        def empty(way: Way, used: np.ndarray, site=site, walkway=walkway) -> np.ndarray:
            return _empty_side(
                site, np.array([*site.line[walkway], *site.line[used], *way.new], dtype=object)
            )

        # Where a side is left with no line, a removed street that leads to the network comes back.
        street, now = [], empty(way, used)
        view = site
        if now.any():
            for rows in _side_streets(net, site, on, alive):
                wider = replace(site, kept=site.kept | np.isin(site.rows, rows))
                other, other_used = way_round(wider, walkway)
                if now.sum() - empty(other, other_used).sum() >= 6:
                    way, used, street, view = other, other_used, rows, wider
                    break
        if _dead_end(net, site, way.arms) or _parts_a_place(site, way, walkway, net.reach / 2):
            continue
        stopped, hold = _choose_sides(net, view, way)
        site.left_out = view.left_out
        net.stopped += stopped
        net.hold[list(hold)] = True
        back |= set(site.rows[used].tolist()) | set(street)
        out |= set(site.rows[way.gone].tolist())
        new[k], area[k] = way.new, way.area
        rings.append(way.outline)
        for i, rest in way.shorter.items():
            i = int(site.rows[i])
            shorter[i] = (
                shapely.intersection(shorter[i], rest.buffer(0.01)) if i in shorter else rest
            )
    net.put_back(back, "closes_ring")
    net.take_out(out, "ring")
    net.shorten(
        {
            i: rest
            for i, rest in shorter.items()
            if i not in out and net.on[i] and not rest.is_empty
        },
        "ring",
    )
    net.add(_one_outline(new, area), "ring_link")
    for site in sites:
        site.touching = net.touching(site.face.buffer(1.0), net.on & net.road & net.ground)
    net.rings = sites
    close_again(net)
    _drop_tails(net, rings + [site.way_round for site in sites if site.way_round is not None])


def close_again(net: Lines) -> None:
    """:func:`close_rings`, but for the roundabouts with a side left out on purpose."""
    close_rings(net, net.rings, {k for k, site in enumerate(net.rings) if site.left_out})


# ── the later steps ───────────────────────────────────────────────────────────
def sides_that_hold(net: Lines) -> None:
    """A side of a way round that was left out comes back if without it a part of the network over
    :data:`HELD_PART` metres is cut off (roads tagged ``sidewalk=no`` not counted); never where
    walking is forbidden."""
    rows = np.flatnonzero(net.on & net.ok)
    own = net.parts(net.on)[net.node[rows, 0]]
    if not len(rows):
        return
    total = np.bincount(own, weights=net.length[rows] * (net.paved[rows] != "no"))
    tree = shapely.STRtree(net.line[rows])
    joined, links = nx.utils.UnionFind(), []
    for site in net.rings:
        pieces = [side for side, why in site.left_out if why != "closed"]
        if not pieces:
            continue
        tips = [shapely.Point(p.coords[e]) for p in pieces for e in (0, -1)]
        which = list(range(len(tips)))
        for a in range(len(tips)):
            for b in range(a):
                if tips[a].distance(tips[b]) < 0.4:
                    which[a] = which[b]
                    break
        graph = nx.Graph()
        for k, piece in enumerate(pieces):
            graph.add_edge(
                ("tip", which[2 * k]), ("tip", which[2 * k + 1]), weight=piece.length, piece=piece
            )
        for a, tip in enumerate(tips):
            near = tree.query(tip, predicate="dwithin", distance=3.0)
            if len(near):
                j = near[shapely.distance(net.line[rows[near]], tip).argmin()]
                link = shapely.shortest_line(tip, net.line[rows[j]])
                graph.add_edge(
                    ("tip", which[a]), ("part", int(own[j])), weight=link.length, piece=link
                )
        large = sorted(
            {n for n in graph if n[0] == "part" and total[n[1]] > HELD_PART},
            key=lambda n: -total[n[1]],
        )
        for x, a in enumerate(large):
            for b in large[x + 1 :]:
                if joined[a[1]] == joined[b[1]] or not nx.has_path(graph, a, b):
                    continue
                way = nx.shortest_path(graph, a, b, weight="weight")
                joined.union(a[1], b[1])
                links += [
                    graph[u][v]["piece"]
                    for u, v in zip(way, way[1:], strict=False)
                    if graph[u][v]["piece"].length > 0.05
                ]
    net.add(links, "ring_link")


def beside_rings(net: Lines) -> None:
    """A road squeezed between the ring of a roundabout and a walkway along the whole of it, joined
    on foot at both ends, goes; not one with a sidewalk in its tags."""
    if not net.rings:
        return
    on = net.on & net.ok
    walkway = on & net.ground & ~net.road
    ends, on_foot = net.degree(on), net.degree(walkway, False) > 0
    tree = shapely.STRtree([site.face for site in net.rings])
    mine = (
        on & net.road & net.ground & (net.highway != "service") & (net.paved != "yes") & ~net.hold
    )
    rows = np.flatnonzero(mine)
    seen, out = set(), []
    for i in rows[
        np.unique(tree.query(net.line[rows], predicate="dwithin", distance=net.reach)[0])
    ]:
        if i in seen:
            continue
        chain, tips = [int(i)], []
        for e in (0, 1):
            n, last = int(net.node[i, e]), int(i)
            while ends[n] == 2 and not net.border[n]:
                ahead = [j for j, _ in net.at[n] if on[j] and j != last]
                if len(ahead) != 1 or not mine[ahead[0]] or ahead[0] in chain:
                    break
                last = ahead[0]
                chain.append(last)
                n = net.other_end(last, n)
            tips.append(n)
        seen |= set(chain)
        if tips[0] == tips[1] or not on_foot[tips].all():
            continue
        points = [
            net.line[j].interpolate(d)
            for j in chain
            for d in np.arange(1.0, max(net.length[j], 1.5), 4.0)
        ]
        near = np.mean(
            [len(tree.query(p, predicate="dwithin", distance=1.5 * net.reach)) > 0 for p in points]
        )
        if near >= 0.8 and lined(net, chain, walkway) >= 0.9:
            out += chain
    net.take_out(out, "beside_ring")
