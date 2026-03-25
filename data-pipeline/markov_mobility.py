#!/usr/bin/env python3
"""
Markov Mobility Model for PathLens.

Computes a stationary distribution π over road network nodes (aggregated to
H3 hexagons) using a Markov Chain with teleportation damping.  Then derives
demand_shift = π / (accessibility + ε) to identify underserved high-traffic
zones.

Outputs:
    markov_hex_demand.csv   – per-hex stationary probability & demand shift
    markov_summary.json     – convergence stats, top demand hexes
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict

import h3
import networkx as nx
import numpy as np
import pandas as pd
import yaml

# Project imports
sys.path.insert(0, str(Path(__file__).parent.parent))
from city_paths import CityDataManager


# ---------------------------------------------------------------------------
# Core computation
# ---------------------------------------------------------------------------


def build_hex_transition_matrix(
    G: nx.MultiDiGraph,
    nodes_gdf: pd.DataFrame,
    h3_resolution: int,
    self_loop_weight: float = 2.0,
) -> tuple[np.ndarray, list[str]]:
    """Build a hex-level transition matrix from the road network graph.

    Steps:
        1. Assign each graph node to an H3 hex.
        2. For every edge (u, v) compute weight = 1 / max(length, 1).
        3. Aggregate weights into a hex-to-hex adjacency matrix.
        4. Add self-loops proportional to outgoing weight.
        5. Row-normalise to get the transition matrix P.

    Returns:
        P            – (n_hex × n_hex) row-stochastic matrix
        hex_labels   – ordered list of H3 hex ids
    """
    # 1 – node → hex mapping
    node_hex: Dict[int, str] = {}
    for node_id, data in G.nodes(data=True):
        lat = data.get("y", data.get("lat", 0))
        lon = data.get("x", data.get("lon", 0))
        # Handle projected coords (UTM) – values > 180 indicate meters
        if abs(lon) > 180 or abs(lat) > 180:
            # Skip precise conversion; use nodes_gdf if available
            if node_id in nodes_gdf.index:
                row = nodes_gdf.loc[node_id]
                if "lat" in row and "lon" in row:
                    lat, lon = float(row["lat"]), float(row["lon"])
                elif "y" in row and "x" in row:
                    lat, lon = float(row["y"]), float(row["x"])
                    if abs(lon) > 180:
                        continue
        try:
            node_hex[node_id] = h3.geo_to_h3(lat, lon, h3_resolution)
        except Exception:
            continue

    hex_set = sorted(set(node_hex.values()))
    hex_idx = {h: i for i, h in enumerate(hex_set)}
    n = len(hex_set)
    if n == 0:
        raise ValueError("No valid H3 hexagons could be created from the graph nodes.")

    # 2 & 3 – aggregate edge weights
    A = np.zeros((n, n), dtype=np.float64)
    for u, v, data in G.edges(data=True):
        hu = node_hex.get(u)
        hv = node_hex.get(v)
        if hu is None or hv is None:
            continue
        length = max(float(data.get("length", 1)), 1.0)
        w = 1.0 / length
        i, j = hex_idx[hu], hex_idx[hv]
        A[i, j] += w

    # 4 – self-loops
    row_sums = A.sum(axis=1)
    for i in range(n):
        A[i, i] += row_sums[i] * self_loop_weight

    # 5 – row-normalise
    row_sums = A.sum(axis=1, keepdims=True)
    row_sums[row_sums == 0] = 1.0
    P = A / row_sums

    return P, hex_set


def power_iteration(
    P: np.ndarray,
    damping: float = 0.05,
    max_iter: int = 500,
    tol: float = 1e-10,
) -> tuple[np.ndarray, int, bool]:
    """Compute stationary distribution via power iteration with teleportation.

    π_{t+1} = (1 - α) · P^T · π_t + (α / n) · 1

    Returns:
        pi         – stationary distribution vector (sums to 1)
        iterations – number of iterations taken
        converged  – whether converged within tol
    """
    n = P.shape[0]
    pi = np.ones(n, dtype=np.float64) / n
    teleport = np.ones(n, dtype=np.float64) * (damping / n)
    PT = P.T.copy()

    for it in range(1, max_iter + 1):
        pi_new = (1.0 - damping) * PT.dot(pi) + teleport
        pi_new /= pi_new.sum()  # safety normalisation
        diff = np.abs(pi_new - pi).max()
        pi = pi_new
        if diff < tol:
            return pi, it, True

    return pi, max_iter, False


def compute_demand_shift(
    pi: np.ndarray,
    hex_labels: list[str],
    accessibility_by_hex: Dict[str, float],
    epsilon: float = 1e-6,
) -> pd.DataFrame:
    """Compute demand_shift = π / (accessibility + ε), normalised to [0, 1]."""
    records = []
    for i, h in enumerate(hex_labels):
        acc = accessibility_by_hex.get(h, 0.0)
        shift = pi[i] / (acc + epsilon)
        records.append(
            {
                "h3": h,
                "stationary_prob": float(pi[i]),
                "accessibility": float(acc),
                "demand_shift_raw": float(shift),
            }
        )

    df = pd.DataFrame(records)

    # Normalise demand_shift to [0, 1]
    raw = df["demand_shift_raw"]
    mn, mx = raw.min(), raw.max()
    if mx > mn:
        df["demand_shift"] = (raw - mn) / (mx - mn)
    else:
        df["demand_shift"] = 0.0

    return df


# ---------------------------------------------------------------------------
# Hex-level accessibility aggregation helper
# ---------------------------------------------------------------------------

def aggregate_accessibility_to_hex(
    nodes_path: Path,
    h3_resolution: int,
) -> Dict[str, float]:
    """Read baseline nodes, assign H3 hex, return mean accessibility per hex."""
    if nodes_path.suffix == ".parquet":
        df = pd.read_parquet(nodes_path)
    else:
        df = pd.read_csv(nodes_path)

    if "accessibility_score" not in df.columns:
        return {}

    # Need lat/lon – try several column combos
    lat_col, lon_col = None, None
    for lat_c, lon_c in [("lat", "lon"), ("y", "x")]:
        if lat_c in df.columns and lon_c in df.columns:
            lat_col, lon_col = lat_c, lon_c
            break

    if lat_col is None:
        return {}

    hex_acc: Dict[str, list] = {}
    for _, row in df.iterrows():
        lat, lon = float(row[lat_col]), float(row[lon_col])
        if abs(lon) > 180 or abs(lat) > 90:
            continue
        try:
            h = h3.geo_to_h3(lat, lon, h3_resolution)
        except Exception:
            continue
        hex_acc.setdefault(h, []).append(float(row["accessibility_score"]))

    return {h: np.mean(vals) for h, vals in hex_acc.items()}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

import osmnx as ox

def main():
    parser = argparse.ArgumentParser(description="Markov Mobility Model for PathLens")
    parser.add_argument("--city", required=True, help="City name (e.g. bangalore)")
    parser.add_argument("--type", default="baseline", choices=["baseline", "optimized"],
                        help="Score type to use for accessibility lookup")
    args = parser.parse_args()

    project_root = Path(__file__).parent.parent
    cdm = CityDataManager(args.city, project_root=project_root)
    cfg = cdm.load_config()
    markov_cfg = cfg.get("markov_model", {})

    damping = float(markov_cfg.get("damping", 0.05))
    self_loop_weight = float(markov_cfg.get("self_loop_weight", 2.0))
    max_iter = int(markov_cfg.get("max_iter", 500))
    tolerance = float(markov_cfg.get("tolerance", 1e-10))
    h3_res = int(markov_cfg.get("h3_resolution", cfg.get("h3", {}).get("resolution", 8)))

    # 1 – Load graph
    graph_path = cdm.processed_graph
    if not graph_path.exists():
        print(f"ERROR: Graph not found at {graph_path}")
        sys.exit(1)

    print(f"Loading graph from {graph_path}...")
    G = ox.load_graphml(graph_path)
    print(f"Graph loaded: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")

    # Load node GeoDataFrame for coordinate fallback
    nodes_gdf_result = ox.graph_to_gdfs(G, nodes=True, edges=False)
    if isinstance(nodes_gdf_result, tuple):
        nodes_gdf = nodes_gdf_result[0]
    else:
        nodes_gdf = nodes_gdf_result

    # Add lat/lon if needed
    if "lat" not in nodes_gdf.columns or "lon" not in nodes_gdf.columns:
        if nodes_gdf.crs is not None and nodes_gdf.crs.to_epsg() != 4326:
            nodes_wgs = nodes_gdf.to_crs(epsg=4326)
            nodes_gdf["lon"] = nodes_wgs.geometry.x
            nodes_gdf["lat"] = nodes_wgs.geometry.y
        else:
            nodes_gdf["lon"] = nodes_gdf.geometry.x
            nodes_gdf["lat"] = nodes_gdf.geometry.y

    # 2 – Build transition matrix
    print(f"Building hex transition matrix (H3 res={h3_res}, self_loop={self_loop_weight})...")
    P, hex_labels = build_hex_transition_matrix(G, nodes_gdf, h3_res, self_loop_weight)
    print(f"Transition matrix: {P.shape[0]} hexagons")

    # 3 – Power iteration
    print(f"Running power iteration (damping={damping}, max_iter={max_iter})...")
    pi, iterations, converged = power_iteration(P, damping, max_iter, tolerance)
    status = "CONVERGED" if converged else "DID NOT CONVERGE"
    print(f"  {status} in {iterations} iterations")
    print(f"  π range: [{pi.min():.8f}, {pi.max():.8f}], entropy: {-np.sum(pi * np.log(pi + 1e-30)):.4f}")

    # 4 – Load accessibility and compute demand shift
    nodes_path = cdm.baseline_nodes
    if not nodes_path.exists():
        # Try CSV fallback
        nodes_path = cdm.baseline_nodes_csv
    if not nodes_path.exists():
        print(f"WARNING: Baseline nodes not found at {nodes_path}. Using zero accessibility.")
        accessibility = {}
    else:
        print(f"Loading accessibility scores from {nodes_path}...")
        accessibility = aggregate_accessibility_to_hex(nodes_path, h3_res)
        print(f"  Aggregated accessibility for {len(accessibility)} hexagons")

    df = compute_demand_shift(pi, hex_labels, accessibility)

    # 5 – Save outputs
    out_dir = cdm.baseline_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "markov_hex_demand.csv"
    df.to_csv(csv_path, index=False)
    print(f"Saved hex demand to {csv_path} ({len(df)} rows)")

    # Summary JSON
    top_demand = df.nlargest(10, "demand_shift")[["h3", "stationary_prob", "demand_shift"]].to_dict("records")
    summary = {
        "converged": converged,
        "iterations": iterations,
        "n_hexagons": len(hex_labels),
        "damping": damping,
        "self_loop_weight": self_loop_weight,
        "entropy": float(-np.sum(pi * np.log(pi + 1e-30))),
        "mean_stationary_prob": float(pi.mean()),
        "max_stationary_prob": float(pi.max()),
        "mean_demand_shift": float(df["demand_shift"].mean()),
        "max_demand_shift": float(df["demand_shift"].max()),
        "std_demand_shift": float(df["demand_shift"].std()),
        "top_demand_hexes": top_demand,
    }

    summary_path = out_dir / "markov_summary.json"
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Saved summary to {summary_path}")

    print("\nMarkov Mobility computation complete.")


if __name__ == "__main__":
    main()
