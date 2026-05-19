from __future__ import annotations

import pandas as pd
import geopandas as gpd
import networkx as nx
import shapely
from shapely.geometry import Point
from shapely.ops import unary_union, linemerge

from .geometry import line_parts, xy_key


def build_node_edge_tables(lines_gdf: gpd.GeoDataFrame, node_precision: float = 0.05, min_edge_length: float = 0.50):
    if lines_gdf is None or lines_gdf.empty:
        crs = getattr(lines_gdf, "crs", None)
        return (
            gpd.GeoDataFrame(columns=["node_id", "geometry"], geometry="geometry", crs=crs),
            gpd.GeoDataFrame(columns=["edge_id", "u", "v", "length_m", "geometry"], geometry="geometry", crs=crs),
        )

    geoms = [
        shapely.set_precision(g, node_precision)
        for g in lines_gdf.geometry
        if g is not None and not g.is_empty
    ]

    if not geoms:
        return (
            gpd.GeoDataFrame(columns=["node_id", "geometry"], geometry="geometry", crs=lines_gdf.crs),
            gpd.GeoDataFrame(columns=["edge_id", "u", "v", "length_m", "geometry"], geometry="geometry", crs=lines_gdf.crs),
        )

    noded = unary_union(geoms)
    primitive_lines = [line for line in line_parts(noded) if line.length >= min_edge_length]

    node_lookup = {}
    node_rows = []
    edge_rows = []

    def get_node_id(pt):
        key = xy_key(pt, node_precision)
        if key not in node_lookup:
            node_id = len(node_lookup)
            node_lookup[key] = node_id
            node_rows.append({"node_id": node_id, "geometry": Point(key)})
        return node_lookup[key]

    for line in primitive_lines:
        if line.length < min_edge_length:
            continue

        u = get_node_id(Point(line.coords[0]))
        v = get_node_id(Point(line.coords[-1]))

        if u == v:
            continue

        edge_rows.append(
            {
                "edge_id": len(edge_rows),
                "u": u,
                "v": v,
                "length_m": line.length,
                "geometry": line,
            }
        )

    nodes = gpd.GeoDataFrame(node_rows, geometry="geometry", crs=lines_gdf.crs)
    edges = gpd.GeoDataFrame(edge_rows, geometry="geometry", crs=lines_gdf.crs)

    return nodes, edges


def to_networkx(nodes_gdf: gpd.GeoDataFrame, edges_gdf: gpd.GeoDataFrame) -> nx.Graph:
    G = nx.Graph()

    for _, row in nodes_gdf.iterrows():
        node_id = int(row["node_id"])
        G.add_node(
            node_id,
            x=float(row.geometry.x),
            y=float(row.geometry.y),
            geometry=row.geometry,
        )

    for _, row in edges_gdf.iterrows():
        G.add_edge(
            int(row["u"]),
            int(row["v"]),
            edge_id=int(row["edge_id"]),
            length_m=float(row["length_m"]),
            geometry=row.geometry,
        )

    return G


def merge_degree2_linework(edges_gdf: gpd.GeoDataFrame, precision: float = 0.05, min_length: float = 0.50):
    if edges_gdf is None or edges_gdf.empty:
        return gpd.GeoDataFrame(columns=["edge_id", "geometry", "length_m"], geometry="geometry", crs=getattr(edges_gdf, "crs", None))

    temp = edges_gdf.copy()
    temp = temp[~temp.geometry.isna() & ~temp.geometry.is_empty].copy()
    temp["geometry"] = temp.geometry.apply(lambda g: shapely.set_precision(g, precision))
    temp["length_m"] = temp.geometry.length
    temp = temp[temp["length_m"] >= min_length].copy()

    if temp.empty:
        return gpd.GeoDataFrame(columns=["edge_id", "geometry", "length_m"], geometry="geometry", crs=edges_gdf.crs)

    noded = unary_union(list(temp.geometry))
    merged = linemerge(noded)

    parts = line_parts(merged)

    out = gpd.GeoDataFrame({"geometry": parts}, geometry="geometry", crs=edges_gdf.crs)
    out = out[~out.geometry.isna() & ~out.geometry.is_empty].copy()
    out["length_m"] = out.geometry.length
    out = out[out["length_m"] >= min_length].copy()
    out = out.reset_index(drop=True)
    out["edge_id"] = out.index

    return out


def prune_short_spurs(edges_gdf: gpd.GeoDataFrame, spur_length: float = 2.0, node_precision: float = 0.05, min_edge_length: float = 0.50, max_iter: int = 20):
    current = edges_gdf.copy()

    for _ in range(max_iter):
        nodes, edges = build_node_edge_tables(
            current,
            node_precision=node_precision,
            min_edge_length=min_edge_length,
        )

        if edges.empty:
            break

        degree = pd.concat([edges["u"], edges["v"]]).value_counts().to_dict()

        is_dangling = edges.apply(
            lambda r: degree.get(r["u"], 0) == 1 or degree.get(r["v"], 0) == 1,
            axis=1,
        )

        to_drop = edges[is_dangling & (edges["length_m"] < spur_length)].index

        if len(to_drop) == 0:
            current = edges
            break

        current = edges.drop(index=to_drop).reset_index(drop=True)

    current = current.reset_index(drop=True)
    current["edge_id"] = current.index
    return current


def remove_small_components(nodes_gdf, edges_gdf, min_component_length: float = 5.0, min_component_edges: int = 1, node_precision: float = 0.05, min_edge_length: float = 0.50):
    G = to_networkx(nodes_gdf, edges_gdf)
    keep_edge_ids = set()

    for comp in nx.connected_components(G):
        sub = G.subgraph(comp)
        total_length = sum(data.get("length_m", 0.0) for _, _, data in sub.edges(data=True))
        n_edges = sub.number_of_edges()

        if total_length >= min_component_length and n_edges >= min_component_edges:
            for _, _, data in sub.edges(data=True):
                keep_edge_ids.add(data["edge_id"])

    out_edges = edges_gdf[edges_gdf["edge_id"].isin(keep_edge_ids)].copy()
    out_edges = out_edges.reset_index(drop=True)
    out_edges["edge_id"] = out_edges.index

    return build_node_edge_tables(
        out_edges,
        node_precision=node_precision,
        min_edge_length=min_edge_length,
    )
