#!/usr/bin/env python3
"""Classify OSM transport links by cycling safety for multimodal analysis.

This script reads a GeoPackage with a `transport_links` layer, assigns a
cycle-safety class to every link, and writes a new GeoPackage in `data/edits/`.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import pandas as pd
import pyogrio


DEFAULT_INPUT = "data/raw/roedovre_osm_multimodal_bbox.gpkg"
DEFAULT_OUTPUT = "data/edits/roedovre_osm_multimodal_bbox_cycle_safety.gpkg"

MAJOR_ROADS = {
    "tertiary",
    "tertiary_link",
    "secondary",
    "secondary_link",
    "primary",
    "primary_link",
}

LOCAL_ROADS = {
    "residential",
    "living_street",
    "unclassified",
    "service",
}

PATH_LIKE = {
    "cycleway",
    "path",
    "footway",
    "pedestrian",
    "track",
}

CYCLEWAY_POSITIVE = {
    "track",
    "lane",
    "separate",
    "shared_lane",
    "shared",
    "crossing",
}

BICYCLE_ALLOWED = {"yes", "designated", "official", "permissive"}
BICYCLE_DISALLOWED = {"no", "dismount", "use_sidepath", "private"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Classify transport links for cycling safety")
    parser.add_argument("--input", default=DEFAULT_INPUT, help="Input GeoPackage path")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output GeoPackage path")
    parser.add_argument("--layer", default="transport_links", help="Transport links layer name")
    return parser.parse_args()


def norm(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().lower()


def first_non_null(row: pd.Series, cols: Iterable[str]) -> object:
    for col in cols:
        if col in row and pd.notna(row[col]):
            return row[col]
    return pd.NA


def has_cycle_facility(row: pd.Series) -> bool:
    facility = first_non_null(
        row,
        [
            "cycleway",
            "cycleway:left",
            "cycleway:right",
            "cycleway:both",
            "cycleway:lane",
            "cycleway:left:lane",
            "cycleway:right:lane",
        ],
    )
    facility_norm = norm(facility)
    sep_norm = norm(row.get("separation_hint"))
    bicycle_norm = norm(row.get("bicycle"))

    return (
        facility_norm in CYCLEWAY_POSITIVE
        or sep_norm in {"separate_cycleway", "segregated_shared_path"}
        or bicycle_norm == "designated"
    )


def classify_row(row: pd.Series) -> tuple[str, int, str]:
    hw = norm(row.get("highway"))
    bicycle = norm(row.get("bicycle"))
    access = norm(row.get("access"))
    motor_vehicle = norm(row.get("motor_vehicle"))
    is_steps = bool(row.get("is_steps", False))
    is_cycleway = bool(row.get("is_separate_cycle_path", False))
    cycle_facility = has_cycle_facility(row)

    # Hard exclusions and explicit restrictions come first.
    if is_steps or hw == "steps":
        return ("restricted_or_not_cycleable", 5, "steps")

    if hw in {"motorway", "motorway_link"}:
        return ("restricted_or_not_cycleable", 5, "motorway")

    if bicycle in BICYCLE_DISALLOWED:
        return ("restricted_or_not_cycleable", 5, f"bicycle={bicycle}")

    if access in {"no", "private"} and bicycle not in BICYCLE_ALLOWED:
        return ("restricted_or_not_cycleable", 5, f"access={access}")

    # Class 1: fully separated cycle-only or car-free links.
    if is_cycleway or hw == "cycleway":
        return ("cycle_only_or_traffic_free", 1, "dedicated_cycleway")

    if hw in PATH_LIKE:
        if motor_vehicle in {"no", "private"} or access in {"no", "private"}:
            return ("cycle_only_or_traffic_free", 1, "path_no_cars")
        if cycle_facility:
            return ("local_or_path_with_cycle_facility", 2, "path_cycle_facility")
        return ("cycle_only_or_traffic_free", 1, "path_mixed_promoted_to_class1")

    if hw in LOCAL_ROADS:
        if cycle_facility:
            return ("local_or_path_with_cycle_facility", 2, "local_with_cycle_facility")
        return ("local_road_mixed", 3, "local_no_cycle_facility")

    if hw in MAJOR_ROADS:
        if cycle_facility:
            return ("major_with_cycle_facility", 3, "major_with_cycle_facility")
        return ("major_without_cycle_facility", 4, "major_no_cycle_facility")

    if hw == "proposed":
        return ("planned_or_not_open", 4, "proposed")

    return ("other_or_unknown", 4, f"highway={hw or 'missing'}")


def classify_links(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    out = gdf.copy()
    classes = out.apply(classify_row, axis=1)
    out["cycle_safety_class"] = classes.map(lambda x: x[0])
    out["cycle_safety_score"] = classes.map(lambda x: x[1])
    out["cycle_safety_reason"] = classes.map(lambda x: x[2])
    out["cycle_safety_version"] = "v3_path_mixed_promoted"
    out["cycle_safety_all_classified"] = True
    return out


def write_output_with_layers(input_path: Path, output_path: Path, target_layer: str, classified: gpd.GeoDataFrame) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    for layer_name, _geom_type in pyogrio.list_layers(str(input_path)):
        if layer_name == target_layer:
            classified.to_file(output_path, layer=layer_name, driver="GPKG")
        else:
            layer_df = gpd.read_file(input_path, layer=layer_name)
            layer_df.to_file(output_path, layer=layer_name, driver="GPKG")


def write_dg_sidecar(output_path: Path, input_path: Path, layer: str, classified: gpd.GeoDataFrame) -> Path:
    dg_path = output_path.with_name(output_path.name + "-dg.md")
    generated_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    class_counts = classified["cycle_safety_class"].value_counts().to_dict()
    class_lines = "\n".join([f"- {k}: {v}" for k, v in sorted(class_counts.items())])

    content = f"""# Data Genesis: {output_path.name}

