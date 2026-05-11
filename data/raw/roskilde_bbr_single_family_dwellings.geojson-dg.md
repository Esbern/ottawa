# Data Genesis: roskilde_bbr_single_family_dwellings.geojson

## Provenance
- Source registry: Bygnings- og Boligregistret (BBR)
- Source manifest: https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
- Service contract: https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
- Endpoint family: Datafordeler GraphQL BBR/v1
- Municipality filter: kommunekode = 0265 (Roskilde)
- Building type filter: enh023Boligtype = 1 (single-family houses)
- Time filter: virkningstid = 2026-05-07T18:01:46Z
- Status filter: status = 6

## Creation History
- Created by AI script execution.
- Script: jobs/roskilde_bbr_dwelling_points/fetch_bbr_single_family_dwellings.py
- Date (UTC): 2026-05-07T18:10:26Z

## Layers
- Single GeoJSON feature layer.
- Geometry type: Point (EPSG:4326)

## Attributes
- unit_id: BBR unit unique identifier
- building_id: BBR building reference (key to join with BBR_Bygning)
- municipality_code: Danish municipality code
- status: BBR status code (6 = active)
- occupation_sqm: Habitation area (enh027ArealTilBeboelse) in square meters
- enhed_use_code: Unit use classification code (enh020EnhedensAnvendelse)
- boligtype: Building type code (1 = single-family house)
- geodanmark_link: URL link to building in GeoDanmark
- snapshot_virkningstid: Time snapshot of BBR record
- geometry_source: Building coordinate point from BBR

## Edits Made
- Filtered BBR_Enhed to municipality = 0265, boligtype = 1, status = 6
- Filtered to units with positive habitation area (enh027 > 0)
- Joined BBR_Enhed to BBR_Bygning using Enhed.bygning = Bygning.id_lokalId
- Geometry chosen: Bygning coordinate point (byg404Koordinat) transformed from EPSG:25832 to EPSG:4326
- Added GeoDanmark building link as geodanmark_link property

## Sanity Metrics
- units_input: 44283
- features_written: 44283
- units_missing_point: 0
