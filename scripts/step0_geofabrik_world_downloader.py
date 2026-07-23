# Copyright (c) 2026 Flavia Luize Pereira de Souza.
# All rights reserved. See LICENSE for permitted portfolio-evaluation use.

from __future__ import annotations
import os

# ============================================================
# VIACROP GEOSPATIAL INTELLIGENCE PLATFORM
# Step 0 - Geofabrik World OSM Roads Downloader
# ============================================================
# Purpose:
# - Start from the Geofabrik root page, a continent page, or a country page
# - Discover countries and sub-regions automatically
# - Prefer leaf/sub-region downloads when available
# - Download Shapefile ZIP or GeoPackage ZIP
# - Keep/export only the OSM roads layer
# - Save roads as: gis_osm_roads_free_1.shp
#
# Examples:
#   Scan the whole Geofabrik tree:
#     python step0_geofabrik_world_downloader_v3.py --root-url https://download.geofabrik.de/ --scan-only
#
#   Scan only South America from the root:
#     python step0_geofabrik_world_downloader_v3.py --root-url https://download.geofabrik.de/ --continents SA --scan-only
#
#   Download Brazil only and clean temporary downloads:
#     python step0_geofabrik_world_downloader_v3.py --scan-url https://download.geofabrik.de/south-america/brazil.html --continent-code SA --country-code BRA --download --cleanup-downloads
#
#   Download all discovered regions for South America after scanning from root:
#     python step0_geofabrik_world_downloader_v3.py --root-url https://download.geofabrik.de/ --continents SA --download
# ============================================================

import argparse
import csv
import re
import shutil
import sys
import time
import zipfile
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

DEFAULT_PROJECT_DIR = Path(os.environ.get("VIACROP_PROJECT_DIR", Path.cwd()))
USER_AGENT = "GlobalCropGSVPipeline/3.0 (research data processing)"

# Region-code convention used in this project.
CONTINENT_CODES = {
    "africa": "AF",
    "antarctica": "AN",
    "asia": "AS",
    "australia and oceania": "OC",
    "australia-oceania": "OC",
    "central america": "CAM",
    "europe": "EU",
    "north america": "NA",
    "south america": "SA",
}

# Country aliases keep project folders clean and predictable.
# The script also tries pycountry when available; otherwise it falls back to automatic codes.
COUNTRY_CODE_OVERRIDES = {
    "canada": "CAN",
    "united states of america": "US",
    "united states": "US",
    "us": "US",
    "mexico": "MEX",
    "brazil": "BRA",
    "argentina": "ARG",
    "bolivia": "BOL",
    "chile": "CHL",
    "colombia": "COL",
    "ecuador": "ECU",
    "guyana": "GUY",
    "paraguay": "PRY",
    "peru": "PER",
    "suriname": "SUR",
    "uruguay": "URY",
    "venezuela": "VEN",
    "french guiana": "GUF",
    "australia": "AUS",
    "new zealand": "NZL",
}

# Known manual aliases. These are NOT the only regions supported.
# They simply preserve names already used in your pipeline.
SPECIAL_REGION_CODES = {
    # USA / California split
    "northern california": "NCA",
    "southern california": "SCA",

    # Canada official provinces/territories
    "alberta": "AB",
    "british columbia": "BC",
    "manitoba": "MB",
    "new brunswick": "NB",
    "newfoundland and labrador": "NL",
    "northwest territories": "NT",
    "nova scotia": "NS",
    "nunavut": "NU",
    "ontario": "ON",
    "prince edward island": "PE",
    "quebec": "QC",
    "saskatchewan": "SK",
    "yukon": "YT",

    # British Columbia split
    "interior administrative region": "BCI",
    "island administrative region": "BCV",
    "kootenay administrative region": "BCK",
    "north administrative region": "BCN",
    "okanagan administrative region": "BCO",
    "south coast administrative region": "BCS",

    # Nunavut split
    "kitikmeot region": "NUK",
    "kivalliq region": "NUV",
    "qikiqtaaluk region": "NUQ",
}

