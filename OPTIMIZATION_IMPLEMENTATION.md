# PathLens Optimization Pipeline: Implementation Guide

> **For Presentation Reference** - This document provides a comprehensive overview of the optimization implementation for PathLens.

---

## 📊 Pipeline Architecture Overview

![Pipeline Diagram](./docs/pipeline_diagram.png)

```
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────────┐
│  User Profiles  │────▶│ GENETIC EVOLUTION │────▶│  MILP REFINEMENT    │
│  (Dirichlet)    │    │   (Global Search) │    │  (Local Optimization)│
└─────────────────┘    └────────┬─────────┘    └──────────┬──────────┘
                                │                         │
┌─────────────────┐             │                         │
│ Candidate Nodes │─────────────┘                         ▼
└─────────────────┘                          ┌─────────────────────────┐
                                             │  PNMLR UTILITY MODEL    │
┌─────────────────┐                          │  (Equity-Aware Scoring) │
│ Seed Population │──────────────────────────└──────────┬──────────────┘
└─────────────────┘                                     │
                                                        ▼
                                             ┌─────────────────────────┐
                                             │  LAND-USE VALIDATION    │
                                             │  (GEE + ESA WorldCover) │
                                             └──────────┬──────────────┘
                                                        ▼
                                             ┌─────────────────────────┐
                                             │   OPTIMIZED AMENITY     │
                                             │      PLACEMENTS         │
                                             └─────────────────────────┘
```

---

## 1️⃣ Genetic Algorithm (Global Exploration)

**File:** `optimization-pipeline/hybrid_ga.py`

### Purpose
GA performs **global exploration** of the solution space, where each chromosome represents a candidate configuration of new amenity locations.

### Why GA?
- Highly combinatorial problem: Selecting 50 amenities from 180,000+ candidate nodes
- Multi-objective nature: balancing accessibility, equity, and travel time
- Enables efficient exploration of diverse trade-offs

### Key Implementation Details

| Component | Description | Code Location |
|-----------|-------------|---------------|
| **Candidate Representation** | Each individual = `{amenity_type: [node_ids]}` | `class Candidate` (line 66-77) |
| **Population Initialization** | Greedy templates + random seeds | `_seed_population()` |
| **Selection** | Tournament selection with elitism | `_select_parents()` |
| **Crossover** | Uniform crossover at amenity level | `_crossover()` |
| **Mutation** | Random node swap within type budget | `_mutate()` |
| **Elite Preservation** | Top 10% preserved unchanged | `elite_ratio = 0.1` |

### GA Configuration Parameters

```yaml
ga_config:
  population_size: 50
  generations: 100
  mutation_rate: 0.1
  crossover_rate: 0.8
  elite_ratio: 0.1
  tournament_size: 3
  parallel_eval: true
```

### Fitness Function

```python
fitness = (
    w_accessibility * mean_accessibility_improvement +
    w_equity * equity_score +
    w_coverage * coverage_ratio -
    w_travel * mean_travel_time
)
```

---

## 2️⃣ MILP (Mixed-Integer Linear Programming) - Constraint Enforcement

**File:** `optimization-pipeline/hybrid_milp_refiner.py`

### Purpose
MILP provides **local optimization and constraint enforcement** within elite GA solutions. It ensures strict adherence to real-world constraints.

### Constraints Enforced

| Constraint | Implementation |
|------------|----------------|
| **Budget Limits** | `max_amenities_per_type ≤ budget` |
| **Minimum Separation** | `distance(a_i, a_j) ≥ d_min` |
| **Service Coverage** | `covered_nodes / total_nodes ≥ threshold` |
| **Hexagon Distribution** | `max_per_hexagon ≤ limit` |

### Key Implementation Details

**Class:** `HybridMILPRefiner` (line 63-762)

```python
# Refinement Configuration
@dataclass
class MILPRefinementConfig:
    enabled: bool = True
    time_limit_seconds: float = 2.0       # Fast solve for GA integration
    max_amenities_to_relocate: int = 4    # Small window size
    max_hexagons_to_optimize: int = 3     # Focus on worst areas
    selection_strategy: str = "worst_hexagons"  # or "random", "least_contributing"
    apply_to_elite_only: bool = True      # Refine only top candidates
    min_improvement_threshold: float = 0.01  # Accept only if improves
```

### MILP Formulation

**Decision Variables:**
- `x[i,a]` ∈ {0,1}: Place amenity type `a` at node `i`
- `y[n,a]` ∈ {0,1}: Node `n` is covered by amenity type `a`

**Objective:**
```
maximize: Σ (population_weight[n] × amenity_weight[a] × y[n,a])
```

**Constraints:**
```
1. Coverage Linking:  y[n,a] ≤ Σ x[i,a] for i within threshold distance
2. Budget:            Σ x[i,a] ≤ budget[a] for each amenity type
3. Separation:        x[i,a] + x[j,a] ≤ 1 for dist(i,j) < min_separation
```

### Window Selection Strategies

