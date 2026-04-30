#!/usr/bin/env python3
"""Fetch OSM multimodal transport features inside a municipality or explicit bbox.

Workflow purpose
- Acquire raw OSM roads, paths, and transit stop/station features for a bounded
  municipality-sized study area.
- Preserve original OSM tags needed for multimodal transport analysis, while
  adding a small set of convenience fields such as road class, speed limit,
  cycle-access hints, and step flags.

Core logic
- `resolve_boundary_and_bbox` gets the municipality polygon and bbox.
- `fetch_transport_links` downloads `highway=*` line features.
- `fetch_transit_stops` downloads stop/station features from transit-related
  OSM tag families and normalizes them to points.
- `write_outputs` writes a multi-layer GeoPackage and a Data Genesis sidecar.

Assumptions
- Bbox coordinates are EPSG:4326 `(left, bottom, right, top)`.
- This is an acquisition-stage script only. It does not build a routable graph
  or a final multimodal model.
- Roads and paths come from `highway=*`. Transit stops/stations come from
  transit-related `highway`, `railway`, `public_transport`, `amenity`, and
  `station` tags.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely.geometry import box


DEFAULT_PLACE = "Rødovre Kommune, Denmark"
DEFAULT_OUTPUT = "data/raw/roedovre_osm_multimodal_bbox.gpkg"

LINK_TAGS = {"highway": True}
STOP_TAGS = {
    "highway": ["bus_stop"],
    "public_transport": ["platform", "stop_position", "station"],
    "railway": ["station", "halt", "tram_stop", "platform", "subway_entrance", "stop"],
    "amenity": ["bus_station", "ferry_terminal"],
    "station": True,
}

DEFAULT_LINK_COLUMNS = [
    "highway",
    "name",
    "ref",
    "oneway",
    "maxspeed",
    "lanes",
    "surface",
    "smoothness",
    "tracktype",
    "bicycle",
    "foot",
    "segregated",
    "cycleway",
    "cycleway:left",
    "cycleway:right",
    "cycleway:both",
    "cycleway:lane",
    "cycleway:left:lane",
    "cycleway:right:lane",
    "sidewalk",
    "sidewalk:left",
    "sidewalk:right",
    "lit",
    "access",
    "motor_vehicle",
    "service",
    "junction",
    "bridge",
    "tunnel",
    "incline",
    "ramp:bicycle",
    "width",
    "step_count",
]

DEFAULT_STOP_COLUMNS = [
    "name",
    "highway",
    "public_transport",
    "railway",
    "amenity",
    "station",
    "bus",
    "tram",
    "train",
    "subway",
    "local_ref",
    "ref",
    "network",
    "operator",
    "shelter",
    "bench",
    "wheelchair",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch OSM roads, paths, and transit stops within a municipality bbox")
    parser.add_argument("--place", default=None, help="Place name resolved by OSMnx geocoder")
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("LEFT", "BOTTOM", "RIGHT", "TOP"),
        help="Explicit bbox in EPSG:4326 coordinates: left bottom right top",
    )
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output GeoPackage path")
    parser.add_argument("--quiet", action="store_true", help="Reduce progress output")
    args = parser.parse_args()

    if args.place and args.bbox:
        parser.error("Use either --place or --bbox, not both.")

    if not args.place and not args.bbox:
        # Preserve previous default behavior when no boundary mode is provided.
        args.place = DEFAULT_PLACE

    return args


def log(message: str, quiet: bool) -> None:
    if not quiet:
        print(message)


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


def resolve_boundary_and_bbox(place: str, quiet: bool) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, tuple[float, float, float, float]]:
    log(f"Resolving municipality boundary for {place}", quiet)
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


def resolve_bbox_only(left: float, bottom: float, right: float, top: float, quiet: bool) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, tuple[float, float, float, float]]:
    if not (left < right and bottom < top):
        raise RuntimeError("Invalid bbox ordering. Expected left < right and bottom < top.")

    log(f"Using explicit bbox: left={left}, bottom={bottom}, right={right}, top={top}", quiet)
    bbox_tuple = (left, bottom, right, top)
    geom = box(left, bottom, right, top)

    boundary = gpd.GeoDataFrame(
        [
            {
                "place_query": "manual_bbox",
                "boundary_source": "explicit_bbox",
                "geometry": geom,
            }
        ],
        geometry="geometry",
        crs="EPSG:4326",
    )

    bbox_gdf = gpd.GeoDataFrame(
        [
            {
                "place_query": "manual_bbox",
                "bbox_left": left,
                "bbox_bottom": bottom,
                "bbox_right": right,
                "bbox_top": top,
                "geometry": geom,
            }
        ],
        geometry="geometry",
        crs="EPSG:4326",
    )

    return boundary, bbox_gdf, bbox_tuple


def first_non_null(row: pd.Series, columns: list[str]) -> Any:
    for column in columns:
        if column in row and pd.notna(row[column]):
            return row[column]
    return pd.NA


def derive_cycle_access(row: pd.Series) -> str | None:
    highway = row.get("highway")
    bicycle = row.get("bicycle")
    cycleway_any = row.get("cycleway_any")

    if highway == "steps":
        return "no"
    if highway == "cycleway":
        return "yes"
    if pd.notna(cycleway_any) and str(cycleway_any).lower() not in {"", "no", "none"}:
        return "yes"
    if pd.notna(bicycle):
        bicycle_value = str(bicycle).lower()
        if bicycle_value in {"yes", "designated", "permissive", "official"}:
            return "yes"
        if bicycle_value in {"no", "dismount", "use_sidepath", "private"}:
            return "no"
        return bicycle_value
    if highway in {"motorway", "motorway_link", "trunk"}:
        return "no"
    if highway in {"cycleway", "path", "track", "living_street", "residential", "service", "unclassified", "tertiary", "secondary", "primary"}:
        return "unknown_or_check_tags"
    return None


def fetch_transport_links(bbox: tuple[float, float, float, float], quiet: bool) -> gpd.GeoDataFrame:
    log("Downloading OSM roads and paths via OSMnx", quiet)
    links = ox.features_from_bbox(bbox=bbox, tags=LINK_TAGS)
    links = reset_osm_index(links)
    links = links.loc[links.geometry.geom_type.isin(["LineString", "MultiLineString"])].copy()
    links = ensure_columns(links, DEFAULT_LINK_COLUMNS)

    links["road_class"] = links["highway"]
    links["speed_limit"] = links["maxspeed"]
    links["is_steps"] = links["highway"].astype(str).eq("steps")
    links["is_separate_cycle_path"] = links["highway"].astype(str).eq("cycleway")
    links["cycleway_any"] = links.apply(
        lambda row: first_non_null(
            row,
            ["cycleway", "cycleway:left", "cycleway:right", "cycleway:both", "cycleway:lane", "cycleway:left:lane", "cycleway:right:lane"],
        ),
        axis=1,
    )
    links["cycle_access_hint"] = links.apply(derive_cycle_access, axis=1)
    links["separation_hint"] = links.apply(
        lambda row: "separate_cycleway"
        if row["is_separate_cycle_path"]
        else ("segregated_shared_path" if str(row.get("segregated", "")).lower() == "yes" else pd.NA),
        axis=1,
    )
    links["has_explicit_cycle_tag"] = links["cycleway_any"].notna() | links["bicycle"].notna()
    return links


def normalize_stop_points(stops: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    stops = stops.copy()
    stops["source_geometry_type"] = stops.geometry.geom_type
    stops["geometry"] = stops.geometry.representative_point()
    return stops


def derive_stop_mode(row: pd.Series) -> str | None:
    values = {
        "highway": row.get("highway"),
        "public_transport": row.get("public_transport"),
        "railway": row.get("railway"),
        "amenity": row.get("amenity"),
        "station": row.get("station"),
    }
    text = " ".join(str(v).lower() for v in values.values() if pd.notna(v))
    if any(token in text for token in ["bus_stop", "bus_station", "bus"]):
        return "bus"
    if any(token in text for token in ["tram", "tram_stop"]):
        return "tram"
    if any(token in text for token in ["subway", "metro"]):
        return "metro"
    if any(token in text for token in ["station", "halt", "train", "railway"]):
        return "rail"
    if "ferry" in text:
        return "ferry"
    return None


def fetch_transit_stops(bbox: tuple[float, float, float, float], quiet: bool) -> gpd.GeoDataFrame:
    log("Downloading OSM bus stops and stations via OSMnx", quiet)
    stops = ox.features_from_bbox(bbox=bbox, tags=STOP_TAGS)
    stops = reset_osm_index(stops)
    stops = ensure_columns(stops, DEFAULT_STOP_COLUMNS)
    stops = normalize_stop_points(stops)
    stops["stop_mode"] = stops.apply(derive_stop_mode, axis=1)
    stops["is_station"] = stops[["railway", "public_transport", "amenity", "station"]].astype(str).apply(
        lambda col: col.str.contains("station", case=False, na=False)
    ).any(axis=1)
    stops["is_bus_stop"] = stops[["highway", "amenity", "public_transport"]].astype(str).apply(
        lambda col: col.str.contains("bus_stop|bus_station", case=False, na=False)
    ).any(axis=1)
    return stops


def write_outputs(
    boundary: gpd.GeoDataFrame,
    bbox_gdf: gpd.GeoDataFrame,
    links: gpd.GeoDataFrame,
    stops: gpd.GeoDataFrame,
    output_path: Path,
) -> dict[str, Any]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    boundary.to_file(output_path, layer="municipality_boundary", driver="GPKG")
    bbox_gdf.to_file(output_path, layer="municipality_bbox", driver="GPKG")
    links.to_file(output_path, layer="transport_links", driver="GPKG")
    stops.to_file(output_path, layer="stops_stations", driver="GPKG")

    return {
        "boundary_rows": int(len(boundary)),
        "transport_link_rows": int(len(links)),
        "stop_station_rows": int(len(stops)),
        "step_rows": int(links["is_steps"].fillna(False).sum()),
        "dedicated_cycleway_rows": int(links["is_separate_cycle_path"].fillna(False).sum()),
        "bus_stop_rows": int(stops["is_bus_stop"].fillna(False).sum()),
        "station_rows": int(stops["is_station"].fillna(False).sum()),
    }


def write_dg_sidecar(
    output_path: Path,
    boundary_input_description: str,
    bbox: tuple[float, float, float, float],
    stats: dict[str, Any],
) -> Path:
    dg_path = output_path.with_name(output_path.name + "-dg.md")
    generated_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    content = f"""# Data Genesis: {output_path.name}

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_transport_networks
  - https://semanticgis.org/Realisations/OpenStreetMap_services
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Boundary input: {boundary_input_description}
- Bounding box used: left={bbox[0]}, bottom={bbox[1]}, right={bbox[2]}, top={bbox[3]}

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/fetch_osm_multimodal_bbox.py
- Date (UTC): {generated_at}

