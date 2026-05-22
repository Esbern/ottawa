#!/usr/bin/env python3
"""Fetch Danish municipality codes and names from Datafordeler DAGI GraphQL v2.

Purpose (GIS user view)
- Extract a current snapshot of municipalities from DAGI.
- Keep only code/name pairs suitable for registry payload building.

Core logic
- `fetch_kommuner()` paginates `DAGI_Kommuneinddeling`.
- `write_outputs()` writes JSON plus Data Genesis sidecar.

Operational safeguard
- The script fails with a blocked checkpoint when DAGI returns zero municipalities,
  and writes a machine-readable diagnostic artifact.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv

ENDPOINT_BASE = "https://graphql.datafordeler.dk/DAGI/v2"
DEFAULT_OUTPUT = "data/raw/dagi_municipality_codes_names_v2.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch municipality codes and names from DAGI v2")
    parser.add_argument(
        "--virkningstid",
        default=dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        help="ISO timestamp snapshot for DAGI valid-time query",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=200,
        help="GraphQL page size",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="Output JSON path",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Reduce console logging",
    )
    return parser.parse_args()


def log(msg: str, quiet: bool) -> None:
    if not quiet:
        print(msg)


def get_api_key() -> str:
    load_dotenv(".env")
    for key_name in ("DATAFORDELER_APIKEY", "DATAFORDELER_API_KEY", "APIKEY"):
        value = os.getenv(key_name)
        if value:
            return value
    raise RuntimeError("Missing API key. Set DATAFORDELER_APIKEY (or DATAFORDELER_API_KEY/APIKEY) in .env")


def run_query(endpoint: str, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
    response = requests.post(endpoint, json={"query": query, "variables": variables}, timeout=90)
    if response.status_code == 401:
        raise RuntimeError("Unauthorized (401). Check Datafordeler API key and DAGI permissions.")
    if response.status_code >= 400:
        raise RuntimeError(f"HTTP {response.status_code} from Datafordeler DAGI GraphQL")
    payload = response.json()
    if "errors" in payload:
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


def fetch_kommuner(endpoint: str, virkningstid: str, page_size: int, quiet: bool) -> List[Dict[str, str]]:
    query = """
    query($first: Int!, $after: String, $virkningstid: DafDateTime) {
      DAGI_Kommuneinddeling(
        first: $first,
        after: $after,
        virkningstid: $virkningstid
      ) {
        edges {
          node {
            kommunekode
            navn
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
    """

    after: Optional[str] = None
    page = 0
    seen_codes: set[str] = set()
    out: List[Dict[str, str]] = []

    while True:
        page += 1
        data = run_query(
            endpoint,
            query,
            {
                "first": page_size,
                "after": after,
                "virkningstid": virkningstid,
            },
        )
        conn = data["DAGI_Kommuneinddeling"]
        edges = conn["edges"]
        log(f"Fetched page {page}: {len(edges)} rows", quiet)

        for edge in edges:
            node = edge.get("node") or {}
            code = str(node.get("kommunekode") or "").strip()
            name = str(node.get("navn") or "").strip()
            if not code or not name:
                continue
            if code in seen_codes:
                continue
            seen_codes.add(code)
            out.append({"municipality_code": code, "municipality_name": name})

        page_info = conn["pageInfo"]
        if not page_info["hasNextPage"]:
            break
        after = page_info.get("endCursor")
        if not after:
            break

    out.sort(key=lambda x: x["municipality_code"])
    return out


def collect_empty_result_diagnostics(endpoint: str, virkningstid: str) -> Dict[str, Any]:
        diagnostics: Dict[str, Any] = {
                "checked_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "endpoint": ENDPOINT_BASE,
                "virkningstid": virkningstid,
                "probes": [],
        }

        probes: List[Dict[str, Any]] = [
                {
                        "name": "events_first_page",
                        "query": """
                        query($first: Int!) {
                            DAGI_Events(first: $first) {
                                edges {
                                    node {
                                        eventid
                                        entityname
                                    }
                                }
                            }
                        }
                        """,
                        "variables": {"first": 1},
                        "extract_path": ["DAGI_Events", "edges"],
                },
                {
                        "name": "kommuneinddeling_with_required_filter_and_virkningstid",
                        "query": """
                        query($first: Int!, $virkningstid: DafDateTime!, $probeId: String!) {
                            DAGI_Kommuneinddeling(
                                first: $first,
                                virkningstid: $virkningstid,
                                where: { id_lokalId: { eq: $probeId } }
                            ) {
                                edges {
                                    node {
                                        kommunekode
                                    }
                                }
                            }
                        }
                        """,
                        "variables": {"first": 1, "virkningstid": virkningstid, "probeId": "__diagnostic_probe__"},
                        "extract_path": ["DAGI_Kommuneinddeling", "edges"],
                },
        ]

        for probe in probes:
                try:
                        data = run_query(endpoint, probe["query"], probe["variables"])
                        extracted = data
                        for key in probe["extract_path"]:
                                extracted = extracted.get(key, {})
                        row_count = len(extracted) if isinstance(extracted, list) else 0
                        diagnostics["probes"].append(
                                {
                                        "name": probe["name"],
                                        "status": "ok",
                                        "row_count": row_count,
                                }
                        )
                except Exception as exc:
                        diagnostics["probes"].append(
                                {
                                        "name": probe["name"],
                                        "status": "error",
                                        "error": str(exc),
                                }
                        )

        diagnostics["likely_causes"] = [
                "API key does not have data access rights for DAGI records.",
                "DAGI_Kommuneinddeling requires id_lokalId/datafordelerRowId-constrained queries that cannot be expanded without known IDs.",
                "Requested snapshot time has no visible records for the caller.",
        ]
        return diagnostics


def write_outputs(output_path: Path, virkningstid: str, rows: List[Dict[str, str]]) -> Path:
    payload = {
        "registry_id": "dk.municipality_codes",
        "registry_version": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "schema_version": "1.0.0",
        "country_code": "DK",
        "source": {
            "provider": "Datafordeler DAGI GraphQL v2",
            "provider_url": "https://graphql.datafordeler.dk/DAGI/v2",
        },
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "virkningstid": virkningstid,
        "municipalities": rows,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")

    dg_path = output_path.with_name(output_path.name + "-dg.md")
    dg = f"""# Data Genesis: {output_path.name}

## Provenance
- Source dataset: Danmarks Administrative Geografiske Inddeling (DAGI)
- Access method: Datafordeler GraphQL v2
- Endpoint: https://graphql.datafordeler.dk/DAGI/v2
- Query entity: DAGI_Kommuneinddeling
- Snapshot time (virkningstid): {virkningstid}

## Creation History
- Script: jobs/dagi_municipality_registry/fetch_dagi_municipality_codes.py
- Date (UTC): {payload['generated_at']}

## Attributes
- municipality_code: DAGI kommunekode
- municipality_name: DAGI navn

## Sanity Metrics
- municipality_count: {len(rows)}
"""
    dg_path.write_text(dg, encoding="utf-8")
    return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, rows: List[Dict[str, str]]) -> None:
    print("stage_name: acquire_raw_dagi_municipality_codes")
    print("status: completed")
    print("outputs:")
    print(f"  - {output_path.as_posix()}")
    print(f"  - {dg_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  municipality_count: {len(rows)}")
    if rows:
        print(f"  first_code: {rows[0]['municipality_code']}")
        print(f"  last_code: {rows[-1]['municipality_code']}")
    print("next_expected_input: user_validation_of_municipality_registry")
    print("notes_for_user_validation: Confirm expected municipality count and spot-check code/name pairs.")


def print_blocked_checkpoint(diagnostic_path: Path, municipality_count: int) -> None:
    print("stage_name: acquire_raw_dagi_municipality_codes")
    print("status: blocked")
    print("outputs:")
    print(f"  - {diagnostic_path.as_posix()}")
    print("sanity_metrics:")
    print(f"  municipality_count: {municipality_count}")
    print("next_expected_input: user_validation_of_dagi_access_and_filter_constraints")
    print(
        "notes_for_user_validation: DAGI returned zero municipality rows. Review diagnostic artifact and confirm API permissions or provide known id_lokalId/datafordelerRowId seeds."
    )


def main() -> int:
    args = parse_args()
    try:
        api_key = get_api_key()
        endpoint = f"{ENDPOINT_BASE}?apikey={api_key}"
        rows = fetch_kommuner(endpoint, args.virkningstid, args.page_size, args.quiet)
        output_path = Path(args.output)
        if not rows:
            diagnostics = collect_empty_result_diagnostics(endpoint, args.virkningstid)
            diagnostic_path = output_path.with_name(output_path.name + ".diagnostic.json")
            diagnostic_path.parent.mkdir(parents=True, exist_ok=True)
            diagnostic_path.write_text(json.dumps(diagnostics, ensure_ascii=True, indent=2), encoding="utf-8")
            print_blocked_checkpoint(diagnostic_path, municipality_count=0)
            return 2

        dg_path = write_outputs(output_path, args.virkningstid, rows)
        print_checkpoint(output_path, dg_path, rows)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
