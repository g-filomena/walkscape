"""The lines of an area while the network is being cleaned: which are in it, and where they meet.

:class:`Lines` holds every OSM line, in the network or not, with its tags. A link that is added is a
line like any other, and two lines of the network are cut where they touch: how many lines meet at a
place, which ends lead to nothing and which parts are loose are all read from the nodes."""

from __future__ import annotations

import heapq
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import geopandas as gpd
import numpy as np
import shapely
from shapely.ops import substring

from ._osm import PED_NO_EVIDENCE, _first_token
from .sidewalks import LEVEL_GROUND, NODE_TOLERANCE, _levels, _off_street_level

# The tags the steps read, as text, "" where there is none.
TAGS = (
    "highway",
    "foot",
    "footway",
    "access",
    "service",
    "tunnel",
    "bridge",
    "junction",
    "oneway",
    "layer",
    "indoor",
    "segregated",
    "bicycle",
)
AS_WRITTEN = ("name", "id", "level", "removed_by", "kept_by", "street")
ROUNDABOUT_TAGS = ("roundabout", "circular")
# Why a line went, in more detail than ``removed_by`` says; what is not here has its own name there.
DETAILS = {
    "ring": "roundabout",
    "in_ring": "roundabout",
    "ring_tail": "roundabout",
    "beside_ring": "roundabout",
    "centre_line": "junction",
    "leftover": "junction",
    "middle": "junction",
    "fork": "junction",
    "triangle": "junction",
    "closed_ring": "junction",
    "at_sidewalk": "junction",
    "short_piece": "stub",
    "past_crossing": "stub",
    "beside_walkway": "stub",
    "drawn_apart": "tagged",
}


