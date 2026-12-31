# Extraction of pedestrian networks from OpenStreetMap: rules and hierarchy

`walkscape.from_osm` converts the streets of OpenStreetMap into a network of the lines where people
walk. Where the sidewalks of a street are mapped, they are included in the network and the road
centreline is removed. Where they are not, the road is kept, since it is the best available
representation of where people walk. When the removal of a road leaves a sidewalk without a connection, a
short link is added.

This manual describes the rules on which each decision is based, and the order in which they are
applied. The order is as relevant as the rules themselves: the presence of a line in the network usually
depends on which rule was applied first.

1. [Principles](#1-principles)
2. [Overview of the hierarchy](#2-overview-of-the-hierarchy)
3. [Input data, line types, distances and streets](#3-input-data-line-types-distances-and-streets)
4. [Rules for the removal of roads](#4-rules-for-the-removal-of-roads)
5. [Examples in cross-section](#5-examples-in-cross-section)
6. [Roundabouts and junctions](#6-roundabouts-and-junctions)
7. [Links and reinstated lines](#7-links-and-reinstated-lines)
8. [Pedestrian filter](#8-pedestrian-filter)
9. [Pedestrian areas](#9-pedestrian-areas)
10. [Inspecting the rules applied](#10-inspecting-the-rules-applied)
11. [Parameters](#11-parameters)
12. [Limitations](#12-limitations)

---

## 1. Principles

1. **Geometry has priority over classification.** The role of a road in its street is derived from the
   lines on the map and not from its class. A `tertiary` road located where a side road would be is
   treated as a side road.
2. **A road is removed only when it is replaced by mapped lines**, namely its sidewalks, a cycleway on
   its outer side, or the outer roads of its street.
3. **When the information is not sufficient, the road is kept.** The absence of tags and of mapped
   sidewalks is not a reason to remove a road.
4. **The middle of a junction is not a walking space.** The roads inside a ring of walkways and
   crossings, and the ring of a roundabout, are not considered as lines where people walk.
5. **Mapped crossings have priority.** Any line that has to traverse a road does so at a crossing mapped
   as a line; if this is not available, at a crossing mapped as a point on the road; otherwise, at the
   distance that is usual in the city.
6. **Links are straight or perpendicular.** They never run diagonally, through a building, or over a road
   that is not in the network. Only a crossing can be oblique, when the street that it follows is.
7. **The length of a detour is not a criterion** for keeping a road or for reinstating it. Only the
   mapped geometry is considered.
8. **The rules are not specific to any city.** The width of the streets, the distance between a sidewalk
   and its road, and the distance between a crossing and a roundabout are derived from the data of the
   city under analysis.

## 2. Overview of the hierarchy

The stages are executed in the following order. Each of them is applied to the output of the previous
ones.

| Stage | Purpose | Possible outcome |
|---|---|---|
| **A. Preparation** | description of the input data | the ways are split at junctions; line types, distances and streets are identified, along with the cycleways that can replace a sidewalk |
| **B. Road rules** | identification of the roads that duplicate the lines mapped beside them | a road is removed ([section 4](#4-rules-for-the-removal-of-roads)) |
| **C. Filter and areas** | identification of the lines where walking is allowed, and of the squares connected to the network | lines that are not walkable are excluded ([section 8](#8-pedestrian-filter)); disconnected outlines are removed ([section 9](#9-pedestrian-areas)) |
| **D. Duplicates** | identification of lines that represent the same path, and of roads that only lead to motor traffic | cycleways that do not replace any road, roads on a bridge with a footway, ramps and slip roads are removed ([section 4.3](#43-roads-without-pedestrian-continuity)) |
| **E. Roundabouts** | representation of how people walk around a roundabout | the ring is removed and the path around it is completed ([section 6.1](#61-roundabouts)) |
| **F. Junctions** | cleaning of the middle of the junctions | remaining pieces and stubs are removed ([section 6.2](#62-junctions)) |
| **G. Links** | connection of the lines that were left with a loose end | links are added, straight on or at a right angle ([section 7.1](#71-links)) |
| **H. Repair and cleaning** | verification that no side with houses is left without a line, and that no part is disconnected | a road is reinstated ([section 7.2](#72-reinstated-lines)); loose ends and islands are removed ([section 7.3](#73-final-cleaning)) |
| **I. Crossings and cycleways** | identification of the lines that are redundant given the mapped crossings, and of the cycleways that pedestrians need | crossings are added or extended, the remaining pieces of road between them are removed, cycleways are reinstated or removed ([section 7.4](#74-crossings-and-cycleways)) |

The filter is applied after the road rules because a road where walking is not allowed still contributes
to the structure of its street: for instance, the central carriageway of a boulevard, tagged `foot=no`,
is what defines the roads beside it as side roads. The filter is consulted beforehand in one case only:
**a walkway that it would exclude never replaces a sidewalk.** The only exception is the cycleway on the
outer side of a street, unless it is closed to pedestrians
([section 3.2](#32-line-types)).

### Conflicting information

| Information | Conflicting information | Priority |
|---|---|---|
| the geometry | the class of the road | the geometry |
| two roads share the same name | a building is located between them | the building: they are two streets |
| two roads share the same name | a walkway runs between them | the walkway: they are two streets, unless the street has a road in the middle |
| a tag indicates a sidewalk | no sidewalk is mapped there | the geometry: the tag only indicates where to search |
| a sidewalk tag confirmed by the geometry | the position of the road in its street | the tag |
| a sidewalk tag not confirmed by the geometry | the road is in the middle of its street | the position: the road is removed |
| the sidewalk tags of a road | the tags transferred from the road that it continues | the tags of the road itself |
| two rules can be applied to the same road | | the first one |
| a rule of stage B removes a road | a part of the network is disconnected | the network: the shortest lines are reinstated |
| the road of a street has no sidewalk, tagged or mapped | a cycleway runs on its outer side | the cycleway: it is kept and the road is removed |
| a `cycleway` is tagged `foot=no` | a road runs beside it, whatever its tags | the road: a line closed to pedestrians never replaces a road |
| a cycleway runs between the carriageway and a `service` road | the tags of the `service` road indicate sidewalks | the `service` road, which represents the side of the street |
| a cycleway is open to pedestrians | a walkway runs beside it | the walkway along a street; both in a park |
| `access=no` or `private` | the road is `primary`, `secondary` or `tertiary` | the class: on a main road the tag may derive from works completed long before |
| a crossing is mapped as a line | a straighter link could be obtained elsewhere | the crossing |
| a road runs straight through a junction and continues | the junction is surrounded by a ring of walkways | the road, unless the ring only consists of walkways and is compact |
| a rule removes a road | the path around it is longer | the rule: the lines that replace the road are mapped, and the road would duplicate them |
| the filter excludes a line | a rule kept the line for a specific reason (`kept_by`) | the rule |
| no information is available | | the road is kept |

### Decision process for a road

```mermaid
flowchart TD
    A(["In a tunnel, without a sidewalk tag of its own?"])
    B(["Sidewalks tagged, and a walkway mapped on every tagged side?"])
    C(["Position in its street?"])
    D(["Walkway or cycleway along its outer side?"])
    E(["Each side has a sidewalk line or is tagged no, at least one line?"])
    F(["Can both sides be walked along mapped walkways?"])
    A -- no --> B -- no --> C
    A -- "yes, over 60 m" --> A1["removed: tunnel"]
    B -- yes --> B1["removed: tagged"]
    C -- "in the middle" --> C1["removed: main_carriageway"]
    C -- "outer road" --> D
    C -- "in no street" --> E
    D -- yes --> D1["removed: side_road or dual_carriageway"]
    D -- no --> F
    E -- no --> F
    E -- yes --> E1["removed: sides"]
    F -- yes --> F1["removed: walked_sides"]
    F -- no --> K["kept"]
    classDef gone fill:#fde0dc,stroke:#c62828,color:#000
    classDef kept fill:#dcedc8,stroke:#558b2f,color:#000
    classDef ask fill:#f5f5f5,stroke:#757575,color:#000
    class A1,B1,C1,D1,E1,F1 gone
    class K kept
    class A,B,C,D,E,F ask
```

---

## 3. Input data, line types, distances and streets

### 3.1 Input data

The extraction is based on the following datasets:

- **All the `highway=*` lines** of the area with their tags, including the roads closed to pedestrians.
- **The buildings** of the area. This dataset is mandatory, since it is employed to distinguish a street
  from the road behind its houses. For this purpose, roofs, carports, underground buildings and any
  building smaller than 20 m² are not considered. The links added to the network avoid all the buildings.
- **The crossings mapped as points** (`highway=crossing` on a road, excluding `crossing=no`). Many
  crossings are only mapped in this way; they indicate where people cross when no line is available.
- **The area** itself. The data outside the area were not downloaded; a line that ends at its boundary may
  therefore continue, and is not considered a dead end. When the area is not provided, the extent of the
  lines is used, reduced by 100 m.

Since an OSM way can run through several junctions, each way is first split at the points that it shares
with other ways. Ways that cross without a shared point, such as a bridge over a road, are not split.

### 3.2 Line types

| Type | Tags | Can it replace a road as its sidewalk? |
|---|---|---|
| **sidewalk line** | `footway=sidewalk`; a `cycleway` shared with pedestrians (`foot=yes`, `foot=designated`, `segregated=yes` or `segregated=no`) | yes, always |
| **generic walkway** | any other `footway`, `pedestrian`, `track`; a `path` with `foot=designated` or `bicycle=designated` | where a tag indicates a sidewalk, or in a city whose sidewalks are mapped in this way |
| **plain path** | any other `path` | no, but it is kept in the network |
| **crossing** | `footway=crossing` | no |
| **plain cycleway** | `cycleway` not shared with pedestrians | only in the three cases below; otherwise it is removed (`plain_cycleway`), unless it connects two parts of the network at the end of the process ([section 7.4](#74-crossings-and-cycleways)) |
| **road** | any other value | no |

A plain cycleway is kept in three cases:

1. **It continues a footpath.** A walkway continues in line with it at both ends (within 30°), and no
   other walkway runs along it (`kept_by="continues_walkway"`).
2. **Its own tags indicate a sidewalk** (`sidewalk=right`, `left`, `both`, `yes`), and no walkway is
   mapped beside it (`kept_by="tagged_cycleway"`).
3. **It represents the outer side of a street** (`kept_by="outer_cycleway"`). Moving outwards from the
   road, one finds the cycleway, no walkway on that side, and no other road beyond it. Where no line is
   mapped for pedestrians, the edge of the street represents where people walk better than the
   carriageway does.

The third case is subject to further conditions:

- the cycleway is kept only where the road beside it was removed because of it; elsewhere it is not
  necessary;
- a cycleway tagged `foot=no` is never considered: the road is kept, regardless of its own tags;
- where the cycleway runs within 8 m of a walkway for half of its length, only one of the two is kept
  (`doubled_line`).

### 3.3 Walkways beside a road

The two sides of a road are inspected every 10 m. At each point, a walkway is considered to be beside the
road when it runs parallel to it (within 20°), on that side, and close enough. A walkway is not
considered when:

- it only starts beyond the end of the road;
- it would be excluded by the filter (`foot=no`, `access=private`);
- it has a name that differs from the name of the road. The name of a cycleway is not considered ("Main
  Street cycle path" does not identify another street), unless a street of the city has that same name;
- the road is in a tunnel or on a bridge, and the walkway is not.

The maximum distance depends on the information available for that side:

| Side | Sidewalk line | Generic walkway |
|---|---|---|
| tagged `separate` | 25 m | 25 m |
| tagged with a sidewalk (`yes`, `both`, `left`, `right`) | 25 m | the **usual** distance |
| outer side of an outer road, without tags | 25 m | the **longest** distance: a path in the green area along the street is its sidewalk |
| any other side, without tags | 25 m | the **middle** distance, and only in a city whose sidewalks are mapped as generic walkways |

Three distances are computed for each city, on the basis of the distance between its sidewalks and their
roads:

| Distance | Share of sidewalks that are closer | Value where the city has too few sidewalks | Used for |
|---|---|---|---|
| **middle** | 50 in 100 | 5.8 m | walkways beside a road without tags |
| **usual** | 90 in 100 | 10.4 m | tagged sides, unfinished crossings, squares |
| **longest** | 95 in 100 | 12.4 m | roads walked on both sides, outer cycleways, all the links of [section 7](#7-links-and-reinstated-lines) |

In eleven European cities, the longest distance ranges from 11 to 19 m.

### 3.4 Identification of streets

A boulevard is represented by several roads on the map: carriageways, side roads, the two halves of a dual
carriageway. These are analysed together, because the lines that replace a road depend on the adjacent
ones.

**Two roads belong to the same street when** they have the same name, run parallel (within 20°), are not
further apart than the width of the streets of the city, and are side by side along at least half of one
of them. A road without a name takes the name of the road of the same class that it continues in line.

**Two roads do not belong to the same street when**:

| | Condition | Threshold |
|---|---|---|
| 1 | buildings are located between them, regardless of the other conditions | half of the points where they are side by side |
| 2 | they diverge or run at an angle, as access roads and slip roads do. A road that connects two roads of a street is in the middle of it | 8°, or 10° on average |
| 3 | a walkway runs between them, and the street has no road in the middle | half of those points |
| 4 | they share both ends, as in the case of a bus bay | |

**The following are never part of a street:** squares (identified by their name), busways, driveways,
private service roads, roads in a tunnel, and roads that turn back on themselves (over 135° within 50 m).

**A `service` road never defines another road as part of a street.** It can be considered as an outer road
itself; however, a carriageway with parking lanes on both sides is not in the middle of a street.

### 3.5 Position of a road in its street

| Position | The other roads of the street are |
|---|---|
| **middle** | on both sides of the road, along at least half of its length |
| **outer** | on one side only. This is the *inner* side of the road; the opposite one is its *outer* side |

The position does not depend on the class of the road or on its number of lanes.

---

## 4. Rules for the removal of roads

### 4.1 Rules

Each road is tested in the following order. **The first rule whose conditions are met is applied.** Its
name is stored in the column `removed_by`.

| # | Rule | `removed_by` | The road is removed when |
|---|---|---|---|
| 1 | **Tunnel** | `tunnel` | it is in a tunnel and has no sidewalk tag of its own. Short tunnels are kept, up to 60 m in total and with a road of the network at both ends (`kept_by="short_tunnel"`), since they pass under a building or a railway and people walk through them |
| 2 | **Confirmed tag** | `tagged` | its tags indicate on which sides there is a sidewalk, and a walkway runs along at least half of **each** of those sides |
| 3 | **Middle of the street** | `main_carriageway` | it is in the middle of its street, in all cases: people walk along the outer roads or along the sidewalks beyond them |
| 4 | **Outer road** | `side_road` | the street has a road in the middle, and a walkway or an outer cycleway runs along at least half of its outer side |
| 5 | **Half of a dual carriageway** | `dual_carriageway` | the street has no road in the middle, and the same condition is met |
| 6 | **Any other road** | `sides` | each side has a sidewalk line along at least 80 % of it, or is tagged `no`, and at least one side has a line |
| 7 | **No evidence** | `unevidenced` | only on request ([section 11](#11-parameters)): it has neither tags nor sidewalk lines. It is kept by default |
| 8 | **Walked on both sides** | `walked_sides` | it can be followed on foot from one end to the other on both sides, along mapped walkways of any type, name or tag |

### 4.2 Further conditions

- **Tags indicate where to search for a sidewalk.** A road tagged `sidewalk=both` with no line mapped
  beside it is not removed by rule 2, and the following rules are tested.
- **Some tags are transferred.** A road without sidewalk tags takes those of the road that it continues
  in line, when they indicate a sidewalk attached to the road (`yes`, `both`, `left`, `right`). The tags
  are transferred up to the first road with tags of its own, and never into or out of a tunnel or a
  bridge. `separate` is not transferred.
- **`separate` on one side does not provide information on the other.** In this case, the road is removed
  only when a walkway is also mapped on the other side, or when that side faces another road of its
  street.
- **Only the outer side of an outer road is considered.** Its inner side faces the rest of the street,
  where no sidewalk is expected.
- **Rule 8 requires sides that can actually be walked.** On each side, the walkway must be located before
  the houses and before any other road, must not diverge from the road (8° or more), and must not have a
  gap that cannot be walked around. A path that leads to the middle of a park is not considered a side. A
  sidewalk that ends early is extended, straight ahead, to the first line in front of it
  (`kept_by="sidewalk_link"`); when there is none, the road is kept.
- **A parking aisle can represent a sidewalk.** When it runs along a road as a side road would, and is open
  to everyone, it replaces a sidewalk that is tagged but not mapped, and it is kept in the network
  (`kept_by="parking_sidewalk"`). The parallel aisles of a car park are not considered.
- **Some service roads are kept as side roads.** A parking aisle, or a service road with neither type nor
  access tags, that is the outer road of a street with a road in the middle is kept when no walkway is
  mapped along it (`side_road_parking`, `side_road_service`).

### 4.3 Roads without pedestrian continuity

Some roads have no lines mapped beside them and are nevertheless not used by pedestrians. They are removed
after the application of the rules above, because their identification depends on the remaining network.

| Case | `removed_by` | The road is removed when |
|---|---|---|
| **Bridge** | `bridge` | a walkway is mapped on the same bridge, along at least half of it. Only the walkway is kept |
| **Underpass ramp** | `underpass_ramp` | it runs from the entrance of a tunnel longer than 60 m to the first junction, and another line of the network runs within 20 m of it for half of its length |
| **Motor traffic only** | `motor_only` | at both ends it is only connected to slip roads, motorways or tunnels |
| | | or it is half of a dual carriageway and, beyond one end, it only continues into those, or straight into a `foot=no` road. It is removed back to the first junction |

A street that ends at a `trunk` road is not included in these cases, since people do walk along many of
them.

---

## 5. Examples in cross-section

Each line below represents the cross-section of a street, from one side to the other. The symbol `x`
indicates the lines that are removed.

| Symbol | Meaning |
|---|---|
| `F` | sidewalk line |
| `f` | generic walkway |
| `y` | cycleway not shared with pedestrians |
| `C` | road in the middle |
| `S` | outer road |
| `R` | road in no street |
| `H` | houses, or any other building |
| `[ ]` | sidewalk tag |

**Boulevard with all the sidewalks mapped.** The roads in the middle are removed by rule 3, the outer ones
by rule 4.

```
F  -  S  -  C  -  C  -  S  -  F
      x     x     x     x
```

**Boulevard without a sidewalk on the right.** The outer road on that side represents where people walk.

```
F  -  S  -  C  -  C  -  S
      x     x     x
```

**Cycleway on the outer side.** When there is no walkway beyond it, the cycleway is kept and the outer
road is removed. When the cycleway is closed to pedestrians, the road is kept.

```
F  -  S  -  C  -  C  -  S  -  y          F  -  S  -  C  -  C  -  S  -  y[foot=no]
      x     x     x     x                      x     x     x           x
```

**Path in a green area.** Along an outer road it is considered as the sidewalk, even without a tag.

```
F  -  S  -  C  -  C  -  S  -  f
      x     x     x     x
```

**Dual carriageway.** Each half is assessed on its own outer side (rule 5).

```
F  -  S  -  S  -  F            F  -  S  -  S
      x     x                        x
```

**Ordinary street.** One mapped side is not sufficient, unless the other is tagged as having no sidewalk
(rule 6).

```
F  -  R  -  F          F  -  R          F  -  R[right=no]
      x                                       x
```

**Generic walkways.** When a tag is available they are considered as the sidewalks (rule 2). Otherwise, the
road is removed only if both can be followed along its entire length (rule 8).

```
f  -  R[separate]  -  f          f  -  R  -  f          f  -  R
      x                                x
```

**Parking along the road.** A `service` road (`P`) does not define a road in the middle: the road is
assessed on its own sides.

```
P  -  R  -  P
```

**Tag without a mapped sidewalk.** The tag is not sufficient to keep a road in the middle of its street, nor
to remove a road that is in no street.

```
S  -  C[both]  -  S            R[both]
      x
```

**Road behind the houses.** It shares the name of the street but it does not belong to it. The second
carriageway is therefore an outer road, without any line mapped beside it, and it is kept.

```
F  -  S  -  S  -  H  -  R
      x
```

**Walkway between two roads.** In general, it separates the two roads. In a street with a road in the middle
it does not.

```
R  -  F  -  R          S  -  F  -  C  -  C  -  S
                                   x     x
```

---

## 6. Roundabouts and junctions

Once all the roads have been assessed, some of the remaining pieces are no longer meaningful on their own.

| Step | Element | Effect | Limit |
|---|---|---|---|
| 1. **Gap** | a piece of a street between two removed pieces of it, for example in front of the entrance of a side street | it is removed (`between_removed`) | 40 m in total |
| 2. **Unfinished crossing** | a crossing that is mapped only up to a carriageway | it is extended, straight ahead, to the walkway in front of it (`kept_by="crossing_link"`) | the usual distance |
| 3. **Roundabout** | the ring and its entrances | they are removed, and the path around them is completed ([6.1](#61-roundabouts)) | rings up to 60 m in radius |
| 4. **Middle of a junction** | the roads inside a ring of walkways and crossings, and their remaining pieces | they are removed ([6.2](#62-junctions)) | |
| 5. **Stub** | the end of a street that only led to removed lines | it is removed ([6.3](#63-stubs)) | 40 m for each stub |

### 6.1 Roundabouts

The ring of a roundabout is not a walking space. It is entirely removed, along with its entrances
(`roundabout`), and is replaced by a path around it.

**Identification.** A roundabout is a ring tagged `junction=roundabout` or `circular`, or a circle of roads
without the tag, identified by its shape. A ring is not considered a roundabout when there are buildings
inside it, when it only consists of `service` roads, or when fewer than two of its arms lead to other
streets (100 m of lines or more). The latter is the turning circle of a dead end, and it is not modified.

**Path around the roundabout.** The following options are assessed in this order:

1. **The path is already mapped.** Walkways and crossings form a closed ring around the roundabout: no road
   is kept inside.
2. **The path is almost entirely mapped.** A line of the map that had been excluded, such as a cycleway,
   closes the ring: that line is included (`kept_by="closes_ring"`), up to 120 m of it. Only the part
   along the ring is kept.
3. **The path is partially mapped.** Only the missing sides are added (`kept_by="ring_link"`). Their
   distance from the carriageway is the one that is usual for the sidewalks at that roundabout or, where
   these are too few, at the roundabouts of the city. Each arm is traversed at its crossing: the one mapped
   as a line, or the one mapped as a point on the road; otherwise, at the usual distance from the ring.

A side that would run beside a road of the network (within 8 m) is not added, since that road represents
the side. Where the rings of two roundabouts overlap, only their joint outline is kept. Where the path
around the roundabout cannot connect the arms that were connected by the ring, the roundabout is not
modified.

**Selection of the added sides.** The first condition that is met determines whether a side between two
arms is kept.

| # | Condition: the side | Outcome |
|---|---|---|
| 1 | faces houses, without any other line in between | kept |
| 2 | has a crossing at both ends, and is not longer than twice the longest distance | kept |
| 3 | is short (the longest distance at most), and no arm is tagged `sidewalk=no` or closed to pedestrians | kept |
| 4 | runs beside a road of the network, with only a green area in between | removed |
| 5 | runs beside any other road open to pedestrians | kept |
| 6 | connects an arm tagged `sidewalk=no`, and none tagged as having a sidewalk | removed |
| 7 | connects an arm whose entrance is `foot=no` | removed |
| 8 | is on a circle without the roundabout tag, and no arm has a sidewalk | removed |
| 9 | any other side | kept |

Where a side is removed, the street may end at the roundabout, and no link is added from there. A removed
side is reinstated when a part of the network longer than 300 m would otherwise be disconnected, without
considering roads tagged `sidewalk=no`. It is never reinstated where walking is forbidden.

**Roads beside the ring.** A road located between the ring and a walkway that runs along its entire length,
and that is connected to walkways at both ends, is also removed. A road tagged as having a sidewalk is
kept.

### 6.2 Junctions

No road is kept inside a ring of walkways and crossings (`junction`), since people walk around it. The ring
is identified on the basis of the geometry only.

| Ring | Removed | Kept |
|---|---|---|
| not wider than a circle of 30 m radius, with at least 4 pieces of crossing, around a point where at least 3 pieces of road meet | all the roads inside | a named street that lies mostly inside, without a walkway beside it |
| any other closed ring of walkways, around roads that leave in at least three directions | the roads inside | a road that runs straight through the ring and continues at both ends |
| as above, only consisting of walkways and compact: within 60 m of radius, not more than three times longer than wide | all the roads inside, including the straight one | |
| walkways for at least 40 % of the ring, and a road that passes along the rest | the other roads inside | the road that passes, and any other that runs straight through |

A ring is not considered a junction, and nothing is removed, when there are houses inside it, when only one
street meets there, or when some point inside it is far from every road; the latter is a garden, or a block
surrounded by a road. Nothing is removed either if a sidewalk inside the ring was only connected by those
roads.

**Remaining pieces.** Some junctions have no closed ring and still include pieces of road in the middle.
These are removed when the walkways that they touch are already connected there:

- short groups of road pieces that only touch walkways and removed roads (60 m in total);
- the pieces left between walkways in the middle of the junction, within a circle of 30 m radius;
- the small triangles where a street splits into two before the crossing;
- one arm of a fork whose two arms, up to 40 m each, reach the same walkways: the slip road or, if neither
  is one, the less straight of the two;
- the last piece of a removed street, between the sidewalk mapped across it and the road that is kept, when
  that sidewalk reaches the same road nearby.

A road that runs straight through (within 30°) and continues on both sides is not considered a remaining
piece.

### 6.3 Stubs

The end of a street that only led to removed lines is removed, piece by piece (`stub`), up to 40 m. Stubs
are identified again after every step that removes a line.

A piece of street up to 60 m long is also considered a stub when it has no houses within the longest
distance and no sidewalk in its tags, and it can only be connected at its side, where people can already
reach it on foot. These are the turning lanes of large junctions.

Two cases are not considered stubs:

- the tip of a long street, where it simply continues into a removed piece of itself;
- the last part of a street that reaches a removed road from the side, if it is longer than the longest
  distance, continues straight from a road that is kept, and is not touched by any walkway.

### 6.4 Incomplete sidewalks

Many mapped sidewalks end before the corner. With `fill_sidewalks=True` (off by default), after step 2,
these sidewalks are extended along their road, at the distance that they had, up to the first walkway or
street. The lines added are deduced and not mapped, and are identified by `kept_by="sidewalk_fill"`.

A sidewalk is extended only where OpenStreetMap itself indicates its presence:

- the road is `residential`, it is the only one of its street, and it is not a square;
- one of its own tags indicates a sidewalk on that side; without a tag, nothing is added;
- there are neither buildings along the extension nor roads that the network excluded, so that no crossing
  is introduced;
- no other road runs along the outer side before the buildings. This would be the middle of a wide street,
  where a walkway often ends where it is mapped.

---

## 7. Links and reinstated lines

### 7.1 Links

The removal of a road can leave the lines that reached it with a loose end. These are connected again in the
following order; each step is applied to the output of the previous ones. **The distance** is the longest
one of the city ([section 3.3](#33-walkways-beside-a-road)).

| # | Loose element | Link | Maximum length | `kept_by` |
|---|---|---|---|---|
| 1 | the sidewalk of a removed road, at the corner of a street that is kept | straight on to that street | the distance | `corner_link` |
| 2 | a walkway | straight on to a road that is kept or, from the middle of a removed road, to the sidewalk in front of it | the distance | `end_link` |
| 3 | a road that is kept and ends where a removed one began | straight on to the first line; if there is none, across the crossing marked just before its end; otherwise, at a right angle to the sidewalks on its sides | the distance | `road_link` |
| 4 | two walkway ends facing each other (within 30°) | along the removed line that connected them, otherwise straight | twice the distance | `gap_link` |
| 5 | a walkway end beside another walkway | the shortest line | 3 m | `gap_link` |
| 6 | a walkway end with another walkway across its direction (70° or more) | straight on | the distance | `end_link` |
| 7 | none: a road that is kept and the sidewalk on its other side, at a crossing mapped as a point | at a right angle, at the crossing | the distance | `crossing_point_link` |
| 8 | a street that ends before a walkway | the removed lines in between are reinstated | twice the distance | `reaches_walkway` |

**A link is not added:**

- through a building, over a removed carriageway, or to a line on another level;
- diagonally: it leaves its line straight on or at a right angle, and never meets the other one at less than
  45°;
- where the two lines are already connected nearby;
- between two small pieces of network that are not reached by any other line;
- along a line tagged `foot=no`.

### 7.2 Reinstated lines

A line that was removed is reinstated in four cases.

| Case | `kept_by` |
|---|---|
| **A part of the network is disconnected** without it, after the application of the rules of section 4. The smallest set of the shortest lines that reconnect it is reinstated | `reconnects` |
| **A side with houses is left without a line.** In a junction, a removed road with houses in front of it along 70 % of its length, and no walkway or cycleway along more than half | `houses` |
| **It closes the path around a roundabout** ([6.1](#61-roundabouts)) | `closes_ring` |
| **It connects a street to the walkway in front of it** ([7.1](#71-links), 8) | `reaches_walkway` |

- Only lines where walking is allowed are reinstated to reconnect the network, with three exceptions: a
  service road with neither type nor access tags, a private alley, and a cycleway beside a walkway.
- **The column `removed_by` is not overwritten.** A line with both columns filled in was removed by the rule
  in `removed_by` and reinstated for the reason in `kept_by`.
- **Detours are not a reason to reinstate a line.** Where the sidewalks are mapped and a crossing is missing,
  the path from one corner to the next can be longer than it actually is. The number of these roads is
  included in the report (`removed_detoured`).

### 7.3 Final cleaning

The elements that are still loose are removed in the following order:

| Element | Limit | `removed_by` |
|---|---|---|
| an added link that connects two points already connected on foot, along not more than twice its length | the longest distance | the link is not added |
| the end of a walkway that leads to nothing and does not touch any road | 5 m | `walkway_stub` |
| a piece of crossing beyond a road that is kept, with a loose end | 40 m | `crossing_to_nothing` |
| an added link with a loose end | | the link is not added |
| a part of the network without any connection: traffic islands, isolated crossings, courtyards | 300 m in total | `detached` |

### 7.4 Crossings and cycleways

Once the network is connected, the mapped crossings make it possible to identify the lines that are still
redundant and the cycleways that pedestrians need. The following steps are executed last, in this order, and
are followed by a further execution of the final cleaning. "A step" is the longest distance between a
sidewalk and its road in the city (`walked`).

| # | Element | Effect | Label |
|---|---|---|---|
| 1 | the loose ends of a walkway and of a road, one in front of the other | they are connected | `end_link` |
| 2 | a slip road (`*_link`) without a sidewalk in its own tags; an elevator | removed | `slip_road`, `elevator` |
| 3 | a `service` road with a walkway beside it, even on one side only, for 90 % of its length | removed, along with the small pieces connected to it (20 m) | `walked_sides` |
| 4 | a road tagged `separate` that no longer continues at one end | removed, regardless of its length | `stub` |
| 5 | the outline of a traffic island that is only reached by crossings | removed, and the crossings are connected across it | `junction`, `crossing_link` |
| 6 | a `service` road with sidewalks in its tags, removed because of a cycleway between it and the carriageway | reinstated, and the cycleway is removed, since it does not represent the side of either road | `side_road_service`, `middle_cycleway` |
| 7 | an excluded cycleway, not closed to pedestrians, with both ends in the network and no equivalent line: up to 2.2 steps long, over a road; or longer, away from the roads | reinstated | `joins_network` |
| 8 | a cycleway of the network with a loose end and an excluded piece ahead of it | extended along that piece to the first walkway, up to 2.2 steps | `reaches_walkway`, `end_link` |
| 9 | a square excluded because it was not connected, with crossings mapped as points that lead straight to it from a walkway | reinstated, along with the path over the crossings | `joins_network`, `crossing_point_link` |
| 10 | a crossing mapped only up to the middle of the road | extended to the walkway in front of it | `crossing_link` |
| 11 | a crossing mapped as a point on a removed road, with a mapped walkway on both sides | added, from one walkway to the other, unless a walkway passes over the road within 2 m of the point | `crossing_point_link` |
| 12 | the piece of a street left between two walkways, with a crossing within 25 m that connects the same two | removed | `junction` |
| 13 | the last piece of a street, between the walkway across it and a road that is kept, where the crossings of that road are mapped | removed, and the crossings are added. A street that continues beyond the road needs one on each side | `junction`, `crossing_point_link` |
| 14 | a walkway mapped over a road within 6 m of a mapped crossing, excluding cycleways | moved to the crossing | |
| 15 | a cycleway without tags on walking (`foot`, `segregated`) between two carriageways of a street, each side of which has a line of its own | removed | `middle_cycleway` |
| 16 | a cycleway with a walkway within 8 m along half of its length | removed, unless it is a path of a park (see below) | `doubled_line` |
| 17 | a ring of walkways around a junction ([section 6.2](#62-junctions)) closed by an arcade under the houses | the roads inside are removed, along with any cycleway without tags on walking | `junction`, `middle_cycleway` |
| 18 | a junction whose crossings are mapped on every side but are not connected | the crossings are connected with straight lines, end to end, and the roads inside are removed. At least half of the ring has to be mapped | `crossing_link`, `junction` |
| 19 | a road whose tags indicate that its sidewalks are mapped separately (`separate`, or `no` on one side), with a walkway (excluding plain paths) or the other carriageway of the street along 70 % (50 %) of each side that has one, up to 40 m away | removed | `tagged` |
| 20 | a piece of road up to 2.2 steps long, without a sidewalk in its tags, that people can walk around: up to twice its length plus one step, mostly on walkways, without houses in between | removed | `junction` |
| 21 | a road with a loose end where another road was removed, with a walkway beside 70 % of it | removed, regardless of its length | `stub` |
| 22 | the last piece of a street, up to 2.2 steps from the road on which it ends, with only the outline of an area beside it and no other line between the two | reinstated, since a garden does not represent its sidewalk | `last_piece` |
| 23 | a road that is kept, where the road inside the junction was removed, not connected to any walkway | connected to the walkway beside it: at a mapped crossing within a step, otherwise at its end | `crossing_point_link` |
| 24 | a walkway that ends in the middle of a removed road | extended to the walkway in front of it | `crossing_link` |
| 25 | a crossing that only led to a removed line | removed, back to the first junction | `crossing_to_nothing` |
| 26 | the continuation of a line that was removed because of an equivalent one beside it | connected to the latter; a piece not longer than 2.2 steps that cannot be connected is removed | `end_link`, `walkway_stub` |
| 27 | a line reinstated to connect a part that was subsequently removed | removed | `stub` |

In steps 15 and 16 a cycleway is removed only where all the lines that it connected are still connected
nearby.

**Selection of cycleways.** People walk along the edge of a street. A cycleway is therefore considered when it
is located there, and not when it runs between two carriageways. A cycleway closed to pedestrians (`foot=no`)
is never considered. Where a walkway runs beside it, one line is sufficient and the walkway is kept. In a park,
a cycleway open to pedestrians (`foot=yes`, `designated` or `permissive`) without a carriageway beside it is a
path of its own, and it is kept even when it runs beside another path. This does not apply when the cycleway
only serves to cross a street (over half of it is within a step of the carriageways that it meets), since the
crossing beside it is sufficient.

**Orientation of crossings.** People cross in the direction of the street that they are following. A crossing
added at a mapped point (11 and 13) is therefore parallel to the street that meets the road there. It is
perpendicular to the road where there is no such street, where the street meets the road at less than 45°, and
where the point is located on the junction itself.

### 7.5 Sidewalks indicated by the tags only

In many cities, residential streets are tagged `sidewalk=both` and no line is mapped beside them. By default, the
road is kept in the network and represents both its sidewalks. With `draw_sidewalks=True` (off by default), at
the end of the process, it is replaced by a line on each side (`removed_by="drawn_sidewalks"`). **These lines are
deduced and not mapped**: `kept_by` is `drawn_sidewalk` for the sidewalks and `drawn_crossing` for the crossings.

**Selection of the streets.** The option applies to `residential` roads whose own tags indicate a sidewalk on both
sides, without walkways or other roads beside them. A street whose houses are more than 14 m away on both sides is
not modified; the same applies to a short piece (35 m) with a crossing mapped on both sides. A short piece in the
middle of a street is treated as the rest of the street.

**Distance from the road.** It depends on the houses, and it is computed for each side, from one junction to the
next:

1. sidewalks are located at about three quarters of the distance between the middle of the road and the houses. The
   exact share is derived from the sidewalks mapped in the same city, for houses up to 6, 8, 10 and 14 m away; where
   there are front gardens, it is much lower;
2. the usual distance of the houses on that side is considered, and the sidewalk does not touch the house that
   protrudes the most;
3. a side without houses within 14 m is as wide as the other. When there are none on either side, the usual distance
   of the city is used.

**Ends of the sidewalks.** At a corner, the two sidewalks meet at one point. At a road that is kept, both reach it, at
the same point where possible. At a dead end, they are connected around it. A walkway that ended on the road ends at
the sidewalk.

**Crossings.** Each arm of a junction has one crossing: the line mapped in OpenStreetMap; otherwise, a crossing at the
mapped point, within 25 m; otherwise, a line from corner to corner, or along the other street if the corners do not
face each other. The latter is an assumption and may not correspond to an actual crossing.

---

## 8. Pedestrian filter

The filter is based on the tags of each line. **The first condition that is met is applied.**

| # | Line | Outcome |
|---|---|---|
| 1 | `motorway`, `trunk` and their links, `busway`, `construction`, `proposed`, `raceway` | excluded |
| 2 | an area that is not a pedestrian one | excluded |
| 3 | `foot` = `no`, `use_sidepath`, `discouraged`, `private` | excluded |
| 4 | `access` = `private` or `no`, without a `foot` tag that allows walking | excluded. The tag is not considered on `primary`, `secondary` and `tertiary` roads and their links |
| 5 | a `cycleway` | included with evidence, with `segregated` = `yes` or `no`, or in one of the three cases of [section 3.2](#32-line-types); otherwise excluded |
| 6 | `footway`, `pedestrian`, `path`, `steps`, `corridor`, `track`, `bridleway`, `living_street` | included |
| 7 | `primary`, `secondary`, `tertiary`, `unclassified`, `residential`, `service=alley` | included |
| 8 | any other `service` open to the public (`access` = `yes`, `permissive`, `destination`) | included |
| 9 | any other line: other `service` roads, `*_link`, `road` | included with evidence, otherwise excluded |

**Evidence** is a `foot` tag that allows walking (`yes`, `designated`, `permissive`, `destination`,
`official`) or a `sidewalk*` tag that indicates a sidewalk.

**`access` on main roads.** A main road is rarely closed to everyone permanently, and the tag may derive from works
completed long before. A main road closed to pedestrians can be tagged `foot=no`, which is always considered. Private
`residential` roads and private drives are excluded.

The column `ped` distinguishes two degrees of certainty: `yes`, or `noEvidence` for a road of row 7 without
evidence, and for a line that is in the network only because of a rule.

---

## 9. Pedestrian areas

A square mapped as an area (`highway=pedestrian` or `footway`, with `area=yes`, or a multipolygon) is
represented by its outline.

| Case | Effect |
|---|---|
| the edge of a hole (a flower bed, a building), or an area on another level, that is not connected to any line | removed (`detached_outline`) |
| a square at street level that is disconnected from the network | one link to the closest line is added (`kept_by="area_link"`), if it does not cross any other road and is not longer than the distance within which 9 in 10 of the city's sidewalks are located from their roads |

The links of the squares, of the unfinished crossings, of the roundabouts and of sections [7.1](#71-links) and
[7.4](#74-crossings-and-cycleways) are the **only lines of the network that are not in OpenStreetMap**, along with
the sidewalks extended with `fill_sidewalks` and those added with `draw_sidewalks`. All of them can be identified
through `kept_by`.

---

## 10. Inspecting the rules applied

`pedestrian_osm_status` returns all the lines, whether they are included in the network or not, along with the
outcome of each stage:

```python
from walkscape.from_osm import (
    buildings_from_osm, crossings_from_osm, highways_from_osm, pedestrian_osm_status)

highways = highways_from_osm("Kraków, Poland")
buildings = buildings_from_osm("Kraków, Poland")
crossings = crossings_from_osm("Kraków, Poland")
status = pedestrian_osm_status(highways, buildings, crossings=crossings)
status[status["id"] == 123456789].T      # one OSM way, all its pieces
```

The columns can be read in the following order:

| Column | Description |
|---|---|
| `in_network` | whether the line is in the network |
| `removed_by` | the rule that removed it |
| `kept_by` | the reason why it was nevertheless kept, or how it was added |
| `ped` | whether walking is allowed; empty when the filter excludes the line |
| `line_class` | the type of line |
| `street`, `street_group`, `street_role` | the street to which it belongs, and its position (`middle` or `outer`) |
| `tag_left`, `tag_right` | the information provided by its tags for each side |
| `sidewalk_carried` | whether the tags were transferred from the road that it continues |
| `side_left`, `side_right` | what was found on each side: `walkway`, mapped; `no`, tagged as having none; `attached`, tagged on the road and not mapped; `missing`, tagged `separate` and not mapped; `open`, no information |
| `sidewalk_line_left`, `sidewalk_line_right` | the share of each side along which a sidewalk line runs |
| `side_road_left_out`, `turns_back` | the reason why it does not belong to any street |

| `in_network` | `removed_by` | `kept_by` | Meaning |
|---|---|---|---|
| yes | – | – | no rule excludes the line |
| yes | – | filled in | the filter or a rule would exclude it, and another rule kept it |
| yes | filled in | filled in | removed, and subsequently reinstated |
| no | filled in | – | removed by that rule |
| no | – | – | not walkable |

Values of `removed_by`:

| `removed_by` | Section |
|---|---|
| `tunnel`, `tagged`, `main_carriageway`, `side_road`, `dual_carriageway`, `sides`, `unevidenced`, `walked_sides` | [4.1](#41-rules) |
| `plain_cycleway`, `doubled_line` | [3.2](#32-line-types), [7.4](#74-crossings-and-cycleways) |
| `middle_cycleway` | [7.4](#74-crossings-and-cycleways) |
| `bridge`, `underpass_ramp`, `motor_only` | [4.3](#43-roads-without-pedestrian-continuity) |
| `between_removed`, `roundabout`, `junction`, `stub` | [6](#6-roundabouts-and-junctions), [7.4](#74-crossings-and-cycleways) |
| `slip_road`, `elevator` | [7.4](#74-crossings-and-cycleways) |
| `walkway_stub`, `crossing_to_nothing`, `detached` | [7.3](#73-final-cleaning) |
| `detached_outline` | [9](#9-pedestrian-areas) |
| `drawn_sidewalks` | [7.5](#75-sidewalks-indicated-by-the-tags-only) |

Values of `kept_by`:

| `kept_by` | In OpenStreetMap | Section |
|---|---|---|
| `continues_walkway`, `tagged_cycleway`, `outer_cycleway` | yes | [3.2](#32-line-types) |
| `short_tunnel`, `parking_sidewalk`, `side_road_parking`, `side_road_service` | yes | [4](#4-rules-for-the-removal-of-roads) |
| `reconnects`, `houses`, `closes_ring`, `reaches_walkway` | yes | [7.2](#72-reinstated-lines) |
| `joins_network`, `last_piece` | yes | [7.4](#74-crossings-and-cycleways) |
| `crossing_link`, `sidewalk_link`, `sidewalk_fill` | no: extension of a mapped line | [4.2](#42-further-conditions), [6](#6-roundabouts-and-junctions) |
| `ring_link` | no | [6.1](#61-roundabouts) |
| `corner_link`, `end_link`, `road_link`, `gap_link`, `crossing_point_link` | no | [7.1](#71-links), [7.4](#74-crossings-and-cycleways) |
| `drawn_sidewalk`, `drawn_crossing` | no | [7.5](#75-sidewalks-indicated-by-the-tags-only) |
| `area_link` | no | [9](#9-pedestrian-areas) |

`attrs["sidewalk_report"]`, available both in this table and in the edges of the network, contains the number of lines
and the kilometres for each value of `removed_by` and `kept_by`, the lines excluded by the filter by class, and the
distances derived from the city. The user should pay particular attention to `separate_left`, namely the number of
roads tagged `separate` that are still in the network, since these may indicate errors in the map or in the rules.

---

## 11. Parameters

The following options are available in `pedestrian_network_from_osm`,
`pedestrian_network_from_osm_features` and `pedestrian_osm_status`:

| Option | Default | Effect |
|---|---|---|
| `sidewalk_policy` | `"sidewalks"` | `"centrelines"` disables the rules and excludes the mapped sidewalks instead: one line per street |
| `unevidenced_major` | `"keep"` | `"remove"` applies rule 7 to `secondary` roads and above |
| `unevidenced_tertiary` | `"keep"` | `"remove"` applies rule 7 to `tertiary` roads |
| `fill_sidewalks` | `False` | `True` extends the sidewalks that end early ([section 6](#6-roundabouts-and-junctions)) |
| `draw_sidewalks` | `False` | `True` adds the sidewalks of the residential streets where they are only indicated by the tags ([section 7.5](#75-sidewalks-indicated-by-the-tags-only)) |
| `offset` | derived from the city | maximum width of a street, in metres |
| `carriageways` | none | roads that are not in the downloaded data but contribute to the structure of a street |
| `crossings` | downloaded | the crossings mapped as points. When the lines are provided by the user, they can be obtained with `crossings_from_osm`; without them, crossings are located at the usual distance from a junction |
| `area` | the polygon passed, otherwise the extent of the lines | the area where the data are complete ([section 3.1](#31-input-data)) |
| `square_name_patterns` | Italian, French, Spanish, Catalan, Polish, English, German | patterns that identify the names of squares |

Distances and angles are defined as constants in `walkscape/from_osm/sidewalks.py`:

| Constant | Value | Used in |
|---|---|---|
| `SIDEWALK_MAX_OFFSET` | 25 m | 3.3 |
| `SIDEWALK_MAX_ANGLE` | 20° | 3.3, 3.4 |
| `SIDEWALK_SAMPLE_STEP` | 10 m | 3.3 |
| `SIDEWALK_TAGGED_COVERAGE` | 0.5 | rules 2, 4, 5 |
| `SIDEWALK_MIN_COVERAGE` | 0.8 | rule 6 |
| `SIDEWALK_WALKED_PERCENTILE`, `SIDEWALK_WALKED_FALLBACK` | 95, 12.4 m | 3.3 (the longest distance), rule 8, sections 6 and 7 |
| `SIDEWALK_ATTACHED_PERCENTILE`, `SIDEWALK_ATTACHED_FALLBACK` | 90, 10.4 m | 3.3 (the usual distance), sections 6 and 9 |
| `SIDEWALK_UNTAGGED_PERCENTILE`, `SIDEWALK_UNTAGGED_FALLBACK` | 50, 5.8 m | 3.3 (the middle distance) |
| `WALKED_CORNER` | 35 m | rule 8: maximum part that can be missing at one end of the road, where the walkway turns the corner |
| `WALKED_ROUND`, `WALKED_SLACK` | 1.5, 15 m | rule 8: maximum detour around a gap in the walkway |
| `CYCLEWAY_CONTINUATION_MAX_ANGLE` | 30° | 3.2 |
| `TUNNEL_SHORT_LENGTH` | 60 m | 4.1, 4.3 |
| `STREET_MIN_ALONGSIDE` | 0.5 | 3.4, 3.5 |
| `STREET_FALLBACK_OFFSET` | 40 m | 3.4, where the city has too few parallel roads |
| `STREET_MAX_SEPARATED` | 0.5 | 3.4 |
| `BUILDING_MIN_AREA` (in `_osm.py`) | 20 m² | 3.1 |
| `SIDE_ROAD_MAX_DIVERGENCE`, `SIDE_ROAD_MAX_MEAN_ANGLE` | 8°, 10° | 3.4 |
| `TURN_BACK_MAX_ANGLE`, `TURN_BACK_WINDOW` | 135°, 50 m | 3.4 |
| `STREET_GAP_MAX_LENGTH` | 40 m | section 6 |
| `STUB_MAX_LENGTH` | 40 m | section 6 |
| `JUNCTION_MAX_RADIUS` | 30 m | section 6 |
| `JUNCTION_MIN_CROSSINGS`, `JUNCTION_MIN_ROADS` | 4, 3 | section 6 |
| `FILL_MAX_LENGTH`, `FILL_REACH` | 300 m, 2.5 m | section 6, `fill_sidewalks` |
| `FILL_MAX_ANGLE` | 30° | section 6, `fill_sidewalks` |
| `DETOUR_RATIO`, `DETOUR_SLACK` | 1.5, 50 m | section 7, only for the count in the report |

Roundabouts, junctions and links are also based on a limited number of fixed distances. All the others are
derived from the city.

| Element | Value | Section |
|---|---|---|
| another line runs beside an underpass ramp | 20 m | 4.3 |
| radius of a roundabout, at most | 60 m | 6.1 |
| search distance from the ring for the crossing of an arm: mapped as a line, mapped as a point | 40 m, 30 m | 6.1 |
| lines of the map that can close the path around a roundabout | 120 m | 6.1 |
| a side reinstated to keep the network connected | 300 m of network | 6.1 |
| a ring is compact | 60 m of radius, 3 times longer than wide | 6.2 |
| a road runs straight on | 30° | 6.2, 6.3 |
| a stub; a stub without houses and sidewalks, only connected at its side | 40 m, 60 m | 6.3 |
| two walkway ends face each other | 30° | 7.1 |
| a walkway lies across the direction of another | 70° | 7.1 |
| a walkway end is beside another walkway | 3 m | 7.1 |
| a loose walkway end | 5 m | 7.3 |
| a loose part of the network | 300 m | 7.3 |
| a `service` road duplicates the walkway beside it | 90 % of its length | 7.4 |
| from a crossing to the street that is traversed with it | 25 m | 7.4 |
| a walkway is moved to a crossing | 6 m | 7.4 |
| a walkway over the road corresponds to the crossing mapped beside it | 2 m | 7.4 |
| over a road and its two edges; a last piece of street or of cycleway | 2.2 times `walked` | 7.4 |
| a side of a road tagged `separate` has its walkway, or the other carriageway | 70 %, 50 % of its length | 7.4 |
| houses in front of a street | 14 m | 7.5 |
| sidewalks of the city necessary to derive the share; share where these are too few | 50 points, 0.74 | 7.5 |
| the crossing of an arm, from the junction | 25 m | 7.5 |

---

## 12. Limitations

- **Lines that are not mapped.** The rules select among the lines of OpenStreetMap. Where the sidewalks of a city
  are not mapped, its network consists of roads.
- **Streets without a name.** Parallel roads are identified as one street on the basis of their name. Two
  carriageways without a name are assessed separately.
- **Missing buildings.** Where the buildings are not mapped, a road behind the houses that has the name of the
  street is considered part of it.
- **Crossings that are not mapped.** A crossing is in the network when it is mapped as a line, or as a point between
  a road that is kept and a sidewalk. Around a roundabout without mapped crossings, its position is an assumption,
  based on the usual distance from the ring.
- **Position of the sidewalks that are only tagged.** `draw_sidewalks` locates them where they usually are, given the
  position of the houses. Streets with trees, parking bays or front gardens may differ.
- **Restrictions that are not mapped.** A gate, a construction site or a private road without the corresponding tag
  cannot be distinguished from any other line. An incorrect `foot=no` excludes a line until the map is corrected.
- **Obstacles along the links.** The links avoid buildings and roads. Walls, fences or steps that are not mapped are
  not considered.

The network is not simplified: pseudo-nodes and actual dead ends are kept, and can be removed with the function
`clean_network` of cityImage.
