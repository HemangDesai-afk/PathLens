#!/usr/bin/env python3
"""
Simplify and annotate graph, map POIs to nearest street nodes.
Inputs: raw graph.graphml and pois (GeoJSON or Parquet)
Outputs: simplified graph.graphml, nodes.parquet, edges.parquet, poi_node_mapping.parquet
"""
import argparse
import sys
from pathlib import Path
import math

import geopandas as gpd
import networkx as nx
import osmnx as ox
import pandas as pd
from tqdm import tqdm

# Import CityDataManager for multi-city support
sys.path.insert(0, str(Path(__file__).parent.parent))
from city_paths import CityDataManager

ox.settings.use_cache = True
ox.settings.log_console = True


def normalize_list_columns(gdf):
    """Convert columns with mixed list/non-list values to consistent string format for parquet compatibility."""
    gdf = gdf.copy()
    for col in gdf.columns:
        if col == 'geometry':
            continue
        # Check if column contains any lists
        # Check if column contains any lists or sets
        if gdf[col].apply(lambda x: isinstance(x, (list, tuple, set))).any():
            gdf[col] = gdf[col].apply(
                lambda x: ','.join(map(str, x)) if isinstance(x, (list, tuple, set)) else str(x) if pd.notna(x) else None
            )
        # Explicitly handle osmid_original if present to ensure it's a string
        if col == "osmid_original":
             gdf[col] = gdf[col].astype(str)
    return gdf


def _prepare_pois_layer(pois: gpd.GeoDataFrame, fallback_source: str) -> gpd.GeoDataFrame:
    """Ensure the POI layer has a source tag so scenarios can be merged safely."""
    prepared = pois.copy()
    if prepared.empty:
        prepared["source"] = fallback_source
        return prepared
    if "source" not in prepared.columns:
        prepared["source"] = fallback_source
    else:
        prepared["source"] = prepared["source"].fillna(fallback_source)
    return prepared


def load_inputs(graph_path: Path, pois_path: Path, optimized_pois_path: Path | None = None):
    print(f"Loading graph from {graph_path}...")
    sys.stdout.flush()
    G = ox.load_graphml(graph_path)
    print(f"Graph loaded: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")
    sys.stdout.flush()
    
    print(f"Loading baseline POIs from {pois_path}...")
    sys.stdout.flush()
    # Use appropriate reader based on file extension
    # Check for parquet cache first
    parquet_path = pois_path.with_suffix(".parquet")
    if pois_path.suffix.lower() == '.parquet':
        base_pois = gpd.read_parquet(pois_path)
    elif parquet_path.exists():
        print(f"Found cached POIs at {parquet_path}")
        base_pois = gpd.read_parquet(parquet_path)
    else:
        base_pois = gpd.read_file(pois_path)
        # Auto-cache to parquet for future runs
        try:
            print(f"Caching loaded POIs to {parquet_path} for future speed...")
            # Normalize list columns to ensure parquet compatibility
            base_pois_norm = normalize_list_columns(base_pois)
            base_pois_norm.to_parquet(parquet_path)
            print("Cache saved.")
        except Exception as e:
            print(f"Warning: Failed to save POI cache: {e}")
    print(f"Loaded {len(base_pois)} baseline POIs")
    sys.stdout.flush()
    base_pois = _prepare_pois_layer(base_pois, "existing")

    if optimized_pois_path:
        opt_path = Path(optimized_pois_path)
        if not opt_path.exists():
            raise FileNotFoundError(f"Optimized POI layer not found: {opt_path}")
        # Use appropriate reader based on file extension
        if opt_path.suffix.lower() == '.parquet':
            optimized = gpd.read_parquet(opt_path)
        else:
            optimized = gpd.read_file(opt_path)
        print(f"Loaded {len(optimized)} optimized POIs")
        sys.stdout.flush()
        if optimized.empty:
            print(f"[WARNING] Optimized POI layer at {opt_path} is empty; continuing with baseline POIs only.")
            sys.stdout.flush()
            pois = base_pois
        else:
            optimized = optimized.copy()
            if optimized.crs and base_pois.crs and optimized.crs != base_pois.crs:
                optimized = optimized.to_crs(base_pois.crs)
            optimized = _prepare_pois_layer(optimized, "optimized")
            
            # Find columns that exist in one but not the other
            missing_in_opt = set(base_pois.columns) - set(optimized.columns) - {'geometry'}
            missing_in_base = set(optimized.columns) - set(base_pois.columns) - {'geometry'}
            
            # Add missing columns with NaN values, using object dtype to avoid type conflicts
            for col in missing_in_opt:
                optimized[col] = None
                optimized[col] = optimized[col].astype('object')
            
            for col in missing_in_base:
                base_pois[col] = None
                base_pois[col] = base_pois[col].astype('object')
            
            # Convert any datetime columns to object to avoid concatenation issues
            for df in [base_pois, optimized]:
                for col in df.columns:
                    if col != 'geometry' and pd.api.types.is_datetime64_any_dtype(df[col]):
                        df[col] = df[col].astype('object')
            
            # Concat the aligned dataframes
            pois = gpd.GeoDataFrame(
                pd.concat([base_pois, optimized], ignore_index=True, sort=False),
                crs=base_pois.crs
            )
            print(f"Merged POIs: {len(pois)} total ({len(base_pois)} baseline + {len(optimized)} optimized)")
            sys.stdout.flush()
    else:
        pois = base_pois

    return G, pois


