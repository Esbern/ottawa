import geopandas as gpd
import sys
import os

file_path = "/Users/holmes/gis_data/NUPS_2026/lecture 9/rodover_buildings.gpkg"

if not os.path.exists(file_path):
    print(f"Error: File not found at {file_path}")
    sys.exit(1)

print(f"Reading {file_path}...")
gdf = gpd.read_file(file_path)

columns_to_normalize = {
    'Green_250mean': 'Green_250_score',
    'Dwelling_densmean': 'Dwelling_dens_score',
    'Instituten_densmean': 'Instituten_dens_score'
}

for old_col, new_col in columns_to_normalize.items():
    if old_col not in gdf.columns:
        print(f"Warning: Column '{old_col}' not found in the dataset.")
        continue

    min_val = gdf[old_col].min()
    max_val = gdf[old_col].max()
    print(f"Normalizing {old_col}: min={min_val}, max={max_val}")
    
    if max_val == min_val:
        gdf[new_col] = 0.0
    else:
        gdf[new_col] = (gdf[old_col] - min_val) / (max_val - min_val) * 100

output_path = "/Users/holmes/gis_data/NUPS_2026/lecture 9/rodover_buildings_scored.gpkg"
print(f"Saving to {output_path}...")
gdf.to_file(output_path, driver="GPKG")
print("Done!")
