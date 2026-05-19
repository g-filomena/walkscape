"""
Synthetic branched-corridor demo for walk2graph v0.3.

Run:

    python examples/synthetic_branched_corridor.py
"""

import geopandas as gpd
from shapely.geometry import box
from shapely.ops import unary_union
from shapely.affinity import rotate, translate
import matplotlib.pyplot as plt

from walk2graph import WalkGraphBuilder, WalkGraphConfig


def make_corridor_arm(length=100, width=4, angle=0, x=0, y=0):
    geom = box(0, -width / 2, length, width / 2)
    geom = rotate(geom, angle, origin=(0, 0))
    geom = translate(geom, xoff=x, yoff=y)
    return geom


arms = [
    make_corridor_arm(90, 4, 65, 0, 0),
    make_corridor_arm(85, 4, 25, 40, 72),
    make_corridor_arm(65, 4, -25, 43, 70),
    make_corridor_arm(50, 4, 155, 43, 70),
]

poly = unary_union(arms).buffer(0)

gdf = gpd.GeoDataFrame(
    {
        "walkable_type": ["pedestrian_circulation_area"],
        "source_layer": ["synthetic"],
        "source_feature_id": ["branched_001"],
    },
    geometry=[poly],
    crs="EPSG:32632",
)

config = WalkGraphConfig(
    target_crs="EPSG:32632",
    fill_holes=True,
    remove_contained=True,
    resolve_overlaps=True,
    complex_corridor_backend="raster",
    raster_resolution=0.8,
    raster_simplify_tolerance=1.4,
    raster_min_branch_length=8.0,
)

builder = WalkGraphBuilder(config)

result = (
    builder
    .from_geodataframe(gdf)
    .prepare_polygons()
    .classify()
    .build_linework()
    .build_graph()
    .clean_graph()
)

print(builder.result.classified_polygons[["area_m2", "rect_fill", "compactness", "mean_width", "graph_class"]])
print(builder.result.raw_linework[["line_type", "length_m"]])

ax = gdf.plot(facecolor="lightgrey", edgecolor="black", figsize=(8, 8), alpha=0.8)
result.edges.plot(ax=ax, color="red", linewidth=2)
ax.set_aspect("equal")
plt.show()
