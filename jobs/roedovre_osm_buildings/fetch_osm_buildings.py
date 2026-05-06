#!/usr/bin/env python3
"""Fetch OSM building footprints for a municipality boundary.

Workflow purpose
- Acquire raw OpenStreetMap building polygons for a municipality-sized study
  area.
- Preserve key OSM building tags and add a small set of convenience fields such
  as geometry type and footprint area.

Core logic
- `resolve_boundary_and_bbox` gets the municipality polygon and bbox via OSMnx.
- `fetch_buildings` downloads `building=*` features inside the bbox.
- `clip_to_boundary` removes features that fall outside the municipality
  polygon.
- `write_outputs` writes a multi-layer GeoPackage and a Data Genesis sidecar.

Assumptions
- Boundary geocoding uses OSM administrative units via `ox.geocode_to_gdf`.
- Building retrieval uses OSMnx with default provider behavior.
- Raw building footprints are polygon or multipolygon geometries in EPSG:4326.
- Area is derived in EPSG:25832 as `footprint_sqm` for quick QA only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely.geometry import box


DEFAULT_PLACE = "Rødovre Kommune, Denmark"
DEFAULT_OUTPUT = "data/raw/roedovre_osm_buildings.gpkg"
BUILDING_TAGS = {"building": True}
DEFAULT_BUILDING_COLUMNS = [
    "building",
    "name",
    "building:levels",
    "building:use",
    "building:part",
    "start_date",
    "addr:street",
    "addr:housenumber",
    "addr:postcode",
    "addr:city",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch OSM buildings within a municipality boundary")
    parser.add_argument("--place", default=DEFAULT_PLACE, help="Place name resolved by OSMnx geocoder")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output GeoPackage path")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )
    return parser.parse_args()


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )


def reset_osm_index(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    frame = gdf.reset_index()
    columns = list(frame.columns)
    if len(columns) >= 2:
        frame = frame.rename(columns={columns[0]: "osm_element_type", columns[1]: "osm_id"})
    return gpd.GeoDataFrame(frame, geometry="geometry", crs=gdf.crs)


def ensure_columns(gdf: gpd.GeoDataFrame, columns: Iterable[str]) -> gpd.GeoDataFrame:
    for column in columns:
        if column not in gdf.columns:
            gdf[column] = pd.NA
    return gdf


def resolve_boundary_and_bbox(place: str) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, tuple[float, float, float, float]]:
    logging.info("Resolving municipality boundary for %s", place)
    ox.settings.cache_folder = ".cache/"
    boundary = ox.geocode_to_gdf(place)
    if boundary.empty:
        raise RuntimeError(f"No boundary found for {place}")

    boundary = boundary.copy()
    boundary["place_query"] = place
    minx, miny, maxx, maxy = boundary.total_bounds.tolist()
    bbox_tuple = (minx, miny, maxx, maxy)

    bbox_gdf = gpd.GeoDataFrame(
        [
            {
                "place_query": place,
                "bbox_left": minx,
                "bbox_bottom": miny,
                "bbox_right": maxx,
                "bbox_top": maxy,
                "geometry": box(minx, miny, maxx, maxy),
            }
        ],
        geometry="geometry",
        crs="EPSG:4326",
    )
    return boundary, bbox_gdf, bbox_tuple


def fetch_buildings(bbox: tuple[float, float, float, float]) -> gpd.GeoDataFrame:
    logging.info("Downloading OSM buildings via OSMnx")
    buildings = ox.features_from_bbox(bbox=bbox, tags=BUILDING_TAGS)
    buildings = reset_osm_index(buildings)
    buildings = buildings.loc[buildings.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    buildings = ensure_columns(buildings, DEFAULT_BUILDING_COLUMNS)
    buildings["geometry_type"] = buildings.geometry.geom_type

    area_frame = buildings.to_crs("EPSG:25832")
    buildings["footprint_sqm"] = area_frame.geometry.area.round(2)
    return buildings


def clip_to_boundary(buildings: gpd.GeoDataFrame, boundary: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    logging.info("Clipping building footprints to municipality boundary")
    boundary_union = boundary.geometry.union_all()
    clipped = buildings.loc[buildings.geometry.intersects(boundary_union)].copy()
    clipped.geometry = clipped.geometry.intersection(boundary_union)
    clipped = clipped.loc[~clipped.geometry.is_empty].copy()
    clipped = clipped.loc[clipped.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    return clipped


def write_outputs(
    boundary: gpd.GeoDataFrame,
    bbox_gdf: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    output_path: Path,
) -> dict[str, Any]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    boundary.to_file(output_path, layer="municipality_boundary", driver="GPKG")
    bbox_gdf.to_file(output_path, layer="municipality_bbox", driver="GPKG")
    buildings.to_file(output_path, layer="osm_buildings", driver="GPKG")

    return {
        "boundary_rows": int(len(boundary)),
        "building_rows": int(len(buildings)),
        "named_building_rows": int(buildings["name"].notna().sum()),
        "typed_building_rows": int(buildings["building"].notna().sum()),
        "median_footprint_sqm": float(buildings["footprint_sqm"].median()),
    }


def write_dg_sidecar(
    output_path: Path,
    place: str,
    bbox: tuple[float, float, float, float],
    stats: dict[str, Any],
) -> Path:
    dg_path = output_path.with_name(output_path.name + "-dg.md")
    generated_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    content = f"""# Data Genesis: {output_path.name}

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_buildings
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Place query used for boundary: {place}
- Bounding box used: left={bbox[0]}, bottom={bbox[1]}, right={bbox[2]}, top={bbox[3]}

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_buildings/fetch_osm_buildings.py
- Date (UTC): {generated_at}

