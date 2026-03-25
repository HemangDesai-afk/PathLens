#!/usr/bin/env python3
"""
GraphBuilder Pipeline for Multiple Cities

Downloads satellite images, runs Sat2Graph inference, and builds OSM-compatible graphs
for Bengaluru, Chandigarh, and Navi Mumbai.

Output structure per city:
    data/cities/{city}/
        ├── raw/
        │   └── satellite_images/    # Downloaded satellite tiles
        ├── satellite_graph/
        │   ├── tile_graphs/         # Individual tile graph pickles
        │   └── visualizations/      # PNG visualizations
        └── osm/
            ├── graph.graphml        # Final merged graph
            ├── nodes.parquet
            └── edges.parquet

Usage:
    python run_graphbuilder_all_cities.py
    python run_graphbuilder_all_cities.py --skip-download
    python run_graphbuilder_all_cities.py --city bangalore
"""

import os
import sys
import argparse
import subprocess
import shutil
import platform
from pathlib import Path
from typing import Dict, List, Tuple

# ============================================================================
# CITY CONFIGURATIONS - EDIT THESE COORDINATES
# Format: (north_lat, south_lat, east_lon, west_lon) OR (NW_lat, SE_lat, SE_lon, NW_lon)
# ============================================================================

CITIES: Dict[str, Dict] = {
    "kolkata": {
        "display_name": "Kolkata, India",
        # Bounding box: NW corner (top-left) to SE corner (bottom-right)
        # EDIT THESE VALUES if needed 
        "bbox": {
            "north": 22.557273,   # Top latitude (NW lat)
            "south": 22.477938,   # Bottom latitude (SE lat)
            "east": 88.417323,    # Right longitude (SE lon)
            "west": 88.301332,    # Left longitude (NW lon)
        }
    },
    "chennai": {
        "display_name": "Chennai, India",
        # EDIT THESE VALUES if needed   

        "bbox": {
            "north": 13.192431,   # Top latitude
            "south": 12.956009,   # Bottom latitude
            "east": 80.260918,    # Right longitude
            "west": 80.141322,    # Left longitude
        }
    },
}

# ============================================================================
# PATHS (Script is now in GraphBuilder/)
# ============================================================================

SCRIPT_DIR = Path(__file__).resolve().parent  # GraphBuilder/
PROJECT_ROOT = SCRIPT_DIR.parent              # PathLens/
GRAPH_BUILDER_DIR = SCRIPT_DIR                # GraphBuilder/
DATA_DIR = PROJECT_ROOT / "data_sat"
CITIES_DIR = DATA_DIR / "cities"

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def log(msg: str, level: str = "INFO"):
    """Print a log message with level prefix."""
    prefix = {
        "INFO": "[INFO]",
        "SUCCESS": "[✓]",
        "ERROR": "[ERROR]",
        "STEP": "\n" + "=" * 60 + "\n",
    }.get(level, "[INFO]")
    
    if level == "STEP":
        print(f"{prefix}{msg}\n{'=' * 60}")
    else:
        print(f"{prefix} {msg}", flush=True)


def get_python_executable(venv_path: Path) -> Path:
    """Get Python executable for a virtual environment."""
    if platform.system() == "Windows":
        return venv_path / "Scripts" / "python.exe"
    return venv_path / "bin" / "python"


def run_command(cmd: List[str], cwd: Path = None, description: str = "") -> int:
    """Run a command and return exit code."""
    if description:
        log(f"Running: {description}")
    
    log(f"Command: {' '.join(str(c) for c in cmd)}")
    
    try:
        result = subprocess.run(cmd, cwd=cwd, check=True)
        return result.returncode
    except subprocess.CalledProcessError as e:
        log(f"Command failed with exit code {e.returncode}", "ERROR")
        raise


