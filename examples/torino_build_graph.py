from pathlib import Path
import re
import pandas as pd
import geopandas as gpd
from shapely.geometry import box

from walk2graph import WalkGraphBuilder, WalkGraphConfig
from walk2graph.io import read_layer, read_many, detect_aree_pedonali_files


ROOT = Path(
    r"C:\Users\gfilo\OneDrive - The University of Liverpool"
    r"\Projects\01 - InProgress\05_NightNav\PolicyFund\DataTorino"
    r"\AreePedonali_x_Liverpool"
)

TARGET_CRS = "EPSG:32632"
FALLBACK_CRS = "EPSG:4326"

P_STRADE = ROOT / "0101_Strade"
P_MANUFATTI = ROOT / "0202_Manufatti"
P_ELEMENTI_GRAFO = ROOT / "ElementiGrafoPedonale"

P_ATTRAVERSAMENTI_DIR = ROOT / "AttraversamentiPedonali"
P_AREE_PEDONALI_DIR = ROOT / "AreePedonali_2024_2025" / "AreePedonali_cartografia"
P_CIRCOSCRIZIONI = ROOT / "circoscrizioni.geojson"

P_AREA_CIRC_PEDONALE = P_STRADE / "010102_Area_Di_Circolazione_Pedonale.shp"
P_CICLABILE = P_STRADE / "010103_AREA_DI_CIRCOLAZIONE_CICLABILE.shp"

P_VEICOLARE_PROMISCUO = P_ELEMENTI_GRAFO / "010101_AreaDiCircolazioneVeicolare_PromiscuoPedonale.geojson"
P_SPARTITRAFFICO = P_ELEMENTI_GRAFO / "SpartitrafficoDiConnessione.geojson"
P_ELEMENTI_CONN = P_ELEMENTI_GRAFO / "ElementiDiConnessione_GrafoPedonale.shp"

P_MANUFATTO = P_MANUFATTI / "020205_MANUFATTO_DI_INFRASTRUTTURA_DI_TRASPORTO.shp"
P_AREA_ATTREZZATA_SUOLO = P_MANUFATTI / "020206_AREA_ATTREZZATA_DEL_SUOLO.shp"


def keep_class_1(gdf, col):
    return gdf[gdf[col].astype(str).str.strip().isin(["1", "1.0"])].copy()


def keep_tipo(gdf, values, col="TIPO"):
    allowed = {v.strip().casefold() for v in values}
    return gdf[gdf[col].astype(str).str.strip().str.casefold().isin(allowed)].copy()


def load_torino_walkable():
    layers = []

    attraversamenti_paths = sorted(
        P_ATTRAVERSAMENTI_DIR.glob("Circoscrizione*/AttraversamentiPedonali_Circ*.geojson")
    )

    layers.append(
        read_many(
            attraversamenti_paths,
            walkable_type="zebra_crossing",
            source_layer="AttraversamentiPedonali",
            target_crs=TARGET_CRS,
            fallback_crs=FALLBACK_CRS,
        )
    )

    layers.append(
        read_layer(
            P_AREA_CIRC_PEDONALE,
            walkable_type="pedestrian_circulation_area",
            source_layer="010102_Area_Di_Circolazione_Pedonale",
            target_crs=TARGET_CRS,
            fallback_crs=FALLBACK_CRS,
        )
    )

    layers.append(
        read_layer(
            P_VEICOLARE_PROMISCUO,
            walkable_type="vehicular_area_promiscuous_pedestrian",
            source_layer="010101_AreaDiCircolazioneVeicolare_PromiscuoPedonale",
            target_crs=TARGET_CRS,
            fallback_crs=FALLBACK_CRS,
        )
    )

    ciclabile = read_layer(
        P_CICLABILE,
        walkable_type="cycle_area_connection",
        source_layer="010103_AREA_DI_CIRCOLAZIONE_CICLABILE",
        target_crs=TARGET_CRS,
        fallback_crs=FALLBACK_CRS,
    )
    ciclabile = keep_class_1(ciclabile, "Clasificaz")
    layers.append(ciclabile)

    manufatto = read_layer(
        P_MANUFATTO,
        walkable_type="transport_infrastructure_pedestrian",
        source_layer="020205_MANUFATTO_DI_INFRASTRUTTURA_DI_TRASPORTO",
        target_crs=TARGET_CRS,
        fallback_crs=FALLBACK_CRS,
    )
    manufatto = keep_tipo(
        manufatto,
        [
            "passaggio pedonale aereo",
            "scala mobile",
            "marciapiede, sagrato, piazza",
        ],
        col="TIPO",
    )
    layers.append(manufatto)

    spartitraffico = read_layer(
        P_SPARTITRAFFICO,
        walkable_type="traffic_island_connection",
        source_layer="SpartitrafficoDiConnessione",
        target_crs=TARGET_CRS,
        fallback_crs=FALLBACK_CRS,
    )
    spartitraffico = keep_class_1(spartitraffico, "Classificazione")
    layers.append(spartitraffico)

    area_attrezzata = read_layer(
        P_AREA_ATTREZZATA_SUOLO,
        walkable_type="stairs",
        source_layer="020206_AREA_ATTREZZATA_DEL_SUOLO",
        target_crs=TARGET_CRS,
        fallback_crs=FALLBACK_CRS,
    )
    tipo_col = "TIPO" if "TIPO" in area_attrezzata.columns else "Tipo"
    area_attrezzata = keep_tipo(area_attrezzata, ["scale"], col=tipo_col)
    layers.append(area_attrezzata)

    layers.append(
        read_layer(
            P_ELEMENTI_CONN,
            walkable_type="manual_connection",
            source_layer="ElementiDiConnessione_GrafoPedonale",
            target_crs=TARGET_CRS,
            fallback_crs=FALLBACK_CRS,
        )
    )

    aree_pedonali_paths = detect_aree_pedonali_files(P_AREE_PEDONALI_DIR)
    layers.append(
        read_many(
            aree_pedonali_paths,
            walkable_type="ordinance_pedestrian_area",
            source_layer="AreePedonali_2024_2025",
            target_crs=TARGET_CRS,
            fallback_crs=FALLBACK_CRS,
        )
    )

    walkable = gpd.GeoDataFrame(
        pd.concat(layers, ignore_index=True),
        geometry="geometry",
        crs=TARGET_CRS,
    )

    return walkable, aree_pedonali_paths


