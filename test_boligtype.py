#!/usr/bin/env python3
import os
import requests
from dotenv import load_dotenv

load_dotenv()
api_key = os.getenv("DATAFORDELER_APIKEY") or os.getenv("DATAFORDELER_API_KEY") or os.getenv("APIKEY")
endpoint = f"https://graphql.datafordeler.dk/BBR/v1?apikey={api_key}"

# Test query to see what data exists for Roskilde without boligtype filter
query = """
query($first: Int!, $virkningstid: DafDateTime, $kommunekode: String!) {
  BBR_Enhed(
    first: $first,
    virkningstid: $virkningstid,
    where: {
      kommunekode: { eq: $kommunekode }
    }
  ) {
    edges {
      node {
        id_lokalId
        enh023Boligtype
        enh027ArealTilBeboelse
      }
    }
    pageInfo {
      hasNextPage
    }
  }
}
"""

data = requests.post(
    endpoint,
    json={
        "query": query,
        "variables": {
            "first": 50,
            "virkningstid": "2026-05-07T00:00:00Z",
            "kommunekode": "0250"  # Testing code for Roskilde
        }
    },
    timeout=90
).json()

if "errors" in data:
    print(f"ERROR: {data['errors']}")
else:
    edges = data["data"]["BBR_Enhed"]["edges"]
    print(f"Found {len(edges)} units in Roskilde")
    if edges:
        boligtype_values = {}
        for edge in edges[:30]:
            bt = edge["node"].get("enh023Boligtype")
            if bt not in boligtype_values:
                boligtype_values[bt] = 0
            boligtype_values[bt] += 1
        print(f"Boligtype distribution:")
        for bt, count in sorted(boligtype_values.items()):
            print(f"  boligtype={bt}: {count} units")
        print(f"\nFirst 10 sample units:")
        for edge in edges[:10]:
            bt = edge["node"].get("enh023Boligtype")
            print(f"  unit={edge['node']['id_lokalId']}, boligtype={bt}, area={edge['node']['enh027ArealTilBeboelse']}")