def create_city_directories(city_slug: str) -> Dict[str, Path]:
    """Create directory structure for a city and return paths."""
    city_dir = CITIES_DIR / city_slug
    
    paths = {
        "root": city_dir,
        "raw": city_dir / "raw",
        "satellite_images": city_dir / "raw" / "satellite_images",
        "satellite_graph": city_dir / "satellite_graph",
        "tile_graphs": city_dir / "satellite_graph" / "tile_graphs",
        "visualizations": city_dir / "satellite_graph" / "visualizations",
        "osm": city_dir / "raw" / "osm",
    }
    
    for name, path in paths.items():
        path.mkdir(parents=True, exist_ok=True)
        log(f"Created: {path}")
    
    return paths


# ============================================================================
# PIPELINE STEPS
# ============================================================================

def step_download_images(city_slug: str, bbox: Dict, paths: Dict) -> bool:
    """Download satellite images for a city."""
    log(f"STEP 1: Downloading satellite images for {city_slug}", "STEP")
    
    download_script = GRAPH_BUILDER_DIR / "downloader" / "download_batch.py"
    if not download_script.exists():
        # Try alternative script
        download_script = GRAPH_BUILDER_DIR / "downloader" / "main.py"
    
    if not download_script.exists():
        log(f"Download script not found in {GRAPH_BUILDER_DIR / 'downloader'}", "ERROR")
        return False
    
    # Build bbox args: north, south, east, west
    bbox_args = [
        str(bbox["north"]),
        str(bbox["south"]),
        str(bbox["east"]),
        str(bbox["west"]),
    ]
    
    cmd = [
        sys.executable,
        str(download_script),
        "--bbox", *bbox_args,
        "--output-dir", str(paths["satellite_images"]),
        "--zoom", "17",
    ]
    
    try:
        run_command(cmd, cwd=GRAPH_BUILDER_DIR, description="Image downloader")
        log(f"Images downloaded to {paths['satellite_images']}", "SUCCESS")
        return True
    except Exception as e:
        log(f"Download failed: {e}", "ERROR")
        return False


def step_run_inference(city_slug: str, paths: Dict) -> bool:
    """Run Sat2Graph inference on downloaded images."""
    log(f"STEP 2: Running Sat2Graph inference for {city_slug}", "STEP")
    
    # Find venvg or venv37 for inference
    venv_candidates = [
        GRAPH_BUILDER_DIR / "venvg",
        GRAPH_BUILDER_DIR / "venv37",
        GRAPH_BUILDER_DIR / "venv",
    ]
    
    inference_venv = None
    for v in venv_candidates:
        if v.exists():
            inference_venv = v
            break
    
    if not inference_venv:
        log("No inference venv found (venvg/venv37). Skipping inference.", "ERROR")
        return False
    
    python_exe = get_python_executable(inference_venv)
    if not python_exe.exists():
        log(f"Python executable not found: {python_exe}", "ERROR")
        return False
    
    log(f"Using inference Python: {python_exe}")
    
    inference_script = GRAPH_BUILDER_DIR / "run_custom_inference.py"
    if not inference_script.exists():
        log(f"Inference script not found: {inference_script}", "ERROR")
        return False
    
    cmd = [
        str(python_exe),
        str(inference_script),
        "--input-dir", str(paths["satellite_images"]),
        "--output-dir", str(paths["tile_graphs"]),
    ]
    
    try:
        run_command(cmd, cwd=GRAPH_BUILDER_DIR, description="Sat2Graph inference")
        
        # Move visualizations
        for png in paths["tile_graphs"].glob("*.png"):
            shutil.move(str(png), str(paths["visualizations"] / png.name))
        
        log(f"Inference complete. Outputs in {paths['tile_graphs']}", "SUCCESS")
        return True
    except Exception as e:
        log(f"Inference failed: {e}", "ERROR")
        return False


