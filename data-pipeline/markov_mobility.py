#!/usr/bin/env python3
"""
Markov Chain Mobility Model for PathLens.

Models how people move across H3 hexagon regions using a discrete-time
Markov chain derived from the street network graph.

States:
    Each H3 hexagon region is a state in the chain.

Transition Matrix:
    P[i,j] = probability of moving from region i to region j.
    Derived from the number and weight of road edges crossing between
    hexagons, normalized per row so each row sums to 1.

    Raw flow:  w[i,j] = sum of 1/length for each edge from hex i to hex j
    Self-loop: w[i,i] = self_loop_weight * sum(w[i,:])
    Normalize: P[i,j] = w[i,j] / sum(w[i,:])

Outputs:
    - Stationary distribution pi: long-run fraction of demand per hexagon
    - Demand shift scores per node: ratio of predicted vs current accessibility
    - Transition matrix and convergence diagnostics
"""
import argparse
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import geopandas as gpd
import h3
import networkx as nx
import numpy as np
import pandas as pd
import yaml
from tqdm import tqdm

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def load_config(config_path: Path) -> Dict:
    if not config_path.exists():
        raise FileNotFoundError(f"Config not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def assign_nodes_to_hexagons(
    nodes_gdf: gpd.GeoDataFrame, h3_res: int
) -> pd.Series:
    """Assign each graph node to an H3 hexagon. Returns a Series indexed by node id."""
    if nodes_gdf.crs is not None and nodes_gdf.crs.to_epsg() != 4326:
        nodes_latlon = nodes_gdf.to_crs(epsg=4326)
    else:
        nodes_latlon = nodes_gdf
    h3_indexes = [
        h3.geo_to_h3(pt.y, pt.x, h3_res) for pt in nodes_latlon.geometry
    ]
    return pd.Series(h3_indexes, index=nodes_gdf.index, name="h3_index")


def build_transition_matrix(
    G: nx.MultiDiGraph,
    node_to_hex: pd.Series,
    self_loop_weight: float = 2.0,
    damping: float = 0.0,
) -> Tuple[np.ndarray, List[str]]:
    """
    Build a row-stochastic transition matrix over H3 hexagons from the road
    network.

    Parameters
    ----------
    G : networkx graph with 'length' edge attribute
    node_to_hex : mapping from graph node id -> H3 hex string
    self_loop_weight : multiplier for the self-loop (staying in the same hex).
        Higher values make the chain "stickier" — people tend to stay local.
    damping : teleportation probability (like PageRank damping).
        0 = pure network transitions; 0.15 = 15% chance of jumping to any hex
        uniformly at random.  Guarantees ergodicity.

    Returns
    -------
    P : (n_hex, n_hex) row-stochastic numpy array
    hex_labels : ordered list of H3 hex strings corresponding to matrix rows/cols
    """
    hex_labels = sorted(node_to_hex.unique())
    hex_to_idx = {h: i for i, h in enumerate(hex_labels)}
    n = len(hex_labels)
    W = np.zeros((n, n), dtype=np.float64)

    for u, v, data in tqdm(
        G.edges(data=True), desc="Building transition flows", unit="edge"
    ):
        h_u = node_to_hex.get(u)
        h_v = node_to_hex.get(v)
        if h_u is None or h_v is None:
            continue
        length = float(data.get("length", 1.0))
        if length <= 0:
            length = 1.0
        flow = 1.0 / length  # shorter edges -> higher transition flow
        i, j = hex_to_idx[h_u], hex_to_idx[h_v]
        W[i, j] += flow

    # Add self-loops: staying in the same hex is common
    for i in range(n):
        outgoing = W[i, :].sum()
        W[i, i] += self_loop_weight * max(outgoing, 1e-12)

    # Row-normalize to get transition probabilities
    row_sums = W.sum(axis=1, keepdims=True)
    row_sums[row_sums == 0] = 1.0  # avoid division by zero for isolated hexes
    P = W / row_sums

    # Apply damping / teleportation for ergodicity
    if damping > 0:
        P = (1.0 - damping) * P + (damping / n) * np.ones_like(P)

    return P, hex_labels


