#!/usr/bin/env python3
import os
import requests
from dotenv import load_dotenv

load_dotenv()
api_key = os.getenv("DATAFORDELER_APIKEY") or os.getenv("DATAFORDELER_API_KEY") or os.getenv("APIKEY")
endpoint = f"https://graphql.datafordeler.dk/BBR/v1?apikey={api_key}"

# Exact query matching the script
query = """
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

data = requests.post(
    endpoint,
    json={
        "query": query,
        "variables": {
            "first": 50,
            "after": None,
            "virkningstid": "2026-05-07T00:00:00Z",
            "kommunekode": "0250",
            "boligtype": "1"
        }
    },
    timeout=90
).json()

if "errors" in data:
    print(f"ERROR: {data['errors']}")
else:
    edges = data["data"]["BBR_Enhed"]["edges"]
    print(f"Found {len(edges)} units")
    for edge in edges[:5]:
        node = edge["node"]
        print(f"  unit={node['id_lokalId']}, boligtype={node['enh023Boligtype']}, area={node['enh027ArealTilBeboelse']}, building_id={node['bygning']}")
