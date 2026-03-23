# PathLens Project File Mapping

This document provides a map of the current project structure and key data flows after the repository cleanup and migration to `uv`.

---

## 🏗️ Project Architecture

The project is organized into a modular structure with a clear separation between the data pipeline, optimization logic, backend API, and frontend.

```bash
PathLens/
├── backend/               # FastAPI backend
├── frontend/              # Next.js frontend
├── data-pipeline/         # OSM collection & scoring
├── optimization-pipeline/ # GA + MILP + PNMLR logic
├── GraphBuilder/          # [DELETED] Satellite extraction (replaced by OSM)
├── data/                  # Core datasets (City-specific)
├── models/                # Trained model weights (PNMLR)
├── docs/                  # Project documentation & papers
└── configs/               # Global & city-specific YAML configs
```

---

## 📊 Directory & File Mapping

### data-pipeline/
| File | Description | Key Data / Dependency |
|------|-------------|-----------------------|
| `run_pipeline.py` | Orchestrates OSM collection and baseline scoring | `configs/base.yaml` |
| `collect_osm_data.py` | Downloads raw street networks and POIs | `OSMnx`, `data/raw/osm/` |
| `build_graph.py` | Constructs the accessibility graph | `data/processed/graph.graphml` |
| `compute_scores.py` | Calculates baseline accessibility & walkability | `data/analysis/baseline_*` |
| `markov_mobility.py` | **[NEW]** Computes Markov steady-state demand | `h3-py`, `scipy.sparse` |

### optimization-pipeline/
| File | Description | Key Data / Dependency |
|------|-------------|-----------------------|
| `run_optimization.py` | Entry point for GA-based placement | `configs/base.yaml` |
| `hybrid_ga.py` | Core Genetic Algorithm logic | `data/analysis/best_candidate.json` |
| `hybrid_milp_refiner.py`| Local constraint optimization (PuLP/CBC) | `data/analysis/milp_refinement.json` |
| `pnmlr_model.py` | Neural utility model for equity | `models/pnmlr_model.pkl` |
| `run_optimized_scoring.py`| Re-scores the city with new placements | `data/analysis/optimized_*` |

### backend/
| File | Description | Key Data / Dependency |
|------|-------------|-----------------------|
| `main.py` | FastAPI application serving the dashboard | `city_paths.py` |
| `start_server.sh` | Bash script to run server via `uv` | `uv run uvicorn` |

### data/cities/{city_name}/
| Directory | Description |
|-----------|-------------|
| `baseline/` | Existing city state (nodes, metrics, Markov demand) |
| `optimized/` | Results for different optimization modes (ga_only, etc.) |
| `processed/` | Master GraphML network and node Parquet files |
| `raw/` | Original OSM/GeoJSON data collections |

---

## 🛠️ Management & Documentation

- **`pyproject.toml` / `uv.lock`**: Managed via `uv`. Defines the Python 3.11 environment.
- **`city_paths.py`**: Central source of truth for all data path resolution in Python.
- **`run_pathlens.py`**: Master orchestrator script for end-to-end city processing.
- **`docs/drafts/`**: Project paper drafts and LaTeX sources.
- **`docs/research/`**: Reference research papers and PDF archives.
- **`OPTIMIZATION_IMPLEMENTATION.md`**: Detailed technical guide for the optimization engine.

---
*Last updated: March 2026*
