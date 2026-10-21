from __future__ import annotations
from pathlib import Path
import geopandas as gpd


def write_layer(gdf, path: Path, layer_name: str) -> None:
    """Append a GeoDataFrame as a GPKG layer; silently skip if empty.

    Uses mode='a' when the file already exists so that successive layers are
    *added* to the same GeoPackage. With the default mode='w' each call
    overwrites the whole datasource, leaving only the last layer written — so
    export_gpkg() must remove any pre-existing file before the first write.
    """
    if gdf is None:
        return
    if hasattr(gdf, "empty") and gdf.empty:
        return
    path = Path(path)
    mode = "a" if path.exists() else "w"
    try:
        gdf.to_file(path, layer=layer_name, driver="GPKG", mode=mode)
    except Exception as e:
        print(f"  [warn] Could not write '{layer_name}': {e}")