def step_build_graph(city_slug: str, paths: Dict) -> bool:
    """Build OSM-compatible graph from tile pickles."""
    log(f"STEP 3: Building merged graph for {city_slug}", "STEP")
    
    # Use main project venv
    main_venv = PROJECT_ROOT / "venv"
    python_exe = get_python_executable(main_venv)
    
    if not python_exe.exists():
        log(f"Main venv Python not found: {python_exe}", "ERROR")
        return False
    
    build_script = GRAPH_BUILDER_DIR / "build_satellite_graph.py"
    if not build_script.exists():
        log(f"Build script not found: {build_script}", "ERROR")
        return False
    
    metadata_file = paths["satellite_images"] / "metadata.json"
    
    cmd = [
        str(python_exe),
        str(build_script),
        "--input-dir", str(paths["tile_graphs"]),
        "--metadata", str(metadata_file),
        "--output-dir", str(paths["osm"]),
    ]
    
    try:
        run_command(cmd, cwd=GRAPH_BUILDER_DIR, description="Graph builder")
        log(f"Graph built successfully. Output in {paths['osm']}", "SUCCESS")
        return True
    except Exception as e:
        log(f"Graph build failed: {e}", "ERROR")
        return False


def process_city(city_slug: str, config: Dict, skip_download: bool = False, skip_inference: bool = False) -> bool:
    """Process a single city through the entire pipeline."""
    log(f"Processing {config['display_name']} ({city_slug})", "STEP")
    
    # Create directories
    paths = create_city_directories(city_slug)
    
    # Step 1: Download
    if not skip_download:
        if not step_download_images(city_slug, config["bbox"], paths):
            return False
    else:
        log("Skipping download (using existing images)")
    
    # Step 2: Inference
    if not skip_inference:
        if not step_run_inference(city_slug, paths):
            return False
    else:
        log("Skipping inference (using existing tile graphs)")
    
    # Step 3: Build
    if not step_build_graph(city_slug, paths):
        return False
    
    log(f"City {city_slug} processed successfully!", "SUCCESS")
    return True


# ============================================================================
# MAIN
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Run GraphBuilder pipeline for multiple cities",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    
    parser.add_argument(
        "--city",
        type=str,
        choices=list(CITIES.keys()) + ["all"],
        default="all",
        help="City to process (default: all)",
    )
    
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip image download step",
    )
    
    parser.add_argument(
        "--skip-inference",
        action="store_true",
        help="Skip inference step",
    )
    
    parser.add_argument(
        "--list-cities",
        action="store_true",
        help="List configured cities and exit",
    )
    
    args = parser.parse_args()
    
    if args.list_cities:
        print("\nConfigured cities:")
        for slug, config in CITIES.items():
            bbox = config["bbox"]
            print(f"\n  {slug}:")
            print(f"    Display: {config['display_name']}")
            print(f"    BBox: N={bbox['north']}, S={bbox['south']}, E={bbox['east']}, W={bbox['west']}")
        return
    
    log("GraphBuilder Multi-City Pipeline", "STEP")
    log(f"Project root: {PROJECT_ROOT}")
    log(f"GraphBuilder: {GRAPH_BUILDER_DIR}")
    log(f"Data dir: {DATA_DIR}")
    
    # Determine which cities to process
    if args.city == "all":
        cities_to_process = list(CITIES.items())
    else:
        cities_to_process = [(args.city, CITIES[args.city])]
    
    # Process each city
    results = {}
    for city_slug, config in cities_to_process:
        success = process_city(
            city_slug,
            config,
            skip_download=args.skip_download,
            skip_inference=args.skip_inference,
        )
        results[city_slug] = success
    
    # Print summary
    log("PIPELINE SUMMARY", "STEP")
    for city_slug, success in results.items():
        status = "SUCCESS" if success else "FAILED"
        log(f"{city_slug}: {status}")
    
    failed = [c for c, s in results.items() if not s]
    if failed:
        log(f"{len(failed)} cities failed", "ERROR")
        sys.exit(1)
    else:
        log("All cities processed successfully!", "SUCCESS")


if __name__ == "__main__":
    main()