def load_optional_layer(layer_path: str | Path | None, strict: bool = False):
    if not layer_path:
        return None
    path_obj = Path(layer_path)
    if not path_obj.exists():
        if strict:
            raise FileNotFoundError(f"Optional layer not found: {path_obj}")
        return None
    try:
        # Use appropriate reader based on file extension
        if path_obj.suffix.lower() == '.parquet':
            layer = gpd.read_parquet(path_obj)
        else:
            layer = gpd.read_file(path_obj)
        if layer.empty:
            return None
        return layer
    except Exception as e:
        print(f"[WARNING] Failed to load optional layer {path_obj}: {e}")
        return None


def _coerce_bool(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    if isinstance(value, (int, float)):
        return bool(value)
    return None


def graph_already_simplified(G: nx.MultiDiGraph) -> bool:
    """Best-effort detection for graphs already simplified, covering common OSMnx flags."""
    # Check graph-level metadata first
    for key in ("is_simplified", "simplified"):
        coerced = _coerce_bool(G.graph.get(key))
        if coerced is not None:
            return coerced
    # Fallback: inspect a sample of edges for the simplified flag
    for _, _, data in G.edges(data=True):
        coerced = _coerce_bool(data.get("simplified"))
        if coerced is not None:
            return coerced
    return False


def add_edge_lengths_compat(G: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """Add edge lengths using whichever OSMnx API is available, falling back to manual computation."""
    # Prefer OSMnx helpers when present to stay consistent with upstream behavior
    if hasattr(ox, "distance") and hasattr(ox.distance, "add_edge_lengths"):
        print("Using ox.distance.add_edge_lengths() for edge length calculation")
        sys.stdout.flush()
        return ox.distance.add_edge_lengths(G)
    
    if hasattr(ox, "add_edge_lengths"):
        try:
            print("Using ox.add_edge_lengths() for edge length calculation")
            sys.stdout.flush()
            return ox.add_edge_lengths(G)
        except AttributeError:
            pass

    # Manual fallback: compute length from geometry or straight-line distance
    # NOTE: This assumes G is in a PROJECTED CRS (meters), not geographic (degrees)
    print("[WARNING] Using manual fallback for edge lengths - ensure graph is projected!")
    sys.stdout.flush()
    for u, v, k, data in G.edges(keys=True, data=True):
        if data.get("length"):
            continue
        geom = data.get("geometry")
        if geom is not None:
            data["length"] = float(geom.length)
            continue
        x1 = G.nodes[u].get("x")
        y1 = G.nodes[u].get("y")
        x2 = G.nodes[v].get("x")
        y2 = G.nodes[v].get("y")
        if None not in (x1, y1, x2, y2):
            data["length"] = math.hypot(x2 - x1, y2 - y1)
        else:
            data["length"] = 0.0
    return G


def simplify_and_annotate(G):
    # Project to UTM for metric calculations
    G_proj = ox.project_graph(G)
    
    # Consolidate intersections to reduce node count (merges complex junctions)
    # Tolerance of 15m is standard for street networks
    print("Consolidating complex intersections (tolerance=15m)...")
    sys.stdout.flush()
    try:
        # rebuild_graph=True ensures the graph is fully reconstructed with new nodes
        G_proj = ox.consolidate_intersections(G_proj, tolerance=15, rebuild_graph=True, dead_ends=False)
        print(f"Graph consolidated: {G_proj.number_of_nodes()} nodes, {G_proj.number_of_edges()} edges")
    except Exception as e:
        print(f"[WARNING] Consolidation failed (skipping): {e}")
    sys.stdout.flush()

    # Simplify (merges nodes on straight lines) only if not already simplified
    if graph_already_simplified(G_proj):
        print("Graph is already simplified; skipping simplify_graph().")
        sys.stdout.flush()
        Gs = G_proj
    else:
        Gs = ox.simplify_graph(G_proj)
    
    # The raw graph already has correct edge lengths in meters - no need to recalculate
    # (ox.distance.add_edge_lengths has a bug where it uses lat/lon for edges without geometry)
    print("Skipping add_edge_lengths - using existing lengths from raw graph")
    sys.stdout.flush()
    
    # add bearing, maybe travel_time at walking speed (4.8 km/h)
    walk_speed_mps = 4.8 * 1000 / 3600.0
    for u, v, k, data in Gs.edges(keys=True, data=True):
        length = data.get("length", 0.0)
        data["walk_time_s"] = length / walk_speed_mps
    return Gs


def nodes_edges_to_gdfs(Gs, crs_epsg=4326):
    nodes, edges = ox.graph_to_gdfs(Gs, nodes=True, edges=True)
    # Preserve length in meters before reprojecting geometry
    if 'length' in edges.columns:
        edges['length_m'] = edges['length']
    # reproject back to EPSG:4326 for storage/visualization
    nodes = nodes.to_crs(epsg=crs_epsg)
    edges = edges.to_crs(epsg=crs_epsg)
    # Restore metric lengths (geometry is now in degrees, but length should stay in meters)
    if 'length_m' in edges.columns:
        edges['length'] = edges['length_m']
        edges = edges.drop(columns=['length_m'])
    # Normalize list columns for parquet compatibility
    nodes = normalize_list_columns(nodes)
    edges = normalize_list_columns(edges)
    print(f"Converted to GeoDataFrames: {len(nodes)} nodes, {len(edges)} edges")
    sys.stdout.flush()
    return nodes, edges


def annotate_nodes(nodes_gdf: gpd.GeoDataFrame, G: nx.MultiDiGraph, buildings: gpd.GeoDataFrame | None, landuse: gpd.GeoDataFrame | None):
    print("Annotating nodes with building and landuse data...")
    sys.stdout.flush()
    nodes = nodes_gdf.copy()
    
    print(f"Computing node degrees for {len(nodes)} nodes...")
    sys.stdout.flush()
    degree_series = pd.Series(dict(G.degree()))
    nodes["degree"] = nodes.index.map(degree_series).fillna(0)
    nodes["intersection_type"] = pd.cut(
        nodes["degree"],
        bins=[-1, 1, 2, 3, float("inf")],
        labels=["dead_end", "midblock", "three_way", "four_plus"],
    )
    if "street_count" in nodes.columns:
        nodes["street_count"].fillna(nodes["degree"], inplace=True)
    print("Node degrees computed")
    sys.stdout.flush()

    if buildings is not None and not buildings.empty:
        try:
            print(f"Processing buildings layer ({len(buildings)} features)...")
            sys.stdout.flush()
            buildings_proj = buildings.to_crs(nodes.crs)
            if "building" in buildings_proj.columns:
                print("Computing nearest buildings (this may take a while)...")
                sys.stdout.flush()
                nearest_buildings = gpd.sjoin_nearest(
                    nodes,
                    buildings_proj[["geometry", "building"]],
                    how="left",
                    distance_col="dist_to_building",
                )
                nodes["nearest_building_type"] = nearest_buildings["building"]
                nodes["dist_to_building"] = nearest_buildings["dist_to_building"]
                print("Buildings annotation complete")
                sys.stdout.flush()
        except Exception as e:
            print(f"[WARNING] Buildings annotation failed: {e}")
            sys.stdout.flush()

    if landuse is not None and not landuse.empty:
        try:
            print(f"Processing landuse layer ({len(landuse)} features)...")
            sys.stdout.flush()
            landuse_proj = landuse.to_crs(nodes.crs)
            if "landuse" in landuse_proj.columns:
                print("Computing nearest landuse (this may take several minutes for large datasets)...")
                sys.stdout.flush()
                nearest_landuse = gpd.sjoin_nearest(
                    nodes,
                    landuse_proj[["geometry", "landuse"]],
                    how="left",
                    distance_col="dist_to_landuse",
                )
                nodes["nearest_landuse_type"] = nearest_landuse["landuse"]
                nodes["dist_to_landuse"] = nearest_landuse["dist_to_landuse"]
                print("Landuse annotation complete")
                sys.stdout.flush()
        except Exception as e:
            print(f"[WARNING] Landuse annotation failed: {e}")
            sys.stdout.flush()

    print(f"Node annotation complete: added degree, intersection_type, and spatial context")
    sys.stdout.flush()
    return nodes


def map_pois_to_nodes(pois_gdf: gpd.GeoDataFrame, nodes_gdf: gpd.GeoDataFrame):
    print(f"[POI MAPPING] Starting POI-to-node mapping for {len(pois_gdf)} POIs...")
    sys.stdout.flush()
    
    # Ensure consistent CRS and filter out invalid geometries
    print("[POI MAPPING] Aligning CRS and filtering geometries...")
    sys.stdout.flush()
    pois = pois_gdf.to_crs(nodes_gdf.crs).copy()
    pois = pois[pois.geometry.notnull()].copy()
    pois = pois[~pois.geometry.is_empty].copy()
    if pois.empty:
        raise ValueError("POI GeoDataFrame has no valid geometries after CRS alignment.")

    # Convert non-point geometries to centroids to enable nearest-node lookup
    non_point_mask = ~pois.geometry.geom_type.isin(["Point", "MultiPoint"])
    if non_point_mask.any():
        print(f"[POI MAPPING] Converting {non_point_mask.sum()} non-point POI geometries to centroids...")
        sys.stdout.flush()
        pois.loc[non_point_mask, "geometry"] = pois.loc[non_point_mask, "geometry"].centroid

    multi_point_mask = pois.geometry.geom_type == "MultiPoint"
    if multi_point_mask.any():
        pois.loc[multi_point_mask, "geometry"] = pois.loc[multi_point_mask, "geometry"].apply(
            lambda geom: next(iter(geom.geoms))
        )

    if not pois.geometry.geom_type.isin(["Point"]).all():
        raise ValueError("Unable to convert all POI geometries to Points for nearest-node mapping.")
    
    # nearest node mapping using spatial index
    print(f"[POI MAPPING] Building spatial index for {len(nodes_gdf)} nodes...")
    sys.stdout.flush()
    xs = pois.geometry.x.values
    ys = pois.geometry.y.values
    # note: for large inputs, consider vectorized rtree nearest neighbor approach
    # Get node IDs from the index
    node_ids = nodes_gdf.index.tolist()
    node_coords = [(nodes_gdf.loc[nid].geometry.x, nodes_gdf.loc[nid].geometry.y) for nid in node_ids]
    
    # For each POI, find nearest node
    from scipy.spatial import cKDTree
    print(f"[POI MAPPING] Building KDTree...")
    sys.stdout.flush()
    tree = cKDTree(node_coords)
    print(f"[POI MAPPING] Querying nearest nodes for {len(pois)} POIs...")
    sys.stdout.flush()
    poi_coords = list(zip(xs, ys))
    distances, indices = tree.query(poi_coords)
    print(f"[POI MAPPING] Nearest node query complete")
    sys.stdout.flush()
    node_index = [node_ids[i] for i in indices]
    
    # Create mapping DataFrame
    print("[POI MAPPING] Creating POI-node mapping DataFrame...")
    sys.stdout.flush()
    primary_category = None
    for col in ("amenity", "shop", "leisure", "landuse"):
        if col in pois.columns:
            primary_category = col
            break

    if primary_category:
        category_values = pois[primary_category].astype(str)
    else:
        category_values = pd.Series([None] * len(pois), index=pois.index)

    source_values = pois["source"] if "source" in pois.columns else pd.Series(["existing"] * len(pois), index=pois.index)

    mapping = pd.DataFrame({
        "poi_index": pois.index,
        "poi_id": pois.get("osmid").astype(str) if "osmid" in pois.columns else pois.index.astype(str),
        "nearest_node": node_index,
        "distance_m": distances,
        "category_type": primary_category,
        "category_value": category_values,
        "source": source_values.values,
    })
    mapping = mapping.set_index("poi_index")

    # annotate node-level POI counts for downstream scoring
    poi_counts = mapping.groupby("nearest_node").size()
    nodes_gdf["poi_count"] = nodes_gdf.index.map(poi_counts).fillna(0)

    if primary_category:
        category_counts = mapping.groupby(["nearest_node", "category_value"]).size().unstack(fill_value=0)
        # retain top categories to avoid wide tables
        top_categories = category_counts.sum().sort_values(ascending=False).head(5).index
        for category in top_categories:
            safe_category = str(category).replace(" ", "_")
            nodes_gdf[f"poi_{safe_category}_count"] = nodes_gdf.index.map(
                category_counts.get(category, pd.Series(dtype=float))
            ).fillna(0)

    print(f"[POI MAPPING] Mapping complete: {len(mapping)} POI-node pairs created")
    sys.stdout.flush()
    return mapping, pois, nodes_gdf


def save_outputs(Gs, nodes, edges, mapping, out_dir: Path, output_prefix: str, merged_pois: gpd.GeoDataFrame | None, merged_pois_out: Path | None):
    print(f"Saving outputs to {out_dir}...")
    sys.stdout.flush()
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = output_prefix if not output_prefix else output_prefix.strip()
    if prefix and not prefix.endswith("_"):
        prefix = f"{prefix}_"
    ox.save_graphml(Gs, out_dir / f"{prefix}graph.graphml")
    nodes.to_parquet(out_dir / f"{prefix}nodes.parquet")
    edges.to_parquet(out_dir / f"{prefix}edges.parquet")
    mapping.to_parquet(out_dir / f"{prefix}poi_node_mapping.parquet")
    print(f"Saved processed graph and mapping to {out_dir} (prefix='{prefix}')")
    sys.stdout.flush()
    if merged_pois is not None and merged_pois_out:
        merged_pois_out = merged_pois_out.with_suffix(merged_pois_out.suffix or ".geojson")
        merged_pois_out.parent.mkdir(parents=True, exist_ok=True)
        
        # Convert any Timestamp columns to strings for GeoJSON compatibility
        merged_pois_copy = merged_pois.copy()
        for col in merged_pois_copy.columns:
            if col != 'geometry' and pd.api.types.is_datetime64_any_dtype(merged_pois_copy[col]):
                merged_pois_copy[col] = merged_pois_copy[col].astype(str)
            # Also handle Timestamp objects that might be stored as objects
            elif col != 'geometry':
                if merged_pois_copy[col].apply(lambda x: isinstance(x, pd.Timestamp)).any():
                    merged_pois_copy[col] = merged_pois_copy[col].apply(
                        lambda x: x.isoformat() if isinstance(x, pd.Timestamp) else x
                    )
        
        merged_pois_copy.to_file(merged_pois_out, driver="GeoJSON")
        print(f"Saved merged POI layer to {merged_pois_out}")
        sys.stdout.flush()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default=None, help="City name for path resolution (e.g., 'bangalore', 'mumbai')")
    p.add_argument("--graph-path", required=False, help="Path to raw graph.graphml (auto-resolved if --city provided)")
    p.add_argument("--pois-path", required=False, help="Path to POIs (auto-resolved if --city provided)")
    p.add_argument("--buildings-path", help="Optional buildings layer")
    p.add_argument("--landuse-path", help="Optional landuse layer")
    p.add_argument("--optimized-pois-path", help="Additional POI layer (e.g., optimized amenities) to merge before mapping")
    p.add_argument("--out-dir", default=None, help="Output directory (auto-resolved if --city provided)")
    p.add_argument("--output-prefix", default="", help="Prefix applied to output filenames for scenario separation")
    p.add_argument("--merged-pois-out", help="Optional path to write the combined POI GeoJSON for inspection")
    args = p.parse_args()
    
    # Initialize CityDataManager if city is specified
    project_root = Path(__file__).parent.parent
    if args.city:
        cdm = CityDataManager(args.city, project_root=project_root)
        print(f"Using city-specific paths for: {cdm.city}")
        sys.stdout.flush()
        
        # Auto-resolve paths
        if not args.graph_path:
            args.graph_path = str(cdm.raw_graph)
        if not args.pois_path:
            # Prefer parquet over geojson
            if cdm.raw_pois.with_suffix('.parquet').exists():
                args.pois_path = str(cdm.raw_pois.with_suffix('.parquet'))
            else:
                args.pois_path = str(cdm.raw_pois)
        if not args.out_dir:
            args.out_dir = str(cdm.processed_dir)
    else:
        # Legacy mode: require explicit paths
        if not args.graph_path or not args.pois_path:
            print("ERROR: Either --city or both --graph-path and --pois-path must be provided")
            sys.exit(1)
        if not args.out_dir:
            args.out_dir = "../data/processed"
    G, pois = load_inputs(Path(args.graph_path), Path(args.pois_path), Path(args.optimized_pois_path) if args.optimized_pois_path else None)
    graph_dir = Path(args.graph_path).resolve().parent
    # Prefer Parquet over GeoJSON for optional layers
    buildings_path = args.buildings_path
    if not buildings_path:
        if (graph_dir / "buildings.parquet").exists():
            buildings_path = graph_dir / "buildings.parquet"
        elif (graph_dir / "buildings.geojson").exists():
            buildings_path = graph_dir / "buildings.geojson"
    landuse_path = args.landuse_path
    if not landuse_path:
        if (graph_dir / "landuse.parquet").exists():
            landuse_path = graph_dir / "landuse.parquet"
        elif (graph_dir / "landuse.geojson").exists():
            landuse_path = graph_dir / "landuse.geojson"
    buildings = load_optional_layer(buildings_path, strict=bool(args.buildings_path))
    landuse = load_optional_layer(landuse_path, strict=bool(args.landuse_path))
    Gs = simplify_and_annotate(G)
    nodes, edges = nodes_edges_to_gdfs(Gs)
    nodes = annotate_nodes(nodes, Gs, buildings, landuse)
    mapping, pois, nodes = map_pois_to_nodes(pois, nodes)
    merged_pois_out = Path(args.merged_pois_out) if args.merged_pois_out else None
    save_outputs(Gs, nodes, edges, mapping, Path(args.out_dir), args.output_prefix, pois, merged_pois_out)


if __name__ == "__main__":
    main()