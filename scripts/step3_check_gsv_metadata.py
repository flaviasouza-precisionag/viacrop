# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

import os
from pathlib import Path
import argparse
import time
import requests
import pandas as pd

# =========================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Step 3 - Check GSV availability using Metadata API
# =========================================================

PROJECT_DIR = Path(os.environ.get("VIACROP_PROJECT_DIR", Path.cwd()))

API_KEY = os.environ.get("GOOGLE_STREET_VIEW_API_KEY", "").strip()

RADIUS_M = 50
SOURCE = "outdoor"

MAX_POINTS = None
SLEEP_SECONDS = 0.05
SAVE_EVERY = 100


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


def check_metadata(lat, lon):
    url = "https://maps.googleapis.com/maps/api/streetview/metadata"

    params = {
        "location": f"{lat},{lon}",
        "radius": RADIUS_M,
        "source": SOURCE,
        "key": API_KEY,
    }

    try:
        r = requests.get(url, params=params, timeout=20)
        data = r.json()

        return {
            "gsv_status": data.get("status"),
            "pano_id": data.get("pano_id"),
            "gsv_date": data.get("date"),
            "gsv_lat": data.get("location", {}).get("lat"),
            "gsv_lon": data.get("location", {}).get("lng"),
            "copyright": data.get("copyright"),
            "error_message": data.get("error_message"),
        }

    except Exception as e:
        return {
            "gsv_status": "REQUEST_ERROR",
            "pano_id": None,
            "gsv_date": None,
            "gsv_lat": None,
            "gsv_lon": None,
            "copyright": None,
            "error_message": str(e),
        }


def append_records(records, output_file):
    temp = pd.DataFrame(records)

    if output_file.exists():
        temp.to_csv(output_file, mode="a", header=False, index=False)
    else:
        temp.to_csv(output_file, index=False)

    return len(temp)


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

    if not API_KEY:
        raise ValueError("Google API key not found.")

    base_output = get_region_output_dir(continent, country, region)

    input_points = (
        base_output
        / "gsv_test_points"
        / f"{region_lower}_gsv_midpoint_probe_points.csv"
    )

    metadata_dir = base_output / "gsv_metadata"
    logs_dir = base_output / "logs"

    metadata_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    output_metadata = metadata_dir / f"{region_lower}_gsv_metadata_midpoints.csv"
    output_summary = logs_dir / f"{region_lower}_gsv_metadata_midpoints_summary.csv"

    print(f"\nStep 3 - Check GSV availability for {continent}/{country}/{region}")

    if not input_points.exists():
        raise FileNotFoundError(f"Input points file not found: {input_points}")

    print(f"\nReading midpoint probe points from:\n{input_points}")
    points = pd.read_csv(input_points)

    required_cols = ["probe_point_id", "road_segment_id", "latitude", "longitude"]
    missing = [c for c in required_cols if c not in points.columns]

    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    print(f"Total input probe points: {len(points):,}")

    if output_metadata.exists():
        print("\nExisting metadata file found. Resuming...")
        done = pd.read_csv(output_metadata)
        done_ids = set(done["probe_point_id"].astype(str))

        points = points[
            ~points["probe_point_id"].astype(str).isin(done_ids)
        ].copy()

        print(f"Already processed: {len(done_ids):,}")
        print(f"Remaining points: {len(points):,}")

    if MAX_POINTS is not None:
        points = points.head(MAX_POINTS).copy()
        print(f"\nRunning test mode with MAX_POINTS = {MAX_POINTS:,}")

    total_to_process = len(points)

    if total_to_process == 0:
        print("\nNo remaining points to process.")
        return

    records = []
    processed_counter = 0
    start_time = time.time()

    print("\nStarting Metadata API requests...\n")

    for _, row in points.iterrows():
        result = check_metadata(row["latitude"], row["longitude"])

        record = row.to_dict()
        record.update(result)
        record["gsv_available"] = result["gsv_status"] == "OK"

        records.append(record)

        if len(records) % SAVE_EVERY == 0:
            processed_now = processed_counter + len(records)
            percent_done = processed_now / total_to_process * 100
            elapsed = elapsed_min(start_time)

            estimated_total = elapsed / processed_now * total_to_process
            remaining = estimated_total - elapsed

            print(
                f"{region} | Processed {processed_now:,}/{total_to_process:,} "
                f"({percent_done:.2f}%) | "
                f"Elapsed: {elapsed:.2f} min | "
                f"Remaining: {remaining:.2f} min"
            )

            saved_count = append_records(records, output_metadata)
            processed_counter += saved_count
            records = []

        time.sleep(SLEEP_SECONDS)

    if records:
        saved_count = append_records(records, output_metadata)
        processed_counter += saved_count

    print("\nCreating summary...")

    metadata = pd.read_csv(output_metadata)

    summary = (
        metadata
        .groupby("gsv_status")
        .agg(
            probe_points=("probe_point_id", "count"),
            unique_road_segments=("road_segment_id", "nunique"),
        )
        .reset_index()
        .sort_values("probe_points", ascending=False)
    )

    summary.to_csv(output_summary, index=False)

    print("\nDone.")
    print(f"Metadata saved to: {output_metadata}")
    print(f"Summary saved to: {output_summary}")
    print(f"Total Step 3 time: {elapsed_min(total_start):.2f} min")

    print("\nGSV status counts:")
    print(metadata["gsv_status"].value_counts(dropna=False))


if __name__ == "__main__":
    main()