def completed_circoscrizioni_from_aree_files(aree_files):
    out = []
    for path in aree_files:
        m = re.search(r"AreePedonali(\d+)\.geojson$", path.name, flags=re.I)
        if m:
            out.append(int(m.group(1)))
    return sorted(set(out))


def clip_to_completed_circoscrizioni_bbox(walkable, aree_files):
    completed = completed_circoscrizioni_from_aree_files(aree_files)

    circ = gpd.read_file(P_CIRCOSCRIZIONI)

    if circ.crs is None:
        circ = circ.set_crs(FALLBACK_CRS)

    circ = circ.to_crs(TARGET_CRS)
    circ["N_circ"] = circ["N_circ"].astype(int)

    circ_completed = circ[circ["N_circ"].isin(completed)].copy()

    if circ_completed.empty:
        raise ValueError("No circoscrizioni matched available AreePedonali files.")

    minx, miny, maxx, maxy = circ_completed.total_bounds

    bbox = gpd.GeoDataFrame(
        {"clip_type": ["completed_circoscrizioni_bbox"]},
        geometry=[box(minx, miny, maxx, maxy)],
        crs=TARGET_CRS,
    )

    # Do not use gpd.clip here before geometry cleanup. Bounding-box filter is enough.
    minx, miny, maxx, maxy = bbox.total_bounds
    clipped = walkable.cx[minx:maxx, miny:maxy].copy()

    return clipped, circ_completed, bbox


def main():
    walkable, aree_files = load_torino_walkable()
    walkable_clip, circ_completed, bbox = clip_to_completed_circoscrizioni_bbox(walkable, aree_files)

    config = WalkGraphConfig(
        target_crs=TARGET_CRS,
        fallback_crs=FALLBACK_CRS,

        fill_holes=True,
        remove_contained=True,
        resolve_overlaps=True,

        axis_corridor_min_elongation=6.0,
        axis_corridor_min_rect_fill=0.55,

        # v0.3: branched/bent narrow polygons
        complex_corridor_backend="raster",
        raster_resolution=0.8,
        raster_simplify_tolerance=1.4,
        raster_min_branch_length=8.0,

        build_open_area_mesh=True,
        open_area_include_axes=True,
        open_area_include_diagonals=True,

        snap_precision=0.05,
        min_edge_length=0.50,
        spur_length=2.0,
        min_component_length=5.0,
        min_component_edges=1,
    )

    builder = WalkGraphBuilder(config)

    result = (
        builder
        .from_geodataframe(walkable_clip)
        .prepare_polygons(show_progress=True)
        .classify()
        .build_linework()
        .build_graph()
        .clean_graph()
        .export_gpkg(ROOT / "walk2graph_torino_output.gpkg")
    )

    builder.export_networkx_pickle(ROOT / "walk2graph_torino_graph.pkl")

    circ_completed.to_file(ROOT / "walk2graph_torino_output.gpkg", layer="circoscrizioni_completed", driver="GPKG")
    bbox.to_file(ROOT / "walk2graph_torino_output.gpkg", layer="clip_bbox", driver="GPKG")

    print("Done")
    print("Nodes:", len(result.nodes))
    print("Edges:", len(result.edges))
    print("Components:", result.component_stats.shape[0] if result.component_stats is not None else None)
    print("Output:", ROOT / "walk2graph_torino_output.gpkg")


if __name__ == "__main__":
    main()
