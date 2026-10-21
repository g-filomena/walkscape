# Changelog

Dates are absolute. Keep `Unreleased` at the top and move its contents under a
version heading when one is cut.

## Unreleased

### 2026-09-19 — output quality audit

- Added `walk2graph/qa.py`: `audit()` scores a built graph on `off_surface`,
  `zigzag`, `detour`, `duplicate`, `clutter` and dead ends, returns scalar
  metrics plus a GeoDataFrame of the offending features. `builder.audit()` runs
  it, stores it on `result.qa` (new field), and `export_gpkg` writes the flags
  as layer `08_qa_flags`.
- Added `qa.render_flags()`: writes the worst sites per flag as zoom tiles
  (`out/qa_<flag>.png`). A number says a run got worse; only a picture says why,
  and this is what made the duplicate-centerline defect below visible.
- `off_surface` is the load-bearing check -- an edge outside the walkable
  polygons is wrong by definition, so it catches false shortcuts, webbing and
  bad stitch connectors without anyone having to look at a map.
- **Found with it:** `pygeoops.centerline` emits a shared trunk once per branch,
  and because it simplifies each branch separately the copies land 0.05-1 m
  apart, so `unary_union` cannot dissolve them. 11.7 km of doubled centerline on
  the 3x3 km centre (up to 294 m of two lines 7 cm apart).
- Added `centerline_dedupe_tol` (default 0.0 = off) and `_dedupe_parallel`,
  which keeps the longest branch and trims from each later branch only what is
  already covered. At 1.0 m on Turin: duplicates 149 -> 30, length -2.4%,
  connectivity 94.1% -> 94.6%. Left off by default pending review of the output.
- Added `tests/test_qa.py` (12 tests); suite is now 19.
- Baseline to watch for regressions on the 3x3 km centre, dedupe on:
  `off_surface_pct` 0.77, `zigzag_edges` 0, `duplicate_edges` 30,
  `clutter_nodes` 12, `main_component_pct` 94.59.
- Two measurement cautions, both learned the hard way:
  validate the reference surface before believing `off_surface` (it is measured
  against `layer_components`, which do cover the input -- 1,324,229 m2 vs
  1,324,944 m2); and `off_surface_pct` is length-outside / total-length, not the
  length of flagged edges, which is several times larger.
- `requirements.txt`: added pytest.

### 2026-09-19 — repo consolidation + connectivity fix

- Consolidated four parallel working folders (`walk2graph`, `walk2graph_`,
  `walk2graph_v0_5_0`, `walk2graph_v0_6`) into one. Recovered the git repo and
  packaging scaffolding from `walk2graph_`, and the original Turin data delivery
  (now `data_raw/`) from `walk2graph_v0_6`; the v0.3-v0.5 trees held nothing else
  unique and were removed.
- Added `.gitignore` and untracked the committed `.pyc` files.
- **Fixed a connectivity livelock.** `_bridge_components` treated a gap below
  1e-9 m as "the lines already touch, re-noding will join them". At Gauss-Boaga
  magnitudes one double-precision ulp is ~2.3e-10 m, so lines at `distance() = 0`
  with `intersects() == False` hit that branch: nothing was added, yet the merge
  was counted, so `repair_connectivity` (which broke on *intended* merges) span
  `max_passes` and gave up with the network still broken. Sub-millimetre
  near-misses are now welded onto a shared coordinate, and the repair loop
  terminates on the achieved component count.
  Centre window: 151 -> 143 components, 94.0% -> 94.1% of length in one
  component, and the documented "nothing disconnected below
  `stitch_component_gap`" invariant holds again (min gap 0.00 m -> 6.02 m).
- Added `tests/` (7 connectivity regression tests, written at real projected
  coordinates because the bug is magnitude-dependent).
- README/CHANGELOG/pyproject rewritten for v0.6; they still described the v0.3
  API.

## 0.6.0

Centerline-based pipeline. Replaces the v0.3 classification/raster approach and
the v0.5 Voronoi + raster medial axis skeletonizers.

- Skeleton is `pygeoops.centerline` with `extend=True`, run per layer component
- Hole/solidity-aware open-area handling: empty compact squares get access-point
  connectors, squares with internal obstacles keep their centerline
- Cross-layer overlap dedup by drop-if-covered rather than `difference`
- Connectivity stitching: endpoint snapping, T-junction bridging, noding, then a
  minimum spanning forest over the remaining components
- Short edges are collapsed onto a shared node instead of being deleted
- Closed rings are split in half instead of being dropped
- Weld sub-millimetre near-misses that `unary_union` cannot node, and terminate
  the repair loop on achieved rather than intended merges — without this the
  loop livelocked and left components disconnected below `stitch_component_gap`
- Full-city run completes in ~60 s with `n_jobs=-1` (vectorised topology, STRtree
  dedup, process-pool centerlines)
- v0.5 skeletonizers and their parameters retained in a legacy block, off the
  live path

## 0.3.0

- Add raster-skeleton backend for complex/branched narrow corridors
- Add raster configuration parameters
- Make `complex_corridor_backend="raster"` the default
- Preserve legitimate dangling corridor arms during skeleton extraction
- Add synthetic branched-corridor demo


## 0.2.0

Major conceptual reset.

- Fill internal polygon rings before graph construction
- Remove contained walkable sub-polygons
- Resolve overlaps using semantic priority
- Add oriented-envelope metrics
- Add `axis_corridor` class for strong linear/rectangular polygons
- Convert axis corridors, crossings, and manual connectors to long-axis lines
- Convert open areas to sparse cross/diagonal mesh
- Export full intermediate QA layers

## 0.1.0

Initial semantic graph scaffold.
