from __future__ import annotations

import pandas as pd
import geopandas as gpd
import networkx as nx

from .topology import to_networkx


def graph_component_stats(nodes_gdf: gpd.GeoDataFrame, edges_gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    G = to_networkx(nodes_gdf, edges_gdf)

    rows = []

    for component_id, comp in enumerate(nx.connected_components(G)):
        sub = G.subgraph(comp)
        total_length = sum(data.get("length_m", 0.0) for _, _, data in sub.edges(data=True))

        rows.append(
            {
                "component_id": component_id,
                "n_nodes": sub.number_of_nodes(),
                "n_edges": sub.number_of_edges(),
                "total_length_m": total_length,
            }
        )

    if not rows:
        return pd.DataFrame(columns=["component_id", "n_nodes", "n_edges", "total_length_m"])

    return pd.DataFrame(rows).sort_values("total_length_m", ascending=False).reset_index(drop=True)


def build_qa_flags(nodes_gdf: gpd.GeoDataFrame, edges_gdf: gpd.GeoDataFrame, min_edge_length: float = 0.50) -> gpd.GeoDataFrame:
    rows = []

    if edges_gdf is not None and not edges_gdf.empty:
        short_edges = edges_gdf[edges_gdf.geometry.length < min_edge_length].copy()

        for _, row in short_edges.iterrows():
            rows.append(
                {
                    "qa_flag": "edge_below_min_length",
                    "edge_id": row.get("edge_id"),
                    "node_id": None,
                    "geometry": row.geometry,
                }
            )

    if nodes_gdf is not None and not nodes_gdf.empty and edges_gdf is not None and not edges_gdf.empty:
        G = to_networkx(nodes_gdf, edges_gdf)
        degree = dict(G.degree())

        nodes = nodes_gdf.copy()
        nodes["degree"] = nodes["node_id"].map(degree)

        dangling = nodes[nodes["degree"] == 1].copy()

        for _, row in dangling.iterrows():
            rows.append(
                {
                    "qa_flag": "dangling_endpoint",
                    "edge_id": None,
                    "node_id": row.get("node_id"),
                    "geometry": row.geometry,
                }
            )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=getattr(edges_gdf, "crs", getattr(nodes_gdf, "crs", None)))
