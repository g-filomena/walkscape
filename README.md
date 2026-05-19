# walk2graph

`walk2graph` is an experimental Python toolkit for constructing a routable pedestrian graph from heterogeneous walkable-area polygons.

The core design principle is:

```text
semantic polygon processing + planar surface cleanup + graph primitives
```

not:

```text
polygon -> raw medial axis -> graph
```

Version `0.3.0` adds a raster-skeleton backend for **branched / bent / complex narrow pedestrian corridors**.

---

## Why v0.3 exists

The oriented-envelope approach works well for straight, strongly linear polygons:

```text
long rectangular sidewalk / crossing / connector
-> minimum rotated rectangle
-> long-axis centreline
```

But it fails on Y-shaped, bent, or branched polygons because one global oriented rectangle creates shortcuts or tiny fragments.

`walk2graph` v0.3 therefore separates corridor-like polygons into:

| Class | Strategy |
|---|---|
| `axis_corridor` | clean long-axis line |
| `complex_corridor` | raster skeleton -> vector branches |
| `crossing` | clean long-axis line |
| `manual_connector` | clean long-axis line |
| `open_area` | sparse internal mesh |
| `small_area` / `sliver` | ignored / QA |

---

## Pipeline

```text
input polygons
→ make valid / force 2D
→ fill internal rings
→ explode multipolygons
→ remove contained walkable sub-polygons
→ resolve overlaps by priority
→ classify polygons
→ simple rectangular polygons: long-axis centreline
→ complex/bent/branched corridors: raster skeleton branches
→ open areas: sparse cross/diagonal mesh
→ build graph nodes/edges
→ clean graph
→ export QGIS-inspectable layers
```

---

## Installation

```bash
git clone https://github.com/YOUR_USERNAME/walk2graph.git
cd walk2graph
python -m pip install -e .
```

Recommended environment:

```bash
conda create -n walk2graph python=3.11 geopandas shapely networkx pandas numpy pyogrio tqdm scikit-image jupyter matplotlib
conda activate walk2graph
pip install -e .
```

Optional:

```bash
pip install pygeoops
```

---

## Minimal usage

```python
import geopandas as gpd
from walk2graph import WalkGraphBuilder, WalkGraphConfig

walkable = gpd.read_file("walkable_polygons.gpkg")

config = WalkGraphConfig(
    target_crs="EPSG:32632",

    fill_holes=True,
    remove_contained=True,
    resolve_overlaps=True,

    axis_corridor_min_elongation=6.0,
    axis_corridor_min_rect_fill=0.55,

    # v0.3: branched/bent corridors
    complex_corridor_backend="raster",
    raster_resolution=0.8,
    raster_simplify_tolerance=1.4,
    raster_min_branch_length=8.0,

    build_open_area_mesh=True,
)

builder = WalkGraphBuilder(config)

result = (
    builder
    .from_geodataframe(walkable)
    .prepare_polygons(show_progress=True)
    .classify()
    .build_linework()
    .build_graph()
    .clean_graph()
    .export_gpkg("pedestrian_graph.gpkg")
)
```

---

## Exported layers

```text
01_input_cleaned
02_polygons_no_holes
03_polygons_containment_cleaned
04_polygons_planar
05_classified_polygons
06_crossing_axes
07_manual_connector_axes
08_axis_corridor_lines
09_complex_corridor_lines
10_open_area_mesh
11_raw_linework
12_nodes_raw
13_edges_raw
14_nodes_cleaned
15_edges_cleaned
16_qa_flags
```

Component stats are exported as CSV.

---

## Main design rules

### Strongly linear / rectangular polygons

Use the oriented long axis.

```text
polygon -> minimum rotated rectangle -> long axis
```

### Bent / Y-shaped / branched narrow polygons

Use raster skeletonisation locally.

```text
polygon -> raster mask -> skeleton pixels -> vector branches -> simplified branches
```

This is only used for complex corridor polygons, not globally.

### Large plazas / sagrati / open pedestrian areas

Use sparse mesh or future access-point visibility graph.

```text
open area -> cross + diagonals clipped to polygon
```

### Holes and contained walkable polygons

Because some internal rings or contained polygons are actually walkable, preprocessing can fill polygon holes and remove contained duplicate walkable fragments.

---

## Known limitations

- Raster skeleton quality depends on `raster_resolution`.
- Open-area mesh is deliberately simple.
- Access-point visibility graphs are not implemented yet.
- Equal-priority overlap partitioning is pragmatic, not full midpoint partitioning.
- Outputs must be inspected in QGIS before downstream routing.

---

## Roadmap

### v0.4

- Access-point visibility graph for open connector areas
- Better automatic detection of `open_connector`
- Equal-priority overlap partitioning
- QGIS style files
- Synthetic tests

### v0.5

- Routing examples
- Cost model for stairs, crossings, lighting, safety
- Validation against observed pedestrian links / OSM / municipal centreline data

---

## License

MIT.