## Provenance
- Source dataset: {input_path.as_posix()}
- Source layer classified: {layer}
- Classification method: rule-based transport link cycling safety classes

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/analyze_cycle_safety_links.py
- Date (UTC): {generated_at}

## Layers
- Preserves all input layers.
- `transport_links` enriched with:
  - `cycle_safety_class`
  - `cycle_safety_score`
  - `cycle_safety_reason`
  - `cycle_safety_version`

## Edits Made
- Classified every link in `transport_links` into a non-null cycle-safety class.
- Added ordinal safety score where lower is safer for cycling.

## Sanity Metrics
- rows_classified: {len(classified)}
- unclassified_rows: {int(classified['cycle_safety_class'].isna().sum())}
- classes:
{class_lines}
"""
    dg_path.write_text(content, encoding="utf-8")
    return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, classified: gpd.GeoDataFrame) -> None:
    class_counts = classified["cycle_safety_class"].value_counts().to_dict()
    print("stage_name: analyze_cycle_safety_classification")
    print("status: completed")
    print("outputs:")
    print(f"  - {output_path.as_posix()}")
    print(f"  - {dg_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  rows_classified: {len(classified)}")
    print(f"  unclassified_rows: {int(classified['cycle_safety_class'].isna().sum())}")
    for k, v in sorted(class_counts.items()):
        print(f"  class_{k}: {v}")
    print("next_expected_input: user_validation_of_cycle_safety_classes")
    print("notes_for_user_validation: Review class logic in QGIS and confirm whether scoring/rules should be adjusted for local context.")


def main() -> int:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)

    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path.as_posix()}")
        return 1

    links = gpd.read_file(input_path, layer=args.layer)
    classified = classify_links(links)

    if classified["cycle_safety_class"].isna().any():
        print("ERROR: Some rows remain unclassified, aborting.")
        return 1

    write_output_with_layers(input_path, output_path, args.layer, classified)
    dg_path = write_dg_sidecar(output_path, input_path, args.layer, classified)
    print_checkpoint(output_path, dg_path, classified)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