| Strategy | Description |
|----------|-------------|
| `worst_hexagons` | Select H3 hexagons with lowest accessibility |
| `least_contributing` | Select amenities serving fewest demand nodes |
| `random` | Random selection for exploration |

---

## 3️⃣ PNMLR (Personalized Neuro-Multiple Linear Regression)

**Files:**
- `optimization-pipeline/pnmlr_model.py` - Neural network model
- `optimization-pipeline/pnmlr_profiles.py` - User profile generation
- `optimization-pipeline/pnmlr_hooks.py` - GA integration hooks
- `optimization-pipeline/pnmlr_features.py` - Feature extraction

### Purpose
PNMLR models **heterogeneous user preferences** by learning utility functions for different demographic profiles. Instead of uniform importance for all amenities, PNMLR predicts personalized accessibility utilities.

### Architecture

```
Input: [node_features (F) | profile_weights (A)]
     ↓
Hidden Layer 1: 64 neurons + ReLU
     ↓
Hidden Layer 2: 32 neurons + ReLU
     ↓
Output: utility score (scalar)

Where: F = node features, A = amenity types (7)
```

### Key Implementation Details

**Class:** `PNMLRModel` (line 21-306)

```python
class PNMLRModel:
    def __init__(
        self,
        n_node_features: int,      # e.g., 10 (distances, scores)
        n_amenity_types: int,      # e.g., 7 (school, hospital, park, bus, etc.)
        hidden_dims: Tuple = (64, 32),
        learning_rate: float = 0.001,
    ):
```

### User Profile Generation (Dirichlet Process)

```python
# From pnmlr_profiles.py
profiles = np.random.dirichlet(
    alpha=np.ones(n_amenity_types),  # Uniform prior
    size=n_profiles                   # e.g., 100 profiles
)
```

### Profile Types Generated

| Profile Type | School | Hospital | Park | Bus | Supermarket | Bank | Restaurant |
|--------------|--------|----------|------|-----|-------------|------|------------|
| Family-focused | 0.35 | 0.20 | 0.25 | 0.10 | 0.05 | 0.02 | 0.03 |
| Elderly | 0.05 | 0.45 | 0.15 | 0.25 | 0.05 | 0.03 | 0.02 |
| Young Professional | 0.02 | 0.10 | 0.10 | 0.30 | 0.15 | 0.08 | 0.25 |
| Balanced | 0.14 | 0.14 | 0.14 | 0.14 | 0.14 | 0.15 | 0.15 |

### Equity-Aware Scoring

```python
def predict_average_utility(self, node_features, profiles):
    """
    Predict average utility across all profiles.
    Used during optimization to evaluate placements
    that benefit diverse population groups.
    """
    utilities = self.predict_multi_profile(node_features, profiles)
    return utilities.mean(axis=1)  # Average across all profiles
```

---

## 4️⃣ Land-Use Feasibility Validation

**File:** `landuse-pipeline/run_feasibility.py`

### Purpose
Uses **Google Earth Engine (GEE) + ESA WorldCover v200** to validate that candidate amenity locations are on physically developable land.

### Data Source
- **ESA WorldCover v200**: 10m resolution global land-cover map
- **Sentinel-1/2 imagery**: Pre-classified into 11 land-cover classes

### ESA WorldCover Classes

| Class ID | Land Cover | Feasible for Development? |
|----------|------------|---------------------------|
| 10 | Tree cover | ❌ No |
| 20 | Shrubland | ⚠️ Conditional |
| 30 | Grassland | ✅ Yes |
| 40 | Cropland | ⚠️ Conditional |
| 50 | Built-up | ⚠️ Already developed |
| 60 | Bare/sparse vegetation | ✅ Yes |
| 70 | Snow/Ice | ❌ No |
| 80 | Permanent water | ❌ No |
| 90 | Herbaceous wetland | ❌ No |
| 95 | Mangroves | ❌ No |
| 100 | Moss/lichen | ❌ No |

### Implementation Flow

```python
class LanduseFeasibilityIntegration:
    """
    Integrated land-use feasibility checker for optimization pipeline.
    
    Steps:
    1. Create GeoJSON from GA candidate nodes
    2. Upload to GEE as FeatureCollection
    3. Buffer each point (200m radius)
    4. Sample ESA WorldCover within buffers
    5. Compute dominant land-use class
    6. Filter to feasible locations
    7. Return filtered node list
    """
```

### Feasibility Scoring

```python
# Buffer each point and sample land-use
def check_feasibility(lat, lon, buffer_m=200):
    point = ee.Geometry.Point([lon, lat]).buffer(buffer_m)
    landuse = worldcover.reduceRegion(
        reducer=ee.Reducer.mode(),  # Most common class in buffer
        geometry=point,
        scale=10
    )
    
    # Check if dominant class is buildable
    dominant_class = landuse.get('Map')
    return dominant_class in BUILDABLE_CLASSES
```

---

## 5️⃣ Optimization Strategy Comparison

### GA-Only (Evolutionary Baseline)

| Aspect | Description |
|--------|-------------|
| **Approach** | Pure genetic algorithm exploration |
| **Strengths** | Wide exploration, identifies improvement directions |
| **Weaknesses** | No constraint awareness, may suggest infeasible locations |
| **Best For** | Initial exploration, understanding solution landscape |