SKIP_LINK_TEXT = {
    "one level up",
    "raw directory index",
    "technical details",
    "legal notice/privacy policy",
    "license: odbl 1.0",
    "contact",
}


@dataclass
class DownloadRecord:
    continent_code: str
    continent_name: str
    country_code: str
    country_name: str
    region_code: str
    region_name: str
    parent_region_code: str
    level: str  # country, region, subregion
    source_page_url: str
    download_url: str
    download_format: str  # shp_zip, gpkg_zip, unsupported
    output_folder: str
    output_roads_shp: str
    status: str = "PENDING"
    needs_review: str = "YES"
    note: str = ""


class LinkCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.title = ""
        self._current_href = None
        self._current_text: list[str] = []
        self._in_title = False
        self._title_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "a" and "href" in attrs:
            self._current_href = attrs["href"]
            self._current_text = []
        if tag.lower() == "title":
            self._in_title = True
            self._title_text = []

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._current_href is not None:
            text = " ".join("".join(self._current_text).split())
            self.links.append((text, self._current_href))
            self._current_href = None
            self._current_text = []
        if tag.lower() == "title":
            self._in_title = False
            self.title = " ".join("".join(self._title_text).split())

    def handle_data(self, data):
        if self._current_href is not None:
            self._current_text.append(data)
        if self._in_title:
            self._title_text.append(data)


def normalize_name(name: str) -> str:
    name = name.replace("&", "and")
    name = re.sub(r"\s+", " ", name)
    return name.strip().lower()


def clean_title(title: str) -> str:
    title = title.replace("Download OpenStreetMap for", "")
    title = title.replace("OpenStreetMap Data Extracts", "")
    return " ".join(title.split()).strip()


def fetch_html(url: str, timeout: int = 90) -> str:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def parse_links(url: str) -> tuple[str, list[tuple[str, str]]]:
    html = fetch_html(url)
    parser = LinkCollector()
    parser.feed(html)
    links = [(text, urljoin(url, href)) for text, href in parser.links]
    return parser.title, links


def slug_to_name(url_or_slug: str) -> str:
    path = urlparse(url_or_slug).path
    stem = Path(path).stem
    stem = re.sub(r"-latest.*$", "", stem)
    stem = stem.replace("-", " ")
    return " ".join(part.capitalize() for part in stem.split())


def auto_code_from_name(name: str, used: set[str], max_len: int = 4, prefix: str = "") -> str:
    clean = re.sub(r"[^A-Za-z0-9 ]+", " ", name)
    stopwords = {"AND", "THE", "OF", "REGION", "ADMINISTRATIVE", "PROVINCE", "STATE", "DISTRICT"}
    words = [w for w in clean.upper().split() if w and w not in stopwords]

    if not words:
        base = "REG"
    elif len(words) == 1:
        base = words[0][:max_len]
    else:
        base = "".join(w[0] for w in words)[:max_len]

    if prefix and len(base) <= 2:
        candidate = (prefix + base)[:max_len]
    else:
        candidate = base[:max_len]

    candidate = candidate.upper()
    if candidate and candidate not in used:
        used.add(candidate)
        return candidate

    for i in range(2, 1000):
        suffix = str(i)
        root = candidate[: max_len - len(suffix)] if len(candidate) + len(suffix) > max_len else candidate
        test = f"{root}{suffix}".upper()
        if test not in used:
            used.add(test)
            return test

    raise RuntimeError(f"Could not create a unique code for {name}")


def country_code_for_name(country_name: str, slug: str, used_country_codes: set[str]) -> tuple[str, str]:
    key = normalize_name(country_name)

    if key in COUNTRY_CODE_OVERRIDES:
        code = COUNTRY_CODE_OVERRIDES[key]
        used_country_codes.add(code)
        return code, "NO"

    try:
        import pycountry  # optional dependency
        match = pycountry.countries.search_fuzzy(country_name)[0]
        code = getattr(match, "alpha_3", None) or getattr(match, "alpha_2", None)
        if code:
            code = code.upper()
            if code not in used_country_codes:
                used_country_codes.add(code)
                return code, "NO"
    except Exception:
        pass

    # Fallback: derive from slug or name. This should be reviewed in the manifest.
    base_name = slug_to_name(slug) if slug else country_name
    code = auto_code_from_name(base_name, used_country_codes, max_len=4)
    return code, "YES"


