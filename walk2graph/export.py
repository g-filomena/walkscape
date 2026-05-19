from __future__ import annotations

from pathlib import Path
import re
import geopandas as gpd


def _safe_field_name(name: str) -> str:
    name = str(name).strip()

    if not name:
        name = "field"

    name = re.sub(r"[^0-9A-Za-z_]+", "_", name)

    if re.match(r"^[0-9]", name):
        name = f"f_{name}"

    if name.casefold() in {"fid", "geom", "geometry"}:
        name = f"{name}_attr"

    return name


def _dedupe_case_insensitive_columns(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    out = gdf.copy()
    geometry_col = out.geometry.name

    rename = {}
    seen = set()

    for col in out.columns:
        if col == geometry_col:
            continue

        base = _safe_field_name(col)
        candidate = base
        key = candidate.casefold()

        i = 2
        while key in seen:
            candidate = f"{base}_{i}"
            key = candidate.casefold()
            i += 1

        seen.add(key)

        if candidate != col:
            rename[col] = candidate

    if rename:
        out = out.rename(columns=rename)

    return out


def write_layer(gdf: gpd.GeoDataFrame | None, path: str | Path, layer: str) -> None:
    if gdf is None or gdf.empty:
        return

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    safe = _dedupe_case_insensitive_columns(gdf)
    safe.to_file(path, layer=layer, driver="GPKG")
