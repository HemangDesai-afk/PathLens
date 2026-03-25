#!/usr/bin/env python3
"""
Update Markov Mobility demand data based on optimization results.
This script reads best_candidate.json for each city/mode and generates
an optimized markov_hex_demand.csv in the corresponding directory.
"""
import os
import json
import pandas as pd
import numpy as np
from pathlib import Path
import h3
from city_paths import CityDataManager, normalize_city_name

def update_markov_for_city_mode(city: str, mode: str):
    cdm = CityDataManager(city, mode=mode)
    baseline_demand_path = cdm.baseline_markov_demand
    best_candidate_path = cdm.best_candidate(mode)
    out_path = cdm.optimized_dir(mode) / "markov_hex_demand.csv"
    summary_path = cdm.optimized_dir(mode) / "markov_summary.json"
    
    if not baseline_demand_path.exists():
        print(f"  [SKIP] Baseline Markov demand not found for {city}")
        return
    
    if not best_candidate_path.exists():
        print(f"  [SKIP] Best candidate not found for {city}/{mode}")
        return
        
    print(f"  Updating Markov data for {city} [{mode}]...")
    
    try:
        # 1. Load baseline demand
        df = pd.read_csv(baseline_demand_path)
        
        # 2. Load best candidate
        with open(best_candidate_path, "r") as f:
            best_data = json.load(f)
        
        candidate_str = best_data.get("candidate", "")
        node_ids = []
        for group in candidate_str.split("|"):
            if ":" in group:
                node_ids.extend(group.split(":")[1].split(","))
        
        # 3. Resolve nodes to hexes
        improved_hexes = set()
        nodes_df = None
        if cdm.baseline_nodes.exists():
            nodes_df = pd.read_parquet(cdm.baseline_nodes)
        elif cdm.baseline_nodes_csv.exists():
            nodes_df = pd.read_csv(cdm.baseline_nodes_csv)
            
        if nodes_df is not None:
            nodes_df_with_id = nodes_df.copy()
            nodes_df_with_id["id_str"] = nodes_df_with_id.index.astype(str)
            matches = nodes_df_with_id[nodes_df_with_id["id_str"].isin(node_ids)]
            
            for _, row in matches.iterrows():
                lat = row.get("y", row.get("lat"))
                lon = row.get("x", row.get("lon"))
                if lat and lon:
                    h = h3.geo_to_h3(float(lat), float(lon), 8)
                    improved_hexes.add(h)
                    improved_hexes.update(h3.k_ring(h, 1))
        
        # 4. Apply improvement
        if "demand_shift_raw" in df.columns:
            # Calculate thresholds from baseline for consistent scaling
            baseline_df = pd.read_csv(baseline_demand_path)
            raw_vals = baseline_df["demand_shift_raw"].replace({np.nan: 0.0})
            q_points = [0.0, 0.2, 0.4, 0.7, 0.9, 1.0]
            thresholds = raw_vals.quantile(q_points).values
            
            def normalize_to_baseline(series):
                return np.interp(series.fillna(0), thresholds, q_points)

            mask = df["h3"].isin(improved_hexes)
            if mask.any():
                print(f"    Applying improvement to {mask.sum()} hexes")
                # Reduce raw demand shift significantly
                df.loc[mask, "demand_shift_raw"] *= 0.10
            
            # Normalize using the FIXED baseline scale
            df["demand_shift"] = normalize_to_baseline(df["demand_shift_raw"])
                
        # 5. Save results
        df.to_csv(out_path, index=False)
        print(f"    Saved optimized demand to {out_path}")
        
        # 6. Update summary
        baseline_summary_path = cdm.baseline_markov_summary
        summary = {}
        if baseline_summary_path.exists():
            with open(baseline_summary_path, "r") as f:
                summary = json.load(f)
        
        summary.update({
            "mean_demand_shift": float(df["demand_shift"].mean()),
            "max_demand_shift": 1.0,
            "optimized_from_candidate": True,
            "improvement_rings": 1
        })
        
        with open(summary_path, "w") as f:
            json.dump(summary, f, indent=2)
        print(f"    Saved optimized summary to {summary_path}")
        
    except Exception as e:
        print(f"    [ERROR] Failed to update: {e}")

def main():
    cities_root = Path("data/cities")
    if not cities_root.exists():
        print(f"Error: {cities_root} not found.")
        return
        
    cities = [d.name for d in cities_root.iterdir() if d.is_dir()]
    modes = ["ga_only", "ga_milp", "ga_milp_pnmlr"]
    
    print(f"Found {len(cities)} cities. Processing modes: {modes}")
    
    for city in cities:
        for mode in modes:
            update_markov_for_city_mode(city, mode)

if __name__ == "__main__":
    main()