def region_code_for_name(region_name: str, used_region_codes: set[str], parent_code: str = "") -> tuple[str, str]:
    key = normalize_name(region_name)
    if key in SPECIAL_REGION_CODES:
        code = SPECIAL_REGION_CODES[key]
        if code not in used_region_codes:
            used_region_codes.add(code)
            return code, "NO"

    code = auto_code_from_name(region_name, used_region_codes, max_len=4, prefix=parent_code)
    return code, "YES"


def is_download_url(url: str, suffix: str) -> bool:
    return url.lower().endswith(suffix.lower())


def best_download_link(links: list[tuple[str, str]]) -> tuple[str, str]:
    shp_links = [(text, url) for text, url in links if is_download_url(url, "-latest-free.shp.zip")]
    gpkg_links = [(text, url) for text, url in links if is_download_url(url, ".gpkg.zip")]

    if shp_links:
        return shp_links[0][1], "shp_zip"
    if gpkg_links:
        return gpkg_links[0][1], "gpkg_zip"
    return "", "unsupported"


def branch_prefix_for_page(page_url: str) -> str:
    path = urlparse(page_url).path
    if not path or path == "/":
        return "/"
    if path.endswith(".html"):
        return path[:-5] + "/"
    if not path.endswith("/"):
        return path + "/"
    return path


def is_direct_child_page(parent_url: str, child_url: str) -> bool:
    parent = urlparse(parent_url)
    child = urlparse(child_url)

    if parent.netloc != child.netloc:
        return False
    if not child.path.lower().endswith(".html"):
        return False

    child_name = Path(child.path).name.lower()
    if child_name == "index.html":
        return False

    branch = branch_prefix_for_page(parent_url)

    if branch == "/":
        rel = child.path.strip("/")
    else:
        if not child.path.startswith(branch):
            return False
        rel = child.path[len(branch):]

    if not rel or "/" in rel:
        return False

    return True


def collect_child_pages(page_url: str, links: list[tuple[str, str]]) -> list[tuple[str, str]]:
    children = []
    seen = set()

    for text, link_url in links:
        label = normalize_name(text or slug_to_name(link_url))
        if label in SKIP_LINK_TEXT:
            continue
        if link_url == page_url:
            continue
        if is_direct_child_page(page_url, link_url) and link_url not in seen:
            seen.add(link_url)
            children.append((text or slug_to_name(link_url), link_url))

    return children


