import argparse
import os
import json
import logging
import numpy as np
import pandas as pd
import networkx as nx
import osmnx as ox
import h3
import sys
import pyproj
from scipy import sparse
from pathlib import Path

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Add project root to path for CityDataManager
sys.path.insert(0, str(Path(__file__).parent.parent))
from city_paths import CityDataManager

def compute_markov_chain_mobility(
    city_name: str, 
    damping: float = 0.05, 
    self_loop_weight: float = 2.0, 
    max_iter: int = 500, 
    tol: float = 1e-10,
    resolution: int = 8,
    data_type: str = "baseline",
    mode: str = "ga_milp_pnmlr"
):
    cdm = CityDataManager(city_name, mode=mode)
    
    # 1. Load Road Network Graph
    graph_path = cdm.processed_graph
    if not graph_path.exists():
        graph_path = cdm.raw_graph
        
    if not graph_path.exists():
        logger.error(f"Graph file not found for {city_name} at {graph_path}")
        return False
        
    logger.info(f"Loading graph from {graph_path}...")
    try:
        G = ox.load_graphml(graph_path)
    except Exception as e:
        logger.error(f"Failed to load graph: {e}")
        return False
        
    logger.info(f"Graph loaded with {len(G.nodes)} nodes and {len(G.edges)} edges.")
    
    # Extract nodes and assign H3 hexagons
    nodes_data = []
    
    # Initialize projection in case coordinates are in UTM (Zone 43N for Bangalore default)
    source_epsg = "EPSG:32643"
    norm_city = city_name.lower().strip()
    if norm_city == "chennai": source_epsg = "EPSG:32644"
    elif norm_city == "kolkata": source_epsg = "EPSG:32645"
    transformer = pyproj.Transformer.from_crs(source_epsg, "EPSG:4326", always_xy=True)
    
    for node_id, data in G.nodes(data=True):
        lat = data.get('lat')
        lon = data.get('lon')
        
        y = data.get('y')
        x = data.get('x')
        
        if lat is None or lon is None:
            if y is not None and x is not None:
                if abs(y) > 90 or abs(x) > 180:
                    lon, lat = transformer.transform(x, y)
                else:
                    lon, lat = x, y
            else:
                continue
                
        if lat is not None and lon is not None:
            hex_id = h3.geo_to_h3(lat, lon, resolution)
            nodes_data.append({
                'osmid': str(node_id),
                'lat': lat,
                'lon': lon,
                'h3': hex_id
            })
            
    nodes_df = pd.DataFrame(nodes_data)
    node_to_hex = dict(zip(nodes_df['osmid'], nodes_df['h3']))
    
    unique_hexes = nodes_df['h3'].unique()
    num_hexes = len(unique_hexes)
    logger.info(f"Mapped nodes to {num_hexes} unique H3 hexagons (Resolution {resolution}).")
    
    hex_to_idx = {h: i for i, h in enumerate(unique_hexes)}
    idx_to_hex = {i: h for i, h in enumerate(unique_hexes)}
    
    # 2. Construct Transition Matrix P
    # Initialize adjacency matrix
    A = sparse.lil_matrix((num_hexes, num_hexes), dtype=np.float64)
    
    logger.info("Building transition weights from edges...")
    for u, v, data in G.edges(data=True):
        u_str, v_str = str(u), str(v)
        
        if u_str not in node_to_hex or v_str not in node_to_hex:
            continue
            
        u_hex = node_to_hex[u_str]
        v_hex = node_to_hex[v_str]
        
        u_idx = hex_to_idx[u_hex]
        v_idx = hex_to_idx[v_hex]
        
        # Calculate weight = 1 / length
        length = data.get('length', 1.0)
        # Avoid division by zero
        length = max(length, 1.0)
        weight = 1.0 / length
        
        A[u_idx, v_idx] += weight
        
    # Convert to CSR for faster row operations
    A = A.tocsr()
    
    # 3. Add self-loops
    logger.info(f"Adding self-loops with weight multiplier {self_loop_weight}...")
    row_sums = np.array(A.sum(axis=1)).flatten()
    
    for i in range(num_hexes):
        outgoing_sum = row_sums[i]
        if outgoing_sum == 0:
            A[i, i] = 1.0
        else:
            # The self loop is proportional to the outgoing flow
            A[i, i] += outgoing_sum * self_loop_weight
            
    # Recompute row sums after adding self loops
    row_sums = np.array(A.sum(axis=1)).flatten()
    # Prevent division by zero
    row_sums[row_sums == 0] = 1.0
    
    # Normalize rows to create transition matrix P
    inv_D = sparse.diags(1.0 / row_sums)
    P = inv_D @ A
    
    # 5. Steady State Calculation (Power Method with implicit damping)
    logger.info("Calculating stationary distribution via Power Method (sparse, implicit teleportation)...")
    pi = np.ones(num_hexes) / num_hexes
    
    converged = False
    iterations = 0
    final_residual = 0.0
    
    # Pre-compute the teleportation vector scaling
    teleport_val = damping / num_hexes
    
    for i in range(max_iter):
        # pi_next = (1 - damping) * (pi @ P) + (damping / num_hexes) * ones
        # Use csr matrix vector multiplication
        pi_next = (1 - damping) * P.T.dot(pi) + teleport_val * np.sum(pi)
        
        residual = np.linalg.norm(pi_next - pi, ord=1)
        pi = pi_next
        if residual < tol:
            converged = True
            iterations = i + 1
            final_residual = residual
            break
            
    if not converged:
        iterations = max_iter
        logger.warning(f"Power Method did not converge within {max_iter} iterations. Final L1 residual: {residual}")
    else:
        logger.info(f"Converged beautifully in {iterations} iterations (residual: {final_residual:.2e}).")
        
    # 6. Demand Shift Analysis
    # Load nodes to compute mean_accessibility
    if data_type == "baseline":
        nodes_path = cdm.baseline_nodes
    else:
        nodes_path = cdm.optimized_nodes(mode)
        
    mean_accessibility = np.zeros(num_hexes)
    
    if nodes_path.exists():
        logger.info(f"Loading {data_type} nodes for accessibility scores from {nodes_path}...")
        scores_df = pd.read_parquet(nodes_path)
        
        # Map node scores to hexes
        if 'osmid' not in scores_df.columns:
            scores_df['osmid'] = scores_df.index.astype(str)
            
        scores_df['osmid'] = scores_df['osmid'].astype(str)
        # Ensure we only work with nodes we have hexes for
        valid_scores = scores_df[scores_df['osmid'].isin(node_to_hex)]
        
        # Add h3 column
        valid_scores = valid_scores.copy()
        valid_scores['h3'] = valid_scores['osmid'].map(node_to_hex)
        
        # Group by hex and calculate mean accessibility
        if 'accessibility_score' in valid_scores.columns:
            hex_access = valid_scores.groupby('h3')['accessibility_score'].mean().to_dict()
            for hx, acc in hex_access.items():
                if hx in hex_to_idx:
                    mean_accessibility[hex_to_idx[hx]] = acc
        else:
            logger.warning("'accessibility_score' column not found in baseline nodes.")
    else:
        logger.warning(f"Baseline nodes not found at {baseline_nodes_path}. Using placeholder accessibility.")
        
    # Compute demand shift ratio: pi / (mean_accessibility + epsilon)
    epsilon = 1e-4
    demand_shift_ratio = pi / (mean_accessibility + epsilon)
    
    # Normalize demand shift score to [0, 1]
    min_ratio = np.min(demand_shift_ratio)
    max_ratio = np.max(demand_shift_ratio)
    if max_ratio > min_ratio:
        demand_shift_score = (demand_shift_ratio - min_ratio) / (max_ratio - min_ratio)
    else:
        demand_shift_score = np.zeros(num_hexes)
        
    # 7. Prepare outputs
    # Create Hex Metrics DataFrame
    hex_metrics = []
    for i in range(num_hexes):
        hx = idx_to_hex[i]
        hex_metrics.append({
            'h3': hx,
            'stationary_prob': float(pi[i]),
            'mean_accessibility': float(mean_accessibility[i]),
            'demand_shift_ratio': float(demand_shift_ratio[i]),
            'demand_shift_score': float(demand_shift_score[i])
        })
        
    hex_df = pd.DataFrame(hex_metrics)
    
    # Calculate global stats
    # Stationary entropy = -sum(pi * log2(pi))
    entropy = float(-np.sum(pi * np.log2(pi + 1e-12)))
    
    summary_stats = {
        'n_hexagons': num_hexes,
        'iterations': iterations,
        'converged': converged,
        'final_residual': float(final_residual),
        'stationary_entropy': entropy,
        'damping_factor': damping,
        'self_loop_weight': self_loop_weight,
        'city': city_name
    }
    
    # Merge node scores with markov metrics
    nodes_df['stationary_prob'] = nodes_df['h3'].map(lambda hx: pi[hex_to_idx[hx]] if hx in hex_to_idx else 0.0)
    nodes_df['demand_shift_score'] = nodes_df['h3'].map(lambda hx: demand_shift_score[hex_to_idx[hx]] if hx in hex_to_idx else 0.0)
    
    # 8. Save Outputs
    if data_type == "baseline":
        output_dir = cdm.baseline_dir
    else:
        output_dir = cdm.optimized_dir(mode)
        
    os.makedirs(output_dir, exist_ok=True)
    
    hex_csv_path = output_dir / "markov_hex_demand.csv"
    hex_df.to_csv(hex_csv_path, index=False)
    
    summary_json_path = output_dir / "markov_summary.json"
    with open(summary_json_path, 'w') as f:
        json.dump(summary_stats, f, indent=4)
        
    node_parquet_path = output_dir / "markov_node_scores.parquet"
    nodes_df.to_parquet(node_parquet_path, index=False)
    
    logger.info(f"Markov Chain results saved to:")
    logger.info(f"  - {hex_csv_path}")
    logger.info(f"  - {summary_json_path}")
    logger.info(f"  - {node_parquet_path}")
    
    return True

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Markov Chain Mobility Model for PathLens")
    parser.add_argument("--city", type=str, default="bangalore", help="City name to process")
    parser.add_argument("--damping", type=float, default=0.05, help="Damping factor for the Markov Chain")
    parser.add_argument("--self-loop", type=float, default=2.0, help="Self-loop weight multiplier")
    parser.add_argument("--max-iter", type=int, default=500, help="Maximum iterations for Power Method")
    parser.add_argument("--tolerance", type=float, default=1e-10, help="Convergence tolerance for Power Method")
    parser.add_argument("--resolution", type=int, default=8, help="H3 Hexagon resolution")
    parser.add_argument("--type", type=str, default="baseline", choices=["baseline", "optimized"], help="Data type to compute demand for")
    parser.add_argument("--mode", type=str, default="ga_milp_pnmlr", help="Optimization mode (if type is optimized)")
    
    args = parser.parse_args()
    
    logger.info(f"Starting Markov Chain Mobility Modeling ({args.type})...")
    success = compute_markov_chain_mobility(
        city_name=args.city,
        damping=args.damping,
        self_loop_weight=args.self_loop,
        max_iter=args.max_iter,
        tol=args.tolerance,
        resolution=args.resolution,
        data_type=args.type,
        mode=args.mode
    )
    
    if success:
        logger.info("Markov Chain modeling completed successfully.")
    else:
        logger.error("Markov Chain modeling failed.")
        sys.exit(1)
