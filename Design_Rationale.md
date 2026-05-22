# Design Rationale

## 2026-05-22 - DAGI municipality code/name extraction (v2 GraphQL)

- Contract source used: Datafordeler DAGI GraphQL v2 schema endpoint and query endpoint.
- Script: jobs/dagi_municipality_registry/fetch_dagi_municipality_codes.py.
- Intended output: data/raw/dagi_municipality_codes_names_v2.json with municipality code/name rows.
- Observed behavior: DAGI_Kommuneinddeling and DAGI_Events both returned zero rows for the current API key/session.
- Operational decision: implement fail-fast behavior for zero-row responses and emit `status: blocked` instead of writing a false-success empty registry file.
- Diagnostic artifact: data/raw/dagi_municipality_codes_names_v2.json.diagnostic.json.
- Expected consequence: prevents downstream use of empty municipality registries and makes access/filter constraints explicit for user validation.

## 2026-04-29 - Rødovre BBR dwelling points (occupied dwellings)

- Contract resolution mode: website machine-readable contracts (local contract snapshot missing).
- Contract sources used:
  - https://semanticgis.dk/assets/sphere-index.v1.json
  - https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.graphql.services.manifest.v1.json
  - https://semanticgis.dk/assets/source-manifests/datafordeler/bbr.source.manifest.v1.json
  - https://semanticgis.dk/assets/source-manifests/datafordeler/datafordeler.dataset-doc-index.v1.json
- Access contract selected: Datafordeler GraphQL service, endpoint stub BBR/v1, API key in query parameter `apikey`.
- Dataset realisation used: BygningerOgBoliger (BBR) as the authoritative unit register for dwellings.
- Geometry mode candidates reviewed:
  - BBR building coordinate point (byg404Koordinat) joined from unit to building.
  - DAR address point via BBR-to-DAR linkage.
- User-selected geometry mode: BBR building coordinate point (shared point when multiple units belong to one building).
- User-selected occupation-area attribute: enh027 (areal til beboelse).
- Temporal mode: current snapshot via virkningstid.
- Municipality scope: Rødovre kommune.
- Deviation note: increased GraphQL page size to 1000 for BBR_Enhed extraction after benchmark confirmed stable responses (status 200, ~4s for 1000 rows) in this environment.
- Expected consequence: faster extraction runtime with moderate timeout risk; fallback is reducing page size if timeout appears.

## 2026-04-30 - Rødovre OSM multimodal transport bbox acquisition

- Contract resolution mode: website machine-readable contracts.
- Contract sources used:
  - https://semanticgis.org/assets/sphere-index.v1.json
  - https://semanticgis.org/Realisations/OpenStreetMap_transport_networks
  - https://semanticgis.org/Realisations/OpenStreetMap_services
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
  - https://semanticgis.dk/assets/sphere-index.v1.json
- Primary realisations selected:
  - `OpenStreetMap_transport_networks` for roads and paths via `highway=*`
  - `OpenStreetMap_services` for bus stops and stations via transit-related tag families
- Boundary candidates considered:
  - `DAGI_Danmarks_Administrative_Geografiske_Inddeling_administrative_units` (authoritative Danish municipality boundary)
  - `OpenStreetMap_administrative_units` (same-source OSM municipality boundary)
- Operational boundary choice for this acquisition stage: OSM administrative boundary resolved through `osmnx.geocode_to_gdf("Rødovre Kommune, Denmark")`, then converted to a bbox.
- Rationale for boundary choice: the user asked to start with a municipality bbox for OSM extraction; OSMnx returned a valid municipality polygon directly, which provides the fastest contract-aligned OSM-first acquisition path without introducing a second source before analysis design.
- Skipped alternative: DAGI remains the preferred override if legal municipal boundary precision is required rather than an OSM-derived bbox.
- OSM access path: OSMnx first, using default endpoint behavior and `.cache/` caching.
- Output design: one raw GeoPackage with layers for municipality boundary, bbox, transport links, and transit stops/stations, plus a `-dg.md` provenance sidecar.

## 2026-05-06 - Rødovre OSM building acquisition