## Layers
- municipality_boundary: Municipality polygon returned by OSMnx geocoder.
- municipality_bbox: Bounding box polygon used for OSM feature retrieval.
- osm_buildings: Raw OSM `building=*` footprints clipped to the municipality boundary.

## Edits Made
- Derived bbox from the municipality polygon and fetched `building=*` features within that bbox.
- Filtered to polygon and multipolygon geometries only.
- Clipped building footprints from bbox extent to the municipality boundary.
- Preserved core OSM building tags and added convenience fields `geometry_type` and `footprint_sqm`.

## Sanity Metrics
- boundary_rows: {stats['boundary_rows']}
- building_rows: {stats['building_rows']}
- named_building_rows: {stats['named_building_rows']}
- typed_building_rows: {stats['typed_building_rows']}
- median_footprint_sqm: {stats['median_footprint_sqm']}
"""
    dg_path.write_text(content, encoding="utf-8")
    return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, stats: dict[str, Any]) -> None:
    print("stage_name: acquire_raw_osm_buildings")
    print("status: completed")
    print("outputs:")
    print(f"  - {output_path.as_posix()}")
    print(f"  - {dg_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  building_rows: {stats['building_rows']}")
    print(f"  named_building_rows: {stats['named_building_rows']}")
    print(f"  typed_building_rows: {stats['typed_building_rows']}")
    print(f"  median_footprint_sqm: {stats['median_footprint_sqm']}")
    print("next_expected_input: user_validation_of_raw_osm_buildings")
    print("notes_for_user_validation: Review municipality extent, building footprint coverage, and tag completeness in QGIS before downstream analysis.")


def main() -> int:
    args = parse_args()
    configure_logging(args.log_level)
    try:
        boundary, bbox_gdf, bbox = resolve_boundary_and_bbox(args.place)
        buildings = fetch_buildings(bbox)
        buildings = clip_to_boundary(buildings, boundary)

        output_path = Path(args.output)
        stats = write_outputs(boundary, bbox_gdf, buildings, output_path)
        dg_path = write_dg_sidecar(output_path, args.place, bbox, stats)
        print_checkpoint(output_path, dg_path, stats)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())