# Data Genesis: lejre_bbr_stald_buildings.geojson

## Provenance
- Source registry: Bygnings- og Boligregistret (BBR)
- Source manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
- Service contract: https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
- Endpoint family: Datafordeler GraphQL BBR/v1
- Municipality filter: kommunekode = 0350 (Lejre Kommune)
- Time filter: virkningstid = 2026-05-05T06:54:11Z
- Status filter: status = 6 (active/in use)

## Stald Use Codes Filtered (byg021BygningensAnvendelse)
  - 220: Stald til svin
  - 221: Stald til kvæg, inkl. malkestald
  - 222: Stald til fjerkræ
  - 223: Stald til får, geder, heste og lign.
  - 224: Ridehal
  - 229: Anden stald til landbrug mv.

## Creation History
- Created by AI script execution.
- Script: jobs/lejre_bbr_stald/fetch_bbr_stald.py
- Date (UTC): 2026-05-05T06:58:04.346735Z

## Layers
- Single GeoJSON feature layer.
- Geometry type: Point (EPSG:4326)

## Edits Made
- Queried BBR_Bygning with kommunekode=0350 and status=6 (active).
- Client-side filtered to stald use codes: 220, 221, 222, 223, 224, 229.
- Geometry: byg404Koordinat (byg404Koordinat.wkt) transformed from EPSG:25832 to EPSG:4326.
- Area attribute: byg041BebyggetAreal (footprint/built area in m²) included as footprint_sqm.

## Sanity Metrics
- features_written: 1362
- missing_coordinates: 0
- missing_area_values: 0
