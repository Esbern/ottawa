# Data Genesis: roedovre_osm_multimodal_bbox.gpkg

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_transport_networks
  - https://semanticgis.org/Realisations/OpenStreetMap_services
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Place query used for boundary: Rødovre Kommune, Denmark
- Bounding box used: left=12.4229917, bottom=55.6647528, right=12.4785735, top=55.7149769

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/fetch_osm_multimodal_bbox.py
- Date (UTC): 2026-04-30T08:29:21Z

## Layers
- municipality_boundary: Municipality polygon returned by OSMnx geocoder.
- municipality_bbox: Bounding box polygon used for OSM feature retrieval.
- transport_links: Raw OSM `highway=*` line features with preserved tags and convenience fields for multimodal analysis.
- stops_stations: OSM transit-related stop/station features normalized to points.

## Edits Made
- Derived bbox from the municipality polygon and fetched features within that bbox.
- Filtered transport links to line geometries only.
- Normalized stop/station geometries to representative points for mixed geometry inputs.
- Added convenience fields including `road_class`, `speed_limit`, `is_steps`, `is_separate_cycle_path`, `cycle_access_hint`, `stop_mode`, `is_station`, and `is_bus_stop`.

## Sanity Metrics
- boundary_rows: 1
- transport_link_rows: 5772
- stop_station_rows: 284
- step_rows: 117
- dedicated_cycleway_rows: 294
- bus_stop_rows: 211
- station_rows: 6