- Task: download raw OSM building footprints for Rødovre Municipality.
- Contract resolution result: local `03_Sanctuary/semanticgis_hub_contract_index.v1.json` was not present, so contract discovery fell back to the SemanticGIS hub realisation pages.
- Contract-backed realisations used:
  - <https://semanticgis.org/Realisations/OpenStreetMap_buildings>
  - <https://semanticgis.org/Realisations/OpenStreetMap_administrative_units>
- Access path: `osmnx` first, using `ox.geocode_to_gdf("Rødovre Kommune, Denmark")` for the municipality boundary and `ox.features_from_bbox(..., tags={"building": True})` for building footprints.
- Boundary handling choice: fetch by municipality bbox, then clip the raw building polygons back to the municipality polygon to avoid bbox spillover while staying on the recommended OSMnx path.
- Output design: one raw GeoPackage with `municipality_boundary`, `municipality_bbox`, and `osm_buildings` layers, plus a `-dg.md` provenance sidecar.

## 2026-05-03 - Rødovre transport link cycle safety classification

- Input dataset: `data/raw/roedovre_osm_multimodal_bbox.gpkg`, layer `transport_links`.
- Output dataset: `data/edits/roedovre_osm_multimodal_bbox_cycle_safety.gpkg`.
- Goal: classify every transport link for cycling safety (no null classes).
- Method: deterministic rule-based classification using OSM tags and derived fields (`highway`, cycleway tags, `bicycle`, `access`, `motor_vehicle`, `is_steps`, `is_separate_cycle_path`, `separation_hint`).
- Class families include:
  - protected cycle-only links
  - traffic-free/shared paths
  - local roads with/without cycle facility
  - major roads with/without cycle facility
  - non-cycleable/restricted/motorway/unknown categories
- Safety score semantics: lower is safer for cycling (1 safest, 5 least safe).
  links["cycle_access_hint"] = links.apply(derive_cycle_access, axis=1)
  links["separation_hint"] = links.apply(
    lambda row: "separate_cycleway"
    if row["is_separate_cycle_path"]
    else ("segregated_shared_path" if str(row.get("segregated", "")).lower() == "yes" else pd.NA),
    axis=1,
  )
  links["has_explicit_cycle_tag"] = links["cycleway_any"].notna() | links["bicycle"].notna()

  return links


