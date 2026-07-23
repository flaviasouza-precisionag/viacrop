# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

import os
from pathlib import Path
import argparse
import time
import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString

# =========================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Step 2 - Generate midpoint probe points
# =========================================================

PROJECT_DIR = Path(os.environ.get("VIACROP_PROJECT_DIR", Path.cwd()))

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
    global_dir = PROJECT_DIR / "outputs" / "global_crop_gsv_pipeline" / continent / country / region
    legacy_dir = PROJECT_DIR / "outputs" / "global_crop_gsv_pipeline" / country / region

    if not global_dir.exists() and legacy_dir.exists():
        return legacy_dir

    return global_dir


def get_main_line(geometry):
    if geometry is None or geometry.is_empty:
        return None

    if isinstance(geometry, LineString):
        return geometry

    if isinstance(geometry, MultiLineString):
        lines = [line for line in geometry.geoms if not line.is_empty]
        if not lines:
            return None
        return max(lines, key=lambda line: line.length)

    return None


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

    base_output = get_region_output_dir(continent, country, region)

    input_roads = base_output / "roads_raw" / f"{region_lower}_roads_raw.gpkg"
    input_layer = f"{region_lower}_roads_raw"

    gsv_points_dir = base_output / "gsv_test_points"
    logs_dir = base_output / "logs"

    gsv_points_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    output_gpkg = gsv_points_dir / f"{region_lower}_gsv_midpoint_probe_points.gpkg"
    output_csv = gsv_points_dir / f"{region_lower}_gsv_midpoint_probe_points.csv"
    output_summary = logs_dir / f"{region_lower}_gsv_midpoint_probe_points_summary.csv"

    print(f"\nStep 2 - Generate midpoint probe points for {continent}/{country}/{region}")

    if not input_roads.exists():
        raise FileNotFoundError(f"Prepared roads file not found: {input_roads}")

    print(f"\nReading prepared roads from:\n{input_roads}")
    t = time.time()
    roads = gpd.read_file(input_roads, layer=input_layer)
    print(f"Road segments loaded: {len(roads):,} | Time: {elapsed_min(t):.2f} min")

    print("\nReprojecting to EPSG:5070...")
    t = time.time()
    roads = roads.to_crs(WORKING_CRS)
    roads = roads.reset_index(drop=True).copy()
    roads["road_segment_id"] = roads.index

    if "length_m" not in roads.columns:
        roads["length_m"] = roads.geometry.length

    print(f"Projection ready | Time: {elapsed_min(t):.2f} min")

    print("\nGenerating midpoint probe points...")

    records = []
    skipped = 0
    start_loop = time.time()
    total_roads = len(roads)

    for idx, row in roads.iterrows():
        line = get_main_line(row.geometry)

        if line is None or line.length <= 0:
            skipped += 1
            continue

        midpoint = line.interpolate(line.length / 2)

        records.append({
            "probe_point_id": f"{region}_GSVPROBE_{idx + 1:09d}",
            "road_segment_id": row["road_segment_id"],
            "osm_id": row.get("osm_id", None),
            "name": row.get("name", None),
            "road_class": row.get("road_class", None),
            "fclass": row.get("fclass", None),
            "road_segment_length_m": round(line.length, 2),
            "geometry": midpoint,
        })

        if idx > 0 and idx % 25000 == 0:
            percent_done = idx / total_roads * 100
            elapsed = elapsed_min(start_loop)

            if idx > 0:
                estimated_total = elapsed / idx * total_roads
                remaining = estimated_total - elapsed
            else:
                remaining = 0

            print(
                f"{region} | Step 2 processed {idx:,}/{total_roads:,} "
                f"({percent_done:.2f}%) | "
                f"Probe points: {len(records):,} | "
                f"Elapsed: {elapsed:.2f} min | "
                f"Remaining: {remaining:.2f} min"
            )

    points = gpd.GeoDataFrame(records, geometry="geometry", crs=WORKING_CRS)

    print(f"\nProbe points created: {len(points):,}")
    print(f"Skipped invalid segments: {skipped:,}")

    print("\nConverting points to WGS84...")
    t = time.time()
    points_wgs84 = points.to_crs(WGS84)
    points_wgs84["longitude"] = points_wgs84.geometry.x
    points_wgs84["latitude"] = points_wgs84.geometry.y
    print(f"Conversion done | Time: {elapsed_min(t):.2f} min")

    summary = pd.DataFrame({
        "metric": [
            "continent",
            "country",
            "region",
            "input_road_segments",
            "probe_points_created",
            "skipped_invalid_segments",
            "strategy",
        ],
        "value": [
            continent,
            country,
            region,
            len(roads),
            len(points_wgs84),
            skipped,
            "one_midpoint_per_original_osm_segment",
        ]
    })

    print("\nSaving outputs...")
    t = time.time()

    points_wgs84.to_file(
        output_gpkg,
        layer=f"{region_lower}_gsv_midpoint_probe_points",
        driver="GPKG"
    )

    points_wgs84.drop(columns="geometry").to_csv(output_csv, index=False)
    summary.to_csv(output_summary, index=False)

    print(f"Files saved | Time: {elapsed_min(t):.2f} min")

    print("\nDone.")
    print(f"Probe points GPKG saved to: {output_gpkg}")
    print(f"Probe points CSV saved to: {output_csv}")
    print(f"Summary saved to: {output_summary}")
    print(f"Total Step 2 time: {elapsed_min(total_start):.2f} min")


if __name__ == "__main__":
    main()