def components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The connected part of each of ``n`` things, tied in pairs ``a[i]``-``b[i]``; the parts are
    numbered by their first member."""
    label = np.arange(n)
    a, b = np.asarray(a, dtype=int), np.asarray(b, dtype=int)
    while len(a):
        la, lb = label[a], label[b]
        apart = la != lb
        a, b, la, lb = a[apart], b[apart], la[apart], lb[apart]
        if not len(a):
            break
        np.minimum.at(label, np.maximum(la, lb), np.minimum(la, lb))
        while True:
            root = label[label]
            if (root == label).all():
                break
            label = root
    return np.unique(label, return_inverse=True)[1].ravel()


def points_of(shape) -> list:
    """The points where two lines touch, from their intersection: the points, and the ends of the
    stretches they share."""
    out = []
    for part in shapely.get_parts(shape):
        if part.geom_type == "Point":
            out.append(part)
        elif part.geom_type == "LineString" and part.length > 0:
            out += [shapely.Point(part.coords[0]), shapely.Point(part.coords[-1])]
    return out


def heading(line, at: float, reach: float = 2.0) -> np.ndarray:
    """The direction of ``line`` at distance ``at`` along it, as a vector of length 1."""
    a, b = line.interpolate(max(at - reach, 0)), line.interpolate(min(at + reach, line.length))
    v = np.array([b.x - a.x, b.y - a.y])
    return v / max(np.hypot(*v), 1e-9)


def turn(p: float, q: float) -> float:
    """The cosine of the angle between two directions in degrees: -1 for a line that carries on
    straight into another (or where a direction is not known)."""
    return np.cos(np.radians(p - q)) if np.isfinite(p) and np.isfinite(q) else -1.0


def at_street_level(level: Any) -> bool:
    """The tag ``level`` includes the ground floor, or is missing."""
    text = str(level).strip()
    if text in ("", "None", "nan"):
        return True
    for part in re.split("[;,]", text):
        m = re.fullmatch(r"\s*(-?[\d.]+)(?:-(-?[\d.]+))?\s*", part)
        if m is None or float(m[1]) <= 0 <= float(m[2] or m[1]):
            return True
    return False


class Lines:
    """Every line of an area, with its tags and whether it is in the network.

    By line: ``line``, its geometry; ``on``, in the network; ``road`` (a walkway otherwise);
    ``ground``, at street level; ``deck`` (:func:`walkscape.from_osm.sidewalks._levels`); ``open``,
    walkable for the filter; ``paved``, what its tags say of sidewalks (``"yes"``, ``"no"`` for none
    on both sides, ``""``); ``source``, its row in the table it comes from (-1 for a link); ``link``,
    the ``kept_by`` of a link; ``out_by`` and ``back_by``, why a step took it out or put it back;
    ``gone_for`` and ``stays_for``, the ``removed_by`` and ``kept_by`` it ends up with; ``hold``, not to
    be taken for a stub; ``left`` and ``right``, what the tags say of each side (``carried``: of the road
    it carries on); ``outline``, the edge of a pedestrian area. And the tags of :data:`TAGS`, ``foot``
    as the rules read it: ``foot_tag`` is the one of OSM.

    ``reach`` is the longest distance of a sidewalk from its road in the city
    (``sidewalk_limits``, ``walked``). An end outside ``area`` is on the edge of the data: the line
    goes on, and the end leads somewhere."""

    def __init__(
        self,
        status: gpd.GeoDataFrame,
        buildings: np.ndarray,
        crossings: np.ndarray,
        reach: float,
        area,
    ) -> None:
        n = len(status)
        self.crs, self.reach, self.area = status.crs, reach, area
        self.buildings, self.crossings = buildings, crossings
        self.building_tree = shapely.STRtree(buildings)
        shapely.prepare(self.area)
        self.line = shapely.line_merge(np.asarray(status.geometry.values))
        self.drawn = self.line.copy()
        c: dict[str, np.ndarray] = {}
        for tag in TAGS:
            values = status[tag] if tag in status else [None] * n
            c[tag] = np.array([_first_token(v) or "" for v in values], dtype=object)
        c["foot_tag"] = (
            np.array([_first_token(v) or "" for v in status["foot in OSM"]], dtype=object)
            if "foot in OSM" in status
            else c["foot"].copy()
        )
        for tag in AS_WRITTEN:
            c[tag] = (
                status[tag].astype(object).where(status[tag].notna(), "").to_numpy(object).copy()
                if tag in status
                else np.full(n, "", dtype=object)
            )
        for mark in ("outer_cycleway", "tagged_cycleway", "by_outer_cycleway"):
            c[mark] = (
                status[mark].fillna(False).astype(bool).to_numpy().copy()
                if mark in status
                else np.zeros(n, dtype=bool)
            )
        c["road"] = status["line_class"].eq("road").to_numpy().copy()
        c["deck"] = _levels(status)
        c["ground"] = (
            (c["deck"] == LEVEL_GROUND)
            & ~_off_street_level(status)
            & np.isin(c["indoor"].astype(str), ["", "no"])
            & np.array([at_street_level(v) for v in c["level"]], dtype=bool)
        )
        c["open"] = status["ped"].notna().to_numpy().copy()
        left, right = (
            status[k].astype(object).where(status[k].notna(), "").astype(str).to_numpy()
            for k in ("tag_left", "tag_right")
        )
        some = np.isin(left, ["attached", "separate"]) | np.isin(right, ["attached", "separate"])
        c["paved"] = np.where(
            some, "yes", np.where((left == "no") & (right == "no"), "no", "")
        ).astype(object)
        # Each side by itself, as in the tags of the road or of the one it carries on; and the outline
        # of a pedestrian area.
        for name, tag in (("left", "tag_left"), ("right", "tag_right"), ("outline", "area_ring")):
            c[name] = (
                status[tag].astype(object).where(status[tag].notna(), "").to_numpy(object)
                if tag in status
                else np.full(n, "", dtype=object)
            ).copy()
        c["carried"] = (
            status["sidewalk_carried"].fillna(False).astype(bool).to_numpy().copy()
            if "sidewalk_carried" in status
            else np.zeros(n, dtype=bool)
        )
        c["on"] = status["in_network"].to_numpy(bool).copy()
        c["source"] = np.arange(n)
        for text in ("link", "out_by", "back_by"):
            c[text] = np.full(n, "", dtype=object)
        c["gone_for"], c["stays_for"] = c["removed_by"].copy(), c["kept_by"].copy()
        c["hold"] = np.zeros(n, dtype=bool)
        self.columns = c
        # The rings of the roundabouts, and where a street stops at one on purpose.
        self.rings: list[dict] = []
        self.stopped: list = []
        # What the network was like at :meth:`mark`.
        self.before, self.loose_before = np.empty(0, dtype=object), set()
        self.refresh()
        c["on"] &= self.ok

    def __getattr__(self, name: str) -> np.ndarray:
        columns = self.__dict__.get("columns")
        if columns is not None and name in columns:
            return columns[name]
        raise AttributeError(name)

    # ── the nodes ─────────────────────────────────────────────────────────────
    def refresh(self) -> None:
        """Lengths, nodes (ends closer than :data:`NODE_TOLERANCE` are one) and directions, to be
        read again after every cut or link."""
        line = self.line
        self.length = shapely.length(line)
        self.ok = (shapely.get_type_id(line) == 1) & (self.length > 0)
        i = np.flatnonzero(self.ok)
        m, n = len(i), len(line)
        ends = np.concatenate([shapely.get_point(line[i], 0), shapely.get_point(line[i], -1)])
        a, b = shapely.STRtree(ends).query(ends, predicate="dwithin", distance=NODE_TOLERANCE)
        label = components(2 * m, a, b)
        self.node = np.full((n, 2), -1)
        self.node[i, 0], self.node[i, 1] = label[:m], label[m:]
        self.nodes = int(label.max()) + 1 if m else 0
        xy = shapely.get_coordinates(ends)
        self.ends = np.full((n, 2, 2), np.nan)
        self.ends[i, 0], self.ends[i, 1] = xy[:m], xy[m:]
        self.point = np.zeros((self.nodes, 2))
        self.point[label] = xy
        self.border = ~shapely.contains_xy(self.area, *self.point.T)
        reach = np.minimum(10.0, self.length[i] / 2)
        near_a = shapely.get_coordinates(shapely.line_interpolate_point(line[i], reach))
        near_b = shapely.get_coordinates(
            shapely.line_interpolate_point(line[i], self.length[i] - reach)
        )
        self.leave = np.full((n, 2), np.nan)
        self.leave[i, 0] = np.degrees(np.arctan2(*(near_a - xy[:m])[:, ::-1].T))
        self.leave[i, 1] = np.degrees(np.arctan2(*(near_b - xy[m:])[:, ::-1].T))
        self._tree = self._at = None

    @property
    def tree(self) -> shapely.STRtree:
        if self._tree is None:
            self._tree = shapely.STRtree(self.line)
        return self._tree

    @property
    def at(self) -> dict[int, list[tuple[int, int]]]:
        """``{node: [(line, end), ...]}``, in the network or not."""
        if self._at is None:
            self._at = defaultdict(list)
            for i in np.flatnonzero(self.ok):
                self._at[int(self.node[i, 0])].append((int(i), 0))
                self._at[int(self.node[i, 1])].append((int(i), 1))
        return self._at

    def other_end(self, i: int, node: int) -> int:
        """The node at the other end of line ``i``."""
        return int(self.node[i, 1] if self.node[i, 0] == node else self.node[i, 0])

    def degree(self, mask: np.ndarray, border: bool = True) -> np.ndarray:
        """How many ends of the lines in ``mask`` are at each node; with ``border``, a node on the
        edge of the data has ten more, so that nothing ends there."""
        count = np.bincount(self.node[mask & self.ok].ravel(), minlength=self.nodes)
        return count + 10 * self.border if border else count

    def parts(self, mask: np.ndarray | None = None) -> np.ndarray:
        """The connected part of each node, joined by the lines in ``mask`` (the network)."""
        node = self.node[(self.on if mask is None else mask) & self.ok]
        return components(self.nodes, node[:, 0], node[:, 1])

    def graph(self, mask: np.ndarray | None = None) -> dict[int, list[tuple[int, float, int]]]:
        """``{node: [(node, length, line), ...]}`` over the lines in ``mask`` (the network)."""
        out = defaultdict(list)
        for i in np.flatnonzero((self.on if mask is None else mask) & self.ok):
            a, b, length = int(self.node[i, 0]), int(self.node[i, 1]), float(self.length[i])
            out[a].append((b, length, int(i)))
            out[b].append((a, length, int(i)))
        return out

    # ── what is near ──────────────────────────────────────────────────────────
    def near(self, point, distance: float, mask: np.ndarray) -> np.ndarray:
        found = self.tree.query(point, predicate="dwithin", distance=distance)
        return found[mask[found]]

    def touching(self, shape, mask: np.ndarray) -> np.ndarray:
        found = self.tree.query(shape, predicate="intersects")
        return found[mask[found]]

    def beside(
        self,
        i: int,
        mask: np.ndarray,
        within: float | None = None,
        step: float = 6.0,
        side: int = 0,
    ) -> list[tuple[float, int, int] | None]:
        """At a point every ``step`` metres of line ``i``, the nearest line in ``mask`` that runs
        along it ``within`` metres (``reach``): how far, which, and on which side (1 on the left of
        the line as drawn, -1 on the right; only there, if ``side`` is given). None where there is
        none."""
        line, out = self.line[i], []
        for at in np.arange(step / 2, max(line.length, step / 2 + 0.1), step):
            at = min(at, line.length)
            point, along, found = line.interpolate(at), heading(line, at, 3.0), []
            for j in self.near(point, self.reach if within is None else within, mask):
                where = self.line[j].project(point)
                near = self.line[j].interpolate(where)
                v = np.array([near.x - point.x, near.y - point.y])
                far = np.hypot(*v)
                if (
                    j != i
                    and far > 0.3
                    and abs(v @ along) < 0.35 * far
                    and abs(heading(self.line[j], where, 3.0) @ along) > 0.94
                ):
                    there = 1 if along[0] * v[1] - along[1] * v[0] > 0 else -1
                    if side in (0, there):
                        found.append((far, int(j), there))
            out.append(min(found, default=None))
        return out

    def share(
        self,
        i: int,
        mask: np.ndarray,
        within: float | None = None,
        step: float = 6.0,
        side: int = 0,
    ) -> float:
        """The share of line ``i`` with a line in ``mask`` beside it (:meth:`beside`)."""
        return float(
            np.mean([b is not None for b in self.beside(int(i), mask, within, step, side)])
        )

    def share_of(self, rows, mask: np.ndarray, within: float | None = None, **how) -> float:
        """:meth:`share` over several lines, each for its length."""
        rows = [int(i) for i in rows]
        return float(
            sum(self.length[i] * self.share(i, mask, within, **how) for i in rows)
            / self.length[rows].sum()
        )

    def through_building(self, line, most: float = 1.0) -> bool:
        """``line`` runs inside a building for more than ``most`` metres."""
        found = self.building_tree.query(line, predicate="intersects")
        return bool(len(found)) and bool(
            (shapely.length(shapely.intersection(line, self.buildings[found])) > most).any()
        )

    def through_other_houses(self, line, most: float = 0.5) -> bool:
        """:meth:`through_building`, but not the ones ``line`` has an end at: a walkway under an arcade
        has the houses above it."""
        found = self.building_tree.query(line, predicate="intersects")
        ends = shapely.points(np.array(line.coords)[[0, -1], :2])
        found = [k for k in found if not shapely.dwithin(self.buildings[k], ends, 0.1).any()]
        return bool(len(found)) and bool(
            (shapely.length(shapely.intersection(line, self.buildings[found])) > most).any()
        )

    # ── before and after ──────────────────────────────────────────────────────
    def mark(self) -> None:
        """Remembers the network as it is: its lines (:meth:`went`) and its loose ends."""
        self.before = self.line[self.on & self.ok].copy()
        self.loose_before = {
            self._spot(n) for n in np.flatnonzero(self.degree(self.on & self.ok) == 1)
        }

    def was_loose(self, node: int) -> bool:
        """The network ended in nothing at ``node`` at the last :meth:`mark` too."""
        return self._spot(node) in self.loose_before

    def _spot(self, node: int) -> tuple[float, float]:
        x, y = self.point[node]
        return round(float(x), 1), round(float(y), 1)

    def went(self) -> np.ndarray:
        """A mask: the lines of the network at the last :meth:`mark` that are no longer in it."""
        out, rows = np.zeros(len(self.line), dtype=bool), np.flatnonzero(self.ok & ~self.on)
        middle = shapely.line_interpolate_point(self.line[rows], 0.5, normalized=True)
        out[
            rows[
                np.unique(
                    shapely.STRtree(self.before).query(middle, predicate="dwithin", distance=0.05)[
                        0
                    ]
                )
            ]
        ] = True
        return out

    # ── changes ───────────────────────────────────────────────────────────────
    def _append(self, lines: list, source: np.ndarray) -> None:
        more = np.empty(len(lines), dtype=object)
        more[:] = lines
        self.line = np.r_[self.line, more]
        for name, values in self.columns.items():
            self.columns[name] = np.r_[values, values[source]]

    def cut(self, cuts: dict[int, list[float]]) -> dict[int, list[int]]:
        """Cuts lines at distances along them (``{line: [distance, ...]}``). A line keeps its first
        piece, the others go to the end; returns the pieces of each."""
        pieces, source, where = [], [], {}
        n = len(self.line)
        for i, at in cuts.items():
            line = self.line[i]
            at = sorted(d for d in at if NODE_TOLERANCE < d < line.length - NODE_TOLERANCE)
            at = [d for k, d in enumerate(at) if k == 0 or d - at[k - 1] > NODE_TOLERANCE]
            if not at:
                continue
            bounds = [0.0, *at, line.length]
            own = [substring(line, a, b) for a, b in zip(bounds, bounds[1:], strict=False)]
            self.line[i] = own[0]
            first = n + len(pieces)
            where[int(i)] = [int(i), *range(first, first + len(own) - 1)]
            pieces += own[1:]
            source += [i] * (len(own) - 1)
        if pieces:
            self._append(pieces, np.array(source))
            self.refresh()
        return where

    def tie(self, rows: np.ndarray | None = None) -> None:
        """Cuts the lines of the network at street level where they touch or cross with no node in
        common: all of them, or ``rows`` and what they touch."""
        mine = self.on & self.ground & self.ok
        if rows is None:
            r = np.flatnonzero(mine)
            nodes = np.unique(self.node[r])
            p, b = self.tree.query(
                shapely.points(self.point[nodes]), predicate="dwithin", distance=0.05
            )
            k = mine[b] & (self.node[b, 0] != nodes[p]) & (self.node[b, 1] != nodes[p])
            first = np.full(self.nodes, -1)
            first[self.node[r, 0]] = r
            first[self.node[r, 1]] = r
            a, b = first[nodes[p[k]]], b[k]
            c, d = self.tree.query(self.line[r], predicate="crosses")
            c = r[c]
            k = mine[d] & (c < d)
            a, b = np.r_[a, c[k]], np.r_[b, d[k]]
        else:
            r = np.asarray(rows, dtype=int)
            a, b = self.tree.query(self.line[r], predicate="dwithin", distance=0.05)
            a = r[a]
            k = mine[b] & (a != b)
            a, b = a[k], b[k]
        cuts = defaultdict(list)
        for i, j, shared in zip(
            a, b, shapely.intersection(self.line[a], self.line[b]), strict=True
        ):
            # An end 1e-10 m away is not in the intersection.
            points = points_of(shared) + [
                end
                for u, v in ((i, j), (j, i))
                for end in (shapely.get_point(self.line[u], 0), shapely.get_point(self.line[u], -1))
                if self.line[v].distance(end) < 0.05
            ]
            if not points:
                points = [shapely.get_point(shapely.shortest_line(self.line[i], self.line[j]), 0)]
            for point in points:
                for row in (i, j):
                    d = self.line[row].project(point)
                    if NODE_TOLERANCE < d < self.length[row] - NODE_TOLERANCE:
                        cuts[int(row)].append(d)
        self.cut(cuts)

    def add(self, links: Iterable, kept_by: str) -> None:
        """Adds ``links`` (lines) as walkways of the network, tied to all they touch."""
        new = [
            part
            for link in links
            for part in shapely.get_parts(shapely.line_merge(link))
            if part.geom_type == "LineString" and part.length > 0.05
        ]
        if not new:
            return
        # An end close to the end of another line goes on its node: cutting that line there would
        # leave a crumb, and not cutting it a loose end.
        mine = self.on & self.ground & self.ok
        for k, link in enumerate(new):
            xy = list(link.coords)
            for e in (0, -1):
                end = shapely.Point(xy[e])
                close = [self.ends[j, f] for j in self.near(end, 0.05, mine) for f in (0, 1)]
                close = [
                    v
                    for v in close
                    if 1e-9 < np.hypot(v[0] - end.x, v[1] - end.y) <= NODE_TOLERANCE
                ]
                if close and link.length > 2 * NODE_TOLERANCE:
                    xy[e] = tuple(close[0])
            new[k] = shapely.LineString(xy)
        n = len(self.line)
        self._append(new, np.zeros(len(new), dtype=int))
        blank = {
            "highway": "footway",
            "deck": LEVEL_GROUND,
            "ground": True,
            "open": True,
            "on": True,
            "source": -1,
            "link": kept_by,
            "stays_for": kept_by,
        }
        for name, values in self.columns.items():
            values[n:] = blank.get(name, False if values.dtype == bool else "")
        self.refresh()
        self.tie(np.arange(n, len(self.line)))

    def shorten(self, rest: dict[int, Any], reason: str) -> None:
        """Cuts lines down to what is left of them (``{line: geometry}``); the rest goes."""
        where = self.cut(
            {
                i: [
                    self.line[i].project(shapely.Point(xy))
                    for part in shapely.get_parts(shape)
                    for xy in (part.coords[0], part.coords[-1])
                ]
                for i, shape in rest.items()
            }
        )
        self.take_out(
            [
                j
                for i, shape in rest.items()
                for j in where.get(i, [i])
                if self.line[j].interpolate(0.5, normalized=True).distance(shape) > 0.3
            ],
            reason,
        )

    @staticmethod
    def _rows(rows) -> np.ndarray:
        if getattr(rows, "dtype", None) == bool:  # noqa: E721 (a numpy dtype, not a type)
            return np.flatnonzero(rows)
        return np.unique(np.asarray(list(rows), dtype=int))

    def take_out(self, rows, reason: str) -> int:
        """Takes lines out of the network; returns how many were in it."""
        r = self._rows(rows)
        r = r[self.on[r]]
        self.on[r] = False
        self.out_by[r] = reason
        self.gone_for[r] = DETAILS.get(reason, reason)
        self.stays_for[r] = ""
        return len(r)

    def put_back(self, rows, kept_by: str) -> int:
        """Puts lines back in the network; returns how many were out of it."""
        r = self._rows(rows)
        r = r[~self.on[r] & self.ok[r]]
        self.on[r] = True
        self.back_by[r] = kept_by
        self.stays_for[r] = kept_by
        self.out_by[r] = ""
        return len(r)

    # ── the result ────────────────────────────────────────────────────────────
    def table(self, status: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, np.ndarray]:
        """``status`` (the table the lines come from) as the steps leave it, and its geometries in
        metres: a row for every piece of its lines, and one for every link. A link is a
        ``highway=footway`` with ``ped="noEvidence"`` and ``kept_by``, and nothing else."""
        rows = np.flatnonzero((self.source >= 0) | (self.on & self.ok))
        source, on = self.source[rows], (self.on & self.ok)[rows]
        link = source < 0
        out = status.iloc[np.where(link, 0, source)].reset_index(drop=True)
        blank = {"b": False, "i": -1, "f": np.nan}
        for column in out.columns.drop(out.geometry.name):
            values = out[column].to_numpy(copy=True)
            values[link] = blank.get(values.dtype.kind)
            out[column] = values
        same = np.array(
            [s >= 0 and self.line[r] is self.drawn[s] for r, s in zip(rows, source, strict=True)],
            dtype=bool,
        )
        shape = np.empty(len(rows), dtype=object)
        shape[same] = np.asarray(status.geometry.values)[source[same]]
        changed = gpd.GeoSeries(self.line[rows[~same]], crs=self.crs)
        if status.crs is not None and self.crs != status.crs:
            changed = changed.to_crs(status.crs)
        shape[~same] = np.asarray(changed.values)
        out = out.set_geometry(gpd.GeoSeries(self._joined(shape, rows, on), crs=status.crs))

        gone = self.gone_for[rows].copy()
        stays = self.stays_for[rows].copy()
        gone[gone == ""] = None
        for mark in ("tagged_cycleway", "outer_cycleway"):
            stays[on & self.columns[mark][rows] & (stays == "")] = mark
        stays[(stays == "") | ~on] = None
        out["highway"] = np.where(link, "footway", out["highway"].to_numpy(object))
        out["line_class"] = np.where(link, "walkway", out["line_class"].to_numpy(object))
        ped = out["ped"].to_numpy(object, copy=True)
        ped[on & out["ped"].isna().to_numpy()] = PED_NO_EVIDENCE
        out["ped"], out["in_network"] = ped, on
        out["removed_by"], out["kept_by"] = gone, stays
        out["drop"] = ~on & np.array([v is not None for v in gone], dtype=bool)
        return out, self.line[rows]

    def _joined(self, shape: np.ndarray, rows: np.ndarray, on: np.ndarray) -> np.ndarray:
        """``shape`` (the lines ``rows``, in any CRS) with the ends that are one node on one point:
        whoever builds a network from the lines joins them where they have the same coordinates. No
        end moves more than :data:`NODE_TOLERANCE`."""
        mine = np.flatnonzero(on)
        if not len(mine):
            return shape
        m = len(mine)
        ends = np.concatenate(
            [shapely.get_point(shape[mine], 0), shapely.get_point(shape[mine], -1)]
        )
        xy, one, point = np.unique(
            shapely.get_coordinates(ends), axis=0, return_index=True, return_inverse=True
        )
        point = point.ravel()
        node = self.node[rows[mine]].T.ravel()
        metres = np.concatenate([self.ends[rows[mine], 0], self.ends[rows[mine], 1]])[one]
        # A crumb of line, with both ends at the node, joins its two points already.
        crumb = np.flatnonzero(
            (node[:m] == node[m:]) & (self.length[rows[mine]] <= 2 * NODE_TOLERANCE)
        )
        group = components(len(xy), point[crumb], point[crumb + m])
        # The point of the first line stays where it is: one of OSM comes before a link.
        rank = np.full(len(xy), len(shape))
        np.minimum.at(rank, point, np.r_[mine, mine])
        goal = np.arange(len(xy))
        order = np.lexsort((rank, node[one]))
        for own in np.split(order, np.flatnonzero(np.diff(node[one][order])) + 1):
            if (group[own] == group[own[0]]).all():
                continue
            still = own[group[own] == group[own[0]]]
            for g in dict.fromkeys(group[own].tolist()):
                more = own[group[own] == g]
                if g != group[own[0]]:
                    far = np.hypot(*(metres[more][:, None] - metres[still][None]).T).T
                    i, j = np.unravel_index(far.argmin(), far.shape)
                    if far[i, j] <= NODE_TOLERANCE:
                        goal[more[i]] = still[j]
                        more = np.delete(more, i)
                    still = np.r_[still, more]
        out = shape.copy()
        for k in np.flatnonzero(goal[point] != point):
            i, e = mine[k % m], 0 if k < m else -1
            coords = shapely.get_coordinates(out[i])
            coords[e] = xy[goal[point[k]]]
            out[i] = shapely.LineString(coords)
        return out


def walk(
    graph: dict,
    start: dict[int, float],
    goal: dict[int, float],
    limit: float,
    without: Iterable[int] = (),
) -> float:
    """The length of the shortest way between two sets of nodes (``{node: metres more}``) over
    :meth:`Lines.graph`, infinite beyond ``limit``; never on the lines ``without``."""
    heap = [(d, n) for n, d in start.items()]
    heapq.heapify(heap)
    seen, best = set(), np.inf
    while heap:
        d, n = heapq.heappop(heap)
        if d > limit or d >= best:
            break
        if n in seen:
            continue
        seen.add(n)
        if n in goal:
            best = min(best, d + goal[n])
        for m, length, i in graph.get(n, ()):
            if m not in seen and i not in without:
                heapq.heappush(heap, (d + length, m))
    return best if best <= limit else np.inf


def text(values: np.ndarray) -> np.ndarray:
    """A column as strings, for numpy's string functions."""
    return values.astype(str)