def compute_stationary_distribution(
    P: np.ndarray,
    max_iter: int = 500,
    tol: float = 1e-10,
) -> Tuple[np.ndarray, int, float]:
    """
    Compute the stationary distribution pi such that pi @ P = pi.

    Uses the power method: start with uniform distribution and repeatedly
    multiply by P until convergence.

    Returns
    -------
    pi : stationary distribution vector (sums to 1)
    iterations : number of iterations taken
    residual : final L1 residual
    """
    n = P.shape[0]
    pi = np.ones(n) / n
    residual = float("inf")

    for iteration in range(1, max_iter + 1):
        pi_next = pi @ P
        residual = np.abs(pi_next - pi).sum()
        pi = pi_next
        if residual < tol:
            logger.info(
                "Stationary distribution converged at iteration %d (residual=%.2e)",
                iteration,
                residual,
            )
            return pi, iteration, residual

    logger.warning(
        "Power method did not converge in %d iterations (residual=%.2e)",
        max_iter,
        residual,
    )
    return pi, max_iter, residual


def compute_demand_shift(
    pi: np.ndarray,
    hex_labels: List[str],
    nodes_gdf: gpd.GeoDataFrame,
    node_to_hex: pd.Series,
    accessibility_col: str = "accessibility_score",
) -> pd.DataFrame:
    """
    Compute per-hexagon demand shift: predicted demand (from stationary
    distribution) relative to current accessibility supply.

    A high demand_shift_ratio means the Markov model predicts more traffic
    in that region than the current amenity coverage supports -> candidate
    for new facilities.

    Returns a DataFrame indexed by H3 hex with columns:
        - stationary_prob: pi value
        - mean_accessibility: average current accessibility in the hex
        - demand_shift_ratio: pi / (mean_accessibility + epsilon)
    """
    pi_series = pd.Series(pi, index=hex_labels, name="stationary_prob")
    hex_groups = node_to_hex.to_frame("h3_index").join(
        nodes_gdf[[accessibility_col]]
    )
    mean_acc = (
        hex_groups.groupby("h3_index")[accessibility_col]
        .mean()
        .rename("mean_accessibility")
    )

    df = pd.DataFrame(pi_series).join(mean_acc, how="left")
    df["mean_accessibility"] = df["mean_accessibility"].fillna(0.0)
    # demand_shift_ratio: high stationary prob + low accessibility = high ratio
    epsilon = 1e-8
    df["demand_shift_ratio"] = df["stationary_prob"] / (
        df["mean_accessibility"] + epsilon
    )

    # Normalize demand_shift_ratio to [0, 1] for downstream composability
    dsr = df["demand_shift_ratio"]
    dsr_min, dsr_max = dsr.min(), dsr.max()
    if dsr_max > dsr_min:
        df["demand_shift_score"] = (dsr - dsr_min) / (dsr_max - dsr_min)
    else:
        df["demand_shift_score"] = 0.0

    return df


def propagate_to_nodes(
    hex_demand: pd.DataFrame,
    node_to_hex: pd.Series,
    columns: Optional[List[str]] = None,
) -> pd.DataFrame:
    """Map hex-level Markov metrics back to individual graph nodes."""
    if columns is None:
        columns = [
            "stationary_prob",
            "demand_shift_ratio",
            "demand_shift_score",
        ]
    mapping = hex_demand[columns]
    node_df = node_to_hex.to_frame("h3_index").join(mapping, on="h3_index")
    return node_df[columns]