def discover_region_downloads(
    page_url: str,
    continent_code: str,
    continent_name: str,
    country_code: str,
    country_name: str,
    output_root: Path,
    used_region_codes: set[str],
    max_depth: int,
    prefer_leaf_regions: bool,
    include_parent_downloads: bool,
    depth: int = 0,
    page_name: str = "",
    parent_region_code: str = "",
) -> list[DownloadRecord]:
    print(f"Scanning region page: {page_url}")
    title, links = parse_links(page_url)
    current_name = page_name or clean_title(title) or slug_to_name(page_url)
    download_url, download_format = best_download_link(links)
    child_pages = collect_child_pages(page_url, links)

    records: list[DownloadRecord] = []

    should_descend = bool(child_pages) and depth < max_depth and (prefer_leaf_regions or not download_url)
    should_record_current = bool(download_url) and (not should_descend or include_parent_downloads)

    if should_record_current:
        region_code, needs_review = region_code_for_name(current_name, used_region_codes, parent_code=parent_region_code)
        out_folder = output_root / continent_code / country_code / region_code
        roads_shp = out_folder / "gis_osm_roads_free_1.shp"
        level = "country" if depth == 0 else ("region" if depth == 1 else "subregion")
        records.append(DownloadRecord(
            continent_code=continent_code,
            continent_name=continent_name,
            country_code=country_code,
            country_name=country_name,
            region_code=region_code,
            region_name=current_name,
            parent_region_code=parent_region_code,
            level=level,
            source_page_url=page_url,
            download_url=download_url,
            download_format=download_format,
            output_folder=str(out_folder),
            output_roads_shp=str(roads_shp),
            needs_review=needs_review,
            note="direct_download",
        ))
        if not parent_region_code:
            parent_region_code = region_code

    if should_descend:
        # If current page has a known/special code, use it as parent for child codes.
        parent_guess = parent_region_code
        key = normalize_name(current_name)
        if key in SPECIAL_REGION_CODES:
            parent_guess = SPECIAL_REGION_CODES[key]

        for child_name, child_url in child_pages:
            records.extend(discover_region_downloads(
                page_url=child_url,
                continent_code=continent_code,
                continent_name=continent_name,
                country_code=country_code,
                country_name=country_name,
                output_root=output_root,
                used_region_codes=used_region_codes,
                max_depth=max_depth,
                prefer_leaf_regions=prefer_leaf_regions,
                include_parent_downloads=include_parent_downloads,
                depth=depth + 1,
                page_name=child_name,
                parent_region_code=parent_guess,
            ))

    if not records and download_url:
        # Fallback if children existed but recursion found nothing.
        region_code, needs_review = region_code_for_name(current_name, used_region_codes, parent_code=parent_region_code)
        out_folder = output_root / continent_code / country_code / region_code
        roads_shp = out_folder / "gis_osm_roads_free_1.shp"
        records.append(DownloadRecord(
            continent_code=continent_code,
            continent_name=continent_name,
            country_code=country_code,
            country_name=country_name,
            region_code=region_code,
            region_name=current_name,
            parent_region_code=parent_region_code,
            level="country" if depth == 0 else "region",
            source_page_url=page_url,
            download_url=download_url,
            download_format=download_format,
            output_folder=str(out_folder),
            output_roads_shp=str(roads_shp),
            needs_review=needs_review,
            note="fallback_direct_download",
        ))

    if not records and not download_url and not child_pages:
        print(f"  No supported download or sub-region found: {page_url}")

    return records


def discover_country_pages_from_continent(continent_url: str) -> list[tuple[str, str]]:
    print(f"Scanning continent page: {continent_url}")
    _, links = parse_links(continent_url)
    return collect_child_pages(continent_url, links)


def discover_continent_pages_from_root(root_url: str) -> list[tuple[str, str]]:
    print(f"Scanning Geofabrik root page: {root_url}")
    _, links = parse_links(root_url)
    children = collect_child_pages(root_url, links)

    # Keep only known continent-level pages.
    filtered = []
    for text, url in children:
        name = normalize_name(text or slug_to_name(url))
        if name in CONTINENT_CODES:
            filtered.append((text or slug_to_name(url), url))
    return filtered


def discover_from_root(
    root_url: str,
    output_root: Path,
    max_depth: int,
    prefer_leaf_regions: bool,
    include_parent_downloads: bool,
    continent_filters: set[str] | None,
    country_filters: set[str] | None,
) -> list[DownloadRecord]:
    records: list[DownloadRecord] = []
    used_country_codes: set[str] = set()

    continent_pages = discover_continent_pages_from_root(root_url)
    for continent_name, continent_url in continent_pages:
        continent_code = CONTINENT_CODES.get(normalize_name(continent_name), auto_code_from_name(continent_name, set(), max_len=3))
        if continent_filters and continent_code.upper() not in continent_filters:
            continue

        country_pages = discover_country_pages_from_continent(continent_url)
        for country_name, country_url in country_pages:
            country_code, _country_review = country_code_for_name(country_name, country_url, used_country_codes)
            if country_filters and country_code.upper() not in country_filters:
                continue

            used_region_codes: set[str] = set()
            records.extend(discover_region_downloads(
                page_url=country_url,
                continent_code=continent_code,
                continent_name=continent_name,
                country_code=country_code,
                country_name=country_name,
                output_root=output_root,
                used_region_codes=used_region_codes,
                max_depth=max_depth,
                prefer_leaf_regions=prefer_leaf_regions,
                include_parent_downloads=include_parent_downloads,
            ))

    return records


