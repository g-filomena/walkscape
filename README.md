# walk2graph

`walk2graph` builds a **routable pedestrian graph** (NetworkX nodes/edges + GeoPackage) from polygons of pedestrian areas — sidewalks, crossings, ramps, squares, shared streets.

```text
polygons → centerlines → connectivity stitching → graph
```

Everything is parameterised in metres, so the pipeline transfers to any city in a metric CRS. The primary case study is Turin (EPSG:3003).

---

## Install

```bash
git clone https://github.com/g-filomena/walk2graph.git
cd walk2graph
python -m pip install -e .
```

Requires `geopandas`, `shapely>=2.0`, `pyogrio`, `networkx`, `numpy`, `pandas` and **`pygeoops`** (the skeletonizer). `matplotlib` is needed only for the QA plots, `pytest` only for the tests.

---

## Usage

```python
import geopandas as gpd
import shapely
from walk2graph import WalkGraphBuilder, WalkGraphConfig

# Input is a dict of layers. Flatten Z and repair geometries first.
def load(path):
    g = gpd.read_file(path).to_crs("EPSG:3003")
    g["geometry"] = g.geometry.apply(lambda x: shapely.make_valid(shapely.force_2d(x)))
    return g[g.geometry.notna() & ~g.geometry.is_empty][["geometry"]]

layers = {
    "P_CIRC_PEDONALE":   load("data/circolazione_pedonale.gpkg"),      # sidewalks
    "P_ATTRAVERSAMENTI": load("data/attraversamenti.gpkg"),            # crossings
    "P_ZONE_PEDONALI":   load("data/zone_pedonali.geojson"),           # squares
}

cfg = WalkGraphConfig(
    target_crs="EPSG:3003",
    merge_degree2=True,
    stitch_component_gap=6.0,   # component-bridging tolerance
    n_jobs=-1,                  # parallel centerlines
)
# Finer geometry wins where layers overlap.
cfg.layer_priority = ("P_CIRC_PEDONALE", "P_ATTRAVERSAMENTI", "P_ZONE_PEDONALI")

b = (WalkGraphBuilder(cfg)
     .from_layers(layers)
     .prepare_polygons()    # clean + dedupe cross-layer overlaps
     .build_linework()      # components + centerlines
     .build_graph()         # stitching + node/edge tables
     .clean_graph())        # repair + spur pruning + small-component removal

b.export_gpkg("out/pedestrian_graph.gpkg")
nodes, edges, G = b.result.nodes, b.result.edges, b.result.graph
```

The end-to-end driver, with QA plots and connectivity checks, is
`notebooks/turin_walk2graph_v06.ipynb`.

---

## How it works

| stage | what it does |
|---|---|
| `prepare_polygons` | explode, `make_valid`, drop slivers, then drop polygons already covered by a higher-priority layer |
| `build_linework` | union polygons per layer+cluster, classify shape, run `pygeoops.centerline` (with `extend=True`) |
| `build_graph` | snap endpoints, bridge T-junctions, node the result, bridge remaining components, build node/edge tables |
| `clean_graph` | repair connectivity, drop small components, prune spurs, merge degree-2 chains, re-attach provenance tags |

Two choices carry most of the quality:

- **Centerlines, not a raw medial axis.** `pygeoops.centerline` with `extend=True`, so centerlines reach the polygon boundary and adjacent corridors actually meet. Without `extend` the largest connected component collapses from ~95 % to ~4 %.
- **Connectivity by stitching, not by large tolerances.** Remaining components are linked by a *minimum spanning forest* — shortest gaps first, and a link is kept only when it merges two different components. That is what makes a street-width `stitch_component_gap` safe: it can never create a false shortcut between parallel sidewalks, and it adds at most (#components − 1) links.

Open areas are handled by solidity and holes, not by size: an **empty, compact, hole-free** square gets access-point connectors (its medial axis is noise), while a square **with internal obstacles** — a garden with flower beds, a market with stalls — keeps its centerline, because there the medial axis *is* the walkway map.

---

## Output

GeoPackage layers `01_input_cleaned` … `07_edges_cleaned`. For QA, every skeleton line carries:

- `skeleton_method` ∈ `centerline`, `open_area_connected`, `open_area_isolated`
- `shape_type` ∈ `linear`, `complex`, `open_area`

Edges with no `skeleton_method` are the stitch connectors — which is also how you find them.

Measured on Turin (72 cores, `n_jobs=-1`):

| extent | nodes | edges | length | one component | wall |
|---|---|---|---|---|---|
| 3×3 km centre | 11.0k | 15.1k | 393 km | 94.1 % | ~10 s |
| whole city | 86.2k | 111.5k | 3,016 km | 78.2 % | ~60 s |

City-wide connectivity is threshold-limited rather than buggy: at 6 m, 78.2 % of length is in one component, rising to 83.1 % (9 m), 86.2 % (12 m) and 89.5 % (15 m). The centre saturates by ~9 m; the periphery keeps climbing because its streets are wider and crossings are sparser there, so those links **assume a crossing the data does not contain**. 6 m is the deliberate conservative default — raise it per run when reachability matters more than strictness, and say so.

---

## Checking the output

Connectivity is easy to measure; the failures that matter are the ones you
normally only catch by looking at the map. `audit()` turns those into numbers
and flags the features responsible:

```python
rep = b.audit()
print(rep.summary())
rep.worst("off_surface", 10)     # the 10 most severe
b.export_gpkg("out/graph.gpkg")  # flags ride along as layer 08_qa_flags
```

| flag | meaning |
|---|---|
| `off_surface` | the edge leaves the walkable polygons — a pedestrian edge outside the pedestrian area is wrong by definition |
| `zigzag` | more than 60°/m of turning: skeleton noise or staircasing |
| `detour` | the edge is far longer than the chord it spans |
| `duplicate` | two long, non-adjacent, near-parallel edges: one sidewalk with two centerlines |
| `clutter` | four or more nodes within 2 m: stitching residue |

Rendering the worst offenders per flag as zoom tiles into `out/` is the fastest
way to judge a run.

## Tests

```bash
python -m pytest tests/
```

Note that the connectivity tests are written at real projected coordinates
(~1.4e6 m). They have to be: the near-miss bugs they cover only reproduce where
one double-precision ulp is large enough to matter, and vanish if the same case
is written around the origin.

---

## License

GPL-3.0-or-later — see [LICENSE](LICENSE).
