#!/usr/bin/env python3
"""Fetch BBR dwelling units for one municipality and export point dataset.

This script uses Datafordeler GraphQL (BBR/v1), extracts active units, keeps
units with positive habitation area (enh027), joins to BBR building points, and
writes a GeoJSON file plus a Data Genesis sidecar.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from pyproj import Transformer

ENDPOINT_BASE = "https://graphql.datafordeler.dk/BBR/v1"
DEFAULT_OUTPUT = "data/raw/roedovre_bbr_dwellings_points.geojson"

ENHED_FIELDS = {
    "id": "id_lokalId",
    "kommunekode": "kommunekode",
    "status": "status",
    "building_fk": "bygning",
    "area": "enh027ArealTilBeboelse",
    "use_code": "enh020EnhedensAnvendelse",
    "boligtype": "enh023Boligtype",
}

BYGNING_FIELDS = {
    "id": "id_lokalId",
    "coordinate": "byg404Koordinat",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch occupied BBR dwelling points")
    parser.add_argument(
        "--municipality-code",
        default="0175",
        help="Danish municipality code, default 0175 (Rodovre)",
    )
    parser.add_argument(
        "--virkningstid",
        default=dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        help="ISO timestamp snapshot for BBR valid-time query",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="Output GeoJSON path",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=200,
        help="Page size for BBR queries (recommended <= 200)",
    )
    return parser.parse_args()


def get_api_key() -> str:
    load_dotenv()
    for key_name in ("DATAFORDELER_APIKEY", "DATAFORDELER_API_KEY", "APIKEY"):
        value = os.getenv(key_name)
        if value:
            return value
    raise RuntimeError(
        "Missing API key. Set DATAFORDELER_APIKEY (or DATAFORDELER_API_KEY/APIKEY) in .env"
    )


def run_query(endpoint: str, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
    response = requests.post(endpoint, json={"query": query, "variables": variables}, timeout=90)
    if response.status_code == 401:
        raise RuntimeError("Unauthorized (401). Check Datafordeler API key and BBR permissions.")
    if response.status_code == 403:
        raise RuntimeError("Forbidden (403). API key exists but lacks required BBR permissions.")
    if response.status_code >= 400:
        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("errors"):
                messages = [str(e.get("message", "unknown error")) for e in payload["errors"][:2]]
                raise RuntimeError(
                    f"HTTP {response.status_code} from Datafordeler GraphQL: {' | '.join(messages)}"
                )
        except ValueError:
            pass
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(f"HTTP error from Datafordeler GraphQL: status={response.status_code}") from exc
    payload = response.json()
    if "errors" in payload:
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


def as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_wkt_point(wkt: Optional[str]) -> Optional[Tuple[float, float]]:
    if not wkt:
        return None
    m = re.match(r"^POINT\s*\(([-0-9.]+)\s+([-0-9.]+)\)$", wkt.strip(), re.IGNORECASE)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def fetch_units(
    endpoint: str,
    municipality_code: str,
    virkningstid: str,
    page_size: int,
    fields: Dict[str, str],
) -> List[Dict[str, Any]]:
    query = f"""
        query($first: Int!, $after: String, $virkningstid: DafDateTime, $kommunekode: String!, $status: String!) {{
      BBR_Enhed(
        first: $first,
        after: $after,
        virkningstid: $virkningstid,
        where: {{
          {fields['kommunekode']}: {{ eq: $kommunekode }},
          {fields['status']}: {{ eq: $status }}
        }}
      ) {{
        edges {{
          node {{
            {fields['id']}
            {fields['kommunekode']}
            {fields['status']}
            {fields['building_fk']}
            {fields['area']}
            {fields['use_code']}
            {fields['boligtype']}
          }}
        }}
        pageInfo {{
          hasNextPage
          endCursor
        }}
      }}
    }}
    """

    items: List[Dict[str, Any]] = []
    after: Optional[str] = None

    while True:
        data = run_query(
            endpoint,
            query,
            {
                "first": page_size,
                "after": after,
                "virkningstid": virkningstid,
                "kommunekode": municipality_code,
                "status": "6",
            },
        )
        conn = data["BBR_Enhed"]
        for edge in conn["edges"]:
            node = edge["node"]
            area = as_float(node.get(fields["area"]))
            if area is None or area <= 0:
                continue
            items.append(
                {
                    "unit_id": node.get(fields["id"]),
                    "municipality_code": node.get(fields["kommunekode"]),
                    "status": node.get(fields["status"]),
                    "building_id": node.get(fields["building_fk"]),
                    "occupation_sqm": area,
                    "enhed_use_code": node.get(fields["use_code"]),
                    "boligtype": node.get(fields["boligtype"]),
                }
            )

        page_info = conn["pageInfo"]
        if not page_info["hasNextPage"]:
            break
        after = page_info["endCursor"]

    return items


def chunked(values: List[str], size: int) -> Iterable[List[str]]:
    for i in range(0, len(values), size):
        yield values[i : i + size]


def fetch_building_points(
    endpoint: str,
    virkningstid: str,
    building_ids: List[str],
    page_size: int,
    fields: Dict[str, str],
) -> Dict[str, Optional[str]]:
    if not building_ids:
        return {}

    query = f"""
        query($first: Int!, $after: String, $virkningstid: DafDateTime, $ids: [String!]) {{
      BBR_Bygning(
        first: $first,
        after: $after,
        virkningstid: $virkningstid,
        where: {{
          {fields['id']}: {{ in: $ids }}
        }}
      ) {{
        edges {{
          node {{
            {fields['id']}
            {fields['coordinate']} {{
              wkt
            }}
          }}
        }}
        pageInfo {{
          hasNextPage
          endCursor
        }}
      }}
    }}
    """

    out: Dict[str, Optional[str]] = {}
    # Datafordeler rejects `in` lists longer than 100 elements.
    for id_chunk in chunked(building_ids, 100):
        after: Optional[str] = None
        while True:
            data = run_query(
                endpoint,
                query,
                {
                    "first": page_size,
                    "after": after,
                    "virkningstid": virkningstid,
                    "ids": id_chunk,
                },
            )
            conn = data["BBR_Bygning"]
            for edge in conn["edges"]:
                node = edge["node"]
                bid = node.get(fields["id"])
                coord = node.get(fields["coordinate"]) or {}
                if bid:
                    out[bid] = coord.get("wkt")

            page_info = conn["pageInfo"]
            if not page_info["hasNextPage"]:
                break
            after = page_info["endCursor"]

    return out


def write_geojson(
    output_path: Path,
    units: List[Dict[str, Any]],
    building_wkts: Dict[str, Optional[str]],
    virkningstid: str,
) -> Dict[str, Any]:
    transformer = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)

    features: List[Dict[str, Any]] = []
    missing_points = 0

    for row in units:
        building_id = row["building_id"]
        wkt = building_wkts.get(building_id)
        xy = parse_wkt_point(wkt)
        if not xy:
            missing_points += 1
            continue

        lon, lat = transformer.transform(xy[0], xy[1])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "unit_id": row["unit_id"],
                    "building_id": building_id,
                    "municipality_code": row["municipality_code"],
                    "status": row["status"],
                    "occupation_sqm": row["occupation_sqm"],
                    "enhed_use_code": row["enhed_use_code"],
                    "boligtype": row["boligtype"],
                    "snapshot_virkningstid": virkningstid,
                    "geometry_source": "BBR_Bygning.byg404Koordinat",
                },
            }
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )

    return {
        "features_written": len(features),
        "units_input": len(units),
        "units_missing_point": missing_points,
    }


def write_dg_sidecar(
    data_path: Path,
    virkningstid: str,
    municipality_code: str,
    stats: Dict[str, Any],
) -> Path:
    dg_path = data_path.with_name(data_path.name + "-dg.md")
    content = f"""# Data Genesis: {data_path.name}