def discover_from_continent(
    continent_url: str,
    continent_code: str,
    continent_name: str,
    output_root: Path,
    max_depth: int,
    prefer_leaf_regions: bool,
    include_parent_downloads: bool,
    country_filters: set[str] | None,
) -> list[DownloadRecord]:
    records: list[DownloadRecord] = []
    used_country_codes: set[str] = set()
    country_pages = discover_country_pages_from_continent(continent_url)

    for country_name, country_url in country_pages:
        country_code, _country_review = country_code_for_name(country_name, country_url, used_country_codes)
        if country_filters and country_code.upper() not in country_filters:
            continue
        used_region_codes: set[str] = set()
        records.extend(discover_region_downloads(
            page_url=country_url,
            continent_code=continent_code,
            continent_name=continent_name,
            country_code=country_code,
            country_name=country_name,
            output_root=output_root,
            used_region_codes=used_region_codes,
            max_depth=max_depth,
            prefer_leaf_regions=prefer_leaf_regions,
            include_parent_downloads=include_parent_downloads,
        ))

    return records


def discover_from_country(
    country_url: str,
    continent_code: str,
    country_code: str,
    output_root: Path,
    max_depth: int,
    prefer_leaf_regions: bool,
    include_parent_downloads: bool,
) -> list[DownloadRecord]:
    title, _ = parse_links(country_url)
    country_name = clean_title(title) or slug_to_name(country_url)
    used_region_codes: set[str] = set()
    return discover_region_downloads(
        page_url=country_url,
        continent_code=continent_code,
        continent_name=continent_code,
        country_code=country_code,
        country_name=country_name,
        output_root=output_root,
        used_region_codes=used_region_codes,
        max_depth=max_depth,
        prefer_leaf_regions=prefer_leaf_regions,
        include_parent_downloads=include_parent_downloads,
    )


def write_manifest(records: list[DownloadRecord], manifest_base: Path):
    manifest_base.parent.mkdir(parents=True, exist_ok=True)
    csv_path = manifest_base.with_suffix(".csv")
    xlsx_path = manifest_base.with_suffix(".xlsx")

    rows = [asdict(r) for r in records]
    fieldnames = list(rows[0].keys()) if rows else [field.name for field in DownloadRecord.__dataclass_fields__.values()]

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    try:
        import pandas as pd
        df = pd.DataFrame(rows)
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="DOWNLOAD_MANIFEST")
        print(f"Manifest Excel saved: {xlsx_path}")
    except Exception as exc:
        print(f"Excel manifest not created ({exc}). CSV was created instead.")

    print(f"Manifest CSV saved: {csv_path}")
    return csv_path, xlsx_path


def write_manifests(records: list[DownloadRecord], data_root: Path):
    master_base = data_root / "_manifests" / "_GLOBAL_geofabrik_download_manifest"
    write_manifest(records, master_base)

    groups: dict[tuple[str, str], list[DownloadRecord]] = {}
    for r in records:
        groups.setdefault((r.continent_code, r.country_code), []).append(r)

    for (continent_code, country_code), group in groups.items():
        country_base = data_root / continent_code / country_code / f"_{country_code}_geofabrik_download_manifest"
        write_manifest(group, country_base)


def download_file(url: str, destination: Path, overwrite: bool = False, retries: int = 3):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not overwrite:
        print(f"  Already downloaded: {destination.name}")
        return destination

    for attempt in range(1, retries + 1):
        try:
            print(f"  Downloading: {url}")
            req = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=180) as response, open(destination, "wb") as out:
                total = response.headers.get("Content-Length")
                total = int(total) if total else None
                downloaded = 0
                last_print = time.time()

                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)

                    if time.time() - last_print > 5:
                        if total:
                            pct = downloaded / total * 100
                            print(f"    {downloaded / 1e6:.1f} MB / {total / 1e6:.1f} MB ({pct:.1f}%)")
                        else:
                            print(f"    {downloaded / 1e6:.1f} MB")
                        last_print = time.time()
            return destination
        except Exception as exc:
            print(f"  Download failed, attempt {attempt}/{retries}: {exc}")
            if attempt == retries:
                raise
            time.sleep(10)


