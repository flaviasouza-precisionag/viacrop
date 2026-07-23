<p align="center">
  <img src="assets/brand/github-banner.png" alt="ViaCrop — Geospatial Intelligence Platform" width="100%">
</p>

# ViaCrop

### Geospatial Intelligence Platform

**Global road intelligence today. Agricultural intelligence next.**

ViaCrop is a scalable, resumable geospatial data-engineering pipeline that transforms
OpenStreetMap road networks and Google Street View metadata into structured road-intelligence
datasets. Its architecture is intentionally future-ready for connecting roads with agricultural
fields, satellite observations, environmental variables, and computer-vision workflows.

> This repository contains the road-intelligence foundation of the broader ViaCrop vision.
> It does not claim to perform crop classification yet.

## Why this project matters

ViaCrop demonstrates production-oriented geospatial engineering at continental scale:

- automated discovery and extraction of OpenStreetMap road data from Geofabrik;
- standardized processing across continents, countries, and subregions;
- one probe point per original OSM road segment;
- parallel Google Street View Metadata API execution;
- resumable processing after interruption;
- automatic transition from metadata collection to road-network construction;
- GeoPackage and CSV outputs with quality-control summaries;
- portable configuration with no credentials or personal paths committed to Git.

<p align="center">
  <img src="assets/diagrams/architecture.svg" alt="ViaCrop architecture" width="100%">
</p>

## Pipeline

| Stage | Purpose |
|---|---|
| Step 0 | Discover and download Geofabrik OSM road extracts |
| Step 1 | Clean, standardize, project, and measure roads |
| Step 2A | Analyze road-segment length distributions |
| Step 2 | Generate representative midpoint probe points |
| Step 3 | Query Google Street View Metadata API in parallel |
| Step 4 | Build road networks with GSV availability and summaries |

## Technology

Python · GeoPandas · Pandas · Shapely · Requests · OpenStreetMap · Geofabrik ·
Google Street View Metadata API · GeoPackage · Parallel processing

## Repository structure

```text
viacrop/
├── assets/
│   ├── brand/
│   └── diagrams/
├── docs/
├── examples/
├── scripts/
├── .github/workflows/
├── .env.example
├── .gitignore
├── CITATION.cff
├── LICENSE
├── NOTICE
├── README.md
├── SECURITY.md
├── environment.yml
└── requirements.txt
```

## Installation

```bash
conda env create -f environment.yml
conda activate viacrop
```

Copy `.env.example` to `.env` or configure the variables directly in your operating system:

```text
VIACROP_PROJECT_DIR=D:\ViaCropProject
GOOGLE_STREET_VIEW_API_KEY=your_api_key_here
```

On Windows:

```bat
set "VIACROP_PROJECT_DIR=D:\ViaCropProject"
set "GOOGLE_STREET_VIEW_API_KEY=your_api_key_here"
```

## Example usage

Run one region:

```bash
python scripts/step1_prepare_roads.py --continent NA --country CAN --state AB
```

Run a resumable continent workflow on Windows:

```bat
scripts\run_continent_pipeline_full.bat SA
```

Run Step 3 in parallel with automatic Step 4:

```bash
python scripts/run_step3_then_step4_parallel.py ^
  --continent NA ^
  --country US ^
  --states AL GA FL TN ^
  --max-step3 4 ^
  --max-step4 2
```

## Outputs

```text
outputs/global_crop_gsv_pipeline/
└── CONTINENT/
    └── COUNTRY/
        └── REGION/
            ├── roads_raw/
            ├── gsv_test_points/
            ├── gsv_metadata/
            ├── roads_filtered/
            └── logs/
```

## Future direction

The current repository provides the road and Street View foundation. Planned extensions may
connect these outputs with:

- agricultural field boundaries;
- crop and land-use classification;
- satellite time series;
- seasonal vegetation indicators;
- weather and environmental variables;
- AI and computer-vision labeling workflows.

## Author

**Flavia Luize Pereira de Souza, Ph.D.**  
Geospatial engineer and agricultural data scientist working across GIS, remote sensing,
precision agriculture, and scalable data pipelines.

## License and permitted use

This public repository is shared for professional portfolio review, technical evaluation,
and noncommercial academic inspection. It is **not** released under an open-source license.
See [`LICENSE`](LICENSE) for the exact permissions and restrictions.

## Citation

See [`CITATION.cff`](CITATION.cff).
