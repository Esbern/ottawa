# Data Genesis: roedovre_osm_multimodal_bbox_cycle_safety.gpkg

## Provenance
- Source dataset: data/raw/roedovre_osm_multimodal_bbox.gpkg
- Source layer classified: transport_links
- Classification method: rule-based transport link cycling safety classes

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/analyze_cycle_safety_links.py
- Date (UTC): 2026-05-03T14:59:11Z

## Layers
- Preserves all input layers.
- `transport_links` enriched with:
  - `cycle_safety_class`
  - `cycle_safety_score`
  - `cycle_safety_reason`
  - `cycle_safety_version`

## Edits Made
- Classified every link in `transport_links` into a non-null cycle-safety class.
- Added ordinal safety score where lower is safer for cycling.

## Sanity Metrics
- rows_classified: 5772
- unclassified_rows: 0
- classes:
- cycle_only_or_traffic_free: 317
- local_or_path_mixed: 4630
- local_or_path_with_cycle_facility: 118
- major_with_cycle_facility: 268
- major_without_cycle_facility: 36
- other_or_unknown: 1
- planned_or_not_open: 7
- restricted_or_not_cycleable: 395
