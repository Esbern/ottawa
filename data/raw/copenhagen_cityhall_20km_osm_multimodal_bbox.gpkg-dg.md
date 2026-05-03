# Data Genesis: copenhagen_cityhall_20km_osm_multimodal_bbox.gpkg

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_transport_networks
  - https://semanticgis.org/Realisations/OpenStreetMap_services
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Boundary input: explicit_bbox(left=12.25190412, bottom=55.4956237, right=12.88767888, top=55.85489681)
- Bounding box used: left=12.25190412, bottom=55.4956237, right=12.88767888, top=55.85489681

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/fetch_osm_multimodal_bbox.py
- Date (UTC): 2026-05-01T07:27:43Z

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
- transport_link_rows: 154892
- stop_station_rows: 6404
- step_rows: 3973
- dedicated_cycleway_rows: 8872
- bus_stop_rows: 4214
- station_rows: 191
