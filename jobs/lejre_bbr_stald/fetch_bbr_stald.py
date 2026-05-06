#!/usr/bin/env python3
"""Fetch BBR stable/livestock buildings (stalbygninger) for Lejre Kommune.

Workflow purpose (GIS-domain):
    Query BBR_Bygning for all active buildings in Lejre Kommune whose
    byg021BygningensAnvendelse code falls in the Danish standard stald range
    (220–224 and 229). Export a GeoJSON point dataset ready for QGIS mapping
    and downstream size-distribution analysis.

Contract:
    Source: Datafordeler GraphQL BBR/v1
    Manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
    Endpoint: https://graphql.datafordeler.dk/BBR/v1
    Auth: API key passed as query parameter (?apiKey=...)

Stald use codes (byg021BygningensAnvendelse):
    220 – Stald til svin
    221 – Stald til kvæg, inkl. malkestald
    222 – Stald til fjerkræ
    223 – Stald til får, geder, heste og lign.
    224 – Ridehal
    229 – Anden stald til landbrug mv.

Key logic:
    - `fetch_buildings()` — paginated BBR_Bygning query with kommunekode + status
      filter, client-side filtered to stald codes (in-filter on string field
      is available per contract, but used here client-side to avoid potential
      query cost issues with the in-operator on byg021).
    - `write_geojson()` — transforms EPSG:25832 → EPSG:4326, writes GeoJSON
      and Data Genesis sidecar.

Usage:
    python jobs/lejre_bbr_stald/fetch_bbr_stald.py
    python jobs/lejre_bbr_stald/fetch_bbr_stald.py --municipality-code 0350 --output data/raw/lejre_bbr_stald_buildings.geojson
    python jobs/lejre_bbr_stald/fetch_bbr_stald.py --log-level DEBUG
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from pyproj import Transformer

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ENDPOINT = "https://graphql.datafordeler.dk/BBR/v1"
DEFAULT_MUNICIPALITY_CODE = "0350"  # Lejre Kommune
DEFAULT_OUTPUT = "data/raw/lejre_bbr_stald_buildings.geojson"
PAGE_SIZE = 200  # max safe page size for BBR_Bygning (cost weight 5000)

# Standard Danish BBR stald use codes (byg021BygningensAnvendelse)
STALD_CODES = {"220", "221", "222", "223", "224", "229"}

STALD_CODE_LABELS: Dict[str, str] = {
    "220": "Stald til svin",
    "221": "Stald til kvæg, inkl. malkestald",
    "222": "Stald til fjerkræ",
    "223": "Stald til får, geder, heste og lign.",
    "224": "Ridehal",
    "229": "Anden stald til landbrug mv.",
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

log = logging.getLogger("fetch_bbr_stald")


def configure_logging(level: str) -> None:
    numeric = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch BBR stalbygninger for a Danish municipality"
    )
    parser.add_argument(
        "--municipality-code",
        default=DEFAULT_MUNICIPALITY_CODE,
        help="4-digit Danish municipality code (default: 0350 = Lejre)",
    )
    parser.add_argument(
        "--virkningstid",
        default=dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        help="ISO timestamp for BBR valid-time snapshot (default: now)",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="Output GeoJSON path (default: data/raw/lejre_bbr_stald_buildings.geojson)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------


def get_api_key() -> str:
    load_dotenv()
    for name in ("DATAFORDELER_APIKEY", "DATAFORDELER_API_KEY", "APIKEY"):
        value = os.getenv(name)
        if value:
            return value
    raise RuntimeError(
        "Missing Datafordeler API key. Set DATAFORDELER_APIKEY in .env"
    )


def run_query(
    api_key: str, query: str, variables: Dict[str, Any]
) -> Dict[str, Any]:
    url = f"{ENDPOINT}?apiKey={api_key}"
    response = requests.post(
        url,
        json={"query": query, "variables": variables},
        timeout=90,
    )
    if response.status_code == 401:
        raise RuntimeError("HTTP 401 Unauthorized — check your Datafordeler API key.")
    if response.status_code == 403:
        raise RuntimeError("HTTP 403 Forbidden — API key lacks BBR permissions.")
    if response.status_code >= 400:
        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("errors"):
                msgs = [str(e.get("message", "?")) for e in payload["errors"][:3]]
                raise RuntimeError(
                    f"HTTP {response.status_code} GraphQL error: {' | '.join(msgs)}"
                )
        except ValueError:
            pass
        response.raise_for_status()
    payload = response.json()
    if "errors" in payload:
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


# ---------------------------------------------------------------------------
# BBR_Bygning fetch
# ---------------------------------------------------------------------------

_BYGNING_QUERY = """
query($first: Int!, $after: String, $virkningstid: DafDateTime, $kommunekode: String!, $status: String!) {
  BBR_Bygning(
    first: $first,
    after: $after,
    virkningstid: $virkningstid,
    where: {
      kommunekode: { eq: $kommunekode },
      status: { eq: $status }
    }
  ) {
    edges {
      node {
        id_lokalId
        kommunekode
        byg021BygningensAnvendelse
        status
        byg026Opfoerelsesaar
        byg041BebyggetAreal
        byg404Koordinat {
          wkt
        }
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""


def fetch_buildings(
    api_key: str,
    municipality_code: str,
    virkningstid: str,
) -> List[Dict[str, Any]]:
    """Fetch all active buildings in the municipality and return stald ones."""
    buildings: List[Dict[str, Any]] = []
    all_count = 0
    after: Optional[str] = None
    page_num = 0

    log.info(
        "Fetching BBR_Bygning for kommunekode=%s, virkningstid=%s …",
        municipality_code,
        virkningstid,
    )

    while True:
        page_num += 1
        log.debug("  Page %d (after=%s) …", page_num, after)

        data = run_query(
            api_key,
            _BYGNING_QUERY,
            {
                "first": PAGE_SIZE,
                "after": after,
                "virkningstid": virkningstid,
                "kommunekode": municipality_code,
                "status": "6",
            },
        )
        conn = data["BBR_Bygning"]
        edges = conn["edges"]
        all_count += len(edges)

        for edge in edges:
            node = edge["node"]
            use_code = node.get("byg021BygningensAnvendelse") or ""
            if use_code not in STALD_CODES:
                continue
            coord_obj = node.get("byg404Koordinat") or {}
            buildings.append(
                {
                    "building_id": node.get("id_lokalId"),
                    "municipality_code": node.get("kommunekode"),
                    "use_code": use_code,
                    "use_label": STALD_CODE_LABELS.get(use_code, use_code),
                    "status": node.get("status"),
                    "construction_year": node.get("byg026Opfoerelsesaar"),
                    "footprint_sqm": _as_float(node.get("byg041BebyggetAreal")),
                    "_wkt": coord_obj.get("wkt"),
                }
            )

        log.debug(
            "  Page %d: %d buildings scanned, %d stald so far",
            page_num,
            len(edges),
            len(buildings),
        )

        page_info = conn["pageInfo"]
        if not page_info["hasNextPage"]:
            break
        after = page_info["endCursor"]

    log.info(
        "Scan complete: %d buildings total in municipality, %d match stald codes",
        all_count,
        len(buildings),
    )
    return buildings


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_wkt_point(wkt: Optional[str]) -> Optional[Tuple[float, float]]:
    if not wkt:
        return None
    m = re.match(r"^POINT\s*\(([-\d.]+)\s+([-\d.]+)\)$", wkt.strip(), re.IGNORECASE)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


# ---------------------------------------------------------------------------
# GeoJSON output + Data Genesis sidecar
# ---------------------------------------------------------------------------


def write_geojson(
    output_path: Path,
    buildings: List[Dict[str, Any]],
    municipality_code: str,
    virkningstid: str,
) -> Dict[str, Any]:
    """Write GeoJSON and return sanity metrics dict."""
    transformer = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)

    features = []
    missing_coords = 0
    missing_area = 0

    for row in buildings:
        xy = _parse_wkt_point(row.pop("_wkt", None))
        if not xy:
            missing_coords += 1
            continue
        lon, lat = transformer.transform(xy[0], xy[1])
        if row["footprint_sqm"] is None:
            missing_area += 1
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "building_id": row["building_id"],
                    "municipality_code": row["municipality_code"],
                    "use_code": row["use_code"],
                    "use_label": row["use_label"],
                    "status": row["status"],
                    "construction_year": row["construction_year"],
                    "footprint_sqm": row["footprint_sqm"],
                },
            }
        )

    geojson = {
        "type": "FeatureCollection",
        "features": features,
        "metadata": {
            "source": "BBR/v1 via Datafordeler GraphQL",
            "municipality_code": municipality_code,
            "virkningstid": virkningstid,
            "generated_utc": dt.datetime.now(dt.timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(geojson, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "features_written": len(features),
        "missing_coordinates": missing_coords,
        "missing_area": missing_area,
    }


def write_data_genesis(
    geojson_path: Path,
    municipality_code: str,
    virkningstid: str,
    metrics: Dict[str, Any],
    stald_codes_used: List[str],
) -> None:
    """Write sibling -dg.md file for the output dataset."""
    dg_path = geojson_path.parent / (geojson_path.name + "-dg.md")
    code_list = "\n".join(
        f"  - {c}: {STALD_CODE_LABELS[c]}" for c in sorted(stald_codes_used) if c in STALD_CODE_LABELS
    )
    now_utc = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")

    content = f"""# Data Genesis: {geojson_path.name}

## Provenance
- Source registry: Bygnings- og Boligregistret (BBR)
- Source manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
- Service contract: https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
- Endpoint family: Datafordeler GraphQL BBR/v1
- Municipality filter: kommunekode = {municipality_code} (Lejre Kommune)
- Time filter: virkningstid = {virkningstid}
- Status filter: status = 6 (active/in use)

## Stald Use Codes Filtered (byg021BygningensAnvendelse)
{code_list}

## Creation History
- Created by AI script execution.
- Script: jobs/lejre_bbr_stald/fetch_bbr_stald.py
- Date (UTC): {now_utc}

## Layers
- Single GeoJSON feature layer.
- Geometry type: Point (EPSG:4326)

## Edits Made
- Queried BBR_Bygning with kommunekode={municipality_code} and status=6 (active).
- Client-side filtered to stald use codes: {', '.join(sorted(stald_codes_used))}.
- Geometry: byg404Koordinat (byg404Koordinat.wkt) transformed from EPSG:25832 to EPSG:4326.
- Area attribute: byg041BebyggetAreal (footprint/built area in m²) included as footprint_sqm.

## Sanity Metrics
- features_written: {metrics['features_written']}
- missing_coordinates: {metrics['missing_coordinates']}
- missing_area_values: {metrics['missing_area']}
"""
    dg_path.write_text(content, encoding="utf-8")
    log.info("Data Genesis sidecar written: %s", dg_path)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    args = parse_args()
    configure_logging(args.log_level)

    root = Path(__file__).resolve().parent.parent.parent
    output_path = root / args.output

    log.info("=== BBR Stalbygninger fetch — Lejre Kommune ===")
    log.info("Municipality code : %s", args.municipality_code)
    log.info("Virkningstid      : %s", args.virkningstid)
    log.info("Output path       : %s", output_path)
    log.info("Stald codes       : %s", ", ".join(sorted(STALD_CODES)))

    api_key = get_api_key()
    log.debug("API key loaded from .env")

    buildings = fetch_buildings(api_key, args.municipality_code, args.virkningstid)

    if not buildings:
        log.warning("No stald buildings found — check municipality code and API access.")
        sys.exit(0)

    metrics = write_geojson(output_path, buildings, args.municipality_code, args.virkningstid)
    log.info("GeoJSON written: %s", output_path)

    write_data_genesis(
        output_path,
        args.municipality_code,
        args.virkningstid,
        metrics,
        list(STALD_CODES),
    )

    # Stage checkpoint
    print("\n" + "=" * 60)
    print("STAGE CHECKPOINT — fetch_bbr_stald")
    print("=" * 60)
    print(f"  stage_name          : fetch_bbr_stald")
    print(f"  status              : completed")
    print(f"  outputs             :")
    print(f"    - {output_path}")
    print(f"    - {output_path}-dg.md")
    print(f"  sanity_metrics      :")
    print(f"    features_written    = {metrics['features_written']}")
    print(f"    missing_coordinates = {metrics['missing_coordinates']}")
    print(f"    missing_area_values = {metrics['missing_area']}")
    print(f"  next_expected_input : data/raw/lejre_bbr_stald_buildings.geojson")
    print(f"  notes_for_user_validation :")
    print(f"    Open in QGIS and confirm points fall within Lejre Kommune.")
    print(f"    Check use_code attribute spread with field statistics.")
    print(f"    footprint_sqm = None means byg041BebyggetAreal was null in BBR.")
    print("=" * 60)
    print("\nStage 1 complete. Please validate the output before running stage 2")
    print("(size distribution visualization).")


if __name__ == "__main__":
    main()
