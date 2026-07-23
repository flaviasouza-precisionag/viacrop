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
# Step 4 - Build GSV Road Network for one global region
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


def first_valid(series):
    valid = series.dropna()
    if len(valid) > 0:
        return valid.iloc[0]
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
    input_roads_layer = f"{region_lower}_roads_raw"

    input_metadata = (
        base_output
        / "gsv_metadata"
        / f"{region_lower}_gsv_metadata_midpoints.csv"
    )

    roads_filtered_dir = base_output / "roads_filtered"
    logs_dir = base_output / "logs"

    roads_filtered_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    output_all = roads_filtered_dir / f"{region_lower}_roads_gsv_status.gpkg"
    output_with_gsv = roads_filtered_dir / f"{region_lower}_gsv_road_network.gpkg"
    output_without_gsv = roads_filtered_dir / f"{region_lower}_roads_without_gsv.gpkg"

    output_summary = logs_dir / f"{region_lower}_gsv_road_network_summary.csv"
    output_class_summary = logs_dir / f"{region_lower}_gsv_coverage_by_road_class.csv"

    print(f"\nStep 4 - Build GSV Road Network for {continent}/{country}/{region}")

    if not input_roads.exists():
        raise FileNotFoundError(f"Roads file not found: {input_roads}")

    if not input_metadata.exists():
        raise FileNotFoundError(f"Metadata file not found: {input_metadata}")

    print("\nReading prepared roads...")
    t = time.time()
    roads = gpd.read_file(input_roads, layer=input_roads_layer)
    roads = roads.reset_index(drop=True).copy()
    roads["road_segment_id"] = roads.index
    print(f"Road segments loaded: {len(roads):,} | Time: {elapsed_min(t):.2f} min")

    if "length_m" not in roads.columns:
        print("\nCalculating road lengths...")
        t = time.time()
        roads_m = roads.to_crs(WORKING_CRS)
        roads["length_m"] = roads_m.geometry.length
        print(f"Length calculated | Time: {elapsed_min(t):.2f} min")

    print("\nReading GSV metadata...")
    t = time.time()
    metadata = pd.read_csv(input_metadata, low_memory=False)
    print(f"Metadata records loaded: {len(metadata):,} | Time: {elapsed_min(t):.2f} min")

    required_cols = ["road_segment_id", "probe_point_id", "gsv_status"]
    missing = [c for c in required_cols if c not in metadata.columns]

    if missing:
        raise ValueError(f"Missing required columns in metadata: {missing}")

    metadata["road_segment_id"] = pd.to_numeric(
        metadata["road_segment_id"],
        errors="coerce"
    )

    invalid_metadata = metadata["road_segment_id"].isna().sum()

    if invalid_metadata > 0:
        print(f"Removing metadata rows with invalid road_segment_id: {invalid_metadata:,}")
        metadata = metadata.dropna(subset=["road_segment_id"]).copy()

    metadata["road_segment_id"] = metadata["road_segment_id"].astype(int)
    metadata["gsv_available"] = metadata["gsv_status"].eq("OK")

    print("\nSummarizing metadata by road segment...")
    t = time.time()

    segment_status = (
        metadata
        .groupby("road_segment_id")
        .agg(
            probe_points=("probe_point_id", "count"),
            ok_points=("gsv_available", "sum"),
            first_gsv_status=("gsv_status", "first"),
            first_pano_id=("pano_id", first_valid),
            first_gsv_date=("gsv_date", first_valid),
            first_gsv_lat=("gsv_lat", first_valid),
            first_gsv_lon=("gsv_lon", first_valid),
        )
        .reset_index()
    )

    segment_status["gsv_available"] = segment_status["ok_points"] > 0
    print(f"Road segment metadata summary ready | Time: {elapsed_min(t):.2f} min")

    print("\nJoining GSV status to roads...")
    t = time.time()

    roads_gsv = roads.merge(
        segment_status,
        on="road_segment_id",
        how="left"
    )

    roads_gsv["probe_points"] = roads_gsv["probe_points"].fillna(0).astype(int)
    roads_gsv["ok_points"] = roads_gsv["ok_points"].fillna(0).astype(int)
    roads_gsv["gsv_available"] = roads_gsv["gsv_available"].fillna(False)

    roads_gsv["gsv_status"] = roads_gsv["gsv_available"].map(
        {True: "with_gsv", False: "without_gsv"}
    )

    roads_with_gsv = roads_gsv[roads_gsv["gsv_available"]].copy()
    roads_without_gsv = roads_gsv[~roads_gsv["gsv_available"]].copy()

    print(f"Join complete | Time: {elapsed_min(t):.2f} min")
    print(f"Roads with GSV: {len(roads_with_gsv):,}")
    print(f"Roads without GSV: {len(roads_without_gsv):,}")

    print("\nCreating summaries...")
    t = time.time()

    total_length = roads_gsv["length_m"].sum()
    gsv_length = roads_with_gsv["length_m"].sum()

    summary = pd.DataFrame({
        "metric": [
            "continent",
            "country",
            "region",
            "total_road_segments",
            "metadata_records",
            "roads_with_gsv",
            "roads_without_gsv",
            "gsv_segment_percent",
            "total_road_length_km",
            "road_length_with_gsv_km",
            "gsv_length_percent",
        ],
        "value": [
            continent,
            country,
            region,
            len(roads_gsv),
            len(metadata),
            len(roads_with_gsv),
            len(roads_without_gsv),
            round(len(roads_with_gsv) / len(roads_gsv) * 100, 2),
            round(total_length / 1000, 2),
            round(gsv_length / 1000, 2),
            round(gsv_length / total_length * 100, 2) if total_length > 0 else 0,
        ]
    })

    class_summary = (
        roads_gsv
        .groupby("road_class")
        .agg(
            total_segments=("road_segment_id", "count"),
            segments_with_gsv=("gsv_available", "sum"),
            total_length_km=("length_m", lambda x: x.sum() / 1000),
            length_with_gsv_km=(
                "length_m",
                lambda x: x[roads_gsv.loc[x.index, "gsv_available"]].sum() / 1000
            ),
        )
        .reset_index()
    )

    class_summary["segments_without_gsv"] = (
        class_summary["total_segments"] - class_summary["segments_with_gsv"]
    )

    class_summary["segment_gsv_percent"] = (
        class_summary["segments_with_gsv"] / class_summary["total_segments"] * 100
    ).round(2)

    class_summary["length_gsv_percent"] = (
        class_summary["length_with_gsv_km"] / class_summary["total_length_km"] * 100
    ).round(2)

    class_summary = class_summary.sort_values(
        "segment_gsv_percent",
        ascending=False
    )

    print(f"Summaries created | Time: {elapsed_min(t):.2f} min")

    print("\nSaving outputs...")
    t = time.time()

    roads_gsv.to_file(
        output_all,
        layer=f"{region_lower}_roads_gsv_status",
        driver="GPKG"
    )

    roads_with_gsv.to_file(
        output_with_gsv,
        layer=f"{region_lower}_gsv_road_network",
        driver="GPKG"
    )

    roads_without_gsv.to_file(
        output_without_gsv,
        layer=f"{region_lower}_roads_without_gsv",
        driver="GPKG"
    )

    summary.to_csv(output_summary, index=False)
    class_summary.to_csv(output_class_summary, index=False)

    print(f"Files saved | Time: {elapsed_min(t):.2f} min")

    print("\nDone.")
    print(f"All roads with status: {output_all}")
    print(f"GSV road network: {output_with_gsv}")
    print(f"Roads without GSV: {output_without_gsv}")
    print(f"Summary: {output_summary}")
    print(f"Coverage by road class: {output_class_summary}")
    print(f"Total Step 4 time: {elapsed_min(total_start):.2f} min")

    print("\nSummary:")
    print(summary)


if __name__ == "__main__":
    main()