def normalize_stop_points(stops: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
  stops = stops.copy()
  stops["source_geometry_type"] = stops.geometry.geom_type
  stops["geometry"] = stops.geometry.representative_point()
  return stops


def derive_stop_mode(row: pd.Series) -> str | None:
  values = {
    "highway": row.get("highway"),
    "public_transport": row.get("public_transport"),
    "railway": row.get("railway"),
    "amenity": row.get("amenity"),
    "station": row.get("station"),
  }
  text = " ".join(str(v).lower() for v in values.values() if pd.notna(v))
  if any(token in text for token in ["bus_stop", "bus_station", "bus"]):
    return "bus"
  if any(token in text for token in ["tram", "tram_stop"]):
    return "tram"
  if any(token in text for token in ["subway", "metro"]):
    return "metro"
  if any(token in text for token in ["station", "halt", "train", "railway"]):
    return "rail"
  if "ferry" in text:
    return "ferry"
  return None


def fetch_transit_stops(bbox: tuple[float, float, float, float], quiet: bool) -> gpd.GeoDataFrame:
  log("Downloading OSM bus stops and stations via OSMnx", quiet)
  stops = ox.features_from_bbox(bbox=bbox, tags=STOP_TAGS)
  stops = reset_osm_index(stops)
  stops = ensure_columns(stops, DEFAULT_STOP_COLUMNS)
  stops = normalize_stop_points(stops)
  stops["stop_mode"] = stops.apply(derive_stop_mode, axis=1)
  stops["is_station"] = stops[["railway", "public_transport", "amenity", "station"]].astype(str).apply(
    lambda col: col.str.contains("station", case=False, na=False)
  ).any(axis=1)
  stops["is_bus_stop"] = stops[["highway", "amenity", "public_transport"]].astype(str).apply(
    lambda col: col.str.contains("bus_stop|bus_station", case=False, na=False)
  ).any(axis=1)
  return stops


def write_outputs(
  boundary: gpd.GeoDataFrame,
  bbox_gdf: gpd.GeoDataFrame,
  links: gpd.GeoDataFrame,
  stops: gpd.GeoDataFrame,
  output_path: Path,
) -> dict[str, Any]:
  output_path.parent.mkdir(parents=True, exist_ok=True)
  boundary.to_file(output_path, layer="municipality_boundary", driver="GPKG")
  bbox_gdf.to_file(output_path, layer="municipality_bbox", driver="GPKG")
  links.to_file(output_path, layer="transport_links", driver="GPKG")
  stops.to_file(output_path, layer="stops_stations", driver="GPKG")

  return {
    "boundary_rows": int(len(boundary)),
    "transport_link_rows": int(len(links)),
    "stop_station_rows": int(len(stops)),
    "step_rows": int(links["is_steps"].fillna(False).sum()),
    "dedicated_cycleway_rows": int(links["is_separate_cycle_path"].fillna(False).sum()),
    "bus_stop_rows": int(stops["is_bus_stop"].fillna(False).sum()),
    "station_rows": int(stops["is_station"].fillna(False).sum()),
  }


def write_dg_sidecar(output_path: Path, place: str, bbox: tuple[float, float, float, float], stats: dict[str, Any]) -> Path:
  dg_path = output_path.with_name(output_path.name + "-dg.md")
  generated_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
  content = f"""# Data Genesis: {output_path.name}

## Provenance
- Source dataset: OpenStreetMap
- Contract-backed realisations:
  - https://semanticgis.org/Realisations/OpenStreetMap_transport_networks
  - https://semanticgis.org/Realisations/OpenStreetMap_services
  - https://semanticgis.org/Realisations/OpenStreetMap_administrative_units
- Access method: OSMnx using default provider behavior
- Place query used for boundary: {place}
- Bounding box used: left={bbox[0]}, bottom={bbox[1]}, right={bbox[2]}, top={bbox[3]}

## Creation History
- Created by AI script execution.
- Script: jobs/roedovre_osm_multimodal_bbox/fetch_osm_multimodal_bbox.py
- Date (UTC): {generated_at}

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
- boundary_rows: {stats['boundary_rows']}
- transport_link_rows: {stats['transport_link_rows']}
- stop_station_rows: {stats['stop_station_rows']}
- step_rows: {stats['step_rows']}
- dedicated_cycleway_rows: {stats['dedicated_cycleway_rows']}
- bus_stop_rows: {stats['bus_stop_rows']}
- station_rows: {stats['station_rows']}
"""
  dg_path.write_text(content, encoding="utf-8")
  return dg_path


def print_checkpoint(output_path: Path, dg_path: Path, stats: dict[str, Any]) -> None:
  print("stage_name: acquire_raw_osm_multimodal_bbox")
  print("status: completed")
  print("outputs:")
  print(f"  - {output_path.as_posix()}")
  print(f"  - {dg_path.as_posix()}")
  print("sanity_metrics:")
  print(f"  transport_link_rows: {stats['transport_link_rows']}")
  print(f"  stop_station_rows: {stats['stop_station_rows']}")
  print(f"  step_rows: {stats['step_rows']}")
  print(f"  dedicated_cycleway_rows: {stats['dedicated_cycleway_rows']}")
  print(f"  bus_stop_rows: {stats['bus_stop_rows']}")
  print(f"  station_rows: {stats['station_rows']}")
  print("next_expected_input: user_validation_of_raw_multimodal_layers")
  print("notes_for_user_validation: Review the bbox extent, link classes, cycle-related tags, and stop/station coverage in QGIS before moving to network analysis.")


def main() -> int:
  args = parse_args()
  try:
    boundary, bbox_gdf, bbox = resolve_boundary_and_bbox(args.place, args.quiet)
    links = fetch_transport_links(bbox, args.quiet)
    stops = fetch_transit_stops(bbox, args.quiet)

    output_path = Path(args.output)
    stats = write_outputs(boundary, bbox_gdf, links, stops, output_path)
    dg_path = write_dg_sidecar(output_path, args.place, bbox, stats)
    print_checkpoint(output_path, dg_path, stats)
    return 0
  except Exception as exc:
    print(f"ERROR: {exc}")
    return 1


if __name__ == "__main__":
  raise SystemExit(main())