### GA + MILP (Constraint-Optimized)

| Aspect | Description |
|--------|-------------|
| **Approach** | GA for global search + MILP for local refinement |
| **Strengths** | Realistic plans under budget/spatial limits |
| **Weaknesses** | No explicit user diversity modeling |
| **Best For** | Practical deployment scenarios |

### GA + MILP + PNMLR (Equity-Aware Hybrid)

| Aspect | Description |
|--------|-------------|
| **Approach** | Full pipeline with personalized utility modeling |
| **Strengths** | Balanced fairness across user groups |
| **Weaknesses** | Slight efficiency trade-off for equity |
| **Best For** | Equity-focused urban planning |

---

## 📈 Results Summary (Bangalore Case Study)

| Metric | Baseline | GA-only | GA+MILP | GA+MILP+PNMLR |
|--------|----------|---------|---------|---------------|
| **Accessibility** | 66.80 | 67.45 (+0.65) | 67.42 (+0.62) | 67.35 (+0.55) |
| **Equity Score** | 86.35 | 95.91 (+9.56) | 95.18 (+8.83) | 95.13 (+8.78) |
| **Travel Time** | 28.45 min | 26.83 (-1.62) | 27.01 (-1.44) | 27.22 (-1.23) |
| **Underserved Accessibility** | 43.57 | 46.04 (+2.47) | 46.08 (+2.51) | 45.90 (+2.33) |

---

## 🗂️ File Structure

```
PathLens/
├── optimization-pipeline/
│   ├── hybrid_ga.py              # Main GA implementation
│   ├── hybrid_milp_refiner.py    # MILP local refinement
│   ├── milp_placement.py         # Standalone MILP solver
│   ├── pnmlr_model.py            # Neural utility model
│   ├── pnmlr_profiles.py         # Dirichlet profile generation
│   ├── pnmlr_hooks.py            # GA integration hooks
│   ├── pnmlr_features.py         # Feature extraction
│   ├── train_pnmlr.py            # Model training script
│   ├── run_optimization.py       # Main entry point
│   └── run_optimized_scoring.py  # Post-optimization scoring
│
├── landuse-pipeline/
│   ├── run_feasibility.py        # GEE feasibility checker
│   ├── feasibility_filter.py     # Node filtering logic
│   ├── amenity_placement.py      # GeoJSON builder
│   ├── gee-auth.py               # GEE authentication helper
│   └── landuse-service-account.json  # GEE credentials
│
└── data/cities/{city}/
    ├── baseline/
    │   ├── nodes_with_scores.parquet
    │   └── metrics_summary.json
    └── optimized/
        ├── ga_only/
        ├── ga_milp/
        └── ga_milp_pnmlr/
            ├── nodes_with_scores.parquet
            ├── best_candidate.json
            ├── optimized_pois.json
            └── metrics_summary.json
```

---

## 🚀 Running the Pipeline

### Full Optimization (All Modes)

```bash
python run_pathlens.py --city bangalore --all-modes
```

### Single Mode

```bash
# GA-only
python optimization-pipeline/run_optimization.py --city bangalore --mode ga_only

# GA + MILP
python optimization-pipeline/run_optimization.py --city bangalore --mode ga_milp

# GA + MILP + PNMLR
python optimization-pipeline/run_optimization.py --city bangalore --mode ga_milp_pnmlr
```

### Land-Use Validation

```bash
python landuse-pipeline/run_feasibility.py --city bangalore --amenity hospital
```

---

## ✅ Key Implementation Points for Presentation

### 1. Genetic Algorithm
- ✅ Tournament selection with elitism
- ✅ Uniform crossover at amenity level
- ✅ Random mutation with budget constraints
- ✅ Greedy template initialization
- ✅ Parallel fitness evaluation

### 2. MILP Refinement
- ✅ PuLP solver with CBC backend
- ✅ 2-second time limit for responsiveness
- ✅ Worst-hexagon window selection
- ✅ Coverage maximization objective
- ✅ Separation and budget constraints
- ✅ Solution caching for efficiency

### 3. PNMLR Model
- ✅ 2-layer MLP (64→32→1)
- ✅ Dirichlet-sampled user profiles
- ✅ Average utility for equity scoring
- ✅ Pure NumPy implementation (no PyTorch dependency)
- ✅ Pickle model persistence

### 4. Land-Use Feasibility
- ✅ Google Earth Engine integration
- ✅ ESA WorldCover v200 (10m resolution)
- ✅ 200m buffer analysis
- ✅ Dominant land-class filtering
- ✅ Hard constraint in optimization

### 5. Multi-City Validation
- ✅ Bangalore (77,018 nodes)
- ✅ Chennai (37,985 nodes)
- ✅ Kolkata (20,458 nodes)
- ✅ Chandigarh (8,790 nodes)
- ✅ Navi Mumbai (4,096 nodes)

---

*Document generated for PathLens EL Project Presentation - January 2026*
