# Data Genesis: roedovre_bbr_dwellings_points.geojson

## Provenance
- Source registry: Bygnings- og Boligregistret (BBR)
- Source manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
- Service contract: https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
- Endpoint family: Datafordeler GraphQL BBR/v1
- Municipality filter: kommunekode = 0175
- Time filter: virkningstid = 2026-04-29T08:58:28Z
- Status filter: status = 6 (active/in use)

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_bbr_dwelling_points/fetch_bbr_dwelling_points.py
- Date (UTC): 2026-04-29T09:01:28Z

## Layers
- Single GeoJSON feature layer.
- Geometry type: Point (EPSG:4326)

## Edits Made
- Filtered BBR_Enhed to occupied units with positive habitation area (enh027 > 0).
- Joined BBR_Enhed to BBR_Bygning using Enhed.bygning = Bygning.id_lokalId.
- Geometry chosen: Bygning coordinate point (byg404Koordinat) transformed from EPSG:25832 to EPSG:4326.
- Occupation area attribute included as occupation_sqm from enh027.

## Sanity Metrics
- units_input: 72040
- features_written: 72040
- units_missing_point: 0