## Provenance
- Source registry: Bygnings- og Boligregistret (BBR)
- Source manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
- Service contract: https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
- Endpoint family: Datafordeler GraphQL BBR/v1
- Municipality filter: kommunekode = {municipality_code}
- Time filter: virkningstid = {virkningstid}
- Status filter: status = 6 (active/in use)

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_bbr_dwelling_points/fetch_bbr_dwelling_points.py
- Date (UTC): {dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')}

## Layers
- Single GeoJSON feature layer.
- Geometry type: Point (EPSG:4326)

## Edits Made
- Filtered BBR_Enhed to occupied units with positive habitation area (enh027 > 0).
- Joined BBR_Enhed to BBR_Bygning using Enhed.bygning = Bygning.id_lokalId.
- Geometry chosen: Bygning coordinate point (byg404Koordinat) transformed from EPSG:25832 to EPSG:4326.
- Occupation area attribute included as occupation_sqm from enh027.

## Sanity Metrics
- units_input: {stats['units_input']}
- features_written: {stats['features_written']}
- units_missing_point: {stats['units_missing_point']}
"""
    dg_path.write_text(content, encoding="utf-8")
    return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, stats: Dict[str, Any]) -> None:
    print("stage_name: acquire_raw_bbr_dwelling_points")
    print("status: completed")
    print("outputs:")
    print(f"  - {output_path.as_posix()}")
    print(f"  - {dg_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  units_input: {stats['units_input']}")
    print(f"  features_written: {stats['features_written']}")
    print(f"  units_missing_point: {stats['units_missing_point']}")
    print("next_expected_input: user_validation_of_output_dataset")
    print("notes_for_user_validation: Verify point locations and occupation_sqm values in QGIS before downstream analysis.")


def main() -> int:
    args = parse_args()
    try:
        api_key = get_api_key()
        endpoint = f"{ENDPOINT_BASE}?apikey={api_key}"

        units = fetch_units(
            endpoint=endpoint,
            municipality_code=args.municipality_code,
            virkningstid=args.virkningstid,
            page_size=args.page_size,
            fields=ENHED_FIELDS,
        )

        unique_buildings = sorted({u["building_id"] for u in units if u.get("building_id")})
        building_wkts = fetch_building_points(
            endpoint=endpoint,
            virkningstid=args.virkningstid,
            building_ids=unique_buildings,
            page_size=args.page_size,
            fields=BYGNING_FIELDS,
        )

        output_path = Path(args.output)
        stats = write_geojson(output_path, units, building_wkts, args.virkningstid)
        dg_path = write_dg_sidecar(output_path, args.virkningstid, args.municipality_code, stats)

        print_checkpoint(output_path, dg_path, stats)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
