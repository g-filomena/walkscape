"""
WalkGraphBuilder: fluent API for the full pipeline.

    builder = WalkGraphBuilder(config)

    # Option A: single GeoDataFrame with a layer column
    builder.from_geodataframe(gdf)

    # Option B: dict of {layer_name: GeoDataFrame}  ← typical Turin use-case
    builder.from_layers({
        "P_AREA_CIRC_PEDONALE": gdf1,
        "P_CICLABILE":          gdf2,
        ...
    })

    (
        builder
        .prepare_polygons()
        .build_linework()     # → layer_components + skeleton_linework
        .build_graph()        # → nodes_raw, edges_raw
        .clean_graph()        # → nodes, edges, graph
    )

    builder.export_gpkg("output.gpkg")
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pandas as pd

from .config import WalkGraphConfig
from .preprocess import clean_input_polygons
from .skeleton import build_layer_components
from .centerline_skeleton import build_skeleton_centerline as build_skeleton
from .connectivity import stitch_network, repair_connectivity
from .topology import (
    consolidate_junctions,
    attach_source_tags,
    build_node_edge_tables,
    to_networkx,
    prune_short_spurs,
    remove_small_components,
    merge_degree2_edges,
)


@dataclass
class WalkGraphResult:
    """Container for all intermediate and final outputs."""
    input_cleaned: gpd.GeoDataFrame | None = None
    layer_components: gpd.GeoDataFrame | None = None   # union components + classification
    skeleton_linework: gpd.GeoDataFrame | None = None  # vectorised skeleton lines
    skeleton_stitched: gpd.GeoDataFrame | None = None  # after connectivity stitch
    nodes_raw: gpd.GeoDataFrame | None = None
    edges_raw: gpd.GeoDataFrame | None = None
    nodes: gpd.GeoDataFrame | None = None              # after cleaning
    edges: gpd.GeoDataFrame | None = None              # after cleaning
    graph: nx.Graph | None = None
    qa: object | None = None                           # qa.QAReport, set by .audit()


@dataclass
class WalkGraphBuilder:
    config: WalkGraphConfig = field(default_factory=WalkGraphConfig)
    result: WalkGraphResult = field(default_factory=WalkGraphResult)
    _input: gpd.GeoDataFrame | None = field(default=None, repr=False)

    # ── Input loading ─────────────────────────────────────────────────────────

    def from_geodataframe(self, gdf: gpd.GeoDataFrame) -> "WalkGraphBuilder":
        """Load from a single GeoDataFrame.  Must have a layer-name column."""
        self._input = gdf.copy()
        return self

    def from_layers(self, layers: dict[str, gpd.GeoDataFrame]) -> "WalkGraphBuilder":
        """
        Load from {layer_name: GeoDataFrame}.
        Adds '_layer_name' column to each GDF, then concatenates.
        This is the typical Turin use-case.
        """
        parts = []
        for name, gdf in layers.items():
            if gdf is None or (hasattr(gdf, "empty") and gdf.empty):
                continue
            g = gdf.copy()
            g["_layer_name"] = name
            parts.append(g)

        if not parts:
            raise ValueError("All layers are empty or None.")

        crs = next(p.crs for p in parts if p.crs is not None)
        combined = gpd.GeoDataFrame(
            pd.concat(parts, ignore_index=True),
            geometry="geometry",
            crs=crs,
        )
        self._input = combined
        return self

    # ── Pipeline steps ────────────────────────────────────────────────────────

    def prepare_polygons(self, show_progress: bool = False) -> "WalkGraphBuilder":
        if self._input is None:
            raise ValueError("No input. Call from_geodataframe() or from_layers() first.")
        if show_progress:
            print(f"  Cleaning {len(self._input)} input features …")
        cleaned = clean_input_polygons(self._input, self.config)
        if getattr(self.config, "dedupe_layer_overlaps", True):
            from .dedupe import dedupe_layer_overlaps
            before = len(cleaned)
            cleaned = dedupe_layer_overlaps(
                cleaned,
                layer_priority=getattr(self.config, "layer_priority", ()),
                drop_if_covered=getattr(self.config, "dedupe_drop_if_covered", 0.7),
            )
            if show_progress:
                print(f"  dedupe overlaps: {before} → {len(cleaned)} polygons")
        self.result.input_cleaned = cleaned
        if show_progress:
            print(f"  → {len(self.result.input_cleaned)} clean polygons")
        return self

    def build_linework(self, show_progress: bool = False) -> "WalkGraphBuilder":
        """
        Unions polygons per layer+cluster, classifies each component,
        and computes the skeleton.
        Produces: result.layer_components, result.skeleton_linework
        """
        if self.result.input_cleaned is None:
            self.prepare_polygons(show_progress=show_progress)

        if show_progress:
            print("  Building layer components …")
        self.result.layer_components = build_layer_components(
            self.result.input_cleaned, self.config
        )
        if show_progress:
            n = len(self.result.layer_components)
            by_type = self.result.layer_components["shape_type"].value_counts().to_dict()
            print(f"  → {n} components: {by_type}")
            print("  Computing skeleton …")

        self.result.skeleton_linework = build_skeleton(
            self.result.layer_components, self.config
        )
        if show_progress:
            print(f"  → {len(self.result.skeleton_linework)} skeleton lines")
        return self

    def build_graph(self, show_progress: bool = False) -> "WalkGraphBuilder":
        """Convert skeleton linework to a node/edge graph."""
        if self.result.skeleton_linework is None:
            self.build_linework(show_progress=show_progress)

        stitched = stitch_network(
            self.result.skeleton_linework,
            node_snap=getattr(self.config, "stitch_node_snap", 2.0),
            bridge_tol=getattr(self.config, "stitch_bridge_tol", 4.0),
            component_gap=getattr(self.config, "stitch_component_gap", 6.0),
            node_precision=self.config.snap_precision,
        )
        self.result.skeleton_stitched = stitched
        self.result.nodes_raw, self.result.edges_raw = build_node_edge_tables(
            stitched,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )
        self.result.nodes = self.result.nodes_raw.copy()
        self.result.edges = self.result.edges_raw.copy()
        self.result.graph = to_networkx(self.result.nodes, self.result.edges)

        if show_progress:
            print(f"  Graph: {len(self.result.nodes)} nodes, "
                  f"{len(self.result.edges)} edges")
        return self

    def clean_graph(self, show_progress: bool = False) -> "WalkGraphBuilder":
        """Repair connectivity, then remove small components and prune spurs.

        Bridging runs *before* the small-component removal on purpose: a stretch
        of real sidewalk that was merely disconnected should be reconnected, not
        deleted for being small. It runs again at the end because ring splitting
        and spur pruning can both expose newly-linkable components.
        """
        if self.result.edges is None:
            self.build_graph(show_progress=show_progress)

        gap = getattr(self.config, "stitch_component_gap", 6.0)
        edges_in = repair_connectivity(
            self.result.edges, gap, self.config.snap_precision
        )
        nodes_in, edges_in = build_node_edge_tables(
            edges_in,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )

        nodes_cc, edges_cc = remove_small_components(
            nodes_in,
            edges_in,
            min_component_length=self.config.min_component_length,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )
        edges_pruned = prune_short_spurs(
            edges_cc,
            spur_length=self.config.spur_length,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )
        edges_pruned = consolidate_junctions(
            edges_pruned,
            merge_dist=getattr(self.config, "junction_merge_dist", 0.0),
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )
        if getattr(self.config, "merge_degree2", False):
            edges_pruned = merge_degree2_edges(
                edges_pruned,
                node_precision=self.config.snap_precision,
                min_edge_length=self.config.min_edge_length,
            )
        edges_pruned = repair_connectivity(
            edges_pruned, gap, self.config.snap_precision
        )
        self.result.nodes, self.result.edges = build_node_edge_tables(
            edges_pruned,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )
        # Recover the per-line QA/provenance tags that noding discarded.
        self.result.edges = attach_source_tags(
            self.result.edges, self.result.skeleton_linework
        )
        self.result.graph = to_networkx(self.result.nodes, self.result.edges)

        if show_progress:
            print(f"  After cleaning: {len(self.result.nodes)} nodes, "
                  f"{len(self.result.edges)} edges")
        return self

    # ── QA ────────────────────────────────────────────────────────────────────

    def audit(self, **kwargs):
        """Run the geometric quality audit on the built graph.

        Returns a `qa.QAReport`; also stores it on `self.result.qa` so that
        `export_gpkg` can write the flagged features as a QGIS layer.
        """
        from .qa import audit as _audit
        rep = _audit(self.result, **kwargs)
        self.result.qa = rep
        return rep

    # ── Export ────────────────────────────────────────────────────────────────

    def export_gpkg(self, path: str | Path) -> "WalkGraphBuilder":
        """Write all intermediate and final layers to a GeoPackage."""
        from .export import write_layer
        p = Path(path)
        if p.exists():            # start clean so layers append into one GPKG
            p.unlink()
        write_layer(self.result.input_cleaned,      p, "01_input_cleaned")
        write_layer(self.result.layer_components,   p, "02_layer_components")
        write_layer(self.result.skeleton_linework,  p, "03_skeleton_linework")
        write_layer(self.result.nodes_raw,          p, "04_nodes_raw")
        write_layer(self.result.edges_raw,          p, "05_edges_raw")
        write_layer(self.result.nodes,              p, "06_nodes_cleaned")
        write_layer(self.result.edges,              p, "07_edges_cleaned")
        write_layer(getattr(getattr(self.result, "qa", None), "flags", None),
                    p, "08_qa_flags")
        print(f"  Exported to {p}")
        return self
