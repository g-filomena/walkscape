from dataclasses import dataclass


@dataclass
class WalkGraphConfig:
    # CRS
    target_crs: str | None = None
    fallback_crs: str = "EPSG:4326"

    # Geometry normalisation
    min_polygon_area: float = 0.25
    fill_holes: bool = True
    force_2d: bool = True
    explode_input: bool = True

    # Containment cleanup
    remove_contained: bool = True
    containment_tolerance: float = 0.01
    protected_contained_types: tuple[str, ...] = (
        "zebra_crossing",
        "crossing",
        "manual_connection",
        "stairs",
        "ramp",
    )

    # Overlap cleanup
    resolve_overlaps: bool = True

    # Classification thresholds
    sliver_area_threshold: float = 1.0
    open_area_min_area: float = 300.0
    large_open_area_threshold: float = 1000.0

    # Simple straight/rectangular corridor detection.
    axis_corridor_min_elongation: float = 6.0
    axis_corridor_min_rect_fill: float = 0.55

    # Complex corridor detection.
    # Low rect_fill + low compactness + narrow mean width indicates a bent/branched corridor.
    complex_corridor_min_elongation: float = 3.0
    complex_corridor_max_rect_fill: float = 0.35
    complex_corridor_max_compactness: float = 0.08
    complex_corridor_max_mean_width: float = 8.0

    compact_open_threshold: float = 0.12

    # Axis extraction
    axis_clip_buffer: float = 1e-6
    min_axis_length: float = 1.0

    # Complex corridor backend
    # Options: raster | axis | pygeoops
    complex_corridor_backend: str = "raster"

    # Optional pygeoops backend parameters
    pygeoops_densify_distance: float = 4.0
    pygeoops_min_branch_length: float = 2.0
    pygeoops_simplify_tolerance: float = 0.30

    # Raster skeleton backend parameters
    raster_resolution: float = 0.8
    raster_simplify_tolerance: float = 1.4
    raster_min_branch_length: float = 8.0
    raster_max_cells: int = 2_000_000
    raster_connectivity: int = 8

    # Open area mesh
    build_open_area_mesh: bool = True
    open_area_include_diagonals: bool = True
    open_area_include_axes: bool = True
    open_area_min_mesh_line_length: float = 2.0

    # Topology
    snap_precision: float = 0.05
    min_edge_length: float = 0.50
    merge_degree2: bool = True
    spur_length: float = 2.0
    min_component_length: float = 5.0
    min_component_edges: int = 1

    # Export / QA
    keep_intermediate: bool = True

    # Semantic maps
    crossing_types: tuple[str, ...] = (
        "zebra_crossing",
        "crossing",
        "pedestrian_crossing",
        "attraversamento",
        "attraversamenti_pedonali",
    )

    manual_connector_types: tuple[str, ...] = (
        "manual_connection",
        "stairs",
        "ramp",
    )

    corridor_like_types: tuple[str, ...] = (
        "pedestrian_circulation_area",
        "vehicular_area_promiscuous_pedestrian",
        "cycle_area_connection",
        "traffic_island_connection",
    )

    open_area_types: tuple[str, ...] = (
        "ordinance_pedestrian_area",
        "transport_infrastructure_pedestrian",
        "open_area",
        "square",
        "plaza",
        "piazza",
        "sagrato",
        "portico",
        "aree solo pedonali",
        "aree solo pedonali (sagrato, piazza)",
    )
