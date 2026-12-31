"""``draw_sidewalks``: the two sidewalks of a residential street that OpenStreetMap has only in the tags
of the road (``docs/osm_manual.md``, section 7.5).

The road goes, and a line on each side stands for its sidewalks: they meet at the corners, and cross
at the crossings of the map or, where it has none, from corner to corner. Everything here is deduced:
where the houses are says how far from the road people walk."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import shapely
from shapely import LineString, Point
from shapely.ops import nearest_points, substring

from . import _links
from ._crossings import _left, _marked, _one, _unit, _xy, carry_on
from ._lines import ROUNDABOUT_TAGS, Lines, heading, points_of
from .sidewalks import SIDEWALK_UNTAGGED_FALLBACK

DRAWN_HIGHWAYS = ("residential",)
# The streets that make a junction, and those that make a street with a sidewalk of its own beside.
STREETS = (
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "pedestrian",
)
WITH_CARRIAGEWAY = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "motorway_link",
    "trunk_link",
    "primary_link",
    "secondary_link",
    "tertiary_link",
)
# A street has nothing beside it, no walkway within reach nor road within ``ROAD_BESIDE`` metres,
# over all but ``MOST_BESIDE`` of its length.
MOST_BESIDE, ROAD_BESIDE = 0.1, 20.0
# From the road to the houses in front of it: a wall closer than ``WALL_LEAST`` is one the road goes
# through or under, and with the houses of both sides beyond ``WIDE`` the street stays a road. Metres.
WALL_LEAST, WIDE, HOUSES_SEEN = 0.5, 14.0, 25.0
# Where between the road and the houses the sidewalk is: the share of the city's drawn sidewalks, by
# the distance of the houses (``SHARE_STEPS``), if it has ``SHARE_LEAST`` points to tell.
SHARE_STEPS, SHARE_LEAST, SHARE_FALLBACK = (0.0, 6.0, 8.0, 10.0, 14.0), 50, 0.74
# A sidewalk keeps this far from the houses, or as far as they leave.
WALL_CLEAR = 0.5
# At the corners. A sidewalk is carried on, or cut, by no more than ``CORNER_REACH``; where the two
# sides of a road that stays reach it less than ``SAME_END`` apart they reach it together, and at a
# node that is there already within ``NODE_REACH``. Metres.
CORNER_REACH, SAME_END, NODE_REACH = 25.0, 6.0, 3.0
# The crossings of an arm are looked for this far from the junction.
ARM_CROSSING = 25.0
# A short piece between two junctions with its crossings drawn on both sides is left as it is.
SHORT_PIECE = 35.0
COS5, COS45, COS60 = (float(np.cos(np.radians(a))) for a in (5.0, 45.0, 60.0))


def _angle(v) -> float:
    return float(np.arctan2(v[1], v[0]))


def _meet(p, u, q, w) -> float | None:
    """How far along ``u`` from ``p`` its line meets the one from ``q`` along ``w``; None if they are
    nearly parallel."""
    cross = u[0] * w[1] - u[1] * w[0]
    if abs(cross) < 0.17:
        return None
    d = q - p
    return (d[0] * w[1] - d[1] * w[0]) / cross


def city_shares(net: Lines) -> tuple[np.ndarray, float]:
    """From the sidewalks drawn along the residential streets of the city: where they are between the
    road (0) and the houses (1), for each step of :data:`SHARE_STEPS`, and their usual distance from
    the road."""
    steps = len(SHARE_STEPS) - 1
    share = np.full(steps, SHARE_FALLBACK)
    drawn = np.flatnonzero(
        net.ok & net.ground & (net.source >= 0) & (net.footway == "sidewalk") & (net.length > 8)
    )
    streets = np.flatnonzero(net.ok & net.ground & np.isin(net.highway, DRAWN_HIGHWAYS))
    if not len(drawn) or not len(streets) or not len(net.buildings):
        return share, SIDEWALK_UNTAGGED_FALLBACK
    count = np.maximum(1, net.length[drawn] // 10).astype(int)
    own = np.repeat(drawn, count)
    at = (np.arange(len(own)) - np.repeat(np.cumsum(count) - count, count) + 0.5) * (
        net.length[own] / np.repeat(count, count)
    )
    line = net.line[own]
    here = shapely.line_interpolate_point(line, at)
    o, a, b = (
        shapely.get_coordinates(p)
        for p in (
            here,
            shapely.line_interpolate_point(line, np.maximum(at - 2, 0)),
            shapely.line_interpolate_point(line, np.minimum(at + 2, net.length[own])),
        )
    )
    v = b - a
    v /= np.maximum(np.hypot(*v.T), 1e-9)[:, None]
    aside = np.c_[-v[:, 1], v[:, 0]]
    road_tree = shapely.STRtree(net.line[streets])

    def seen(tree, shapes, sign: int, far: float) -> np.ndarray:
        rays = shapely.linestrings(np.stack([o, o + sign * aside * far], axis=1))
        i, j = tree.query(rays, predicate="intersects")
        out = np.full(len(own), np.inf)
        np.minimum.at(out, i, shapely.distance(here[i], shapely.intersection(rays[i], shapes[j])))
        return out

    offsets, fronts = [], []
    for sign in (1, -1):
        road = seen(road_tree, net.line[streets], sign, net.reach)
        wall = seen(net.building_tree, net.buildings, -sign, WIDE)
        both = np.isfinite(road) & np.isfinite(wall)
        offsets.append(road[both])
        fronts.append(road[both] + wall[both])
    offset, front = np.concatenate(offsets), np.concatenate(fronts)
    for k in range(steps):
        inside = (front >= SHARE_STEPS[k]) & (front < SHARE_STEPS[k + 1])
        if inside.sum() >= SHARE_LEAST:
            share[k] = np.median(offset[inside] / front[inside])
    usual = float(np.median(offset)) if len(offset) >= SHARE_LEAST else SIDEWALK_UNTAGGED_FALLBACK
    return share, usual


class Drawing:
    """The streets to draw, and what is drawn for them. A side of a street is (line, 1) on the left of
    the line as drawn, (line, -1) on the right; an arm of a junction is (line, end, direction)."""

    def __init__(self, net: Lines) -> None:
        self.net = net
        self.on = net.on & net.ok & net.ground
        self.streets = self.on & net.road & (net.link == "") & np.isin(net.highway, STREETS)
        self.leaving = self._leaving()
        self.drawn, short = self._eligible()
        self.front = {
            (i, s): self._front(i, s)
            for i in [*map(int, np.flatnonzero(self.drawn)), *short]
            for s in (1, -1)
        }
        for i in map(int, np.flatnonzero(self.drawn)):
            if WIDE < min(self.front[i, s][0] for s in (1, -1)) < np.inf:
                self.drawn[i] = False
                if net.length[i] <= net.reach:
                    short.append(i)
        # A short piece has always the start of something beside it, or the opening of a street: it
        # does as the street it is a piece of.
        arms = self._arms(self.drawn)
        for i in short:
            self.drawn[i] = all(
                any(
                    self.leaving[i, e] @ w < -COS45 for _, _, w in arms.get(int(net.node[i, e]), ())
                )
                for e in (0, 1)
            )
        self.arms = self._arms(self.streets)
        self.group = self._sides()
        self.offset = self._offsets()
        # What stays: from here on a service road counts too.
        self.stays = (self.streets | (self.on & (net.highway == "service"))) & ~self.drawn
        self.arms = self._arms(self.drawn | self.stays)
        kept = self.on & ~self.drawn
        self.kept_nodes = net.point[np.unique(net.node[kept])] if kept.any() else np.empty((0, 2))
        self.kept_tree = shapely.STRtree(shapely.points(self.kept_nodes))
        self.walkway = self.on & ~net.road
        self.corner: dict[tuple[int, int, int], np.ndarray] = {}
        self.ends: dict[tuple[int, int, int], tuple[str, np.ndarray]] = {}
        self.sidewalks: list = []
        self.crossings: list = []
        self.back: list[int] = []
        # Where a road that stays now stops at the sidewalks: the junction, and how far from it.
        self.inside: list[tuple[np.ndarray, float]] = []

    # ── which streets ─────────────────────────────────────────────────────────
    def _leaving(self) -> np.ndarray:
        """The direction of each line as it leaves each of its ends, over 6 metres."""
        net, out = self.net, np.zeros((len(self.net.line), 2, 2))
        i = np.flatnonzero(net.ok)
        far = np.minimum(6.0, net.length[i])
        for e, at in ((0, far), (1, net.length[i] - far)):
            v = (
                shapely.get_coordinates(shapely.line_interpolate_point(net.line[i], at))
                - net.ends[i, e]
            )
            out[i, e] = v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]
        return out

    def _eligible(self) -> tuple[np.ndarray, list[int]]:
        """The streets with nothing drawn beside them, and the short pieces that have something."""
        net = self.net
        out = (
            self.streets
            & np.isin(net.highway, DRAWN_HIGHWAYS)
            & (net.left == "attached")
            & (net.right == "attached")
            & ~net.carried
            & ~np.isin(net.junction, ROUNDABOUT_TAGS)
            & (net.length > 1)
        )
        crossing = net.ok & (net.source >= 0) & (net.footway == "crossing")
        walkway = net.ok & ~net.road & (net.link == "") & (net.footway != "crossing")
        roads = net.ok & net.road & np.isin(net.highway, WITH_CARRIAGEWAY)
        short = []
        for i in map(int, np.flatnonzero(out)):
            if net.length[i] <= SHORT_PIECE and self._between_crossings(i, crossing):
                out[i] = False
                continue
            beside = [
                np.mean([b is not None for b in net.beside(i, mask, within)])
                for mask, within in ((walkway, net.reach), (roads, ROAD_BESIDE))
            ]
            out[i] = max(beside) < MOST_BESIDE
            if not out[i] and net.length[i] <= net.reach:
                short.append(i)
        return out, short

    def _between_crossings(self, i: int, crossing: np.ndarray) -> bool:
        net = self.net
        middle, u = (
            net.line[i].interpolate(0.5, normalized=True),
            _unit(net.ends[i, 1] - net.ends[i, 0]),
        )
        o = _xy(middle)
        ray = LineString([o - _left(u) * net.reach, o + _left(u) * net.reach])
        return any(
            abs(_unit(net.ends[j, 1] - net.ends[j, 0]) @ u) > 0.94
            for j in net.touching(ray, crossing)
        )

    # ── how far from the road ─────────────────────────────────────────────────
    def _front(self, i: int, s: int) -> tuple[float, list[float]]:
        """The houses on one side: the nearest, and how far they are every 5 metres."""
        net, line = self.net, self.net.line[i]
        strip = shapely.buffer(line, s * HOUSES_SEEN, single_sided=True)
        found = net.building_tree.query(strip, predicate="intersects")
        if not len(found):
            return np.inf, []
        far = shapely.distance(line, shapely.intersection(net.buildings[found], strip))
        far = far[far > WALL_LEAST]
        seen = []
        for at in np.arange(2.5, max(line.length, 2.6), 5.0):
            at = min(at, line.length)
            p = line.interpolate(at)
            out = _left(heading(line, at, 1.0)) * s
            ray = LineString([_xy(p) + out * WALL_LEAST, _xy(p) + out * WIDE])
            hits = net.building_tree.query(ray, predicate="intersects")
            if len(hits):
                seen.append(
                    float(shapely.distance(p, shapely.intersection(net.buildings[hits], ray)).min())
                )
        return float(far.min(initial=np.inf)), seen

    def _arms(self, mask: np.ndarray) -> dict[int, list[tuple[int, int, np.ndarray]]]:
        out = defaultdict(list)
        for i in np.flatnonzero(mask):
            for e in (0, 1):
                out[int(self.net.node[i, e])].append((int(i), e, self.leaving[i, e]))
        return out

    def _sides(self) -> dict[tuple[int, int], tuple[int, int]]:
        """The sides that are one: a side goes on past a junction where no street leaves from it."""
        first = {side: side for side in self.front if self.drawn[side[0]]}

        def root(side):
            while first[side] != side:
                side = first[side]
            return side

        for arms in self.arms.values():
            for x, (i, e, u) in enumerate(arms):
                for y in range(x + 1, len(arms)):
                    j, f, v = arms[y]
                    if i == j or not (self.drawn[i] and self.drawn[j]) or u @ v > -0.5:
                        continue
                    for side in (1, -1):

                        def turned(w, side=side, v=v):
                            return (side * (_angle(w) - _angle(v))) % (2 * np.pi)

                        if any(
                            0 < turned(w) < turned(u)
                            for k, (_, _, w) in enumerate(arms)
                            if k not in (x, y)
                        ):
                            continue
                        first[root((i, side if e == 1 else -side))] = root(
                            (j, side if f == 0 else -side)
                        )
        return {side: root(side) for side in first}

    def _offsets(self) -> dict[tuple[int, int], float]:
        """How far from the road the sidewalk of each side is."""
        share, usual = city_shares(self.net)
        members = defaultdict(list)
        for side, root in self.group.items():
            members[root].append(side)
        nearest, typical = {}, {}
        for sides in members.values():
            least = min(self.front[side][0] for side in sides)
            seen = [x for side in sides for x in self.front[side][1]]
            for side in sides:
                nearest[side] = least
                typical[side] = max(least, float(np.median(seen))) if seen else least

        def offset(side) -> float:
            if nearest[side] > WIDE:
                side = side[0], -side[1]
            x = nearest[side]
            if x > WIDE:
                return usual
            a, b = (
                share[min(np.searchsorted(SHARE_STEPS, d, side="right") - 1, len(share) - 1)]
                for d in (x, typical[side])
            )
            # Three quarters of the way to the houses, but not onto the one that stands out.
            return min(b * typical[side], max(a * x, x - 1.0))

        own = {side: offset(side) for side in self.group}
        return {
            side: min(own[other] for other in members[root]) for side, root in self.group.items()
        }

    # ── the ends of the sidewalks ─────────────────────────────────────────────
    def _around(self, n: int, i: int, e: int, side: int) -> list[tuple[int, int, np.ndarray]]:
        """The other arms of the junction, in the order they are met turning from (i, e) to one side:
        1 for the left of who looks out from the junction along it."""
        u = self.leaving[i, e]
        return sorted(
            (a for a in self.arms[n] if (a[0], a[1]) != (i, e)),
            key=lambda a: (side * (_angle(a[2]) - _angle(u))) % (2 * np.pi),
        )

    def _way(self, i: int, e: int, mask: np.ndarray, far: float = 35.0):
        """The street from its end ``e``, straight on past the pieces it is cut into."""
        net = self.net
        xy = [tuple(p[:2]) for p in net.line[i].coords][:: 1 if e == 0 else -1]
        n, seen = int(net.node[i, 1 - e]), {i}
        while LineString(xy).length < far:
            u = _unit(np.subtract(xy[-1], xy[-2]))
            on = [(w @ u, k, h) for k, h, w in self.arms[n] if mask[k] and k not in seen]
            if not on or max(on)[0] < COS45:
                break
            _, k, h = max(on)
            seen.add(k)
            xy += [tuple(p[:2]) for p in net.line[k].coords][:: 1 if h == 0 else -1][1:]
            n = int(net.node[k, 1 - h])
        return LineString(xy)

    def _start(self, n: int, i: int, e: int, side: int) -> np.ndarray:
        """Where the sidewalk on one side of an arm would start, level with the junction."""
        own = side if e == 0 else -side
        return self.net.point[n] + _left(self.leaving[i, e]) * side * self.offset[i, own]

    def _reached(self, n: int, i: int, e: int, side: int, way) -> float | None:
        """How far from the junction the sidewalk meets the road ``way``, which stays."""
        p, u = self._start(n, i, e, side), self.leaving[i, e]
        ray = LineString([p - u * CORNER_REACH, p + u * CORNER_REACH])
        met = [
            (abs((_xy(q) - p) @ u), way.project(q))
            for q in points_of(shapely.intersection(ray, way))
        ]
        return min(met)[1] if met and min(met)[1] < 30 else None

    def _on_road(self, n: int, i: int, e: int, side: int, j: int, f: int) -> np.ndarray | None:
        way = self._way(j, f, self.stays)
        at = self._reached(n, i, e, side, way)
        if at is None:
            return None
        ahead = self._around(n, j, f, side)
        if ahead and self.drawn[ahead[0][0]] and ahead[0][:2] != (i, e):
            other = self._reached(n, ahead[0][0], ahead[0][1], -side, way)
            if other is not None and abs(other - at) <= SAME_END:
                at = (at + other) / 2
        point = way.interpolate(at)
        near = [
            (point.distance(Point(q)), tuple(q))
            for q in self.kept_nodes[
                self.kept_tree.query(point, predicate="dwithin", distance=NODE_REACH)
            ]
            if np.hypot(*(q - self.net.point[n])) > 0.5 and way.distance(Point(q)) < 0.1
        ]
        return np.array(min(near)[1]) if near else _xy(point)

    def _end(self, i: int, e: int, s: int) -> tuple[str, np.ndarray, float]:
        """Where the sidewalk (i, s) ends at the end ``e`` of the street: how, the point, and how much
        shorter than the street it is (longer if negative)."""
        net, n = self.net, int(self.net.node[i, e])
        u, side = self.leaving[i, e], s if e == 0 else -s
        p, ahead = self._start(n, i, e, side), self._around(n, i, e, side)
        if not ahead:
            back = LineString(
                [p + u * min(self.offset[i, s], net.length[i] / 2), p - u * net.reach]
            )
            met = [
                _one(shapely.intersection(back, net.line[j]))
                for j in net.touching(back, self.walkway)
            ]
            if met:
                q = _xy(min(met, key=lambda m: Point(p).distance(m)))
                return "walkway", q, float((q - p) @ u)
            return "open", p, 0.0
        j, f, w = ahead[0]
        if self.drawn[j]:
            q = net.point[n] - _left(w) * side * self.offset[j, -side if f == 0 else side]
            a, b = _meet(p, u, q, w), _meet(q, w, p, u)
            if a is not None and max(abs(a), abs(b)) < CORNER_REACH:
                # One point for the two sidewalks of a corner.
                key = min((i, e), (j, f)) + (side if (i, e) < (j, f) else -side,)
                return "corner", self.corner.setdefault(key, p + u * a), a
            return "straight", (p + q) / 2, 0.0
        q = self._on_road(n, i, e, side, j, f)
        if q is not None:
            return "road", q, float((q - p) @ u)
        return "node", net.point[n], 0.0

    # ── the sidewalks ─────────────────────────────────────────────────────────
    def draw_sidewalks(self) -> None:
        members = defaultdict(list)
        for side, root in self.group.items():
            members[root].append(side)
        for sides in members.values():
            whole = shapely.line_merge(shapely.union_all(self.net.line[[i for i, _ in sides]]))
            for line in shapely.get_parts(whole):
                own = [
                    (i, s)
                    for i, s in sides
                    if line.distance(self.net.line[i].interpolate(0.5, normalized=True)) < 0.01
                ]
                if own:
                    self._draw(line, own)
        for n, arms in self.arms.items():
            if len(arms) == 1 and self.drawn[arms[0][0]] and not self.net.border[n]:
                i, e, _ = arms[0]
                ends = [self.ends.get((i, e, s)) for s in (1, -1)]
                if all(ends) and "open" in (ends[0][0], ends[1][0]):  # a dead end: round it
                    self.sidewalks.append(LineString([ends[0][1], ends[1][1]]))

    def _draw(self, line, own: list[tuple[int, int]]) -> None:
        """The sidewalk along ``line``, made of the streets ``own``."""
        net = self.net
        i, s = own[0]
        middle = net.line[i].interpolate(0.5, normalized=True)
        same = (
            heading(line, line.project(middle), 0.5)
            @ heading(net.line[i], net.line[i].project(middle), 0.5)
            > 0
        )
        curve = line.offset_curve(
            (s if same else -s) * self.offset[i, s], join_style="mitre", mitre_limit=3.0
        )
        curve = max(shapely.get_parts(curve), key=lambda c: c.length, default=None)
        if curve is None or curve.length < 0.5:
            return
        start = Point(line.coords[0])
        if start.distance(Point(curve.coords[0])) > start.distance(Point(curve.coords[-1])):
            curve = shapely.reverse(curve)
        if line.is_closed:
            self.sidewalks.append(curve)
            return
        ends = []
        for p in (line.coords[0], line.coords[-1]):
            i, e, s = min(
                ((i, e, s) for i, s in own for e in (0, 1)),
                key=lambda x: np.hypot(*(net.ends[x[0], x[1]] - p[:2])),
            )
            end = self._end(i, e, s)
            self.ends[i, e, s] = end[:2]
            ends.append(end)
        first, last = max(0.0, ends[0][2]), curve.length - max(0.0, ends[1][2])
        if last - first < 0.5:
            points = [ends[0][1], ends[1][1]]
            if np.hypot(*(points[0] - points[1])) > 0.3:
                self.sidewalks.append(LineString(points))
            return
        xy = shapely.get_coordinates(substring(curve, first, last))
        for k, (how, point, _) in enumerate(ends):
            if how != "open":
                xy = self._up_to(xy if k else xy[::-1], how, point)
                xy = xy if k else xy[::-1]
        keep = np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > 0.05]
        last_point = xy[-1]
        xy = xy[keep]
        xy[-1] = last_point
        if len(xy) > 1 and LineString(xy).length > 0.3:
            self.sidewalks.append(LineString(xy))

    def _up_to(self, xy: np.ndarray, how: str, point: np.ndarray) -> np.ndarray:
        """The line with its last point on ``point``: it turns as a whole, or only at the end where that
        would bring it to the houses."""
        if how in ("straight", "node"):
            return np.vstack([xy, point])
        before = LineString(xy)
        m = len(xy) - 1
        aside = abs((point - xy[-1]) @ _left(_unit(xy[-1] - xy[-2]))) > 0.2
        while aside and m > 1 and np.hypot(*(xy[m - 1] - xy[-1])) < 8:
            m -= 1
        out = np.vstack([xy[:m], point])
        if aside and self._clear(LineString(out)) < min(WALL_CLEAR, self._clear(before)):
            short = substring(before, 0, max(before.length - 8, before.length / 2))
            out = np.vstack([shapely.get_coordinates(short), point])
        return out

    def _clear(self, line) -> float:
        found = self.net.building_tree.query(line, predicate="dwithin", distance=1.0)
        return float(shapely.distance(self.net.buildings[found], line).min(initial=1.0))

    # ── what the junctions become ─────────────────────────────────────────────
    def close_junctions(self) -> None:
        """Where the roads that stay come to a junction from one side only, and together, they stop at
        the line of the sidewalks."""
        for n, arms in self.arms.items():
            stay = [a for a in arms if not self.drawn[a[0]]]
            gone = [a for a in arms if self.drawn[a[0]]]
            if (
                len(gone) < 2
                or not stay
                or (len(stay) > 1 and min(a[2] @ b[2] for a in stay for b in stay) < COS60)
            ):
                continue
            facing = [
                (i, e, side if e == 0 else -side)
                for i, e, _ in gone
                for side in (1, -1)
                if not self.drawn[self._around(n, i, e, side)[0][0]]
            ]
            ends = [self.ends.get(side) for side in facing]
            if len(facing) != 2 or any(end is None or end[0] != "road" for end in ends):
                continue
            points = [end[1] for end in ends]
            if np.hypot(*(points[0] - points[1])) > 0.05:
                self.sidewalks.append(LineString(points))
            line = LineString(points)
            for j, f, _ in stay:
                way = self._way(j, f, self.stays)
                at = [way.project(Point(p)) for p in points if way.distance(Point(p)) < 0.4]
                at = at or [way.project(q) for q in points_of(shapely.intersection(way, line))]
                if at and max(at) > 0.1:
                    self.inside.append((self.net.point[n], max(at) + 0.5))

    # ── the crossings ─────────────────────────────────────────────────────────
    def draw_crossings(self) -> None:
        """One on every arm that goes, where another street meets it: the one drawn on the map, at the
        point it marks, or from the corner along the other street."""
        net = self.net
        self.drawn_tree = shapely.STRtree(self.sidewalks)
        marked = _marked(net)
        tree = shapely.STRtree(marked)
        lines = net.ok & net.ground & (net.source >= 0) & (net.footway == "crossing")
        for n, arms in self.arms.items():
            if len(arms) < 3 or net.border[n]:
                continue
            for i, e, u in arms:
                if not self.drawn[i]:
                    continue
                others = [w for j, _, w in arms if j != i and abs(w @ u) <= COS45 + 0.003]
                if not others:
                    continue
                way = self._way(i, e, self.drawn, ARM_CROSSING)
                near = substring(way, 0.0, min(ARM_CROSSING, 0.6 * way.length))
                past_node = substring(near, 0.4, near.length)
                there = [
                    int(j)
                    for j in net.near(past_node, 0.05, lines)
                    if abs(
                        heading(
                            net.line[j],
                            net.line[j].project(nearest_points(net.line[j], past_node)[0]),
                        )
                        @ u
                    )
                    < COS45
                ]
                if there:
                    self.back += there
                    continue
                corners = {}
                for side in (1, -1):
                    end = self.ends.get((i, e, side if e == 0 else -side))
                    if end and end[0] == "corner":
                        corners[side] = end[1]
                points = (
                    sorted(
                        (near.project(marked[k]), k)
                        for k in tree.query(near, predicate="dwithin", distance=0.6)
                    )
                    if len(marked)
                    else []
                )
                past = max(((k - net.point[n]) @ u for k in corners.values()), default=0.0)
                line = None
                if points and points[0][0] > past - 0.5:
                    along = _unit(sum(w * (1 if w @ _left(u) > 0 else -1) for w in others))
                    line = self._over(_xy(marked[points[0][1]]), along)
                if line is None:
                    line = self._from_corner(n, i, e, u, corners)
                if line is not None and line.length < 24:
                    self.crossings.append(line)

    def _first(self, p: np.ndarray, v: np.ndarray, far: float = 24.0) -> np.ndarray | None:
        """The first new sidewalk met from ``p`` in direction ``v``."""
        ray, start = LineString([p + v * 0.3, p + v * far]), Point(p)
        met = [
            q
            for k in self.drawn_tree.query(ray, predicate="intersects")
            for q in points_of(shapely.intersection(ray, self.sidewalks[k]))
        ]
        return _xy(min(met, key=start.distance)) if met else None

    def _over(self, p: np.ndarray, v: np.ndarray):
        ends = [self._first(p, v * sign) for sign in (1, -1)]
        return None if any(end is None for end in ends) else LineString(ends)

    def _from_corner(self, n: int, i: int, e: int, u: np.ndarray, corners: dict):
        """From corner to corner; if that is more than 5 degrees off the street it goes along, from the
        corner it reaches the other sidewalk from."""

        def way(side: int) -> np.ndarray:
            w = self._around(n, i, e, side)[0][2]
            return -w if abs(w @ u) <= COS45 + 0.003 else -_left(u) * side

        def ray(side: int):
            end = self._first(corners[side], way(side))
            return None if end is None else LineString([corners[side], end])

        if len(corners) == 1:
            return ray(next(iter(corners)))
        if len(corners) < 2:
            return None
        if max(abs(_unit(corners[-side] - corners[side]) @ way(side)) for side in (1, -1)) < COS5:
            rays = [
                r
                for side in (1, -1)
                for r in [ray(side)]
                if r is not None and Point(r.coords[-1]).distance(Point(corners[-side])) < 8
            ]
            if rays:
                return min(rays, key=lambda r: r.length)
        return LineString([corners[1], corners[-1]])

    # ── in the network ────────────────────────────────────────────────────────
    def apply(self) -> None:
        net, rows = self.net, np.flatnonzero(self.drawn)
        nodes = np.unique(net.node[rows])
        # A walkway that ended on the road, on one side of it, now ends at the sidewalk.
        left = self.on & ~self.drawn
        ends = net.degree(left)
        loose = [
            (
                net.point[n].copy(),
                2.0
                + max(
                    self.offset[j, s] for j, _ in net.at[int(n)] if self.drawn[j] for s in (1, -1)
                ),
            )
            for n in nodes
            if ends[n] == 1
        ]
        net.take_out(rows, "drawn_sidewalks")
        net.put_back(self.back, "crossing_link")
        net.add(self.sidewalks, "drawn_sidewalk")
        net.add(self.crossings, "drawn_crossing")
        # What is left between the sidewalks: of the roads that stop at them, and of the walkways.
        for points, one_only in ((self.inside, False), (loose, True)):
            on = net.on & net.ok & net.ground & (net.link == "")
            ends, out = net.degree(net.on & net.ok), []
            for p, far in points:
                for j in net.near(Point(p), 0.1, on):
                    at_p = [n for n in net.node[j] if np.hypot(*(net.point[n] - p)) < 0.1]
                    if (
                        at_p
                        and net.length[j] <= far
                        and (not one_only or ends[at_p[0]] == 1)
                        and (ends[net.other_end(j, at_p[0])] > 1)
                    ):
                        out.append(int(j))
            net.take_out(out, "stub")
        carry_on(net)
        _links.ends_beside(net)


def draw_sidewalks(net: Lines) -> None:
    """The option, on the finished network."""
    drawing = Drawing(net)
    if not drawing.drawn.any():
        return
    drawing.draw_sidewalks()
    drawing.close_junctions()
    drawing.draw_crossings()
    drawing.apply()
    _links.last_cleaning(net)
