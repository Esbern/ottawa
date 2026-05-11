#!/usr/bin/env python3
"""Simplified Roskilde single-family dwellings fetch from BBR.

Two-step approach:
1. Fetch all units from BBR_Enhed
2. Fetch building coordinates in chunks from BBR_Bygning
"""

import os
import json
import re
from pathlib import Path
from typing import Optional, Tuple
import datetime as dt

import requests
from dotenv import load_dotenv
from pyproj import Transformer


def get_api_key() -> str:
    load_dotenv()
    for key_name in ("DATAFORDELER_APIKEY", "DATAFORDELER_API_KEY", "APIKEY"):
        value = os.getenv(key_name)
        if value:
            return value
    raise RuntimeError("Missing API key in .env")


def parse_wkt_point(wkt: Optional[str]) -> Optional[Tuple[float, float]]:
    if not wkt:
        return None
    m = re.match(r"^POINT\s*\(([-0-9.]+)\s+([-0-9.]+)\)$", wkt.strip(), re.IGNORECASE)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


api_key = get_api_key()
endpoint = f"https://graphql.datafordeler.dk/BBR/v1?apikey={api_key}"
transformer = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)

# Step 1: Fetch all units
print("Step 1: Fetching units from BBR_Enhed...")
units_query = """
query($first: Int!, $after: String, $virkningstid: DafDateTime, $kommunekode: String!, $boligtype: String!) {
  BBR_Enhed(
    first: $first,
    after: $after,
    virkningstid: $virkningstid,
    where: {
      kommunekode: { eq: $kommunekode },
      enh023Boligtype: { eq: $boligtype }
    }
  ) {
    edges {
      node {
        id_lokalId
        kommunekode
        status
        bygning
        enh027ArealTilBeboelse
        enh020EnhedensAnvendelse
        enh023Boligtype
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""

units = []
after = None
page_num = 0

while True:
    page_num += 1
    print(f"  Page {page_num}...", end=" ", flush=True)
    response = requests.post(
        endpoint,
        json={
            "query": units_query,
            "variables": {
                "first": 100,
                "after": after,
                "virkningstid": "2026-05-07T00:00:00Z",
                "kommunekode": "0250",
                "boligtype": "1"
            }
        },
        timeout=90
    )
    
    data = response.json()
    if "errors" in data:
        print(f"ERROR: {data['errors']}")
        exit(1)
    
    edges = data["data"]["BBR_Enhed"]["edges"]
    print(f"{len(edges)} units")
    
    for edge in edges:
        node = edge["node"]
        area = node.get("enh027ArealTilBeboelse")
        if area and area > 0:
            units.append(node)
    
    page_info = data["data"]["BBR_Enhed"]["pageInfo"]
    if not page_info["hasNextPage"]:
        break
    after = page_info["endCursor"]

print(f"Total units with positive area: {len(units)}")

# Step 2: Fetch building coordinates
print("\nStep 2: Fetching building coordinates from BBR_Bygning...")
building_query = """
query($first: Int!, $after: String, $virkningstid: DafDateTime, $ids: [String!]) {
  BBR_Bygning(
    first: $first,
    after: $after,
    virkningstid: $virkningstid,
    where: {
      id_lokalId: { in: $ids }
    }
  ) {
    edges {
      node {
        id_lokalId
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

building_ids = list(set([u["bygning"] for u in units if u.get("bygning")]))
print(f"Found {len(building_ids)} unique building IDs")

building_coords = {}

# Chunk building IDs (Datafordeler limit: 100 per query)
for i in range(0, len(building_ids), 100):
    chunk = building_ids[i:i+100]
    chunk_num = i // 100 + 1
    print(f"  Chunk {chunk_num} ({len(chunk)} buildings)...", end=" ", flush=True)
    
    after = None
    chunk_results = 0
    
    while True:
        response = requests.post(
            endpoint,
            json={
                "query": building_query,
                "variables": {
                    "first": 100,
                    "after": after,
                    "virkningstid": "2026-05-07T00:00:00Z",
                    "ids": chunk
                }
            },
            timeout=90
        )
        
        data = response.json()
        if "errors" in data:
            print(f"ERROR: {data['errors']}")
            exit(1)
        
        edges = data["data"]["BBR_Bygning"]["edges"]
        chunk_results += len(edges)
        
        for edge in edges:
            node = edge["node"]
            bid = node.get("id_lokalId")
            coord = node.get("byg404Koordinat", {})
            if bid:
                building_coords[bid] = coord.get("wkt")
        
        page_info = data["data"]["BBR_Bygning"]["pageInfo"]
        if not page_info["hasNextPage"]:
            break
        after = page_info["endCursor"]
    
    print(f"got {chunk_results} coordinates")

print(f"Total building coordinates: {len(building_coords)}")

# Step 3: Build GeoJSON features
print("\nStep 3: Building GeoJSON features...")
features = []
missing_geom = 0

for unit in units:
    building_id = unit.get("bygning")
    wkt = building_coords.get(building_id)
    xy = parse_wkt_point(wkt)
    
    if not xy:
        missing_geom += 1
        continue
    
    lon, lat = transformer.transform(xy[0], xy[1])
    area = unit.get("enh027ArealTilBeboelse")
    
    features.append({
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "unit_id": unit.get("id_lokalId"),
            "building_id": building_id,
            "municipality_code": unit.get("kommunekode"),
            "status": unit.get("status"),
            "occupation_sqm": area,
            "enhed_use_code": unit.get("enh020EnhedensAnvendelse"),
            "boligtype": unit.get("enh023Boligtype"),
            "geodanmark_link": f"https://geodanmark.dk/kort?id=bbr_bygning_{building_id}" if building_id else None,
        }
    })

print(f"Features created: {len(features)}")

# Step 4: Write output
print("\nStep 4: Writing output files...")
output_path = Path("data/raw/roskilde_bbr_single_family_dwellings.geojson")
output_path.parent.mkdir(parents=True, exist_ok=True)

geojson = {"type": "FeatureCollection", "features": features}
output_path.write_text(json.dumps(geojson, ensure_ascii=True, indent=2), encoding="utf-8")

dg_path = output_path.with_suffix(output_path.suffix + "-dg.md")
dg_content = f"""# Data Genesis: {output_path.name}

## Provenance
- Source: BBR (Bygnings- og Boligregistret)
- Service: Datafordeler GraphQL BBR/v1
- Municipality: Roskilde (0250)
- Building type: Single-family houses (boligtype=1)

## Creation
- Script: jobs/roskilde_bbr_dwelling_points/fetch_bbr_single_family_dwellings_simple.py
- Date: {dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')}

## Attributes
- unit_id: BBR unit identifier
- building_id: BBR building reference (key to GeoDanmark)
- municipality_code: Danish municipality code
- status: BBR status
- occupation_sqm: Dwelling area (enh027ArealTilBeboelse) in m²
- enhed_use_code: Unit use classification
- boligtype: Building type (1=single-family)
- geodanmark_link: Direct link to building in GeoDanmark
- geometry: Building point (EPSG:4326)

## Stats
- features_written: {len(features)}
- units_input: {len(units)}
- unique_buildings: {len(building_coords)}
- units_missing_geometry: {missing_geom}
"""
dg_path.write_text(dg_content, encoding="utf-8")

print(f"\nDone!")
print(f"  Output: {output_path.as_posix()}")
print(f"  Sidecar: {dg_path.as_posix()}")
print(f"  Features: {len(features)}")
