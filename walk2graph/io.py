from __future__ import annotations

from pathlib import Path
import re
import pandas as pd
import geopandas as gpd


def read_layer(path, walkable_type: str, source_layer: str | None = None, target_crs: str | None = None, fallback_crs: str = "EPSG:4326") -> gpd.GeoDataFrame:
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(path)

    gdf = gpd.read_file(path)

    if gdf.crs is None:
        gdf = gdf.set_crs(fallback_crs)

    if target_crs is not None:
        gdf = gdf.to_crs(target_crs)

    gdf = gdf.copy()
    gdf["walkable_type"] = walkable_type
    gdf["source_layer"] = source_layer or path.stem
    gdf["source_file"] = str(path)

    if "source_feature_id" not in gdf.columns:
        gdf["source_feature_id"] = [f"{path.stem}:{i}" for i in range(len(gdf))]

    return gdf


def read_many(paths, walkable_type: str, source_layer: str, target_crs: str | None = None, fallback_crs: str = "EPSG:4326") -> gpd.GeoDataFrame:
    frames = [
        read_layer(p, walkable_type=walkable_type, source_layer=source_layer, target_crs=target_crs, fallback_crs=fallback_crs)
        for p in paths
    ]

    if not frames:
        return gpd.GeoDataFrame(
            columns=["walkable_type", "source_layer", "source_file", "source_feature_id", "geometry"],
            geometry="geometry",
            crs=target_crs,
        )

    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=frames[0].crs)


def detect_aree_pedonali_files(folder: str | Path) -> list[Path]:
    folder = Path(folder)

    def number(path):
        match = re.search(r"AreePedonali(\d+)\.geojson$", path.name, flags=re.I)
        return int(match.group(1)) if match else None

    paths = []

    for path in folder.glob("AreePedonali*.geojson"):
        n = number(path)
        if n is not None:
            paths.append(path)

    return sorted(paths, key=number)
