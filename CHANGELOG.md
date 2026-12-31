# Changelog

All notable changes to **walkscape** are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). It is an alpha: until 1.0 a minor version can change rules
and column names.

## [Unreleased]

## [0.7.0] — 2026-12-31

The first release: the OSM modules (`from_osm`, `streets`, `isovists`), on cityImage 3. Entries by date,
newest first.

### 2026-12-31 — cycleways, and the last pieces in the junctions

- **A cycleway closed to walkers never takes the place of a road.** The rule that let a `foot=no` cycleway
  stand for the outer side of a street is gone, with its exceptions.
- **Cycleways are judged again with the network in one piece** (`docs/osm_manual.md`, section 7.4): one that
  joins two parts of it comes back, unless closed to walkers (`joins_network`); one in the middle of a
  street goes (`middle_cycleway`), and so does one with a walkway beside it (`doubled_line`), but not a path
  of a park. A `service` road with sidewalks in its tags stays, and the cycleway between it and the
  carriageway goes.
- **Junctions**: a ring of walkways closed by an arcade counts, and so does one whose crossings do not meet
  at the corners: they are joined. A piece of road that people walk round goes, and so does a road tagged
  `separate` whose sidewalks are drawn far from it.
- **What the roads that went leave** is joined to the walkway beside it, at the crossings of the map first of
  all, or goes with them. The last piece of a street beside a garden comes back (`last_piece`).
- A crossing marked as a point is not drawn where a walkway goes over the road beside it already, and a
  cycleway is not moved to it.

### 2026-12-28 — crossings at the end, and sidewalks drawn from the tags

- **`draw_sidewalks`**, a new option of `pedestrian_osm_status`, `pedestrian_osm_features` and the network
  functions, off by default: a `residential` street with `sidewalk=both` and nothing drawn beside it gives
  way to a line on each side, at the distance its houses suggest, with corners and crossings
  (`drawn_sidewalks`, `drawn_sidewalk`, `drawn_crossing`). They are deduced, not mapped.
- **A last round of steps on the crossings** (`docs/osm_manual.md`, section 7.4): crossings marked as points
  are drawn between the two sidewalks, along the street that is crossed with them; the pieces of road
  they make useless go; crossings drawn too short are carried on; traffic islands are crossed.
- **Slip roads with no sidewalk of their own and elevators go** (`slip_road`, `elevator`), and so does a
  `service` road with a walkway along 90 % of one side.

### 2026-12-27 — roundabouts, junctions, links: the network ends in one piece

- **A new last stage** (`walkscape.from_osm._cleaning`) works on the network the road rules leave, a step at
  a time; every step is in `docs/osm_manual.md`:
  - roundabouts are walked round: the ring goes, and the way round is the one on the map, with only its
    missing sides added (`roundabout`, `closes_ring`, `ring_link`);
  - what is left in the middle of a junction goes, and so do short dead ends, zebra pieces that lead
    nowhere and parts joined to nothing under 300 m (`junction`, `stub`, `crossing_to_nothing`,
    `walkway_stub`, `detached`);
  - roads on a bridge with its own footway, ramps of long underpasses and roads that go on only as
    motorways or slip roads go (`bridge`, `underpass_ramp`, `motor_only`);
  - what ends in nothing is joined to the line in front, straight on or at a right angle, at a crossing of
    the map first of all (`corner_link`, `end_link`, `road_link`, `gap_link`, `crossing_point_link`);
  - lines are cut where they cross, and two ends at one node have the same coordinates.
- **Two new inputs**: `crossings`, the crossings OSM marks as points (`crossings_from_osm`), and `area`,
  where the data is complete. `pedestrian_network_from_osm` finds both by itself.
- **Cycleways stand for a missing sidewalk** when their tags say they have one (`tagged_cycleway`), or when
  they are the outer side of a street (`outer_cycleway`).
- **A road walked on both sides goes**, whatever the type or name of the walkways (`walked_sides`).
- **`access=no` and `private` are not read on `primary`, `secondary` and `tertiary` roads**; `foot=no`
  always is.
- **A `service` road or a car park never makes a road the middle of a street.** Short tunnels stay
  (`short_tunnel`), and an outer road goes for a path in the green too.
- `street_class` leaves every added link its own `highway`, not only the links of the squares.

### 2026-12-25 — isovists without cityImage

