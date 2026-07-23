# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

from pathlib import Path
import argparse
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime


# ============================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Professional parallel runner
#
# Runs Step 3 in parallel and automatically starts Step 4
# after each region completes Step 3.
#
# IMPORTANT:
# This script does NOT change any input/output folders.
# It only calls the existing scripts:
#
#   python -u step3_check_gsv_metadata.py --continent AA --country XX --state YY
#   python -u step4_build_gsv_road_network.py --continent AA --country XX --state YY
#
# All files continue to be saved by Step 3 and Step 4 exactly
# where they already save them.
# ============================================================


SCRIPT_DIR = Path(__file__).resolve().parent

STEP3_SCRIPT = SCRIPT_DIR / "step3_check_gsv_metadata.py"
STEP4_SCRIPT = SCRIPT_DIR / "step4_build_gsv_road_network.py"

REFRESH_SECONDS = 15


PROGRESS_PATTERN = re.compile(
    r"(?P<state>[A-Z0-9]{2,5})\s*\|\s*Processed\s*"
    r"(?P<done>[\d,]+)\s*/\s*(?P<total>[\d,]+)\s*"
    r"\((?P<pct>[\d.]+)%\)\s*\|\s*Elapsed:\s*"
    r"(?P<elapsed>[\d.]+)\s*min",
    re.IGNORECASE,
)

REMAINING_PATTERN = re.compile(
    r"Remaining:\s*(?P<remaining>[\d.]+)\s*min",
    re.IGNORECASE,
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Run Step 3 in parallel and automatically run Step 4 after each region finishes Step 3."
    )

    parser.add_argument(
        "--states",
        nargs="+",
        required=True,
        help="Region/state codes. Example US: --states VA WV PA. Example Canada: --states AB BC ON"
    )

    parser.add_argument(
        "--country",
        default="US",
        help="Country code. Default: US. Example: CAN, BRA"
    )

    parser.add_argument(
        "--continent",
        default="NA",
        help="Continent/region code. Default: NA. Example: SA, EU, AF"
    )

    parser.add_argument(
        "--max-step3",
        type=int,
        default=4,
        help="Maximum number of Step 3 processes running at the same time."
    )

    parser.add_argument(
        "--max-step4",
        type=int,
        default=2,
        help="Maximum number of Step 4 processes running at the same time."
    )

    return parser.parse_args()


def clean_states(states):
    cleaned = []
    seen = set()

    for state in states:
        state = state.strip().upper()

        if not re.fullmatch(r"[A-Z0-9]{2,5}", state):
            raise ValueError(f"Invalid state/region code: {state}")

        if state not in seen:
            cleaned.append(state)
            seen.add(state)

    return cleaned


