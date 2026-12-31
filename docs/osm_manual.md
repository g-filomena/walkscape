# From OpenStreetMap to a pedestrian network: how every line is decided

`walkscape.from_osm` turns the streets of OpenStreetMap into a network of what people walk on. Where
the sidewalks of a street are drawn, they are the network, and the centreline of the road goes. Where
they are not, the road stays: it is the best description there is of where people walk. Where a road
that goes leaves a sidewalk ending in nothing, a short link joins it again.

This manual says how that is decided, and in which order. The order matters as much as the rules: it
is a hierarchy, and most questions of the kind *"why is this line here?"* are answered by which rule
came first.

1. [Principles](#1-principles)
2. [The hierarchy at a glance](#2-the-hierarchy-at-a-glance)
3. [Before any rule: lines, distances, streets](#3-before-any-rule-lines-distances-streets)
4. [Is this road a duplicate?](#4-is-this-road-a-duplicate)
5. [Streets in cross-section](#5-streets-in-cross-section)
6. [Roundabouts and junctions](#6-roundabouts-and-junctions)
7. [Links, and what goes back](#7-links-and-what-goes-back)
8. [Is it walkable?](#8-is-it-walkable)
9. [Pedestrian areas](#9-pedestrian-areas)
10. [Asking why](#10-asking-why)
11. [Parameters](#11-parameters)
12. [What it cannot know](#12-what-it-cannot-know)

---

## 1. Principles

1. **The drawing comes first.** What a road is in its street is read from the lines on the map, never
   from its class. A `tertiary` that runs where a side road runs is a side road.
2. **A road goes when something drawn replaces it:** its sidewalks, a cycleway on its outer side, or
   the outer roads of its street.
3. **In doubt, the road stays.** No tag and nothing drawn is no reason to remove it.
4. **Nobody walks in the middle of a junction.** The roads inside a ring of walkways and crossings, and
   the ring of a roundabout, are not where people walk.
5. **Crossings are looked for first.** Whatever has to cross a road does it at the crossing drawn as a
   line, else at the one marked as a point on the road, else at the distance usual in the city.
6. **Links are plain.** They run straight on or at a right angle: never aslant, through a building, or
   over a road that is not in the network. Only a crossing may lean, if the street it goes along does.
7. **A longer way round is no reason to keep a road,** or to bring one back. Only the drawing is.
8. **No city is special.** How wide a street is, how far a sidewalk stands from its road and how far a
   crossing is from a roundabout are read from the data of the city itself.

## 2. The hierarchy at a glance

The stages run in this order. Each one works on what the previous ones left.

| stage | question | what can happen to a line |
|---|---|---|
| **A. Prepare** | what is there? | ways are cut at junctions; lines, distances and streets are read; the cycleways that can stand for a sidewalk are found |
| **B. Road by road** | is this road a duplicate of what is drawn beside it? | a road goes ([section 4](#4-is-this-road-a-duplicate)) |
| **C. Filter and areas** | may people walk here? does this square lead anywhere? | a line that is not walkable stays out ([section 8](#8-is-it-walkable)); loose outlines go ([section 9](#9-pedestrian-areas)) |
| **D. Doubles** | are there two lines for one path? does this road lead only to motor traffic? | cycleways that replace nothing, roads on a bridge with a footway, ramps and slip roads go ([section 4.3](#43-roads-that-lead-nowhere-on-foot)) |
| **E. Roundabouts** | how do people walk round it? | the ring goes, and a way round is completed ([section 6.1](#61-roundabouts)) |
| **F. Junctions** | what is left in the middle? | leftovers and stubs go ([section 6.2](#62-junctions)) |
| **G. Links** | does a line now end in nothing? | it is joined, straight on or at a right angle ([section 7.1](#71-links)) |
| **H. Repair and cleaning** | is a side with houses left without a line? is something still loose? | a road goes back ([section 7.2](#72-what-goes-back)); loose ends and islands go ([section 7.3](#73-last-cleaning)) |
| **I. Crossings and cycleways** | what do the crossings of the map make useless? which cycleways do people need? | crossings are drawn or carried on, the last pieces of road between them go, cycleways come back or go ([section 7.4](#74-with-the-crossings-in-place)) |

The filter comes after the roads because one nobody may walk on still shapes its street: the central
carriageway of a boulevard, `foot=no`, is what makes the roads beside it side roads. It is asked one
thing beforehand: **a walkway it would reject never stands for a sidewalk.** The cycleway on the outer
side of a street is the one exception, unless it is closed to walkers
([section 3.2](#32-what-kind-of-line-it-is)).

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
| a rule of stage B removes a road | a part of the network is cut off | the network: the shortest lines go back |
| the road of a street has no sidewalk tagged or drawn | a cycleway runs on its outer side | the cycleway: it stays and the road goes |
| a `cycleway` is `foot=no` | a road beside it, whatever its tags | the road: a line closed to walkers never takes the place of one |
| a cycleway runs between the carriageway and a `service` road | the `service` road has sidewalks in its tags | the `service` road: it is the side of the street |
| a cycleway is open to walkers | a walkway runs beside it | the walkway along a street; both in a park |
| `access=no` or `private` | the road is `primary`, `secondary` or `tertiary` | the class: on a main road the tag can be left over from works long finished |
| a crossing is drawn as a line | another place would make a straighter link | the crossing |
| a road runs straight through a junction and on | the junction has a ring of walkways round it | the road, unless the ring is all walkways and compact |
| a rule removes a road | the way round is longer without it | the rule: what replaces the road is drawn, and the road beside it would be a duplicate |
| the filter says not walkable | a rule kept the line for a reason (`kept_by`) | the rule |
| nothing is known | | the road stays |

### The road decision

```mermaid
flowchart TD
    A(["In a tunnel, no sidewalk tag of its own?"])
    B(["Sidewalks tagged, and a walkway drawn on every tagged side?"])
    C(["Where is it in its street?"])
    D(["Walkway or cycleway along its outer side?"])
    E(["Each side has a sidewalk line or is tagged no, at least one line?"])
    F(["Can it be walked along on both sides, on any drawn walkway?"])
    A -- no --> B -- no --> C
    A -- "yes, over 60 m" --> A1["goes: tunnel"]
    B -- yes --> B1["goes: tagged"]
    C -- "in the middle" --> C1["goes: main_carriageway"]
    C -- "outer road" --> D
    C -- "in no street" --> E
    D -- yes --> D1["goes: side_road or dual_carriageway"]
    D -- no --> F
    E -- no --> F
    E -- yes --> E1["goes: sides"]
    F -- yes --> F1["goes: walked_sides"]
    F -- no --> K["stays"]
    classDef gone fill:#fde0dc,stroke:#c62828,color:#000
    classDef kept fill:#dcedc8,stroke:#558b2f,color:#000
    classDef ask fill:#f5f5f5,stroke:#757575,color:#000
    class A1,B1,C1,D1,E1,F1 gone
    class K kept
    class A,B,C,D,E,F ask
```

---

## 3. Before any rule: lines, distances, streets

### 3.1 What comes in

- **Every `highway=*`** of the area, with all its tags, roads closed to pedestrians included.
- **The buildings** of the area. They are required: they tell the street from the road behind the
  houses. For that, roofs, carports, underground buildings and anything under 20 m² do not count. An
  added link goes round all of them.
- **The crossings marked as points** (`highway=crossing` on a road, but not `crossing=no`). Many crossings
  are on the map only this way: they say where people cross when no line is drawn.
- **The area** itself. Outside it the map was not downloaded, so a line that ends there may well go on: it
  is no dead end. If the area is not given, the ground the lines cover is used, less 100 m.

An OSM way runs through junctions, so every way is first cut at the points it shares with another
one. Ways that cross without a shared point, such as a bridge over a road, are not cut.

### 3.2 What kind of line it is

| kind | tags | can it stand for a sidewalk? |
|---|---|---|
| **sidewalk line** | `footway=sidewalk`; a `cycleway` shared with walkers (`foot=yes`, `foot=designated`, `segregated=yes` or `segregated=no`) | yes, always |
| **generic walkway** | any other `footway`, `pedestrian`, `track`; a `path` with `foot=designated` or `bicycle=designated` | where a tag says there is a sidewalk, or in a city that draws its sidewalks this way |
| **plain path** | any other `path` | no, but it stays in the network |
| **crossing** | `footway=crossing` | no |
| **plain cycleway** | `cycleway` not shared with walkers | only in the three cases below; otherwise it goes (`plain_cycleway`), unless it joins two parts of the network at the end ([section 7.4](#74-with-the-crossings-in-place)) |
| **road** | everything else | no |

A plain cycleway is kept in three cases:

1. **It continues a footpath.** A walkway carries on in line with it at both ends (within 30°), and no
   other walkway runs along it (`kept_by="continues_walkway"`).
2. **Its own tags say it has a sidewalk** (`sidewalk=right`, `left`, `both`, `yes`), and no walkway is
   drawn beside it (`kept_by="tagged_cycleway"`).
3. **It is the outer side of a street** (`kept_by="outer_cycleway"`). Going out from the road there is
   the cycleway, no walkway on that side, and no other road beyond it. Where nothing is mapped for
   walkers, the edge of the street is a better place to walk than the carriageway.

The third case has limits of its own:

- the cycleway stays only where, thanks to it, the road beside it has gone. Elsewhere it is not needed;
- one tagged `foot=no` never counts: the road stays, whatever its own tags say;
- where it runs within 8 m of a walkway for half of its length, only one of the two stays
  (`doubled_line`).

### 3.3 When a walkway is beside a road

A road is looked at every 10 m, on its left and on its right. A walkway is beside it at a point when
it runs parallel (within 20°), on that side, and close enough. It does not count when

- it only starts past the end of the road;
- the filter would reject it (`foot=no`, `access=private`);
- it has a name, and the road has another one. The name of a cycleway does not count ("Main Street
  cycle path" is no other street), unless a street of the city has that very name;
- the road is in a tunnel or on a bridge, and the walkway is not.

How close is *close enough* depends on what is known about that side:

| the side | a sidewalk line | a generic walkway |
|---|---|---|
| tagged `separate` | 25 m | 25 m |
| tagged with a sidewalk on it (`yes`, `both`, `left`, `right`) | 25 m | the **usual** distance |
| the outer side of an outer road, no tag | 25 m | the **longest** distance: a path in the green along the street is its sidewalk |
| any other, no tag | 25 m | the **middle** distance, and only in a city that draws its sidewalks as generic walkways |

Three distances are measured on the city, from how far its sidewalks stand from their roads:

| distance | how many sidewalks are nearer | where the city draws too few | used for |
|---|---|---|---|
| **middle** | 50 in 100 | 5.8 m | walkways beside a road with no tag |
| **usual** | 90 in 100 | 10.4 m | tagged sides, unfinished crossings, squares |
| **longest** | 95 in 100 | 12.4 m | roads walked on both sides, outer cycleways, all the links of [section 7](#7-links-and-what-goes-back) |

In eleven European cities the longest distance goes from 11 to 19 m.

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

**A `service` road never makes a street out of another road.** It can be judged as an outer road itself,
but a carriageway with car park lanes on both sides is not in the middle of anything.

### 3.5 A road's place in its street

| place | the other roads of the street are |
|---|---|
| **middle** | on both sides of it, over at least half of its length |
| **outer** | on one side only. That is its *inner* side; the other is its *outer* side |

Nothing else is needed: neither the class of the road nor its lanes.

---

## 4. Is this road a duplicate?

### 4.1 The rules

Every road is tested in this order. **The first rule that applies decides.** Its name is written in
the column `removed_by`.

| # | rule | `removed_by` | the road goes when |
|---|---|---|---|
| 1 | **Tunnel** | `tunnel` | it is in a tunnel and has no sidewalk tag of its own. A short one stays: up to 60 m in all, with a road of the network at both ends (`kept_by="short_tunnel"`). It passes under a building or a railway, and people walk through |
| 2 | **Confirmed tag** | `tagged` | its tags say on which sides there is a sidewalk, and a walkway runs along at least half of **each** of those sides |
| 3 | **Middle of the street** | `main_carriageway` | it is in the middle. Always: people walk on the outer roads or on the sidewalks beyond them |
| 4 | **Outer road** | `side_road` | the street has a road in the middle, and a walkway or an outer cycleway runs along at least half of its outer side |
| 5 | **Half of a dual carriageway** | `dual_carriageway` | the street has no road in the middle, and the same holds |
| 6 | **Any other road** | `sides` | each side has a sidewalk line along at least 80 % of it, or is tagged `no`, and at least one has a line |
| 7 | **No evidence** | `unevidenced` | only on request ([section 11](#11-parameters)): it has no tag and no sidewalk line. By default it stays |
| 8 | **Walked on both sides** | `walked_sides` | it can be followed on foot from one end to the other on both sides, on drawn walkways of any type, name or tag |

### 4.2 The fine print

- **A tag tells where to look, not what to do.** A road tagged `sidewalk=both` with nothing drawn
  beside it is not removed by rule 2. It goes on to the next rules.
- **Some tags travel.** A road with no sidewalk tags takes those of the road it continues in line, when
  they say that a sidewalk is attached to it (`yes`, `both`, `left`, `right`). They travel up to the
  first road with tags of its own, and never into or out of a tunnel or a bridge. `separate` does not
  travel.
- **`separate` on one side says nothing of the other.** The road then goes only with a walkway drawn
  on the other side too, or where that side faces another road of its street.
- **An outer road looks outwards only.** Its inner side faces the rest of the street, where no
  sidewalk is expected.
- **Rule 8 asks for sides that can really be walked.** On each side, the walkway must come before the
  houses and before any other road, must not drift away from the road (8° or more), and must not have a
  gap that cannot be walked round. A path that leaves for the middle of a park is no side. A sidewalk
  that stops short is carried on, straight ahead, to the first line in front
  (`kept_by="sidewalk_link"`); with nothing there, the road stays.
- **A parking aisle can be a sidewalk.** One that runs along a road like a side road, open to
  everybody, stands for a tagged sidewalk that is not drawn, and stays in the network
  (`kept_by="parking_sidewalk"`). A car park's comb of aisles does not.
- **Some service roads stay as side roads.** A parking aisle, or a service road with neither type nor
  access tags, that is the outer road of a street with a road in the middle stays when no walkway is
  drawn along it (`side_road_parking`, `side_road_service`).

### 4.3 Roads that lead nowhere on foot

Some roads have nothing drawn beside them, and yet nobody walks there. They go after the rules above,
because they are told by what is left of the network around them.

| case | `removed_by` | the road goes when |
|---|---|---|
| **Bridge** | `bridge` | a walkway is drawn on the same bridge, along at least half of it. Only the walkway stays |
| **Underpass ramp** | `underpass_ramp` | it runs from the mouth of a tunnel over 60 m long to the first junction, and another line of the network runs within 20 m of it for half of its length |
| **Motor traffic only** | `motor_only` | at both ends it touches only slip roads, motorways or tunnels |
| | | or it is half of a dual carriageway and, past one end, goes on only into those, or straight into a `foot=no` road. It goes back to the first junction |

A street that ends at a `trunk` road is not one of these: people do walk along many of them.

---

## 5. Streets in cross-section

Each line below is a street seen across, from one side to the other. An `x` marks what goes.

| symbol | meaning |
|---|---|
| `F` | sidewalk line |
| `f` | generic walkway |
| `y` | cycleway not shared with walkers |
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

**A cycleway on the outer side.** With no walkway beyond it, it stays and the outer road goes. Not one
closed to walkers: there the road stays.

```
F  -  S  -  C  -  C  -  S  -  y          F  -  S  -  C  -  C  -  S  -  y[foot=no]
      x     x     x     x                      x     x     x           x
```

**A path in the green.** Along an outer road it is the sidewalk, even without a tag.

```
F  -  S  -  C  -  C  -  S  -  f
      x     x     x     x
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

**Generic walkways.** With a tag they are the sidewalks (rule 2). Without one the road goes only if
both can be followed along the whole of it (rule 8).

```
f  -  R[separate]  -  f          f  -  R  -  f          f  -  R
      x                                x
```

**A car park along the road.** A `service` road (`P`) makes no middle: the road is judged by its own sides.

```
P  -  R  -  P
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

## 6. Roundabouts and junctions

Once every road has been judged, some pieces make no sense any more on their own.

| step | what | effect | limit |
|---|---|---|---|
| 1. **Gap** | a piece of a street between two removed pieces of it, such as in front of a side street's mouth | goes (`between_removed`) | 40 m in all |
| 2. **Unfinished crossing** | a crossing drawn only up to a carriageway | is carried on, straight ahead, to the walkway in front (`kept_by="crossing_link"`) | the usual distance |
| 3. **Roundabout** | the ring and its mouths | go, and the way round is completed ([6.1](#61-roundabouts)) | rings up to 60 m in radius |
| 4. **Middle of a junction** | the roads inside a ring of walkways and crossings, and what is left of them | go ([6.2](#62-junctions)) | |
| 5. **Stub** | the end of a street that led only to removed lines | goes ([6.3](#63-stubs)) | 40 m for each stub |

### 6.1 Roundabouts

Nobody walks on the ring of a roundabout. It goes whole, with its mouths (`roundabout`), and people
walk round it.

**What a roundabout is.** A ring tagged `junction=roundabout` or `circular`, or a circle of road
without the tag, told by its shape. It is no roundabout when there are buildings inside, when it is
made of `service` roads only, or when fewer than two of its arms lead anywhere (100 m of lines or
more): that is the turning circle of a dead end, and it stays as it is.

**The way round**, in this order:

1. **It is already drawn.** Walkways and crossings make a closed ring about it: no road stays inside.
2. **It is nearly drawn.** A line of the map that was left out, such as a cycleway, closes it: that line
   comes in (`kept_by="closes_ring"`), up to 120 m of it. Only the stretch along the ring stays.
3. **It is drawn in part.** Only the missing sides are added (`kept_by="ring_link"`). They run as far from
   the carriageway as sidewalks usually do at that roundabout or, where it has too few, at those of the
   city. Each arm is crossed where its crossing is: the line, else the point on the road, else the
   usual distance from the ring.

A side that would run beside a road of the network (8 m) is not added: that road is the side. Where the
rings of two roundabouts overlap, only the outline of the two together stays. Where the way round
cannot join the arms that the ring joined, the roundabout stays as it is.

**Which of the added sides stay.** A side between two arms is there for a reason, or not at all. The
first line that applies decides.

| # | the side | it |
|---|---|---|
| 1 | has houses in front, with nothing in between | stays |
| 2 | has a crossing at both ends, and is no longer than twice the longest distance | stays |
| 3 | is short (the longest distance at most), with no arm tagged `sidewalk=no` or closed to walkers | stays |
| 4 | runs beside a road of the network, with only green in between | goes |
| 5 | runs beside any other road open to walkers | stays |
| 6 | joins an arm tagged `sidewalk=no`, and none tagged as having a sidewalk | goes |
| 7 | joins an arm whose mouth is `foot=no` | goes |
| 8 | is on a circle without the roundabout tag, and no arm has a sidewalk | goes |
| 9 | is any other | stays |

Where a side goes, the street may simply end at the roundabout, and no link is drawn from there. A side
that went comes back if without it a part of the network over 300 m long is cut off, roads tagged
`sidewalk=no` not counted. It never does where walking is forbidden.

**Beside the ring.** A road squeezed between the ring and a walkway that runs along the whole of it,
and joined to walkways at both ends, goes too. One tagged as having a sidewalk stays.

### 6.2 Junctions

Inside a ring of walkways and crossings no road stays (`junction`): people walk round. The ring is read
from the drawing alone.

| the ring | what goes | what stays |
|---|---|---|
| no wider than a circle of 30 m radius, with 4 pieces of crossing or more, around a point where 3 pieces of road or more meet | all the roads inside | a named street that lies mostly inside, with no walkway beside it |
| any other closed ring of walkways, around roads that leave in at least three directions | the roads inside | a road that runs straight through and goes on at both ends |
| the same, all of walkways and compact: within 60 m of radius, no more than three times longer than wide | all the roads inside, the straight one too | |
| walkways for at least 40 % of the ring, and a road that passes along the rest | the other roads inside | the road that passes, and any other that runs straight through |

It is not a junction, and nothing goes, when there are houses inside, when only one street meets there,
or when some point inside is far from every road: that is a garden, or a block with a road around it.
Nothing goes either if a sidewalk inside the ring was joined only by those roads.

**Leftovers.** Some junctions have no closed ring, and still have pieces of road left in the middle.
They go when the walkways they touch are already joined there:

- short groups of road pieces that touch only walkways and removed roads (60 m in all);
- the pieces left between walkways in the middle of the junction, within a circle of 30 m radius;
- the small triangles where a street splits in two before the crossing;
- one arm of a fork whose two arms, up to 40 m each, reach the same walkways: the slip road or, if
  neither is one, the less straight of the two;
- the last piece of a removed street, between the sidewalk drawn across it and the road that stays,
  when that sidewalk reaches the same road nearby.

A road that runs straight through (within 30°) and goes on at both sides is no leftover.

### 6.3 Stubs

The end of a street that led only to removed lines goes, piece by piece (`stub`), up to 40 m. Stubs are
looked for again after every step that removes something.

A piece of street up to 60 m long is a stub too when it has no houses within the longest distance and
no sidewalk in its tags, and can only be joined at its side, where people already get on foot. These are
the turning lanes of large junctions.

Two are not stubs:

- the tip of a long street, where it simply carries on into a removed piece of itself;
- the last stretch of a street that arrives from the side at a road that is gone, if it is longer than
  the longest distance, carries on straight a road that stays, and no walkway touches it.

### 6.4 Sidewalks that stop short

Many drawn sidewalks end before the corner. With `fill_sidewalks=True` (off by default), after step 2,
such a sidewalk is carried on along its road, at the distance it had, up to the first walkway or street
it meets. The lines added are deduced, not mapped: they have `kept_by="sidewalk_fill"`.

It is done only where OpenStreetMap itself says that the sidewalk is there:

- the road is `residential`, the only one of its street, and not a square;
- a tag of its own says that there is a sidewalk on that side: no tag, no guess;
- no building stands in the way, and no road that the network left out: a crossing is never invented;
- no other road runs along the outer side before the buildings. That would be the middle of a wide
  street, where a walkway often does end where it is drawn.

---

## 7. Links, and what goes back

### 7.1 Links

A road that goes can leave the lines that reached it ending in nothing. They are joined again, in this
order, each step on what the previous ones left. **The distance** is the longest one of the city
([section 3.3](#33-when-a-walkway-is-beside-a-road)).

| # | what ends in nothing | link | how far | `kept_by` |
|---|---|---|---|---|
| 1 | the sidewalk of a removed road, at the corner of a street that stays | straight on to that street | the distance | `corner_link` |
| 2 | a walkway | straight on to a road that stays or, from the middle of a removed road, to the sidewalk in front | the distance | `end_link` |
| 3 | a road that stays and ends where a removed one began | straight on to the first line; if there is none, across the crossing marked just before its end; else at a right angle to the sidewalks on its sides | the distance | `road_link` |
| 4 | two walkway ends facing each other (within 30°) | along the removed line that led from one to the other, else straight | twice the distance | `gap_link` |
| 5 | a walkway end beside another walkway | the shortest line | 3 m | `gap_link` |
| 6 | a walkway end with another walkway across its way (70° or more) | straight on | the distance | `end_link` |
| 7 | nothing: a kept road and the sidewalk on its other side, at a crossing marked as a point | at a right angle, at the crossing | the distance | `crossing_point_link` |
| 8 | a street that stops short of a walkway | the removed lines in between come back | twice the distance | `reaches_walkway` |

**No link is drawn**

- through a building, over a removed carriageway, or to a line on another level;
- aslant: it leaves the line it starts from straight on or at a right angle, and never meets the other
  at less than 45°;
- where the two are already joined nearby;
- between two crumbs of network that nothing else reaches;
- along a line tagged `foot=no`.

### 7.2 What goes back

A line that was removed returns in four cases.

| case | `kept_by` |
|---|---|
| **A part of the network is cut off** without it, after the rules of section 4. The fewest, shortest lines that join it again go back | `reconnects` |
| **A side with houses is left with no line.** In a junction, a removed road with houses in front along 70 % of it, and no walkway or cycleway along more than half | `houses` |
| **It closes the way round a roundabout** ([6.1](#61-roundabouts)) | `closes_ring` |
| **It takes a street to the walkway in front** ([7.1](#71-links), 8) | `reaches_walkway` |

- To reconnect, only lines people may walk on go back, and three others: a service road with neither type
  nor access tags, a private alley, and a cycleway beside a walkway.
- **`removed_by` is not erased.** A line with both columns filled was removed by the rule in
  `removed_by` and brought back for the reason in `kept_by`.
- **A longer way round brings nothing back.** Where the sidewalks are drawn and a crossing is missing
  on the map, the walk from one corner to the next can be longer than on the ground. The report counts
  these roads (`removed_detoured`).

### 7.3 Last cleaning

What is still loose at the end goes, in this order:

| what | limit | `removed_by` |
|---|---|---|
| an added link that joins two points already joined on foot, in no more than twice its length | the longest distance | the link is not drawn |
| the end of a walkway that leads to nothing and touches no road | 5 m | `walkway_stub` |
| a piece of crossing past a road that stays, ending in nothing | 40 m | `crossing_to_nothing` |
| an added link with a loose end | | the link is not drawn |
| a part of the network joined to nothing: traffic islands, lone crossings, courtyards | 300 m in all | `detached` |

### 7.4 With the crossings in place

With the network in one piece, the crossings of the map show what is still left over, and it is clear
which cycleways people need. These steps run last, in this order, and the last cleaning runs again after
them. "A step" is the longest distance of a sidewalk from its road in the city (`walked`).

| # | where | what happens | label |
|---|---|---|---|
| 1 | the loose ends of a walkway and of a road, one in front of the other | they are joined | `end_link` |
| 2 | a slip road (`*_link`) with no sidewalk of its own in the tags; an elevator | goes | `slip_road`, `elevator` |
| 3 | a `service` road with a walkway beside it, even on one side only, for 90 % of its length | goes, with the crumbs that hung from it (20 m) | `walked_sides` |
| 4 | a road tagged `separate` that no longer goes on at one end | goes, however long | `stub` |
| 5 | the outline of a traffic island reached only by crossings | goes, and the crossings are joined across it | `junction`, `crossing_link` |
| 6 | a `service` road with sidewalks in its tags that went because of a cycleway between it and the carriageway | comes back, and the cycleway goes: it is the side of neither | `side_road_service`, `middle_cycleway` |
| 7 | a cycleway left out, not closed to walkers, with both ends in the network and nothing that does the same: up to 2.2 steps long, over a road; or longer, away from the roads | comes back | `joins_network` |
| 8 | a cycleway of the network that ends in nothing, with a piece left out ahead of it | goes on along that piece to the first walkway, up to 2.2 steps | `reaches_walkway`, `end_link` |
| 9 | a square left out because nothing reached it, with crossings marked as points that lead straight to it from a walkway | comes back, with the way over the crossings | `joins_network`, `crossing_point_link` |
| 10 | a crossing drawn only up to the middle of the road | is carried on to the walkway in front | `crossing_link` |
| 11 | a crossing marked as a point on a road that went, with a walkway of the map on both sides | is drawn, from one to the other, unless a walkway goes over the road within 2 m of the point | `crossing_point_link` |
| 12 | the piece of a street left between two walkways, with a crossing within 25 m that joins the same two | goes | `junction` |
| 13 | the last piece of a street, between the walkway across it and a road that stays, where that road has its crossings marked | goes, and the crossings are drawn. A street that carries on beyond the road needs one on each side | `junction`, `crossing_point_link` |
| 14 | a walkway drawn over a road within 6 m of a marked crossing, but not a cycleway | goes over it at the crossing | |
| 15 | a cycleway with no word on walking (`foot`, `segregated`) between two carriageways of a street, each side with a line of its own | goes | `middle_cycleway` |
| 16 | a cycleway with a walkway within 8 m along half of its length | goes, unless it is a path of a park (below) | `doubled_line` |
| 17 | a ring of walkways round a junction ([section 6.2](#62-junctions)) closed by an arcade under the houses | the roads inside go, and so does a cycleway with no word on walking | `junction`, `middle_cycleway` |
| 18 | a junction whose crossings are drawn on every side but do not meet | they are joined straight, end to end, and the roads inside go. At least half of the ring has to be on the map | `crossing_link`, `junction` |
| 19 | a road whose tags say that its sidewalks are drawn apart (`separate`, or `no` on one side), with a walkway (no plain path) or the other carriageway of the street along 70 % (50 %) of each side that has one, up to 40 m away | goes | `tagged` |
| 20 | a piece of road up to 2.2 steps long, with no sidewalk in its tags, that people walk round: up to twice its length and a step more, mostly on walkways, with no houses in between | goes | `junction` |
| 21 | a road that ends in nothing where another went, with a walkway beside 70 % of it | goes, however long | `stub` |
| 22 | the last piece of a street, up to 2.2 steps from the road it ends on, with only the outline of an area beside it and no other line from one to the other | comes back: a garden is not its sidewalk | `last_piece` |
| 23 | a road that stays, where the road inside the junction went, joined to no walkway | is joined to the walkway beside it: at a marked crossing within a step, else at its end | `crossing_point_link` |
| 24 | a walkway that stops in the middle of a road that went | is carried on to the walkway in front | `crossing_link` |
| 25 | a crossing that led only to a line that went | goes, back to the first junction | `crossing_to_nothing` |
| 26 | what went on from a line that went because another beside it does the same | is joined to that one; a piece no longer than 2.2 steps with nothing to be joined to goes | `end_link`, `walkway_stub` |
| 27 | a line put back to join a part that has gone since | goes | `stub` |

In steps 15 and 16 a cycleway goes only where all that it joined is still joined nearby.

**Which cycleways.** People walk on the edge of a street, so a cycleway counts for them there, and not
between two carriageways. One closed to walkers (`foot=no`) never does. Where there is a walkway beside
it, one line is enough and the walkway is the one that stays. In a park it is different: a cycleway open
to walkers (`foot=yes`, `designated` or `permissive`) with no carriageway beside it is a path of its own,
and it stays beside another path. Not where it is there only to cross a street (over half of it is within a
step of the carriageways it meets): the crossing beside it is enough.

**The angle of a crossing.** People cross along the street they are following, so a crossing drawn at a
marked point (11 and 13) is parallel to the street that meets the road there. It is at a right angle to the
road where no street does, where the street meets it at less than 45°, and where the point is on the
junction itself.

### 7.5 Sidewalks that are only in the tags

In many cities a residential street says `sidewalk=both` and has nothing drawn beside it. The road stays
in the network for both its sidewalks, and that is right. With `draw_sidewalks=True` (off by default) it
gives way to a line on each side (`removed_by="drawn_sidewalks"`), at the very end. **These lines are
deduced, not mapped**: `kept_by` is `drawn_sidewalk` for the sidewalks and `drawn_crossing` for the
crossings.

**Which streets.** `residential` roads with a sidewalk on both sides in tags of their own, and neither a
walkway nor another road beside them. A street with its houses more than 14 m away on both sides stays as
it is, and so does a short piece (35 m) that has a crossing drawn on both sides. A short piece in the
middle of a street does as the street does.

**How far from the road.** It depends on the houses, side by side, from one junction to the next:

1. sidewalks run at about three quarters of the way from the middle of the road to the houses. The exact
   share is read from the sidewalks drawn in the same city, for houses up to 6, 8, 10 and 14 m away: where
   there are gardens in front it is much less;
2. the houses are taken at their usual distance on that side, and the sidewalk stays clear of the one that
   stands out most;
3. a side with no houses within 14 m is as wide as the other. With none on either, the usual distance of
   the city is used.

**Where they end.** At a corner the two sidewalks meet in one point. At a road that stays, both reach it, at
the same point where that is possible. At a dead end they are joined round it. A walkway that ended on the
road ends at the sidewalk.

**Crossings.** Each arm of a junction gets one: the line drawn on the map; else a crossing at the point the
map marks, within 25 m; else a line from corner to corner, or along the other street if the corners do not
face each other. The last kind is a guess, and may be where nobody has painted anything.

---

## 8. Is it walkable?

The filter reads the tags of one line at a time. **The first match decides.**

| # | the line is | result |
|---|---|---|
| 1 | `motorway`, `trunk` and their links, `busway`, `construction`, `proposed`, `raceway` | out |
| 2 | an area that is not a pedestrian one | out |
| 3 | `foot` = `no`, `use_sidepath`, `discouraged`, `private` | out |
| 4 | `access` = `private` or `no`, with no `foot` tag that allows walking | out. On `primary`, `secondary` and `tertiary` roads and their links the tag is not read |
| 5 | a `cycleway` | in with evidence, with `segregated` = `yes` or `no`, or in one of the three cases of [section 3.2](#32-what-kind-of-line-it-is); otherwise out |
| 6 | `footway`, `pedestrian`, `path`, `steps`, `corridor`, `track`, `bridleway`, `living_street` | in |
| 7 | `primary`, `secondary`, `tertiary`, `unclassified`, `residential`, `service=alley` | in |
| 8 | any other `service` open to the public (`access` = `yes`, `permissive`, `destination`) | in |
| 9 | anything else: other `service` roads, `*_link`, `road` | in with evidence, otherwise out |

**Evidence** is a `foot` tag that allows walking (`yes`, `designated`, `permissive`, `destination`,
`official`) or a `sidewalk*` tag that says there is a sidewalk.

**Why `access` is not read on main roads.** A main road is rarely closed to everybody for good, and the tag
can be left over from works long finished. One that is closed to walkers can be tagged `foot=no`, which is
always read. A private `residential` road or a private drive is another matter, and stays out.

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

The links of the squares, of the unfinished crossings, of the roundabouts and of sections
[7.1](#71-links) and [7.4](#74-with-the-crossings-in-place) are the **only lines of the network that are
not in OpenStreetMap**, with the sidewalks carried on if `fill_sidewalks` is on, and those drawn if
`draw_sidewalks` is. All can be told by `kept_by`.

---

## 10. Asking why

`pedestrian_osm_status` returns every line, in the network or not, with what each stage made of it:

```python
from walkscape.from_osm import (
    buildings_from_osm, crossings_from_osm, highways_from_osm, pedestrian_osm_status)

highways = highways_from_osm("Kraków, Poland")
buildings = buildings_from_osm("Kraków, Poland")
crossings = crossings_from_osm("Kraków, Poland")
status = pedestrian_osm_status(highways, buildings, crossings=crossings)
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

Every value of `removed_by`:

| `removed_by` | section |
|---|---|
| `tunnel`, `tagged`, `main_carriageway`, `side_road`, `dual_carriageway`, `sides`, `unevidenced`, `walked_sides` | [4.1](#41-the-rules) |
| `plain_cycleway`, `doubled_line` | [3.2](#32-what-kind-of-line-it-is), [7.4](#74-with-the-crossings-in-place) |
| `middle_cycleway` | [7.4](#74-with-the-crossings-in-place) |
| `bridge`, `underpass_ramp`, `motor_only` | [4.3](#43-roads-that-lead-nowhere-on-foot) |
| `between_removed`, `roundabout`, `junction`, `stub` | [6](#6-roundabouts-and-junctions), [7.4](#74-with-the-crossings-in-place) |
| `slip_road`, `elevator` | [7.4](#74-with-the-crossings-in-place) |
| `walkway_stub`, `crossing_to_nothing`, `detached` | [7.3](#73-last-cleaning) |
| `detached_outline` | [9](#9-pedestrian-areas) |
| `drawn_sidewalks` | [7.5](#75-sidewalks-that-are-only-in-the-tags) |

Every value of `kept_by`:

| `kept_by` | in OpenStreetMap? | section |
|---|---|---|
| `continues_walkway`, `tagged_cycleway`, `outer_cycleway` | yes | [3.2](#32-what-kind-of-line-it-is) |
| `short_tunnel`, `parking_sidewalk`, `side_road_parking`, `side_road_service` | yes | [4](#4-is-this-road-a-duplicate) |
| `reconnects`, `houses`, `closes_ring`, `reaches_walkway` | yes | [7.2](#72-what-goes-back) |
| `joins_network`, `last_piece` | yes | [7.4](#74-with-the-crossings-in-place) |
| `crossing_link`, `sidewalk_link`, `sidewalk_fill` | no: a drawn line carried on | [4.2](#42-the-fine-print), [6](#6-roundabouts-and-junctions) |
| `ring_link` | no | [6.1](#61-roundabouts) |
| `corner_link`, `end_link`, `road_link`, `gap_link`, `crossing_point_link` | no | [7.1](#71-links), [7.4](#74-with-the-crossings-in-place) |
| `drawn_sidewalk`, `drawn_crossing` | no | [7.5](#75-sidewalks-that-are-only-in-the-tags) |
| `area_link` | no | [9](#9-pedestrian-areas) |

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
| `fill_sidewalks` | `False` | `True` carries on the sidewalks that stop short ([section 6](#6-roundabouts-and-junctions)) |
| `draw_sidewalks` | `False` | `True` draws the sidewalks of the residential streets that have them only in the tags ([section 7.5](#75-sidewalks-that-are-only-in-the-tags)) |
| `offset` | read from the city | how wide a street can be, in metres |
| `carriageways` | none | roads missing from the download that still shape a street |
| `crossings` | downloaded | the crossings marked as points. With lines you already have, take them from `crossings_from_osm`; without them, people cross at the usual distance from a junction |
| `area` | the polygon asked for, else the ground the lines cover | where the data is complete ([section 3.1](#31-what-comes-in)) |
| `square_name_patterns` | Italian, French, Spanish, Catalan, Polish, English, German | how squares are recognised |

Distances and angles are constants of `walkscape/from_osm/sidewalks.py`:

| constant | value | used in |
|---|---|---|
| `SIDEWALK_MAX_OFFSET` | 25 m | 3.3 |
| `SIDEWALK_MAX_ANGLE` | 20° | 3.3, 3.4 |
| `SIDEWALK_SAMPLE_STEP` | 10 m | 3.3 |
| `SIDEWALK_TAGGED_COVERAGE` | 0.5 | rules 2, 4, 5 |
| `SIDEWALK_MIN_COVERAGE` | 0.8 | rule 6 |
| `SIDEWALK_WALKED_PERCENTILE`, `SIDEWALK_WALKED_FALLBACK` | 95, 12.4 m | 3.3 (the longest distance), rule 8, sections 6 and 7 |
| `SIDEWALK_ATTACHED_PERCENTILE`, `SIDEWALK_ATTACHED_FALLBACK` | 90, 10.4 m | 3.3 (the usual distance), sections 6 and 9 |
| `SIDEWALK_UNTAGGED_PERCENTILE`, `SIDEWALK_UNTAGGED_FALLBACK` | 50, 5.8 m | 3.3 (the middle distance) |
| `WALKED_CORNER` | 35 m | rule 8: how much may be missing at an end of the road, where the walkway turns the corner |
| `WALKED_ROUND`, `WALKED_SLACK` | 1.5, 15 m | rule 8: how a gap in the walkway may be walked round |
| `CYCLEWAY_CONTINUATION_MAX_ANGLE` | 30° | 3.2 |
| `TUNNEL_SHORT_LENGTH` | 60 m | 4.1, 4.3 |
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
| `FILL_MAX_LENGTH`, `FILL_REACH` | 300 m, 2.5 m | section 6, `fill_sidewalks` |
| `FILL_MAX_ANGLE` | 30° | section 6, `fill_sidewalks` |
| `DETOUR_RATIO`, `DETOUR_SLACK` | 1.5, 50 m | section 7, only for the count in the report |

Roundabouts, junctions and links have fixed distances of their own, few on purpose. The rest is read
from the city.

| what | value | section |
|---|---|---|
| another line runs beside an underpass ramp | 20 m | 4.3 |
| radius of a roundabout, at most | 60 m | 6.1 |
| where the crossing of an arm is looked for, from the ring: drawn as a line, marked as a point | 40 m, 30 m | 6.1 |
| lines of the map that may close the way round | 120 m | 6.1 |
| a side brought back because it holds the network together | 300 m of network | 6.1 |
| a ring is compact | 60 m of radius, 3 times longer than wide | 6.2 |
| a road runs straight on | 30° | 6.2, 6.3 |
| a stub; one with no houses and no sidewalk, joined only at its side | 40 m, 60 m | 6.3 |
| two walkway ends face each other | 30° | 7.1 |
| a walkway lies across the way | 70° | 7.1 |
| a walkway end is beside another walkway | 3 m | 7.1 |
| a loose walkway end | 5 m | 7.3 |
| a loose part of the network | 300 m | 7.3 |
| a `service` road is the double of the walkway beside it | 90 % of its length | 7.4 |
| from a crossing to the street that is crossed with it | 25 m | 7.4 |
| a walkway is moved to a crossing | 6 m | 7.4 |
| a walkway over the road is the crossing marked beside it | 2 m | 7.4 |
| over a road and its two edges; a last piece of street or of cycleway | 2.2 times `walked` | 7.4 |
| a side of a road tagged `separate` has its walkway, or the other carriageway | 70 %, 50 % of its length | 7.4 |
| houses in front of a street | 14 m | 7.5 |
| sidewalks of the city needed to read its share; the share where they are too few | 50 points, 0.74 | 7.5 |
| the crossing of an arm, from the junction | 25 m | 7.5 |

---

## 12. What it cannot know

- **What is not drawn.** The rules choose among the lines of OpenStreetMap. Where a city has no
  sidewalks on the map, its network is made of roads.
- **Streets without a name.** Parallel roads are recognised as one street by their name. Two unnamed
  carriageways are judged one by one.
- **Missing buildings.** Where they are not mapped, a road behind the houses with the name of the
  street counts as part of it.
- **Where people cross, if nothing says so.** A crossing is in the network when it is drawn, or when it is
  marked as a point between a kept road and a sidewalk. Round a roundabout with no crossing on the map,
  its place is a guess: the usual distance from the ring.
- **Where the sidewalks of the tags are.** `draw_sidewalks` puts them where they usually are, given the
  houses. A street with trees, parking bays or front gardens of its own can be different.
- **What is closed on the ground.** A gate, a building site or a private road without its tag looks like
  any other line. A `foot=no` that is wrong keeps people out until the map is corrected.
- **What a link crosses.** Links avoid buildings and roads. A wall, a fence or a flight of steps that is
  not on the map is not seen.

The network is not simplified either: pseudo-nodes and real dead ends are left as they are, for
`clean_network` of cityImage or for whoever uses it.