- **`walkscape.isovists.isovist_measures`**: the measures of one isovist (area, compactness,
  occluding edges and their length) are walkscape's, moved from cityImage, which removes
  `isovist_measures` in 3.3.0. `street_isovists` no longer needs cityImage; its results are the
  same.

### 2026-12-24 — no road back for a long way round; sidewalks that stop short; the manual

- **A removed road no longer goes back because the way round is too long** (`kept_by="long_detour"` is
  gone). Nearly all of them had a walkway drawn beside them, and stood twice in the network. The lines
  that join a part cut off still go back (`reconnects`), and the report still counts the roads whose
  ends are left far apart (`removed_detoured`).
- **`fill_sidewalks`**, a new option of `pedestrian_osm_status`, `pedestrian_osm_features`,
  `pedestrian_network_from_osm_features` and `pedestrian_network_from_osm`, off by default: a drawn
  sidewalk that stops short is carried on along a residential road whose own tags say there is a
  sidewalk on that side (`kept_by="sidewalk_fill"`).
- `docs/osm_manual.md` says how every OSM line is decided and what wins over what. It replaces
  `docs/sidewalks_guide.md`, which was behind the code.

### 2026-12-24 — the class of the street; buildings between two roads

- **`street_class`** (`walkscape.streets.street_corridors`, `label_streets`): the class of the
  street each edge belongs to, an OSM `highway` value. Where sidewalks replace a carriageway its
  class left the network with it. A sidewalk and a side road take the highest class among the
  roads of their street within `max_width` of the edge's midpoint, reference roads included; a
  sidewalk of no street along an unnamed road the class of that road; every other edge, crossings
  and links that are not in OSM among them, its own `highway`. Unnamed `reference_roads` were
  dropped, and now serve for this only. `highway`, the geometry and the other three columns do
  not change.
- **Two roads with buildings between them are not one street**, whatever their name: the service
  road behind the houses of Via Plava made its south carriageway the middle of three roads, and
  268 m of sidewalk went with it. Read on the roads joined in line, over at least half of the
  points where they are side by side.
- **The buildings are required.** `pedestrian_osm_status`, `pedestrian_osm_features`,
  `pedestrian_network_from_osm_features`, `sidewalk_side_status`,
  `centrelines_with_mapped_sidewalks`, `drop_mapped_centrelines` and `label_streets` take
  `buildings` right after the highways; `pedestrian_network_from_osm` downloads them, and stops
  if none come. New: `walkscape.from_osm.buildings_from_osm`.

### 2026-12-23 — the package is `walkscape`

- Renamed from `walk2graph`, with the OSM network in **`walkscape.from_osm`** (`sidewalks`, `_osm`;
  its public functions are importable from the subpackage) and `walkscape.streets` and
  `walkscape.isovists` beside it.
- The pipeline from polygons of walkable areas (`walk2graph`, up to 0.6.0) is not in the repository
  for now, nor are its tests and notebook. `requirements.txt` is gone: `pyproject.toml` lists the
  dependencies.

### 2026-12-23 — OSM: streets read from the drawing, junctions

Measured on Turin and Krakow.

- **A road's place across its street comes from the drawing, not from its class.** With roads of
  its street on both sides it is in the middle and goes; with roads on one side only it is an
  outer road and goes only with a sidewalk line on its outer side. A controviale that OSM tags
  `tertiary` for a stretch is a controviale (Corso Francia 1503878709). `street_role` is now
  `"middle"` or `"outer"` (was `"main"` / `"side_road"`), `side_road_left_out` only
  `"diverging"`; a street needs no `tertiary` road.
- **Junctions.** The roads inside a closed ring of walkways and crossings go
  (`removed_by="junction"`), except a named street that lies mostly inside with no walkway
  beside it. Squares and roundabouts always go.
- **Half-drawn crossings** are carried on, straight ahead, to the walkway in front
  (`kept_by="crossing_link"`).

### 2026-11-30 — OSM: download, rules, then the pedestrian filter

cityImage 3.0.0 removed its `pedestrian` module (`filter_pedestrian_osm_features`,
`pedestrian_network_from_osm_features`), on which the OSM functions stood. They now take only
cityImage's `features_from_osm` and `network_from_lines` (`cityImage>=3.0.0`). The chain is in
`docs/sidewalks_guide.md` (now `docs/osm_manual.md`).