def run_markov_model(
    graph_path: Path,
    nodes_scores_path: Path,
    config_path: Path,
    out_dir: Path,
    output_prefix: str = "",
) -> Dict:
    """
    End-to-end Markov mobility analysis.

    Parameters
    ----------
    graph_path : path to graph.graphml
    nodes_scores_path : path to nodes_with_scores.parquet (must have accessibility_score)
    config_path : path to config.yaml
    out_dir : directory for output artifacts
    output_prefix : filename prefix (e.g. "baseline" or "optimized")

    Returns
    -------
    summary dict with key metrics
    """
    config = load_config(config_path)
    markov_cfg = config.get("markov", {})
    h3_res = config.get("h3", {}).get("resolution", 8)
    self_loop_weight = float(markov_cfg.get("self_loop_weight", 2.0))
    damping = float(markov_cfg.get("damping", 0.05))
    max_iter = int(markov_cfg.get("max_iter", 500))
    tol = float(markov_cfg.get("convergence_tol", 1e-10))

    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = output_prefix.strip()
    if prefix and not prefix.endswith("_"):
        prefix = f"{prefix}_"

    # --- Load data ---
    import osmnx as ox

    logger.info("Loading graph from %s", graph_path)
    G = ox.load_graphml(graph_path)

    logger.info("Loading scored nodes from %s", nodes_scores_path)
    nodes_gdf = gpd.read_parquet(nodes_scores_path)

    # --- Assign nodes to hexagons ---
    node_to_hex = assign_nodes_to_hexagons(nodes_gdf, h3_res)

    # --- Build transition matrix ---
    P, hex_labels = build_transition_matrix(
        G, node_to_hex, self_loop_weight=self_loop_weight, damping=damping
    )
    n_hex = len(hex_labels)
    logger.info("Transition matrix: %d x %d hexagons", n_hex, n_hex)

    # --- Compute stationary distribution ---
    pi, iterations, residual = compute_stationary_distribution(
        P, max_iter=max_iter, tol=tol
    )

    # --- Demand shift analysis ---
    accessibility_col = "accessibility_score"
    if accessibility_col not in nodes_gdf.columns:
        logger.warning(
            "Column '%s' not found in nodes; demand shift will use zeros.",
            accessibility_col,
        )
        nodes_gdf[accessibility_col] = 0.0

    hex_demand = compute_demand_shift(
        pi, hex_labels, nodes_gdf, node_to_hex, accessibility_col
    )

    # --- Propagate to nodes ---
    node_markov = propagate_to_nodes(hex_demand, node_to_hex)

    # --- Save outputs ---
    # 1. Hex-level results
    hex_out = out_dir / f"{prefix}markov_hex_demand.csv"
    hex_demand.to_csv(hex_out)
    logger.info("Saved hex demand to %s", hex_out)

    # 2. Transition matrix (compressed npz)
    tm_out = out_dir / f"{prefix}markov_transition_matrix.npz"
    np.savez_compressed(tm_out, P=P, hex_labels=np.array(hex_labels))
    logger.info("Saved transition matrix to %s", tm_out)

    # 3. Node-level Markov scores (parquet for pipeline integration)
    node_out = out_dir / f"{prefix}markov_node_scores.parquet"
    node_markov_gdf = nodes_gdf[["geometry"]].join(node_markov)
    node_markov_gdf.to_parquet(node_out)
    logger.info("Saved node-level Markov scores to %s", node_out)

    # 4. Summary JSON
    top_demand_hexes = (
        hex_demand.nlargest(10, "demand_shift_ratio").index.tolist()
    )
    summary = {
        "markov": {
            "n_hexagons": n_hex,
            "convergence_iterations": iterations,
            "convergence_residual": float(residual),
            "self_loop_weight": self_loop_weight,
            "damping": damping,
            "stationary_entropy": float(
                -np.sum(pi * np.log(pi + 1e-30))
            ),
            "stationary_max": float(pi.max()),
            "stationary_min": float(pi.min()),
            "demand_shift_mean": float(
                hex_demand["demand_shift_score"].mean()
            ),
            "top_demand_hexagons": top_demand_hexes,
        }
    }
    summary_out = out_dir / f"{prefix}markov_summary.json"
    with summary_out.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    logger.info("Saved summary to %s", summary_out)

    return summary


def main():
    p = argparse.ArgumentParser(
        description="Run Markov Chain Mobility Model for PathLens"
    )
    p.add_argument(
        "--graph-path",
        required=True,
        help="Path to graph.graphml",
    )
    p.add_argument(
        "--nodes-scores",
        required=True,
        help="Path to nodes_with_scores.parquet (output of compute_scores)",
    )
    p.add_argument("--config", default="../config.yaml", help="Config YAML")
    p.add_argument(
        "--out-dir", default="../data/analysis", help="Output directory"
    )
    p.add_argument(
        "--output-prefix",
        default="",
        help="Prefix for output filenames (e.g. 'baseline' or 'optimized')",
    )
    args = p.parse_args()

    summary = run_markov_model(
        graph_path=Path(args.graph_path),
        nodes_scores_path=Path(args.nodes_scores),
        config_path=Path(args.config),
        out_dir=Path(args.out_dir),
        output_prefix=args.output_prefix,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