def format_minutes(minutes):
    if minutes is None:
        return "-"

    minutes = float(minutes)

    if minutes < 60:
        return f"{minutes:.1f} min"

    hours = int(minutes // 60)
    mins = int(minutes % 60)

    return f"{hours}h {mins:02d}m"


def format_runtime(start_time):
    if start_time is None:
        return "-"

    seconds = int((datetime.now() - start_time).total_seconds())
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60

    if hours > 0:
        return f"{hours}h {minutes:02d}m"

    return f"{minutes}m"


def compact_number(value):
    if value is None:
        return "-"

    value = int(value)

    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"

    if value >= 1_000:
        return f"{value / 1_000:.1f}k"

    return str(value)


def progress_bar(percent, width=20):
    if percent is None:
        return "[" + "-" * width + "]"

    percent = max(0, min(100, float(percent)))
    filled = int(width * percent / 100)
    empty = width - filled

    return "[" + "#" * filled + "-" * empty + "]"


def run_pipeline_step(script_path, continent, country, state):
    command = [
        sys.executable,
        "-u",
        str(script_path),
        "--continent",
        continent,
        "--country",
        country,
        "--state",
        state,
    ]

    return subprocess.Popen(
        command,
        cwd=SCRIPT_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )


def read_process_output(process, state, output_queue):
    try:
        for line in process.stdout:
            output_queue.put((state, line.rstrip()))
    except Exception as exc:
        output_queue.put((state, f"OUTPUT_READER_ERROR: {exc}"))


def start_process(script_path, continent, country, state, output_queue):
    process = run_pipeline_step(script_path, continent, country, state)

    thread = threading.Thread(
        target=read_process_output,
        args=(process, state, output_queue),
        daemon=True,
    )

    thread.start()

    return process


def clear_terminal():
    os.system("cls" if os.name == "nt" else "clear")


def update_progress_from_line(state, line, progress):
    progress_match = PROGRESS_PATTERN.search(line)

    if progress_match:
        done = int(progress_match.group("done").replace(",", ""))
        total = int(progress_match.group("total").replace(",", ""))
        pct = float(progress_match.group("pct"))
        elapsed_min = float(progress_match.group("elapsed"))

        progress[state]["done"] = done
        progress[state]["total"] = total
        progress[state]["pct"] = pct
        progress[state]["elapsed_min"] = elapsed_min

        if total > 0:
            progress[state]["remaining_points"] = max(total - done, 0)

        return

    remaining_match = REMAINING_PATTERN.search(line)

    if remaining_match:
        progress[state]["remaining_min"] = float(remaining_match.group("remaining"))


def drain_output_queue(output_queue, progress, output_tail):
    while True:
        try:
            state, line = output_queue.get_nowait()
        except queue.Empty:
            break

        if line:
            output_tail[state].append(line)
            update_progress_from_line(state, line, progress)


def calculate_overall_step3_progress(states, progress):
    total_done = 0
    total_points = 0

    for state in states:
        done = progress[state]["done"]
        total = progress[state]["total"]

        if done is not None and total is not None:
            total_done += done
            total_points += total

    if total_points == 0:
        return None, None, None

    pct = (total_done / total_points) * 100
    return total_done, total_points, pct


def print_dashboard(
    continent,
    country,
    states,
    status,
    progress,
    pipeline_start_time,
    state_start_times,
    running_step3,
    running_step4,
    completed_step3,
    completed_step4,
    failed_states,
):
    clear_terminal()

    total_regions = len(states)
    total_done, total_points, overall_pct = calculate_overall_step3_progress(states, progress)

    print("=" * 118)
    print("VIACROP GEOSPATIAL INTELLIGENCE PLATFORM")
    print(f"REGION: {continent}/{country} | STEP 3 METADATA API IN PARALLEL  +  AUTOMATIC STEP 4 ROAD NETWORK BUILD")
    print("=" * 118)
    print(f"Started: {pipeline_start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Runtime: {format_runtime(pipeline_start_time)}")
    print("-" * 118)

    if overall_pct is None:
        overall_text = "Waiting for Step 3 progress..."
    else:
        overall_text = (
            f"{overall_pct:6.2f}% {progress_bar(overall_pct, 30)} "
            f"{compact_number(total_done)}/{compact_number(total_points)} points"
        )

    print(f"Overall Step 3 progress: {overall_text}")
    print()
    print(f"Regions total:      {total_regions}")
    print(f"Step 3 completed:   {len(completed_step3)}/{total_regions}")
    print(f"Step 4 completed:   {len(completed_step4)}/{total_regions}")
    print(f"Running Step 3:     {len(running_step3)}")
    print(f"Running Step 4:     {len(running_step4)}")
    print(f"Failed:             {len(failed_states)}")
    print("=" * 118)
    print()

    print(
        f"{'Region':<6} "
        f"{'Phase':<12} "
        f"{'Step 3 Progress':<34} "
        f"{'Processed':<15} "
        f"{'Remaining':<15} "
        f"{'ETA':<10} "
        f"{'Step 4':<10} "
        f"{'Runtime':<10}"
    )
    print("-" * 118)

    for state in states:
        phase = status[state]["current"]
        s4 = status[state]["step4"]

        pct = progress[state]["pct"]
        done = progress[state]["done"]
        total = progress[state]["total"]
        remaining_points = progress[state]["remaining_points"]
        remaining_min = progress[state]["remaining_min"]

        if pct is None:
            progress_text = "-"
        else:
            progress_text = f"{pct:6.2f}% {progress_bar(pct)}"

        processed_text = f"{compact_number(done)}/{compact_number(total)}"
        remaining_text = compact_number(remaining_points)
        eta_text = format_minutes(remaining_min)
        runtime_text = format_runtime(state_start_times.get(state))

        print(
            f"{state:<6} "
            f"{phase:<12} "
            f"{progress_text:<34} "
            f"{processed_text:<15} "
            f"{remaining_text:<15} "
            f"{eta_text:<10} "
            f"{s4:<10} "
            f"{runtime_text:<10}"
        )

    print("-" * 118)
    print()
    print("Legend: WAITING = not started | STEP 3 = querying GSV Metadata API | STEP 4 = building road network")
    print("        DONE = completed successfully | FAILED = error")
    print()
    print("The runner does not change output folders. Step 3 and Step 4 save files exactly as before.")
    print("Press Ctrl+C to stop running processes safely.")


def main():
    args = parse_args()
    continent = args.continent.strip().upper()
    country = args.country.strip().upper()
    states = clean_states(args.states)

    if not STEP3_SCRIPT.exists():
        raise FileNotFoundError(f"Step 3 script not found: {STEP3_SCRIPT}")

    if not STEP4_SCRIPT.exists():
        raise FileNotFoundError(f"Step 4 script not found: {STEP4_SCRIPT}")

    pending_step3 = states.copy()
    pending_step4 = []

    running_step3 = {}
    running_step4 = {}

    completed_step3 = []
    completed_step4 = []
    failed_states = {}

    output_queue = queue.Queue()
    output_tail = {state: deque(maxlen=10) for state in states}

    status = {
        state: {
            "step3": "WAITING",
            "step4": "WAITING",
            "current": "WAITING"
        }
        for state in states
    }

    progress = {
        state: {
            "done": None,
            "total": None,
            "pct": None,
            "elapsed_min": None,
            "remaining_min": None,
            "remaining_points": None,
        }
        for state in states
    }

    state_start_times = {}
    pipeline_start_time = datetime.now()
    last_dashboard_update = 0

    try:
        while pending_step3 or pending_step4 or running_step3 or running_step4:
            drain_output_queue(output_queue, progress, output_tail)

            # Start Step 3 processes
            while pending_step3 and len(running_step3) < args.max_step3:
                state = pending_step3.pop(0)

                process = start_process(STEP3_SCRIPT, continent, country, state, output_queue)
                running_step3[state] = process
                state_start_times[state] = datetime.now()

                status[state]["step3"] = "RUNNING"
                status[state]["current"] = "STEP 3"

            # Check Step 3 processes
            finished_step3 = []

            for state, process in list(running_step3.items()):
                return_code = process.poll()

                if return_code is None:
                    continue

                finished_step3.append(state)

                if return_code == 0:
                    completed_step3.append(state)
                    pending_step4.append(state)

                    status[state]["step3"] = "DONE"
                    status[state]["step4"] = "WAITING"
                    status[state]["current"] = "WAIT STEP 4"

                    if progress[state]["pct"] is not None:
                        progress[state]["pct"] = 100.0
                        progress[state]["remaining_points"] = 0
                        progress[state]["remaining_min"] = 0

                else:
                    failed_states[state] = "Step 3"

                    status[state]["step3"] = "FAILED"
                    status[state]["step4"] = "BLOCKED"
                    status[state]["current"] = "FAILED"

            for state in finished_step3:
                del running_step3[state]

            # Start Step 4 processes
            while pending_step4 and len(running_step4) < args.max_step4:
                state = pending_step4.pop(0)

                process = start_process(STEP4_SCRIPT, continent, country, state, output_queue)
                running_step4[state] = process

                status[state]["step4"] = "RUNNING"
                status[state]["current"] = "STEP 4"

            # Check Step 4 processes
            finished_step4 = []

            for state, process in list(running_step4.items()):
                return_code = process.poll()

                if return_code is None:
                    continue

                finished_step4.append(state)

                if return_code == 0:
                    completed_step4.append(state)

                    status[state]["step4"] = "DONE"
                    status[state]["current"] = "DONE"
                else:
                    failed_states[state] = "Step 4"

                    status[state]["step4"] = "FAILED"
                    status[state]["current"] = "FAILED"

            for state in finished_step4:
                del running_step4[state]

            drain_output_queue(output_queue, progress, output_tail)

            now = time.time()

            if now - last_dashboard_update >= REFRESH_SECONDS:
                print_dashboard(
                    continent=continent,
                    country=country,
                    states=states,
                    status=status,
                    progress=progress,
                    pipeline_start_time=pipeline_start_time,
                    state_start_times=state_start_times,
                    running_step3=running_step3,
                    running_step4=running_step4,
                    completed_step3=completed_step3,
                    completed_step4=completed_step4,
                    failed_states=failed_states,
                )

                last_dashboard_update = now

            time.sleep(5)

    except KeyboardInterrupt:
        print("\nStopping safely...")

        for process in running_step3.values():
            process.terminate()

        for process in running_step4.values():
            process.terminate()

        print("Running processes were asked to stop.")
        sys.exit(1)

    drain_output_queue(output_queue, progress, output_tail)

    print_dashboard(
        continent=continent,
        country=country,
        states=states,
        status=status,
        progress=progress,
        pipeline_start_time=pipeline_start_time,
        state_start_times=state_start_times,
        running_step3=running_step3,
        running_step4=running_step4,
        completed_step3=completed_step3,
        completed_step4=completed_step4,
        failed_states=failed_states,
    )

    print()
    print("=" * 118)
    print("PIPELINE FINISHED")
    print("=" * 118)

    print(f"Step 3 completed: {completed_step3}")
    print(f"Step 4 completed: {completed_step4}")

    if failed_states:
        print()
        print("Failed regions:")
        for state, step in failed_states.items():
            print(f"{state} - {step}")

            print()
            print(f"Last messages from {state}:")
            for line in output_tail[state]:
                print(f"  {line}")

        sys.exit(1)

    print()
    print("No failures.")
    print(f"Finished at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")


if __name__ == "__main__":
    main()