- **The pedestrian filter is walkscape's** (`walkscape.from_osm._osm.pedestrian_status`), copied from
  cityImage 2.x with one change: an `unclassified` road with no tags is kept (`ped=
  "noEvidence"`), like a residential one. `service` (but alleys) and `*_link` still need
  evidence.
- **The rules come before the filter.** Every road of the download, walkable or not, takes part
  in the street groups and is judged by the rules: a `foot=no` side road is still a side road
  (Corso Regina Margherita). The filter then decides what is in the network. **Only a walkway
  the filter keeps can stand for a road's sidewalk**, and every walkway still closes a street.
- **Ways are cut at junctions first** (`split_at_junctions`), as the rules were tuned on a
  noded network. Nothing is merged or removed: the network is left for `clean_network`.
- **`sidewalk_policy`** is `"sidewalks"` (default) or `"centrelines"`; `"keep_both"` is gone.
- New public API in `walkscape.from_osm.sidewalks`: `pedestrian_network_from_osm(query, ...)`,
  `pedestrian_network_from_osm_features`, `pedestrian_osm_features`, `pedestrian_osm_status`
  (every line with what each stage made of it), `split_at_junctions`; and
  `walkscape.from_osm._osm.highways_from_osm`. They replace `sidewalk_osm_features` and
  `sidewalk_network_from_osm_features`. `label_streets` defaults to `"sidewalks"`.
- The report adds what the filter left out, per highway class, and the network size.

### 2026-11-16 — road centrelines beside drawn sidewalks: evidence per road

Implemented in `walkscape/from_osm/sidewalks.py`.

- **Line classes.** A plain cycleway (no `foot`) is not walkable and is removed.
  A *sidewalk line*, the evidence on an untagged road, is `footway=sidewalk` or
  a hybrid cycleway (`foot=yes|designated`). A generic footway, path or track
  (a park path) is not one: Corso Mortara 36272–36275.
- **Street groups.** Squares are never grouped (`SQUARE_NAME_PATTERNS`,
  Italian, French, English and German names). Two roads with a walkway between
  them over half their shared length are not one street (Corso Bolzano 2597).
  A chain of side roads diverging ≥ 8° or at ≥ 10° on average is no side road
  (Corso Moncalieri 6514, Via Madama Cristina 9231, Corso Venezia 41636). A
  group has side roads only when they cover ≥ 50 % of its main carriageways,
  measured on the whole street (Corso Casale 412/3356 is a dual carriageway).
- **Per road, first rule wins.**
  - *tagged*: a sidewalk tag, its own or carried along the carriageway, is
    checked on the tagged sides only. If any walkway is drawn there (porticoes
    of Via Po 49497 included), the road goes. A tag with nothing drawn does not
    decide, but it counts as evidence.
  - *main_carriageway*: a main carriageway with side roads goes, even when its
    tag finds nothing (Corso Castelfidardo 45831).
  - *side_road* / *dual_carriageway*: the road goes with a sidewalk line on
    its outer side; the inner side faces the street. Corso Mortara: 41797 goes,
    12092 stays.
  - *sides*: any other road, **of any class**, goes with sidewalk lines on
    every side (Via Sospello 3455).
  - *unevidenced*: a road with no evidence at all **stays** by default.
    `unevidenced="remove"` removes them from `min_rank` (`tertiary`) up.
- Turin, default: 4,211 edges (202.5 km) removed, against 2,703 (184 km) on
  2026-11-14; 795 removals leave a detour (915).

### 2026-11-14 — road centrelines beside drawn sidewalks: streets first, then sides

Rewritten from the 2026-11-13 version.

- **Step 1, the street's cross-section.** Roads of the same name side by side
  (parallel within 20°, within the street's width, over half of the shorter
  one) are one street group. The `foot=no` roads the pedestrian filter left
  out take part (`carriageways=`). A group needs a `tertiary` or higher road
  (a main carriageway); `residential` and lower roads in it are side roads.
  **Where a group has side roads, its main carriageways go**, whatever their
  tags (Corso Ferrucci, Via Ala di Stura 44992 and 642, Corso Casale 9001).
  Kept out of the groups: a road turning back more than 135° within 50 m
  (Via Servais 1927, a U-turn; the internal road of Corso Chieri 13562), and
  a road sharing both ends with the other (a bus bay, Corso Palermo). An
  unnamed road takes the name of the same-class road it continues in line
  (Corso Ferrucci 48943). A piece of carriageway up to 40 m long, in line at
  both ends with grouped roads of its name and class, joins them (Corso
  Galileo Ferraris 48858, across Via Tirreno).
