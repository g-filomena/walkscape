# From OSM to a pedestrian network: the rules, in order

walkscape builds a pedestrian network from OpenStreetMap. It keeps only what people walk on.
Where it is not clear, it keeps the representation people can most plausibly walk: a drawn
sidewalk rather than the road centreline beside it, and a road with nothing drawn beside it
rather than nothing at all.

The rules run in five stages. Each stage only sees what the previous one let through:

| stage | what it decides | output |
|---|---|---|
| [0. Download](#0-download) | nothing: take every `highway=*` with all its tags | raw ways |
| [1. Cut at junctions](#1-cut-at-junctions) | nothing: one line per stretch between junctions | lines |
| [2. Line classes](#2-line-classes) | what kind of line is it? | labels |
| [3. Street groups](#3-street-groups) | which roads form one street, and how? (**all** roads, walkable or not) | groups and roles |
| [4. Per-road decision](#4-per-road-decision) | is this centreline a duplicate of drawn sidewalks? | removed / kept |
| [5. Pedestrian filter](#5-pedestrian-filter) | is the line walkable at all? | the walkable lines |
| [6. Network](#6-network) | build nodes and edges, report | network + report |

**The rules come before the filter.** Street groups and rules see every road of the download,
whatever the filter will make of it. A `foot=no` central carriageway still makes the roads
beside it side roads, and a `foot=no` side road is still a side road. The filter only decides,
at the end, what is in the network. One exception runs the other way: **only a walkway the
filter keeps can stand for a road's sidewalk.** A road is removed only when the walkway that
replaces it stays.

The examples in italics are roads of Turin, with the number of the edge they were checked on.

---

## 0. Download

All `highway=*` features in the area, **with every tag**. They are downloaded through
cityImage's `features_from_osm`, which takes a place name, an address or point with a distance,
or a polygon.

Everything is downloaded, including roads pedestrians may not use. A `foot=no` carriageway never
enters the network, but it is still part of its street's cross-section: the central carriageway
of a corso is what makes the roads beside it side roads ([stage 3](#3-street-groups)). The rules
need the full picture to decide what to remove.

## 1. Cut at junctions

An OSM way runs through junctions. The rules judge a road stretch by stretch, as on a
network: what is beside it, and which road it continues in line. So every way is first cut at
the vertices it shares with another way (`split_at_junctions`). Ways that cross without a
shared vertex, such as a bridge over a road, are not cut. Nothing is merged and nothing is
removed.

## 2. Line classes

This stage labels every line that passed the filter once, so the rules can refer to the labels.
The only removal is the plain cycleway.

| class | what it is | role in the rules |
|---|---|---|
| **walkway** | `footway` (any, including `footway=sidewalk`), `pedestrian`, `path`, `track` | sidewalk geometry, if the filter keeps it; always closes a street (3.4) |
| **sidewalk line** | `footway=sidewalk` | evidence on an **untagged** road |
| **hybrid cycleway** | `cycleway` + `foot=yes\|designated` | a walkway and a sidewalk line |
| **plain cycleway** | `cycleway` with no `foot` | **removed** before anything else: not walkable |
| **park path** | a generic footway, path or track beside an untagged road | **not** evidence |
| **road** | anything else: carriageways, walkable or not (`foot=no`, motorway…) | takes part in street groups and is judged by the rules; the filter decides later whether it can be in the network |

*A plain cycleway (47639) is removed. The hybrid cycleway beside it stays and counts as
a sidewalk.*

*Corso Mortara: the generic footways of the park (36272–36275) are not sidewalks of the road.
Only the hybrid cycleway counts.*

## 3. Street groups

A corso, its side roads (*controviali*) and the two carriageways of a dual carriageway are one
street. The per-road rules need to know which role each road plays. The group rules run in
this order, on every road of the download:

| # | rule | default |
|---|---|---|
| 3.1 | Roads with the **same name**, parallel, within the street width and side by side over at least half of one of the two, are one street. An unnamed road takes the name of the same-class road it continues in line. Context roads take part | angle 20°, width read from the city (44 m in Turin), 50 % alongside |
| 3.2 | Left out: a road that turns back by more than 135° within 50 m, and two roads sharing both ends (a bus bay) | 135°, 50 m |
| 3.3 | **A road's place is read from the drawing, never from its class.** With others of the street on both sides over ≥ 50 % of its length it is in the **middle**; with others on one side only it is an **outer** road (`street_role`) | 50 % |
| 3.4 | **Two roads with a walkway between them are not one street**, unless the street has a road in the middle | 50 % |
| 3.4b | **Two roads with buildings between them are never one street**, whatever their name: the road behind the houses is not the street in front (Via Plava). Read on the roads joined in line. The OSM buildings of the area are a required input; roofs, carports, underground buildings and those under 20 m² do not count | 50 % |
| 3.5 | **Two roads that drift apart are not of one street**: their distance spreads by ≥ 8°, or they run at ≥ 10° on average. A slip road from one road of a street to another is in its middle | 8°, 10° |
| 3.6 | A street with no road in the middle is a **dual carriageway**: both its roads are outer | — |
| 3.7 | **Squares are never grouped.** Roads named as a square are judged one by one | `square_name_patterns` |

Squares are recognised by name, because a group's roads almost never close a ring around them.
The default list covers Italian (`piazza`, `piazzale`, `piazzetta`, `largo`), French (`place`,
`placette`, `parvis`), English (`square`, `plaza`, `circus`) and German (`platz`, `markt`).

*Corso Bolzano (3.4): 4860 is in the middle, so the footway does not part the street. 4860 goes,
4364 goes for the sidewalk outside it, and 2597, with nothing drawn outside it, stays.*

*Corso Moncalieri (3.5): 6514 moves away from 18 (13 → 37 m) and ends blind. It is an access road,
not a side road.*

*Corso Casale (3.3): the third road runs beside only 27 % of the carriageways, so neither is in the
middle, and 412 and 3356 are outer roads.*

*Piazza Statuto (3.7): its roads are no street, and are judged one by one.*

## 4. Per-road decision

Each road (not a walkway) is tested in order, and **the first rule that applies decides**. The
rule that removed a road is in its `removed_by` column.

| rule | `removed_by` | applies to | the road goes when… |
|---|---|---|---|
| **P1** | `tagged` | a road with a sidewalk tag (`yes`, `both`, `left`, `right`, `separate`) | a walkway (any, porticoes included) runs along **every tagged side**, coverage ≥ 0.5. Untagged and `no` sides are not checked. If not, P1 does not decide, but the tag counts as evidence |
| P1-b | `tagged` | an untagged road continuing a tagged one in line | as P1, with the carried tag |
| P1-a | — | P1 on a road in the middle | another road never counts as the sidewalk of a tag, so P2 decides |
| **P2** | `main_carriageway` | a road in the middle of its street | always: the outer roads carry the pedestrians |
| **P2-b** | `side_road` | an outer road of a street with a road in the middle | a sidewalk line runs along its **outer** side (≥ 0.5). The inner side faces the street |
| **P3** | `dual_carriageway` | each road of a street with none in the middle | a sidewalk line runs along its **outer** side (≥ 0.5). The inner side faces the twin |
| **P4 / P6** | `sides` | any other road, of any class | **every side** has a sidewalk line (≥ 0.8) or is tagged `no`, and at least one has a line |
| **P5** | `unevidenced` | a road with no evidence at all | **never by default** (`unevidenced="keep"`): people walk on it. With `unevidenced="remove"`, from `min_rank` (`tertiary`) up |

*Via Po 49497 (P1): `sidewalk=separate`, and the porticoes run along both sides. The centreline
goes.*

*Corso Marche 2178 (P1-b): it carries `sidewalk=yes` from the road it continues, but nothing
is drawn. Kept.*

*Corso Castelfidardo (P1-a ⇒ P2): the tag of 45831 finds no walkway, but the street has side
roads, so P2 removes the carriageways. The side roads have sidewalks outside them, so P2-b
removes them too.*

*Corso Galileo Ferraris (P2, P2-b): F – S – M – S – F. The carriageway goes because there are
side roads, and the side roads go because each has a sidewalk outside it. Only the sidewalks
are left.*

*Viale Primo Maggio 3289 / 3288 (P3): sidewalks on both outer sides, so both carriageways go.*

*Corso Mortara (P3): 41797 has a hybrid cycleway on its outer side and goes. 12092 has nothing on
its side and stays.*

*Via Fratelli Calandra 24231 (P6): sidewalk lines on both sides. It goes.*

*Corso Unità d'Italia 44819 (P5): only park paths beside it, which are not evidence. Kept.*

*Strada Val Salice 4720 (P5): no tag, nothing drawn. Kept by default.*

## 5. Pedestrian filter

Each line is tested in this order, and the **first match decides**. The filter runs after the
rules: a line that fails it has already played its part in the street groups, and it is left
out of the network only now.

| # | the line is… | result |
|---|---|---|
| 5.1 | `motorway`, `motorway_link`, `trunk`, `trunk_link`, `busway`, `construction`, `proposed`, `raceway` | out |
| 5.2 | `area=yes` | out |
| 5.3 | `foot` = `no`, `use_sidepath`, `discouraged`, `private` | out |
| 5.4 | `access` = `private` or `no`, without `foot` = `yes`, `designated`, `permissive`, `destination` or `official` | out |
| 5.5 | a `footway=sidewalk`, with `sidewalk_policy="centrelines"` | out |
| 5.6 | a `cycleway` | in with evidence, else out |
| 5.7 | `footway`, `pedestrian`, `path`, `steps`, `corridor`, `track`, `bridleway` | in |
| 5.8 | `living_street` | in |
| 5.9 | `residential`, `tertiary`, `secondary`, `primary`, **`unclassified`** | in; `ped="noEvidence"` without evidence |
| 5.10 | `service=alley` | in; `ped="noEvidence"` without evidence |
| 5.11 | anything else: `service`, `*_link`, `road`, unknown values | **in only with evidence** |

*Evidence* is a `foot` tag that allows walking (as in 5.4), or a `sidewalk*` tag saying a
sidewalk is there: `yes`, `both`, `left`, `right` or `separate`.

**When in doubt, walkable.** A road where people plausibly walk on the carriageway stays in
(5.9, 5.10) and is flagged `noEvidence`. A slip road (`*_link`) or a generic service road
without evidence is not a place people walk (5.11).

> Decided on 2026-11-30: `unclassified` moved from 5.11 to 5.9. The old
> cityImage filter dropped untagged unclassified roads, which emptied the Turin hills: about
> 1,000 roads, of which `Torino_edges.gpkg` keeps 146.

*Strada Mongreno, in the Turin hills: no sidewalk, no tags, and people walk on the road. Kept
(5.9).*

*Corso Venezia 15815, a `primary_link` with `sidewalk=right`: there is evidence, so it is kept
(5.11).*

## 6. Network

The lines left after stages 4 and 5 become nodes and edges with cityImage's `network_from_lines`. A
removal that cuts part of the network off is **not undone**, and the network is not cleaned
(pseudo-nodes, islands and dead ends are left to cityImage's `clean_network`). The report is in
the edges' `attrs["sidewalk_report"]`:

- what each rule removed, in edges and km;
- how many removals leave a detour: the ends of the removed road are further apart in the
  network than `max(1.5 L, L + 50 m)`;
- the roads tagged `separate` that are **still there**, which is where the data or the rules
  deserve a look;
- the street width used;
- what the filter left out, in edges and km per highway class.

On Turin (2026-11-16, defaults): 4,211 edges (202.5 km) removed, leaving 37,682 edges
(2,038 km).

## Parameters

| parameter | default | stage |
|---|---|---|
| `sidewalk_policy` | `"sidewalks"`: stages 2–4 run. `"centrelines"`: one line per street, sidewalks dropped by 5.5 | 1 |
| `unevidenced` | `"keep"` | 4 (P5) |
| `min_rank` | `"tertiary"` | 4 (P5) |
| `square_name_patterns` | Italian, French, English, German | 3.7 |

The angles, coverages and distances of stages 3–4 are module constants in
`walkscape/from_osm/sidewalks.py`. The street width is read from each city's data.
