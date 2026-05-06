# Data Genesis: roedovre_osm_buildings.gpkg

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_buildings
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Place query used for boundary: Rødovre Kommune, Denmark
- Bounding box used: left=12.4229917, bottom=55.6647528, right=12.4785735, top=55.7149769

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_buildings/fetch_osm_buildings.py
- Date (UTC): 2026-05-06T14:58:41Z

## Layers
- municipality_boundary: Municipality polygon returned by OSMnx geocoder.
- municipality_bbox: Bounding box polygon used for OSM feature retrieval.
- osm_buildings: Raw OSM `building=*` footprints clipped to the municipality boundary.

## Edits Made
- Derived bbox from the municipality polygon and fetched `building=*` features within that bbox.
- Filtered to polygon and multipolygon geometries only.
- Clipped building footprints from bbox extent to the municipality boundary.
- Preserved core OSM building tags and added convenience fields `geometry_type` and `footprint_sqm`.

## Sanity Metrics
- boundary_rows: 1
- building_rows: 13905
- named_building_rows: 78
- typed_building_rows: 13905
- median_footprint_sqm: 58.95