def remove_existing_shapefile(folder: Path, stem: str = "gis_osm_roads_free_1"):
    for ext in [".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx"]:
        path = folder / f"{stem}{ext}"
        if path.exists():
            path.unlink()


def extract_roads_from_shp_zip(zip_path: Path, out_folder: Path):
    out_folder.mkdir(parents=True, exist_ok=True)
    road_files = []
    with zipfile.ZipFile(zip_path, "r") as z:
        for member in z.namelist():
            name = Path(member).name
            if name.lower().startswith("gis_osm_roads_free_1."):
                road_files.append(member)
        if not road_files:
            raise FileNotFoundError("No gis_osm_roads_free_1 shapefile found inside zip.")
        remove_existing_shapefile(out_folder)
        for member in road_files:
            target = out_folder / Path(member).name
            with z.open(member) as source, open(target, "wb") as dest:
                shutil.copyfileobj(source, dest)
    return out_folder / "gis_osm_roads_free_1.shp"


def list_gpkg_layers(gpkg_path: Path) -> list[str]:
    try:
        import pyogrio
        layers = pyogrio.list_layers(gpkg_path)
        return [str(row[0]) for row in layers]
    except Exception:
        pass

    try:
        import fiona
        return list(fiona.listlayers(gpkg_path))
    except Exception as exc:
        raise RuntimeError(f"Could not list GeoPackage layers. Error: {exc}")


def choose_roads_layer(layers: list[str]) -> str:
    exact = [layer for layer in layers if layer.lower() == "gis_osm_roads_free_1"]
    if exact:
        return exact[0]
    roads = [layer for layer in layers if "roads" in layer.lower()]
    if roads:
        roads_free = [layer for layer in roads if "free" in layer.lower()]
        return roads_free[0] if roads_free else roads[0]
    raise ValueError(f"Could not find a roads layer. Available layers: {layers}")


def extract_roads_from_gpkg_zip(zip_path: Path, out_folder: Path, temp_root: Path):
    import geopandas as gpd

    out_folder.mkdir(parents=True, exist_ok=True)
    temp_dir = temp_root / zip_path.stem.replace(".", "_")
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(temp_dir)

    gpkg_files = list(temp_dir.rglob("*.gpkg"))
    if not gpkg_files:
        raise FileNotFoundError("No .gpkg file found inside zip.")

    gpkg_path = gpkg_files[0]
    layers = list_gpkg_layers(gpkg_path)
    roads_layer = choose_roads_layer(layers)

    print(f"  Reading GeoPackage roads layer: {roads_layer}")
    roads = gpd.read_file(gpkg_path, layer=roads_layer)

    remove_existing_shapefile(out_folder)
    output_shp = out_folder / "gis_osm_roads_free_1.shp"
    roads.to_file(output_shp, driver="ESRI Shapefile")

    shutil.rmtree(temp_dir, ignore_errors=True)
    return output_shp


def remove_empty_parent_dirs(start_dir: Path, stop_dir: Path):
    """
    Remove empty parent directories up to, but not including, stop_dir.
    This keeps the main project structure but removes empty download/tmp folders.
    """
    start_dir = start_dir.resolve()
    stop_dir = stop_dir.resolve()

    current = start_dir
    while current != stop_dir and stop_dir in current.parents:
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def cleanup_download_artifacts(
    zip_path: Path | None,
    temp_dir: Path,
    data_root: Path,
    record: DownloadRecord,
):
    """
    Optional cleanup after a successful roads shapefile export.

    It removes:
    - the downloaded Geofabrik zip file
    - the temporary extraction folder for that country
    - empty parent folders under _downloads and _tmp

    It does NOT remove:
    - the final roads shapefile
    - country/region folders
    - manifest files
    """
    if zip_path is not None and zip_path.exists():
        zip_path.unlink()
        print(f"  Deleted downloaded zip: {zip_path}")

    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
        print(f"  Deleted temporary folder: {temp_dir}")

    downloads_root = data_root / "_downloads"
    tmp_root = data_root / "_tmp"

    remove_empty_parent_dirs(
        data_root / "_downloads" / record.continent_code / record.country_code,
        downloads_root,
    )
    remove_empty_parent_dirs(
        data_root / "_tmp" / record.continent_code / record.country_code,
        tmp_root,
    )