## Layers
- municipality_boundary: Municipality polygon returned by OSMnx geocoder.
- municipality_bbox: Bounding box polygon used for OSM feature retrieval.
- transport_links: Raw OSM `highway=*` line features with preserved tags and convenience fields for multimodal analysis.
- stops_stations: OSM transit-related stop/station features normalized to points.

## Edits Made
- Derived bbox from the municipality polygon and fetched features within that bbox.
- Filtered transport links to line geometries only.
- Normalized stop/station geometries to representative points for mixed geometry inputs.
- Added convenience fields including `road_class`, `speed_limit`, `is_steps`, `is_separate_cycle_path`, `cycle_access_hint`, `stop_mode`, `is_station`, and `is_bus_stop`.

## Sanity Metrics
- boundary_rows: {stats['boundary_rows']}
- transport_link_rows: {stats['transport_link_rows']}
- stop_station_rows: {stats['stop_station_rows']}
- step_rows: {stats['step_rows']}
- dedicated_cycleway_rows: {stats['dedicated_cycleway_rows']}
- bus_stop_rows: {stats['bus_stop_rows']}
- station_rows: {stats['station_rows']}
"""
    dg_path.write_text(content, encoding="utf-8")
    return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, stats: dict[str, Any]) -> None:
    print("stage_name: acquire_raw_osm_multimodal_bbox")
    print("status: completed")
    print("outputs:")
    print(f"  - {output_path.as_posix()}")
    print(f"  - {dg_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  transport_link_rows: {stats['transport_link_rows']}")
    print(f"  stop_station_rows: {stats['stop_station_rows']}")
    print(f"  step_rows: {stats['step_rows']}")
    print(f"  dedicated_cycleway_rows: {stats['dedicated_cycleway_rows']}")
    print(f"  bus_stop_rows: {stats['bus_stop_rows']}")
    print(f"  station_rows: {stats['station_rows']}")
    print("next_expected_input: user_validation_of_raw_multimodal_layers")
    print("notes_for_user_validation: Review the bbox extent, link classes, cycle-related tags, and stop/station coverage in QGIS before moving to network analysis.")


def main() -> int:
    args = parse_args()
    try:
        if args.bbox:
            left, bottom, right, top = args.bbox
            boundary, bbox_gdf, bbox = resolve_bbox_only(left, bottom, right, top, args.quiet)
            boundary_input_description = f"explicit_bbox(left={left}, bottom={bottom}, right={right}, top={top})"
        else:
            boundary, bbox_gdf, bbox = resolve_boundary_and_bbox(args.place, args.quiet)
            boundary_input_description = f"place_query({args.place})"

        links = fetch_transport_links(bbox, args.quiet)
        stops = fetch_transit_stops(bbox, args.quiet)

        output_path = Path(args.output)
        stats = write_outputs(boundary, bbox_gdf, links, stops, output_path)
        dg_path = write_dg_sidecar(output_path, boundary_input_description, bbox, stats)
        print_checkpoint(output_path, dg_path, stats)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())