- **Step 2, what is left.** A main carriageway in a group without side roads
  (a dual carriageway) stays only if a sidewalk is tagged on it
  (`sidewalk=yes|both|left|right`) or carried to it: along the same
  carriageway, forward and back, through the one segment in line at each end,
  up to the first segment with sidewalk tags of its own, never to the other
  carriageway (Via Reiss Romoli). Every other road goes when its sides are
  `walkway` or `no` and one is `walkway`. Sidewalk lines are footway,
  pedestrian, path and track, and a cycleway with `foot=yes|designated`; not
  steps, corridor, bridleway or a plain cycleway. An untagged side counts as
  `walkway` by geometry alone (80 %) only on a `tertiary` or higher road; a
  side tagged `separate` at 50 %.
- **The street's width is read from the city**, not fixed:
  `carriageway_offset` bins the distances between same-name roads side by
  side and takes where the histogram drops to three times its background
  after the peak; 40 m with a warning when the city has too little of it.
  Turin: 46 m.
- Gone: the `carriageway` side state and the "between two side roads" test
  (both replaced by step 1), and the pass that put back removals cutting part
  of the network off. Isolated pieces are left for a look by hand.
- `sidewalk_side_status` returns, per road, `street`, `street_group`,
  `street_role`, `turns_back`, `sidewalk_carried` and `removed_by`
  (`main_carriageway`, `dual_carriageway`, `sides`). The report counts each
  step and carries the street width with its histogram.
- Turin (`Torino_edges.gpkg`, 41,893 edges, 1,427 `foot=no` roads), 25 s:
  1,936 street groups; removed 745 main carriageways (60.1 km), 1,346 dual
  carriageways (97.5 km), 612 roads by their sides (26.4 km); 915 removals
  leave their ends beyond the detour limit or apart. Edges tagged `separate`
  left: 601 (30.1 km).

### 2026-10-21 — sidewalks, streets and isovists, from cityImage

- Added `walkscape.from_osm.sidewalks`: `sidewalk_network_from_osm_features` (and
  `sidewalk_osm_features`), the walking-surface network that was cityImage's
  `sidewalk_policy="sidewalks"`, with its rule fixed: a road's centreline goes
  only when each side is `separate` or `no`, at least one is `separate`, and a
  walkway is actually drawn along every `separate` side (parallel, on that
  side, within 25 m, at 80% of points every 10 m; `sidewalk_coverage`,
  `centrelines_with_mapped_sidewalks`). cityImage dropped any road with a
  `separate` among its `sidewalk*` tags, so `sidewalk:left=separate` +
  `sidewalk:right=yes` lost the right sidewalk, and a road tagged `separate`
  with no walkway drawn beside it left a hole in the network. Left and right
  follow the way's direction, as in OSM.
- Added `walkscape.streets`: `street_corridors` (the street each edge of a
  network belongs to: `street_id`, `street_name`, `street_role`, without
  changing the network) and `label_streets` (the same for a network from
  `cityImage.pedestrian_network_from_osm_features`, against the roads it left
  out). Moved from cityImage before release, where they were
  `street_corridors` and that function's `label_streets=True`.
  `label_streets(..., sidewalk_policy="sidewalks")` labels the sidewalk
  network, whose dropped centrelines take part as reference roads. On Turin's
  41,893 OSM edges: 2,345 streets in six seconds.
- Added `walkscape.isovists`: `street_isovists`, isovists from points along
  every street summarised per street (`iso_area_mean`, `iso_area_min`,
  `iso_compactness_mean`, `iso_occlusions_mean`, `iso_occlusivity_mean`).
  Moved from cityImage before release; the measures on one isovist stay there
  as `cityImage.isovist_measures`. Turin's 41,893 streets take about a minute
  on eight processes.
- Extra `streets` (`cityImage>=2.2.0`), needed by the networks, `label_streets`
  and `street_isovists`; `street_corridors` and `sidewalk_coverage` need only
  the core dependencies. OSM tag helpers shared by the three are in
  `walkscape/from_osm/_osm.py`, copied from cityImage, whose versions are private.