def process_download(
    record: DownloadRecord,
    data_root: Path,
    overwrite: bool = False,
    cleanup_downloads: bool = False,
) -> DownloadRecord:
    out_folder = Path(record.output_folder)
    out_shp = Path(record.output_roads_shp)
    downloads_dir = data_root / "_downloads" / record.continent_code / record.country_code
    temp_dir = data_root / "_tmp" / record.continent_code / record.country_code

    filename = Path(urlparse(record.download_url).path).name if record.download_url else ""
    zip_path = downloads_dir / filename if filename else None

    if out_shp.exists() and not overwrite:
        record.status = "READY"
        record.note = "roads_shapefile_already_exists"
        print(f"[{record.continent_code}/{record.country_code}/{record.region_code}] READY already exists")

        if cleanup_downloads:
            cleanup_download_artifacts(zip_path, temp_dir, data_root, record)

        return record

    if record.download_format not in {"shp_zip", "gpkg_zip"}:
        record.status = "FAILED"
        record.note = f"unsupported_download_format: {record.download_format}"
        return record

    if zip_path is None:
        record.status = "FAILED"
        record.note = "missing_download_url"
        return record

    print("=" * 100)
    print(f"[{record.continent_code}/{record.country_code}/{record.region_code}] {record.region_name}")
    print(f"Format: {record.download_format}")

    try:
        download_file(record.download_url, zip_path, overwrite=overwrite)
        if record.download_format == "shp_zip":
            shp = extract_roads_from_shp_zip(zip_path, out_folder)
        else:
            shp = extract_roads_from_gpkg_zip(zip_path, out_folder, temp_dir)
        record.status = "READY"
        record.note = f"roads_saved: {shp}"
        print(f"  Roads saved: {shp}")

        if cleanup_downloads:
            cleanup_download_artifacts(zip_path, temp_dir, data_root, record)

    except Exception as exc:
        record.status = "FAILED"
        record.note = str(exc)
        print(f"  FAILED: {exc}")

    return record


def parse_filter(values: list[str] | None) -> set[str] | None:
    if not values:
        return None
    return {v.strip().upper() for v in values if v.strip()}


