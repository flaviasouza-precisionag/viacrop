# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

import os
from pathlib import Path
import argparse
import math
import time
import geopandas as gpd
import pandas as pd

# =========================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Step 2A - Analyze road segment length distribution
# =========================================================

PROJECT_DIR = Path(os.environ.get("VIACROP_PROJECT_DIR", Path.cwd()))

WORKING_CRS = "EPSG:5070"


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


def points_one_per_segment(length_m):
    return 1 if length_m > 0 else 0


def points_skip_short_1km(length_m):
    return 0 if length_m < 1000 else 1


def points_adaptive(length_m):
    if length_m <= 0:
        return 0
    if length_m < 1000:
        return 1
    if length_m < 5000:
        return 2
    if length_m < 10000:
        return 3
    return math.ceil(length_m / 5000)


def points_every_10km_with_midpoint(length_m):
    if length_m <= 0:
        return 0
    if length_m < 10000:
        return 1
    return math.ceil(length_m / 10000)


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

    logs_dir = base_output / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    output_segment_lengths = logs_dir / f"{region_lower}_road_segment_length_distribution.csv"
    output_point_scenarios = logs_dir / f"{region_lower}_probe_point_scenarios.csv"
    output_summary = logs_dir / f"{region_lower}_segment_length_summary.csv"

    print(f"\nStep 2A - Analyze road segment lengths for {continent}/{country}/{region}")

    if not input_roads.exists():
        raise FileNotFoundError(f"Prepared roads file not found: {input_roads}")

    print(f"\nReading prepared roads from:\n{input_roads}")
    t = time.time()
    roads = gpd.read_file(input_roads, layer=input_layer)
    print(f"Road segments loaded: {len(roads):,} | Time: {elapsed_min(t):.2f} min")

    print("\nCalculating segment lengths...")
    t = time.time()
    roads = roads.to_crs(WORKING_CRS)

    if "length_m" not in roads.columns:
        roads["length_m"] = roads.geometry.length

    print(f"Lengths ready | Time: {elapsed_min(t):.2f} min")

    bins = [
        0, 50, 100, 250, 500, 1000,
        2500, 5000, 10000, 20000, float("inf")
    ]

    labels = [
        "0-50 m",
        "50-100 m",
        "100-250 m",
        "250-500 m",
        "500 m-1 km",
        "1-2.5 km",
        "2.5-5 km",
        "5-10 km",
        "10-20 km",
        ">20 km"
    ]

    roads["length_class"] = pd.cut(
        roads["length_m"],
        bins=bins,
        labels=labels,
        right=False
    )

    print("\nCreating length distribution...")
    distribution = (
        roads
        .groupby("length_class", observed=False)
        .agg(
            road_segments=("length_m", "count"),
            total_length_km=("length_m", lambda x: x.sum() / 1000),
            mean_length_m=("length_m", "mean")
        )
        .reset_index()
    )

    distribution["percent_segments"] = (
        distribution["road_segments"] / len(roads) * 100
    ).round(2)

    distribution["total_length_km"] = distribution["total_length_km"].round(2)
    distribution["mean_length_m"] = distribution["mean_length_m"].round(2)

    print("\nCreating probe point scenarios...")
    scenarios = pd.DataFrame({
        "scenario": [
            "one_midpoint_per_original_segment",
            "skip_segments_shorter_than_1km",
            "adaptive_points_by_segment_length",
            "one_point_every_10km_with_midpoint_for_short_segments",
        ],
        "estimated_probe_points": [
            int(roads["length_m"].apply(points_one_per_segment).sum()),
            int(roads["length_m"].apply(points_skip_short_1km).sum()),
            int(roads["length_m"].apply(points_adaptive).sum()),
            int(roads["length_m"].apply(points_every_10km_with_midpoint).sum()),
        ]
    })

    summary = pd.DataFrame({
        "metric": [
            "continent",
            "country",
            "region",
            "road_segments",
            "total_road_length_km",
            "mean_segment_length_m",
            "median_segment_length_m",
            "segments_shorter_than_500m_percent",
            "segments_shorter_than_1km_percent",
            "selected_strategy",
            "estimated_probe_points_selected_strategy",
        ],
        "value": [
            continent,
            country,
            region,
            len(roads),
            round(roads["length_m"].sum() / 1000, 2),
            round(roads["length_m"].mean(), 2),
            round(roads["length_m"].median(), 2),
            round((roads["length_m"] < 500).mean() * 100, 2),
            round((roads["length_m"] < 1000).mean() * 100, 2),
            "one_midpoint_per_original_segment",
            int(roads["length_m"].apply(points_one_per_segment).sum()),
        ]
    })

    print("\nSegment length distribution:")
    print(distribution)

    print("\nProbe point scenarios:")
    print(scenarios)

    print("\nSummary:")
    print(summary)

    print("\nSaving outputs...")
    distribution.to_csv(output_segment_lengths, index=False)
    scenarios.to_csv(output_point_scenarios, index=False)
    summary.to_csv(output_summary, index=False)

    print("\nDone.")
    print(f"Segment length distribution saved to: {output_segment_lengths}")
    print(f"Probe point scenarios saved to: {output_point_scenarios}")
    print(f"Summary saved to: {output_summary}")
    print(f"Total Step 2A time: {elapsed_min(total_start):.2f} min")


if __name__ == "__main__":
    main()
