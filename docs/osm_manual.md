# From OpenStreetMap to a pedestrian network: how every line is decided

`walkscape.from_osm` turns the streets of OpenStreetMap into a network of what people walk on. Where
the sidewalks of a street are drawn, they are the network, and the centreline of the road goes. Where
they are not, the road stays: it is the best description there is of where people walk.

This manual says how that is decided, and in which order. The order matters as much as the rules: it
is a hierarchy, and most questions of the kind *"why is this line here?"* are answered by which rule
came first.

1. [Principles](#1-principles)
2. [The hierarchy at a glance](#2-the-hierarchy-at-a-glance)
3. [Before any rule: lines, distances, streets](#3-before-any-rule-lines-distances-streets)
4. [Is this road a duplicate?](#4-is-this-road-a-duplicate)
5. [Streets in cross-section](#5-streets-in-cross-section)
6. [Around the junctions](#6-around-the-junctions)
7. [What goes back](#7-what-goes-back)
8. [Is it walkable?](#8-is-it-walkable)
9. [Pedestrian areas](#9-pedestrian-areas)
10. [Asking why](#10-asking-why)
11. [Parameters](#11-parameters)
12. [What it cannot know](#12-what-it-cannot-know)

---

## 1. Principles

1. **The drawing comes first.** What a road is in its street is read from the lines on the map, never
   from its class. A `tertiary` that runs where a side road runs is a side road.
2. **A road goes when something drawn replaces it:** its sidewalks, or the outer roads of its street.
   A walkway counts only if people may walk on it.
3. **In doubt, the road stays.** No tag and nothing drawn is no reason to remove it.
4. **The network stays whole.** A removal that cuts a part off, or that makes the way round too long,
   is undone.
5. **No city is special.** How wide a street is and how far a sidewalk stands from its road are read
   from the data of the city itself.

## 2. The hierarchy at a glance

The stages run in this order. Each one works on what the previous ones left.

| stage | question | what can happen to a line |
|---|---|---|
| **A. Prepare** | what is there? | ways are cut at junctions; lines, distances and streets are read |
| **B. Road by road** | is this road a duplicate of drawn sidewalks? | a road goes ([section 4](#4-is-this-road-a-duplicate)) |
| **C. Leftovers** | is this piece left hanging by B? | short gaps, stubs and the middle of junctions go ([section 6](#6-around-the-junctions)) |
| **D. Repair** | does the network need it? | a removed line goes back ([section 7](#7-what-goes-back)) |
| **E. Filter** | may people walk here? | a line that is not walkable stays out ([section 8](#8-is-it-walkable)) |
| **F. Areas** | does this square lead anywhere? | loose outlines go, squares cut off are linked ([section 9](#9-pedestrian-areas)) |

The filter comes last because a road nobody may walk on still shapes its street: the central
carriageway of a boulevard, `foot=no`, is what makes the roads beside it side roads. It is asked one
thing beforehand: **a walkway it would reject never stands for a sidewalk.**

### When two things disagree

| on one side | on the other | what wins |
|---|---|---|
| the drawing | the class of the road | the drawing |
| two roads share a name | a building stands between them | the building: two streets |
| two roads share a name | a walkway runs between them | the walkway: two streets, unless the street has a road in the middle |
| a tag says there is a sidewalk | none is drawn there | the drawing: the tag only says where to look |
| a sidewalk tag confirmed by the drawing | the road's place in its street | the tag |
| a sidewalk tag that finds nothing | the road is in the middle of its street | the place: the road goes |
| a road's own sidewalk tags | tags carried from the road it continues | its own |
| two rules apply to one road | | the first |
| a rule removes a line | the network falls apart, or the way round is too long | the network: the line goes back |
| the filter says not walkable | a rule kept the line for a reason (`kept_by`) | the rule |
| nothing is known | | the road stays |

### The road decision

```mermaid
flowchart TD
    A(["In a tunnel, no sidewalk tag of its own?"])
    B(["Sidewalks tagged, and a walkway drawn on every tagged side?"])
    C(["Where is it in its street?"])
    D(["Sidewalk line along its outer side?"])
    E(["Each side has a sidewalk line or is tagged no, at least one line?"])
    A -- no --> B -- no --> C
    A -- yes --> A1["goes: tunnel"]
    B -- yes --> B1["goes: tagged"]
    C -- "in the middle" --> C1["goes: main_carriageway"]
    C -- "outer road" --> D
    C -- "in no street" --> E
    D -- yes --> D1["goes: side_road or dual_carriageway"]
    D -- no --> K["stays"]
    E -- no --> K
    E -- yes --> E1["goes: sides"]
    classDef gone fill:#fde0dc,stroke:#c62828,color:#000
    classDef kept fill:#dcedc8,stroke:#558b2f,color:#000
    classDef ask fill:#f5f5f5,stroke:#757575,color:#000
    class A1,B1,C1,D1,E1 gone
    class K kept
    class A,B,C,D,E ask
```

---

## 3. Before any rule: lines, distances, streets

### 3.1 What comes in

- **Every `highway=*`** of the area, with all its tags, roads closed to pedestrians included.
- **The buildings** of the area. They are required: they tell the street from the road behind the
  houses. Roofs, carports, underground buildings and anything under 20 m² do not count.

An OSM way runs through junctions, so every way is first cut at the points it shares with another
one. Ways that cross without a shared point, such as a bridge over a road, are not cut.

### 3.2 What kind of line it is

| kind | tags | can it stand for a sidewalk? |
|---|---|---|
| **sidewalk line** | `footway=sidewalk`; a `cycleway` shared with walkers (`foot=yes`, `foot=designated`, `segregated=yes` or `segregated=no`) | yes, always |
| **generic walkway** | any other `footway`, `pedestrian`, `track`; a `path` with `foot=designated` or `bicycle=designated` | where a tag says there is a sidewalk, or in a city that draws its sidewalks this way |
| **plain path** | any other `path` | no, but it stays in the network |
| **crossing** | `footway=crossing` | no |
| **plain cycleway** | `cycleway` not shared with walkers | no: not walkable, it goes (`plain_cycleway`) |
| **road** | everything else | no |

A plain cycleway is saved when a walkway carries on in line with it at both ends (within 30°) and no
other walkway already runs along it: it is the missing piece of a footpath
(`kept_by="continues_walkway"`).

### 3.3 When a walkway is beside a road

A road is looked at every 10 m, on its left and on its right. A walkway is beside it at a point when
it runs parallel (within 20°), on that side, and close enough. It does not count when

- it only starts past the end of the road;
- the filter would reject it (`foot=no`, `access=private`);
- it has a name, and the road has another one;
- the road is in a tunnel or on a bridge, and the walkway is not.

How close is *close enough* depends on what is known about that side:

| the side | a sidewalk line | a generic walkway |
|---|---|---|
| tagged `separate` | 25 m | 25 m |
| tagged with a sidewalk on it (`yes`, `both`, `left`, `right`) | 25 m | as far as 9 in 10 of the city's sidewalks stand from their roads |
| no tag | 25 m | as far as half of them do, and only in a city that draws its sidewalks as generic walkways |

The two distances are measured on the city. Where it draws too few sidewalks they are 10.4 m and
5.8 m, the medians of seven European cities.

### 3.4 What is a street

A boulevard is several roads on the map: carriageways, side roads, the two halves of a dual
carriageway. They are read together, because what replaces a road depends on its neighbours.

**Two roads are one street when** they have the same name, run parallel (within 20°), are no further
apart than the city's streets are wide, and are side by side over at least half of one of them. An
unnamed road takes the name of the road of its class that it continues in line.

**They are not, when**

| | reason | threshold |
|---|---|---|
| 1 | buildings stand between them, whatever else holds | half of the points where they are side by side |
| 2 | they drift apart, or run at an angle: an access road, a slip road. One that crosses from one road of a street to another is in the middle of it | 8° apart, or 10° on average |
| 3 | a walkway runs between them, and the street has no road in the middle | half of those points |
| 4 | they share both ends: a bus bay | |

**Never part of a street:** squares (told by their name), busways, driveways, private service roads,
roads in a tunnel, and roads that turn back on themselves (over 135° within 50 m).

### 3.5 A road's place in its street

| place | the other roads of the street are |
|---|---|
| **middle** | on both sides of it, over at least half of its length |
| **outer** | on one side only. That is its *inner* side; the other is its *outer* side |

Nothing else is needed: neither the class of the road nor its lanes.

---

## 4. Is this road a duplicate?

Every road is tested in this order. **The first rule that applies decides.** Its name is written in
the column `removed_by`.

| # | rule | `removed_by` | the road goes when |
|---|---|---|---|
| 1 | **Tunnel** | `tunnel` | it is in a tunnel and has no sidewalk tag of its own |
| 2 | **Confirmed tag** | `tagged` | its tags say on which sides there is a sidewalk, and a walkway runs along at least half of **each** of those sides |
| 3 | **Middle of the street** | `main_carriageway` | it is in the middle. Always: people walk on the outer roads or on the sidewalks beyond them |
| 4 | **Outer road** | `side_road` | the street has a road in the middle, and a sidewalk line runs along at least half of its outer side |
| 5 | **Half of a dual carriageway** | `dual_carriageway` | the street has no road in the middle, and the same holds |
| 6 | **Any other road** | `sides` | each side has a sidewalk line along at least 80 % of it, or is tagged `no`, and at least one has a line |
| 7 | **No evidence** | `unevidenced` | only on request ([section 11](#11-parameters)): it has no tag and no sidewalk line. By default it stays |

### The fine print

- **A tag tells where to look, not what to do.** A road tagged `sidewalk=both` with nothing drawn
  beside it is not removed by rule 2. It goes on to rules 3 to 6.
- **Some tags travel.** A road with no sidewalk tags takes those of the road it continues in line, when
  they say that a sidewalk is attached to it (`yes`, `both`, `left`, `right`). They travel up to the
  first road with tags of its own, and never into or out of a tunnel or a bridge. `separate` does not
  travel.
- **`separate` on one side says nothing of the other.** The road then goes only with a walkway drawn
  on the other side too, or where that side faces another road of its street.
- **An outer road looks outwards only.** Its inner side faces the rest of the street, where no
  sidewalk is expected.
- **A parking aisle can be a sidewalk.** One that runs along a road like a side road, open to
  everybody, stands for a tagged sidewalk that is not drawn, and stays in the network
  (`kept_by="parking_sidewalk"`). A car park's comb of aisles does not.
- **Some service roads stay as side roads.** A parking aisle, or a service road with neither type nor
  access tags, that is the outer road of a street with a road in the middle stays when no walkway is
  drawn along it (`side_road_parking`, `side_road_service`).

---

## 5. Streets in cross-section

Each line below is a street seen across, from one side to the other. An `x` marks what goes.

| symbol | meaning |
|---|---|
| `F` | sidewalk line |
| `f` | generic walkway |
| `C` | road in the middle |
| `S` | outer road |
| `R` | road in no street |
| `H` | houses, or any other building |
| `[ ]` | sidewalk tag |

**A boulevard with everything drawn.** The middle goes by rule 3, the outer roads by rule 4.

```
F  -  S  -  C  -  C  -  S  -  F
      x     x     x     x
```

**The same, with nothing drawn on the right.** The outer road on that side is where people walk.

```
F  -  S  -  C  -  C  -  S
      x     x     x
```

**A dual carriageway.** Each half looks at its own outer side (rule 5).

```
F  -  S  -  S  -  F            F  -  S  -  S
      x     x                        x
```

**An ordinary street.** One drawn side is not enough, unless the other is tagged as having none
(rule 6).

```
F  -  R  -  F          F  -  R          F  -  R[right=no]
      x                                       x
```

**Generic walkways.** Without a tag they may be paths in a park. With one they are the sidewalks
(rule 2).

```
f  -  R  -  f          f  -  R[separate]  -  f
                             x
```

**A tag with nothing drawn.** It keeps no road in the middle of its street, and removes no road
outside one.

```
S  -  C[both]  -  S            R[both]
      x
```

**A road behind the houses.** It has the name of the street but is not part of it. The second
carriageway is therefore an outer road, with nothing drawn beside it, and stays.

```
F  -  S  -  S  -  H  -  R
      x
```

**A walkway in between.** On its own it parts two roads. In a street with a road in the middle it does
not.

```
R  -  F  -  R          S  -  F  -  C  -  C  -  S
                                   x     x
```

---

## 6. Around the junctions

Once every road has been judged, some pieces make no sense any more on their own.

| step | what | effect | limit |
|---|---|---|---|
| 1. **Gap** | a piece of a street between two removed pieces of it, such as in front of a side street's mouth | goes (`between_removed`) | 40 m in all |
| 2. **Unfinished crossing** | a crossing drawn only up to a carriageway | is carried on, straight ahead, to the walkway in front (`kept_by="crossing_link"`) | as far as 9 in 10 of the city's sidewalks stand from their roads |
| 3. **Stub** | the end of a side street that led only to removed lines | goes, piece by piece (`stub`) | 40 m for each stub |
| 4. **Middle of a junction** | the roads inside a closed ring of walkways and crossings | go (`junction`): people walk round the ring | a ring no wider than a circle of 30 m radius, with 4 pieces of crossing or more, around a point where 3 pieces of road or more meet |

- **Stubs are looked for again** once the middle of a junction is gone.
- **A side road can close the ring** where the crossings of a boulevard stop on it because its
  sidewalk is not drawn.
- **A real street is not a junction.** A named street that lies mostly inside the ring, with no
  walkway beside it, stays. Squares and roundabouts do not have this protection.
- **The tip of a long street is not a stub.** Where the street simply carries on into a removed piece
  of itself, its last piece stays.

---

## 7. What goes back

The network is then checked as a whole, and a line that was removed returns in two cases.

| case | `kept_by` | what goes back |
|---|---|---|
| a part of the network is **cut off** | `reconnects` | the fewest, shortest lines that join it again |
| the **way round is too long** | `long_detour` | the removed stretch, when the way without it is longer than both 1.5 times its length and its length plus 50 m |

- Only lines people may walk on go back. To rejoin a part cut off, three others may too: a service
  road with neither type nor access tags, a private alley, and a cycleway beside a walkway.
- A road in a tunnel does not go back for a long detour.
- The two checks repeat until nothing changes, since a road that returns can be the way round for the
  next.
- **`removed_by` is not erased.** A line with both columns filled was removed by the rule in
  `removed_by` and brought back for the reason in `kept_by`.

> **Example.** A 60 m piece is removed. The limit is the larger of 90 m and 110 m. With a way round of
> 100 m it stays out; with one of 300 m it goes back.

---

## 8. Is it walkable?

The filter reads the tags of one line at a time. **The first match decides.**

| # | the line is | result |
|---|---|---|
| 1 | `motorway`, `trunk` and their links, `busway`, `construction`, `proposed`, `raceway` | out |
| 2 | an area that is not a pedestrian one | out |
| 3 | `foot` = `no`, `use_sidepath`, `discouraged`, `private` | out |
| 4 | `access` = `private` or `no`, with no `foot` tag that allows walking | out |
| 5 | a `cycleway` | in with evidence, or with `segregated` = `yes` or `no`; otherwise out |
| 6 | `footway`, `pedestrian`, `path`, `steps`, `corridor`, `track`, `bridleway`, `living_street` | in |
| 7 | `primary`, `secondary`, `tertiary`, `unclassified`, `residential`, `service=alley` | in |
| 8 | any other `service` open to the public (`access` = `yes`, `permissive`, `destination`) | in |
| 9 | anything else: other `service` roads, `*_link`, `road` | in with evidence, otherwise out |

**Evidence** is a `foot` tag that allows walking (`yes`, `designated`, `permissive`, `destination`,
`official`) or a `sidewalk*` tag that says there is a sidewalk.

The column `ped` tells the two degrees of certainty apart: `yes`, or `noEvidence` for a road of row 7
that has none, and for a line that is in the network only because a rule kept it.

---

## 9. Pedestrian areas

A square drawn as an area (`highway=pedestrian` or `footway`, with `area=yes`, or a multipolygon) is
walked round, along its outline.

| case | effect |
|---|---|
| the edge of a hole (a flower bed, a building), or an area on another level, that nothing reaches | goes (`detached_outline`) |
| a square at street level cut off from the network | gets one link to the nearest line (`kept_by="area_link"`), if it crosses no other road and is no longer than 9 in 10 of the city's sidewalks stand from their roads |

These links and those of the unfinished crossings are the **only lines of the network that are not in
OpenStreetMap**. Both can be told by `kept_by`.

---

## 10. Asking why

`pedestrian_osm_status` returns every line, in the network or not, with what each stage made of it:

```python
from walkscape.from_osm import buildings_from_osm, highways_from_osm, pedestrian_osm_status

highways = highways_from_osm("Kraków, Poland")
buildings = buildings_from_osm("Kraków, Poland")
status = pedestrian_osm_status(highways, buildings)
status[status["id"] == 123456789].T      # one OSM way, all its pieces
```

Read the columns in this order:

| column | question it answers |
|---|---|
| `in_network` | is it in the network? |
| `removed_by` | which rule took it out? |
| `kept_by` | why is it in all the same? |
| `ped` | may people walk there? Empty when the filter says no |
| `line_class` | what kind of line is it? |
| `street`, `street_group`, `street_role` | which street, and `middle` or `outer`? |
| `tag_left`, `tag_right` | what do its tags say of each side? |
| `sidewalk_carried` | were the tags carried from the road it continues? |
| `side_left`, `side_right` | what was found on each side: `walkway`, drawn; `no`, tagged as having none; `attached`, tagged on the road and not drawn; `missing`, tagged `separate` and not drawn; `open`, nothing known |
| `sidewalk_line_left`, `sidewalk_line_right` | along what share of each side? |
| `side_road_left_out`, `turns_back` | why is it in no street? |

| `in_network` | `removed_by` | `kept_by` | meaning |
|---|---|---|---|
| yes | – | – | nothing against it |
| yes | – | filled | the filter or a rule would leave it out, and a rule kept it |
| yes | filled | filled | removed, then brought back |
| no | filled | – | removed by that rule |
| no | – | – | not walkable |

`attrs["sidewalk_report"]`, on this table and on the edges of the network, counts pieces and
kilometres for every value of `removed_by` and `kept_by`, what the filter left out by class, and the
distances read from the city. `separate_left` deserves a look: it counts the roads tagged `separate`
that are still there, which is where the map or the rules may be wrong.

---

## 11. Parameters

Options of `pedestrian_network_from_osm`, `pedestrian_network_from_osm_features` and
`pedestrian_osm_status`:

| option | default | effect |
|---|---|---|
| `sidewalk_policy` | `"sidewalks"` | `"centrelines"` skips the rules and drops the drawn sidewalks instead: one line per street |
| `unevidenced_major` | `"keep"` | `"remove"` applies rule 7 to `secondary` roads and above |
| `unevidenced_tertiary` | `"keep"` | `"remove"` applies rule 7 to `tertiary` roads |
| `offset` | read from the city | how wide a street can be, in metres |
| `carriageways` | none | roads missing from the download that still shape a street |
| `square_name_patterns` | Italian, French, Spanish, Catalan, Polish, English, German | how squares are recognised |

Distances and angles are constants of `walkscape/from_osm/sidewalks.py`:

| constant | value | used in |
|---|---|---|
| `SIDEWALK_MAX_OFFSET` | 25 m | 3.3 |
| `SIDEWALK_MAX_ANGLE` | 20° | 3.3, 3.4 |
| `SIDEWALK_SAMPLE_STEP` | 10 m | 3.3 |
| `SIDEWALK_TAGGED_COVERAGE` | 0.5 | rules 2, 4, 5 |
| `SIDEWALK_MIN_COVERAGE` | 0.8 | rule 6 |
| `SIDEWALK_ATTACHED_PERCENTILE`, `SIDEWALK_ATTACHED_FALLBACK` | 90, 10.4 m | 3.3, sections 6 and 9 |
| `SIDEWALK_UNTAGGED_PERCENTILE`, `SIDEWALK_UNTAGGED_FALLBACK` | 50, 5.8 m | 3.3 |
| `CYCLEWAY_CONTINUATION_MAX_ANGLE` | 30° | 3.2 |
| `STREET_MIN_ALONGSIDE` | 0.5 | 3.4, 3.5 |
| `STREET_FALLBACK_OFFSET` | 40 m | 3.4, where the city has too few parallel roads to tell |
| `STREET_MAX_SEPARATED` | 0.5 | 3.4 |
| `BUILDING_MIN_AREA` (in `_osm.py`) | 20 m² | 3.1 |
| `SIDE_ROAD_MAX_DIVERGENCE`, `SIDE_ROAD_MAX_MEAN_ANGLE` | 8°, 10° | 3.4 |
| `TURN_BACK_MAX_ANGLE`, `TURN_BACK_WINDOW` | 135°, 50 m | 3.4 |
| `STREET_GAP_MAX_LENGTH` | 40 m | section 6 |
| `STUB_MAX_LENGTH` | 40 m | section 6 |
| `JUNCTION_MAX_RADIUS` | 30 m | section 6 |
| `JUNCTION_MIN_CROSSINGS`, `JUNCTION_MIN_ROADS` | 4, 3 | section 6 |
| `DETOUR_RATIO`, `DETOUR_SLACK` | 1.5, 50 m | section 7 |

---

## 12. What it cannot know

- **What is not drawn.** The rules choose among the lines of OpenStreetMap. Where a city has no
  sidewalks on the map, its network is made of roads.
- **Streets without a name.** Parallel roads are recognised as one street by their name. Two unnamed
  carriageways are judged one by one.
- **Missing buildings.** Where they are not mapped, a road behind the houses with the name of the
  street counts as part of it.
- **Where people cross.** A crossing is in the network only if it is drawn. None is invented; the
  unfinished ones are carried on.

The network is not simplified either: pseudo-nodes, dead ends and small islands are left as they are,
for `clean_network` of cityImage or for whoever uses it.
