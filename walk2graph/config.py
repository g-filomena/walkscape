from __future__ import annotations
from dataclasses import dataclass


@dataclass
class WalkGraphConfig:
    """Configuration for walk2graph v0.6.

    The active pipeline is:
        preprocess.clean_input_polygons
        -> dedupe.dedupe_layer_overlaps
        -> skeleton.build_layer_components            (union + shape class)
        -> centerline_skeleton.build_skeleton_centerline  (pygeoops.centerline)
        -> connectivity.stitch_network
        -> topology.build_node_edge_tables / clean

    Every field below is read by that pipeline. All values are physical
    (metres / dimensionless), so the configuration transfers across cities in
    any metric CRS.

    Note: the dataclass is not frozen, so extra attributes may also be set after
    construction (``cfg.x = ...``); but all supported knobs are declared here so
    that ``WalkGraphConfig(x=...)`` works and the defaults are discoverable.
    """

    # ── CRS ──────────────────────────────────────────────────────────────────
    target_crs: str | None = None
    fallback_crs: str = "EPSG:4326"

    # ── Layer grouping ────────────────────────────────────────────────────────
    # Which column(s) to treat as the layer key.
    #   "first_existing": use the first column that exists in the data.
    #   "concat":         join all present columns with "|".
    # When you call from_layers({name: gdf}), a '_layer_name' column is added
    # automatically and takes priority.
    layer_group_fields: tuple[str, ...] = (
        "_layer_name",   # added by from_layers()
        "layer_name",
        "source_layer",
        "walkable_type",
        "Tipo",
    )
    layer_group_mode: str = "first_existing"

    # ── Geometry cleaning ─────────────────────────────────────────────────────
    min_polygon_area: float = 0.5   # m²
    force_2d: bool = True

    # ── Spatial clustering (within a layer group) ─────────────────────────────
    cluster_distance: float = 0.5   # m; features within this distance are clustered
    close_small_gaps: bool = False
    closing_distance: float = 0.25  # m (only used when close_small_gaps=True)

    # ── Hole handling ─────────────────────────────────────────────────────────
    fill_holes: bool = False
    fill_holes_max_area: float = 0.0  # 0 = fill ALL holes (only if fill_holes=True)

    # ── Cross-layer overlap dedup (dedupe.py) ─────────────────────────────────
    # Drop a polygon entirely when it is >= dedupe_drop_if_covered covered by a
    # higher-priority layer (NOT difference, which would shatter squares).
    dedupe_layer_overlaps: bool = True
    layer_priority: tuple[str, ...] = ()   # precedence order; empty = finer geometry wins
    dedupe_drop_if_covered: float = 0.7

    # ── Shape classification (skeleton.py) ────────────────────────────────────
    # "linear"    : obb_elongation >= threshold AND obb_width <= max_width
    # "open_area" : obb_elongation <  oa_max_elongation AND area >= oa_min_area
    # "complex"   : everything else
    linear_elongation_threshold: float = 4.0
    linear_max_width: float = 12.0       # m

    # Wider than this (mean width = 2 * area / perimeter) a polygon is an open
    # area rather than a footway. A sidewalk stays 2-4 m wide however much it
    # curves or wraps a block; a piazza is tens of metres across. Bounding-box
    # elongation cannot tell the two apart.
    open_area_min_width: float = 8.0     # m
    open_area_max_elongation: float = 2.5
    open_area_min_area: float = 500.0    # m²

    # ── Centerline skeleton (centerline_skeleton.py, pygeoops.centerline) ──────
    # Negative *_factor values are multiples of each polygon's average width
    # (pygeoops auto-tuning). centerline_densify_distance < 0 => auto.
    centerline_extend: bool = True                  # reach the polygon boundary
    centerline_densify_distance: float = -1.0       # m; <0 = auto
    centerline_corridor_branch_factor: float = 1.5  # corridor pruning
    centerline_corridor_simplify_factor: float = 0.5
    centerline_open_branch_factor: float = 3.0      # heavier pruning (blob fallback)
    centerline_open_simplify_factor: float = 1.0
    # Collapse branches that retrace a trunk another branch already covers.
    # pygeoops simplifies each branch separately, so a shared trunk comes back
    # as two lines 0.05-1 m apart that `unary_union` cannot dissolve -- one
    # corridor, two centerlines. 0 disables; ~1.0 m clears it on Turin.
    centerline_dedupe_tol: float = 0.0      # m
    # Cap on the centerline simplification tolerance, in metres.
    # `simplify_factor` is a multiple of the polygon's *average width*, so a
    # 35 m-wide square is simplified with a 17 m tolerance and its medial axis
    # collapses into straight chords that leave the polygon. Douglas-Peucker
    # keeps the simplified line within `tolerance` of the original, so this is
    # the physical statement "the centerline may not stray more than X m from
    # the medial axis it summarises". 0 disables (pure pygeoops behaviour).
    centerline_simplify_max_m: float = 0.0  # m

    # ── Per-class skeleton strategy ───────────────────────────────────────────
    # A pedestrian crossing is not a corridor to be skeletonised: it is a bar
    # spanning a carriageway, and the only sensible line through it is the
    # straight one from kerb to kerb. Layers named here are (a) never unioned
    # with their neighbours into a component -- two crossings meeting at a
    # corner are two crossings, not one L-shaped area -- and (b) represented by
    # one straight line along each polygon's long axis. Empty = the medial axis
    # is used for everything, as before.
    axis_layers: tuple = ()
    # A polygon only gets the straight axis if it really is a bar: at least
    # this elongated, and no wider than this. Anything squarer (a big painted
    # junction area, a shared surface) falls back to the centerline.
    axis_min_elongation: float = 1.6
    axis_max_width: float = 12.0    # m
    # How far a crossing axis may be extended, along its own direction, to
    # reach the footway centerline it serves. The axis stops at the kerb; the
    # footway line runs down the middle of the pavement beyond it (Turin:
    # median 1.1 m, 90 % within 3 m). Extending keeps the crossing perfectly
    # straight and turns a bridged near-miss into a plain node. 0 disables.
    axis_extend_max: float = 4.0    # m

    # ── Junction consolidation (topology.consolidate_junctions) ───────────────
    # A kerb corner is a rounded bulge and the medial axis of a bulge is a
    # little delta of branches, not a point: three or four nodes a metre or so
    # apart where there is one junction. An edge shorter than this whose *both*
    # endpoints are already junctions (degree >= 3) is contracted. Contraction
    # can only merge nodes an edge already joins, so unlike a merge-by-radius
    # it cannot link two sidewalks that merely pass close to each other.
    # Physically this is the kerb radius. 0 disables.
    junction_merge_dist: float = 2.0    # m

    # ── Open-area access connector (open_area.py) ─────────────────────────────
    # Applied ONLY to large, near-empty, near-convex blobs (bare piazze), where
    # the medial axis is noise. Areas with internal obstacles keep their
    # centerline (their medial axis IS the walkway map).
    open_blob_min_area: float = 1500.0      # m²
    open_blob_min_solidity: float = 0.85    # area / convex-hull area
    open_blob_max_hole_frac: float = 0.05   # interior-hole area fraction
    open_gap_tol: float = 7.0               # m; max entrance gap (~street/crossing width)
    open_access_min_sep: float = 3.0        # m; merge entrances closer than this
    open_simplify_tol: float = 1.0          # m; boundary generalisation
    open_sparsify: bool = False             # True = relative-neighbourhood graph between accesses

    # ── Connectivity stitching (connectivity.py) ──────────────────────────────
    # Small physical tolerances (below sidewalk+crossing width); raising them
    # carelessly creates false links between parallel sidewalks.
    stitch_node_snap: float = 2.0   # m; cluster near-coincident endpoints
    stitch_bridge_tol: float = 4.0  # m; bridge dangling endpoint to nearby line (T-junctions)
    # Final pass: link components that are still separate but within this gap,
    # nearest-point to nearest-point (the two above only fire from a line END,
    # so they miss a component whose closest approach is mid-span). Only links
    # that MERGE two components are added, so unlike the two tolerances above
    # this cannot short-circuit parallel sidewalks. 0 disables. ~street width.
    stitch_component_gap: float = 6.0  # m

    # ── Graph cleaning (topology.py) ──────────────────────────────────────────
    snap_precision: float = 0.05       # m
    min_edge_length: float = 0.5       # m
    spur_length: float = 3.0           # m; remove dead-end branches shorter than this
    min_component_length: float = 5.0  # m; drop disconnected micro-components
    merge_degree2: bool = False        # collapse chains of degree-2 nodes into single edges

    # ── Misc ──────────────────────────────────────────────────────────────────
    keep_intermediate: bool = True
    # Processes used for the centerline stage (the dominant cost: one Voronoi
    # diagram per polygon, and polygons are independent). 1 = in-process,
    # -1 = every core. Only kicks in above a few hundred polygons.
    n_jobs: int = 1

    # ── Legacy (v0.5) ─────────────────────────────────────────────────────────
    # Retained ONLY for the deprecated raster/Voronoi functions still present in
    # skeleton.py (build_skeleton, _voronoi_centerline, _medial_axis_skeleton).
    # The active pipeline uses centerline_skeleton instead and ignores these.
    # Do not reintroduce these strategies.
    voronoi_densify_distance: float = 0.5  # m
    raster_resolution: float = 0.5    # m/pixel
    raster_max_cells: int = 4_000_000
    medial_axis_min_radius: float = 1.0          # m  (corridors)
    medial_axis_open_area_min_radius: float = 3.0  # m  (piazze / open areas)
