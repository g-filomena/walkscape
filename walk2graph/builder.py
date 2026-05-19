from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import pickle

import pandas as pd
import geopandas as gpd
import networkx as nx

from .config import WalkGraphConfig
from .preprocess import clean_input_polygons, remove_contained_polygons, resolve_overlaps_by_priority
from .classification import classify_polygons
from .linework import build_linework
from .topology import build_node_edge_tables, to_networkx, merge_degree2_linework, prune_short_spurs, remove_small_components
from .qa import build_qa_flags, graph_component_stats
from .export import write_layer


@dataclass
class WalkGraphResult:
    input_cleaned: gpd.GeoDataFrame | None = None
    polygons_no_holes: gpd.GeoDataFrame | None = None
    polygons_containment_cleaned: gpd.GeoDataFrame | None = None
    polygons_planar: gpd.GeoDataFrame | None = None
    classified_polygons: gpd.GeoDataFrame | None = None

    crossing_axes: gpd.GeoDataFrame | None = None
    manual_connector_axes: gpd.GeoDataFrame | None = None
    axis_corridor_lines: gpd.GeoDataFrame | None = None
    complex_corridor_lines: gpd.GeoDataFrame | None = None
    open_area_mesh: gpd.GeoDataFrame | None = None
    raw_linework: gpd.GeoDataFrame | None = None

    nodes_raw: gpd.GeoDataFrame | None = None
    edges_raw: gpd.GeoDataFrame | None = None

    nodes: gpd.GeoDataFrame | None = None
    edges: gpd.GeoDataFrame | None = None
    graph: nx.Graph | None = None

    qa_flags: gpd.GeoDataFrame | None = None
    component_stats: pd.DataFrame | None = None


@dataclass
class WalkGraphBuilder:
    config: WalkGraphConfig = field(default_factory=WalkGraphConfig)
    result: WalkGraphResult = field(default_factory=WalkGraphResult)
    _input: gpd.GeoDataFrame | None = None

    def from_geodataframe(self, gdf: gpd.GeoDataFrame) -> "WalkGraphBuilder":
        self._input = gdf.copy()
        return self

    def prepare_polygons(self, show_progress: bool = False) -> "WalkGraphBuilder":
        if self._input is None:
            raise ValueError("No input GeoDataFrame. Call from_geodataframe() first.")

        cleaned = clean_input_polygons(self._input, self.config)
        self.result.input_cleaned = cleaned
        self.result.polygons_no_holes = cleaned

        if self.config.remove_contained:
            containment_cleaned = remove_contained_polygons(cleaned, self.config)
        else:
            containment_cleaned = cleaned.copy()

        self.result.polygons_containment_cleaned = containment_cleaned

        if self.config.resolve_overlaps:
            planar = resolve_overlaps_by_priority(containment_cleaned, self.config, show_progress=show_progress)
        else:
            planar = containment_cleaned.copy()

        self.result.polygons_planar = planar

        return self

    def classify(self) -> "WalkGraphBuilder":
        if self.result.polygons_planar is None:
            self.prepare_polygons()

        self.result.classified_polygons = classify_polygons(self.result.polygons_planar, self.config)

        return self

    def build_linework(self) -> "WalkGraphBuilder":
        if self.result.classified_polygons is None:
            self.classify()

        layers = build_linework(self.result.classified_polygons, self.config)

        self.result.crossing_axes = layers.get("crossing_axes")
        self.result.manual_connector_axes = layers.get("manual_connector_axes")
        self.result.axis_corridor_lines = layers.get("axis_corridor_lines")
        self.result.complex_corridor_lines = layers.get("complex_corridor_lines")
        self.result.open_area_mesh = layers.get("open_area_mesh")
        self.result.raw_linework = layers.get("raw_linework")

        return self

    def build_graph(self) -> "WalkGraphBuilder":
        if self.result.raw_linework is None:
            self.build_linework()

        self.result.nodes_raw, self.result.edges_raw = build_node_edge_tables(
            self.result.raw_linework,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )

        self.result.nodes = self.result.nodes_raw.copy()
        self.result.edges = self.result.edges_raw.copy()
        self.result.graph = to_networkx(self.result.nodes, self.result.edges)

        return self

    def clean_graph(self) -> "WalkGraphBuilder":
        if self.result.edges is None:
            self.build_graph()

        current_edges = self.result.edges.copy()

        if self.config.merge_degree2:
            merged_geom = merge_degree2_linework(
                current_edges,
                precision=self.config.snap_precision,
                min_length=self.config.min_edge_length,
            )

            nodes_merged, edges_merged = build_node_edge_tables(
                merged_geom,
                node_precision=self.config.snap_precision,
                min_edge_length=self.config.min_edge_length,
            )
        else:
            nodes_merged, edges_merged = self.result.nodes, current_edges

        nodes_cc, edges_cc = remove_small_components(
            nodes_merged,
            edges_merged,
            min_component_length=self.config.min_component_length,
            min_component_edges=self.config.min_component_edges,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )

        edges_pruned = prune_short_spurs(
            edges_cc,
            spur_length=self.config.spur_length,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )

        self.result.nodes, self.result.edges = build_node_edge_tables(
            edges_pruned,
            node_precision=self.config.snap_precision,
            min_edge_length=self.config.min_edge_length,
        )

        self.result.graph = to_networkx(self.result.nodes, self.result.edges)

        self.result.qa_flags = build_qa_flags(
            self.result.nodes,
            self.result.edges,
            min_edge_length=self.config.min_edge_length,
        )

        self.result.component_stats = graph_component_stats(
            self.result.nodes,
            self.result.edges,
        )

        return self

    def export_gpkg(self, path: str | Path) -> WalkGraphResult:
        path = Path(path)

        write_layer(self.result.input_cleaned, path, "01_input_cleaned")
        write_layer(self.result.polygons_no_holes, path, "02_polygons_no_holes")
        write_layer(self.result.polygons_containment_cleaned, path, "03_polygons_containment_cleaned")
        write_layer(self.result.polygons_planar, path, "04_polygons_planar")
        write_layer(self.result.classified_polygons, path, "05_classified_polygons")

        write_layer(self.result.crossing_axes, path, "06_crossing_axes")
        write_layer(self.result.manual_connector_axes, path, "07_manual_connector_axes")
        write_layer(self.result.axis_corridor_lines, path, "08_axis_corridor_lines")
        write_layer(self.result.complex_corridor_lines, path, "09_complex_corridor_lines")
        write_layer(self.result.open_area_mesh, path, "10_open_area_mesh")
        write_layer(self.result.raw_linework, path, "11_raw_linework")

        write_layer(self.result.nodes_raw, path, "12_nodes_raw")
        write_layer(self.result.edges_raw, path, "13_edges_raw")

        write_layer(self.result.nodes, path, "14_nodes_cleaned")
        write_layer(self.result.edges, path, "15_edges_cleaned")
        write_layer(self.result.qa_flags, path, "16_qa_flags")

        if self.result.component_stats is not None and not self.result.component_stats.empty:
            self.result.component_stats.to_csv(path.with_suffix(".component_stats.csv"), index=False)

        return self.result

    def export_networkx_pickle(self, path: str | Path) -> None:
        if self.result.graph is None:
            self.build_graph()

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("wb") as f:
            pickle.dump(self.result.graph, f)
