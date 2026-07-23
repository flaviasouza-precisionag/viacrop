@echo off
setlocal EnableExtensions EnableDelayedExpansion

REM ============================================================
REM VIACROP - RESUMABLE FULL CONTINENT RUNNER
REM Step 0 -> Step 1 -> Step 2A -> Step 2 -> Step 3 -> Step 4
REM Runs only missing outputs.
REM ============================================================

set "CONT=%~1"

if not defined CONT (
    echo Usage: run_continent_pipeline_full.bat CONTINENT_CODE
    echo Example: run_continent_pipeline_full.bat SA
    exit /b 1
)

if not defined VIACROP_PROJECT_DIR (
    echo ERROR: VIACROP_PROJECT_DIR is not configured.
    echo Example:
    echo   set "VIACROP_PROJECT_DIR=D:\ViaCropProject"
    exit /b 1
)

if not defined GOOGLE_STREET_VIEW_API_KEY (
    echo ERROR: GOOGLE_STREET_VIEW_API_KEY is not configured.
    exit /b 1
)

set "PROJECT=%VIACROP_PROJECT_DIR%"
set "DATA=%PROJECT%\data\osm_regions"
set "OUTPUT=%PROJECT%\outputs\global_crop_gsv_pipeline"
set "CODE=%~dp0"
set "MAX_STEP3=10"
set "MAX_STEP4=3"

cd /d "%CODE%"

echo ============================================================
echo VIACROP - RESUMABLE CONTINENT RUN
echo CONTINENT: %CONT%
echo PROJECT:   %PROJECT%
echo ============================================================

echo.
echo STEP 0 - Download only missing Geofabrik roads
python "%CODE%step0_geofabrik_world_downloader.py" --root-url https://download.geofabrik.de/ --continents %CONT% --download --allow-large-run --cleanup-downloads --project-dir "%PROJECT%"
if errorlevel 1 exit /b 1

echo.
echo STEPS 1, 2A AND 2 - Run only missing outputs
for /d %%C in ("%DATA%\%CONT%\*") do (
    set "COUNTRY=%%~nxC"

    for /d %%R in ("%%C\*") do (
        if exist "%%R\gis_osm_roads_free_1.shp" (
            set "REGION=%%~nxR"
            set "REGION_OUT=%OUTPUT%\%CONT%\!COUNTRY!\!REGION!"

            if exist "!REGION_OUT!\roads_raw\!REGION!_roads_raw.gpkg" (
                echo [SKIP] Step 1: %CONT%/!COUNTRY!/!REGION!
            ) else (
                echo [RUN ] Step 1: %CONT%/!COUNTRY!/!REGION!
                python "%CODE%step1_prepare_roads.py" --continent %CONT% --country !COUNTRY! --state !REGION!
                if errorlevel 1 exit /b 1
            )

            if exist "!REGION_OUT!\gsv_test_points\!REGION!_gsv_midpoint_probe_points.csv" (
                echo [SKIP] Step 2: %CONT%/!COUNTRY!/!REGION!
            ) else (
                echo [RUN ] Step 2A: %CONT%/!COUNTRY!/!REGION!
                python "%CODE%step2a_analyze_road_segment_lengths.py" --continent %CONT% --country !COUNTRY! --state !REGION!
                if errorlevel 1 exit /b 1

                echo [RUN ] Step 2: %CONT%/!COUNTRY!/!REGION!
                python "%CODE%step2_generate_midpoint_probe_points.py" --continent %CONT% --country !COUNTRY! --state !REGION!
                if errorlevel 1 exit /b 1
            )
        )
    )
)

echo.
echo STEPS 3 AND 4 - Resume only missing work
for /d %%C in ("%DATA%\%CONT%\*") do (
    set "COUNTRY=%%~nxC"
    set "NEED_STEP3="
    set "NEED_STEP4="

    for /d %%R in ("%%C\*") do (
        if exist "%%R\gis_osm_roads_free_1.shp" (
            set "REGION=%%~nxR"
            set "REGION_OUT=%OUTPUT%\%CONT%\!COUNTRY!\!REGION!"

            if exist "!REGION_OUT!\roads_filtered\!REGION!_gsv_road_network.gpkg" (
                echo [DONE] Step 4: %CONT%/!COUNTRY!/!REGION!
            ) else if exist "!REGION_OUT!\logs\!REGION!_gsv_metadata_midpoints_summary.csv" (
                set "NEED_STEP4=!NEED_STEP4! !REGION!"
            ) else (
                set "NEED_STEP3=!NEED_STEP3! !REGION!"
            )
        )
    )

    if defined NEED_STEP3 (
        echo Running Step 3 + Step 4 for %CONT%/!COUNTRY!: !NEED_STEP3!
        python "%CODE%run_step3_then_step4_parallel.py" --continent %CONT% --country !COUNTRY! --states !NEED_STEP3! --max-step3 %MAX_STEP3% --max-step4 %MAX_STEP4%
        if errorlevel 1 exit /b 1
    )

    if defined NEED_STEP4 (
        echo Running Step 4 only for %CONT%/!COUNTRY!: !NEED_STEP4!
        for %%S in (!NEED_STEP4!) do (
            python "%CODE%step4_build_gsv_road_network.py" --continent %CONT% --country !COUNTRY! --state %%S
            if errorlevel 1 exit /b 1
        )
    )
)

echo.
echo ============================================================
echo VIACROP CONTINENT PIPELINE FINISHED: %CONT%
echo ============================================================

endlocal
