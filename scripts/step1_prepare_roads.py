# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

import os
from pathlib import Path
import argparse
import time
import geopandas as gpd
import pandas as pd

# =========================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Step 1 - Prepare OSM roads for one global processing region
#
# Examples:
#   US legacy/default:
#       python step1_prepare_roads.py --state MS
#
#   Global structure:
#       python step1_prepare_roads.py --continent NA --country CAN --state AB
#       python step1_prepare_roads.py --continent SA --country BRA --state SP
# =========================================================

PROJECT_DIR = Path(os.environ.get("VIACROP_PROJECT_DIR", Path.cwd()))

ROADS_CLASS_COL = "fclass"
WORKING_CRS = "EPSG:5070"
WGS84 = "EPSG:4326"


def elapsed_min(start_time):
    return (time.time() - start_time) / 60


def normalize_codes(continent, country, state):
    continent = (continent or "NA").strip().upper()
    country = (country or "US").strip().upper()
    region = state.strip().upper()
    region_lower = region.lower()
    return continent, country, region, region_lower


def get_region_output_dir(continent, country, region):
    return (
        PROJECT_DIR
        / "outputs"
        / "global_crop_gsv_pipeline"
        / continent
        / country
        / region
    )


def get_region_input_dir(continent, country, region):
    """
    Preferred new global structure:
        data/osm_regions/NA/CAN/AB

    Backward-compatible fallbacks:
        data/osm_regions/CAN/AB
        data/osm_states/AB       only for old US workflow
    """
    candidates = [
        PROJECT_DIR / "data" / "osm_regions" / continent / country / region,
        PROJECT_DIR / "data" / "osm_regions" / country / region,
    ]

    if country == "US":
        candidates.append(PROJECT_DIR / "data" / "osm_states" / region)

    for candidate in candidates:
        if candidate.exists():
            return candidate

    return candidates[0]


def find_roads_file(input_dir):
    candidates = [
        input_dir / "gis_osm_roads_free_1.shp",
        input_dir / "gis_osm_roads_free_1.gpkg",
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    shp_matches = sorted(input_dir.glob("*roads*.shp"))
    if shp_matches:
        return shp_matches[0]

    gpkg_matches = sorted(input_dir.glob("*roads*.gpkg"))
    if gpkg_matches:
        return gpkg_matches[0]

    return candidates[0]


def read_input_roads(input_roads):
    if input_roads.suffix.lower() == ".gpkg":
        try:
            return gpd.read_file(input_roads, layer="gis_osm_roads_free_1")
        except Exception:
            return gpd.read_file(input_roads)

    return gpd.read_file(input_roads)


def main():
    total_start = time.time()

    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, help="Region code, e.g., MS, NCA, AB, SP")
    parser.add_argument("--country", default="US", help="Country code. Default: US. Example: CAN, BRA")
    parser.add_argument("--continent", default="NA", help="Continent/region code. Default: NA. Example: SA, EU, AF")
    args = parser.parse_args()

    continent, country, region, region_lower = normalize_codes(
        args.continent,
        args.country,
        args.state,
    )

    input_dir = get_region_input_dir(continent, country, region)
    input_roads = find_roads_file(input_dir)

    base_output = get_region_output_dir(continent, country, region)

    roads_raw_dir = base_output / "roads_raw"
    logs_dir = base_output / "logs"

    roads_raw_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    output_gpkg = roads_raw_dir / f"{region_lower}_roads_raw.gpkg"
    output_csv_summary = logs_dir / f"{region_lower}_roads_class_summary.csv"

    print(f"\nStep 1 - Prepare OSM roads for {continent}/{country}/{region}")
    print(f"\nInput folder:\n{input_dir}")
    print(f"\nInput roads:\n{input_roads}")

    if not input_roads.exists():
        raise FileNotFoundError(
            f"Roads file not found: {input_roads}\n"
            f"Expected folder for this region: {input_dir}\n"
            "Expected file name: gis_osm_roads_free_1.shp or gis_osm_roads_free_1.gpkg"
        )

    print("\nReading roads...")
    t = time.time()
    roads = read_input_roads(input_roads)
    print(f"Loaded roads: {len(roads):,} | Time: {elapsed_min(t):.2f} min")

    if ROADS_CLASS_COL not in roads.columns:
        raise ValueError(
            f"Column '{ROADS_CLASS_COL}' was not found. "
            f"Available columns: {list(roads.columns)}"
        )

    print(f"Original CRS: {roads.crs}")

    print("\nCleaning geometries...")
    t = time.time()
    original_count = len(roads)
    roads = roads[roads.geometry.notnull()].copy()
    roads = roads[~roads.geometry.is_empty].copy()
    removed_count = original_count - len(roads)
    print(f"Valid roads: {len(roads):,} | Removed invalid: {removed_count:,} | Time: {elapsed_min(t):.2f} min")

    print("\nPreparing attributes...")
    roads["road_class"] = roads[ROADS_CLASS_COL].astype(str)

    keep_cols = ["road_class", ROADS_CLASS_COL, "geometry"]

    if "osm_id" in roads.columns:
        keep_cols.insert(0, "osm_id")

    if "name" in roads.columns:
        keep_cols.insert(1, "name")

    roads = roads[keep_cols].copy()

    print("\nReprojecting to EPSG:5070 and calculating length...")
    t = time.time()
    roads_working = roads.to_crs(WORKING_CRS)
    roads_working["length_m"] = roads_working.geometry.length
    print(f"Length calculated for {len(roads_working):,} roads | Time: {elapsed_min(t):.2f} min")

    print("\nCreating road class summary...")
    t = time.time()

    summary = (
        roads_working
        .groupby("road_class")
        .agg(
            road_count=("road_class", "count"),
            total_length_m=("length_m", "sum"),
            mean_length_m=("length_m", "mean")
        )
        .reset_index()
        .sort_values("total_length_m", ascending=False)
    )

    summary["total_length_km"] = (summary["total_length_m"] / 1000).round(2)
    summary["mean_length_m"] = summary["mean_length_m"].round(2)

    summary = summary[
        ["road_class", "road_count", "total_length_km", "mean_length_m"]
    ]

    print(f"Summary created | Time: {elapsed_min(t):.2f} min")

    print("\nSaving prepared roads...")
    t = time.time()

    roads_output = roads_working.to_crs(WGS84)

    roads_output.to_file(
        output_gpkg,
        layer=f"{region_lower}_roads_raw",
        driver="GPKG"
    )

    summary.to_csv(output_csv_summary, index=False)

    print(f"Files saved | Time: {elapsed_min(t):.2f} min")

    print("\nDone.")
    print(f"Prepared roads saved to: {output_gpkg}")
    print(f"Road class summary saved to: {output_csv_summary}")
    print(f"Total Step 1 time: {elapsed_min(total_start):.2f} min")


if __name__ == "__main__":
    main()