def main():
    parser = argparse.ArgumentParser(description="Global Geofabrik crawler/downloader for OSM roads shapefiles.")
    parser.add_argument("--root-url", default="https://download.geofabrik.de/", help="Geofabrik root page URL")
    parser.add_argument("--scan-url", help="Optional specific continent or country page URL")
    parser.add_argument("--continent-code", help="Required when --scan-url is a continent or country page")
    parser.add_argument("--country-code", help="Use this when --scan-url is a country page")
    parser.add_argument("--project-dir", default=str(DEFAULT_PROJECT_DIR), help="Project root folder")
    parser.add_argument("--continents", nargs="*", help="Optional continent filters: NA SA EU AF AS OC AN CAM")
    parser.add_argument("--countries", nargs="*", help="Optional country-code filters, e.g. BRA ARG CHL")
    parser.add_argument("--regions", nargs="*", help="Optional region-code filters after discovery")
    parser.add_argument("--max-depth", type=int, default=5, help="Maximum sub-region depth inside a country")
    parser.add_argument("--scan-only", action="store_true", help="Only scan and write manifest; do not download")
    parser.add_argument("--download", action="store_true", help="Download and prepare roads shapefiles")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing downloads and roads shapefiles")
    parser.add_argument("--cleanup-downloads", action="store_true", help="Delete downloaded zip files and temporary extraction folders after roads are successfully saved")
    parser.add_argument("--include-parent-downloads", action="store_true", help="Also download parent regions even when sub-regions exist")
    parser.add_argument("--allow-large-run", action="store_true", help="Allow downloading many regions from root/continent scans")
    parser.add_argument("--limit", type=int, help="Limit number of records after discovery, useful for testing")
    args = parser.parse_args()

    project_dir = Path(args.project_dir)
    data_root = project_dir / "data" / "osm_regions"
    output_root = data_root

    continent_filters = parse_filter(args.continents)
    country_filters = parse_filter(args.countries)
    region_filters = parse_filter(args.regions)

    prefer_leaf_regions = not args.include_parent_downloads

    print("=" * 100)
    print("VIACROP GEOSPATIAL INTELLIGENCE PLATFORM - STEP 0")
    print("Geofabrik world crawler + OSM roads downloader")
    print("=" * 100)
    print(f"Project dir: {project_dir}")
    print(f"Data root:   {data_root}")
    print()

    if args.scan_url and args.country_code:
        if not args.continent_code:
            raise ValueError("Use --continent-code with --country-code when scanning a country page.")
        records = discover_from_country(
            country_url=args.scan_url,
            continent_code=args.continent_code.upper(),
            country_code=args.country_code.upper(),
            output_root=output_root,
            max_depth=args.max_depth,
            prefer_leaf_regions=prefer_leaf_regions,
            include_parent_downloads=args.include_parent_downloads,
        )
    elif args.scan_url and args.continent_code:
        records = discover_from_continent(
            continent_url=args.scan_url,
            continent_code=args.continent_code.upper(),
            continent_name=args.continent_code.upper(),
            output_root=output_root,
            max_depth=args.max_depth,
            prefer_leaf_regions=prefer_leaf_regions,
            include_parent_downloads=args.include_parent_downloads,
            country_filters=country_filters,
        )
    else:
        records = discover_from_root(
            root_url=args.root_url,
            output_root=output_root,
            max_depth=args.max_depth,
            prefer_leaf_regions=prefer_leaf_regions,
            include_parent_downloads=args.include_parent_downloads,
            continent_filters=continent_filters,
            country_filters=country_filters,
        )

    if region_filters:
        records = [r for r in records if r.region_code.upper() in region_filters]

    if args.limit is not None:
        records = records[: args.limit]

    records = sorted(records, key=lambda r: (r.continent_code, r.country_code, r.region_code))

    print()
    print(f"Download records discovered: {len(records)}")
    for r in records:
        print(f"  {r.continent_code:<3} {r.country_code:<5} {r.region_code:<6} {r.region_name:<45} {r.download_format:<8} review={r.needs_review}")

    write_manifests(records, data_root)

    if args.scan_only or not args.download:
        print("\nScan complete. No downloads were started.")
        print("Review the manifest first. Then run again with --download.")
        return

    if len(records) > 40 and not args.allow_large_run:
        print("\nLarge download blocked for safety.")
        print(f"Records discovered: {len(records)}")
        print("Use filters such as --continents SA or --countries BRA, or add --allow-large-run if you really want to download all.")
        sys.exit(2)

    updated: list[DownloadRecord] = []
    for i, record in enumerate(records, start=1):
        print(f"\nProcessing {i}/{len(records)}")
        updated.append(
            process_download(
                record,
                data_root,
                overwrite=args.overwrite,
                cleanup_downloads=args.cleanup_downloads,
            )
        )
        write_manifests(updated + records[len(updated):], data_root)

    ready = [r.region_code for r in updated if r.status == "READY"]
    failed = [r.region_code for r in updated if r.status == "FAILED"]

    print("\n" + "=" * 100)
    print("STEP 0 FINISHED")
    print("=" * 100)
    print(f"READY:  {ready}")
    print(f"FAILED: {failed}")
    print(f"Master manifest: {data_root / '_manifests' / '_GLOBAL_geofabrik_download_manifest.xlsx'}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
