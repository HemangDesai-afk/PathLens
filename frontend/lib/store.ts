import { create } from 'zustand';

export interface Node {
  osmid: string;
  x: number;
  y: number;
  accessibility_score?: number;
  walkability_score?: number;
  equity_score?: number;
  travel_time_min?: number;
  betweenness_centrality?: number;
  dist_to_school?: number;
  dist_to_hospital?: number;
  dist_to_park?: number;
}

export interface Suggestion {
  type: string;
  geometry: {
    type: string;
    coordinates: [number, number];
  } | null;
  properties: {
    // Frontend naming
    id?: string;
    amenity_type?: string;
    expected_impact?: number;
    affected_nodes?: number;
    land_availability?: 'feasible' | 'limited' | 'unavailable';
    available_area_sqm?: number;
    satellite_confidence?: number;
    description?: string;
    impact_score?: number;
    cost_estimate?: string | number;
    // Backend naming (from optimization POIs)
    osmid?: string;
    amenity?: string;
    travel_time_min?: number;
    distance_m?: number;
    source?: string;
    optimization_mode?: string;
    mode_name?: string;
    lon?: number;
    lat?: number;
  };
}

export interface MarkovHex {
  h3: string;
  coordinates: [number, number][];
  demand_shift: number;
}

interface PathLensState {
  // Location & Config
  location: string;
  customBounds: {
    north: number;
    south: number;
    east: number;
    west: number;
  } | null;
  budget: number;
  maxAmenities: number;
  addSchools: boolean;
  addHospitals: boolean;
  addParks: boolean;
  addBusStations: boolean;
  demoMode: boolean;
  selectedCity: string;

  // Data
  baselineNodes: Node[];
  optimizedNodes: Node[];
  existingPois: Suggestion[]; // Re-using Suggestion type as it fits Feature structure
  suggestions: Suggestion[];
  selectedSuggestionIds: Set<string>;
  markovHexagons: MarkovHex[];

  // Loading states
  isOptimizing: boolean;
  isRescoring: boolean;
  optimizationProgress: string;

  // Metrics
  baselineScore: number;
  optimizedScore: number;
  currentScore: number;

  // Map container for report generation
  mapContainer: HTMLDivElement | null;

  // Actions
  setLocation: (location: string) => void;
  setCustomBounds: (bounds: { north: number; south: number; east: number; west: number; } | null) => void;
  setBudget: (budget: number) => void;
  setMaxAmenities: (max: number) => void;
  setAddSchools: (add: boolean) => void;
  setAddHospitals: (add: boolean) => void;
  setAddParks: (add: boolean) => void;
  setAddBusStations: (add: boolean) => void;
  setDemoMode: (demoMode: boolean) => void;
  setSelectedCity: (city: string) => void;
  setBaselineNodes: (nodes: Node[]) => void;
  setOptimizedNodes: (nodes: Node[]) => void;
  setExistingPois: (pois: Suggestion[]) => void;
  setSuggestions: (suggestions: Suggestion[]) => void;
  toggleSuggestion: (id: string) => void;
  selectAllSuggestions: () => void;
  setMarkovHexagons: (hexagons: MarkovHex[]) => void;
  setIsOptimizing: (optimizing: boolean) => void;
  setIsRescoring: (rescoring: boolean) => void;
  setOptimizationProgress: (progress: string) => void;
  setBaselineScore: (score: number) => void;
  setOptimizedScore: (score: number) => void;
  setCurrentScore: (score: number) => void;
  setMapContainer: (container: HTMLDivElement | null) => void;
  reset: () => void;
}

export const usePathLensStore = create<PathLensState>((set) => ({
  // Initial state
  location: '',
  selectedCity: typeof window !== 'undefined' 
    ? (sessionStorage.getItem('selectedCity') === 'bengaluru' ? 'bangalore' : sessionStorage.getItem('selectedCity') || 'bangalore') 
    : 'bangalore',
  customBounds: null,
  budget: 50000000,
  maxAmenities: 10,
  addSchools: true,
  addHospitals: true,
  addParks: true,
  addBusStations: false,
  baselineNodes: [],
  optimizedNodes: [],
  existingPois: [],
  suggestions: [],
  selectedSuggestionIds: new Set(),
  markovHexagons: [],
  isOptimizing: false,
  isRescoring: false,
  optimizationProgress: '',
  baselineScore: 0,
  optimizedScore: 0,
  currentScore: 0,
  demoMode: false,
  mapContainer: null,

  // Actions
  setLocation: (location) => set({ location }),
  setCustomBounds: (customBounds) => set({ customBounds }),
  setBudget: (budget) => set({ budget }),
  setMaxAmenities: (maxAmenities) => set({ maxAmenities }),
  setAddSchools: (addSchools) => set({ addSchools }),
  setAddHospitals: (addHospitals) => set({ addHospitals }),
  setAddParks: (addParks) => set({ addParks }),
  setAddBusStations: (addBusStations) => set({ addBusStations }),
  setDemoMode: (demoMode) => set({ demoMode }),
  setSelectedCity: (selectedCity) => {
    if (typeof window !== 'undefined') {
      sessionStorage.setItem('selectedCity', selectedCity);
    }
    set({ selectedCity });
  },
  setBaselineNodes: (baselineNodes) => set({ baselineNodes }),
  setOptimizedNodes: (optimizedNodes) => set({ optimizedNodes }),
  setExistingPois: (existingPois) => set({ existingPois }),
  setSuggestions: (suggestions) => set({ suggestions }),
  toggleSuggestion: (id) =>
    set((state) => {
      const newSet = new Set(state.selectedSuggestionIds);
      if (newSet.has(id)) {
        newSet.delete(id);
      } else {
        newSet.add(id);
      }
      return { selectedSuggestionIds: newSet };
    }),
  setMarkovHexagons: (markovHexagons) => set({ markovHexagons }),
  selectAllSuggestions: () =>
    set((state) => {
      const allIds = new Set(
        state.suggestions
          .map(s => s.properties.id || s.properties.osmid)
          .filter((id): id is string => id !== undefined)
      );
      return { selectedSuggestionIds: allIds };
    }),
  setIsOptimizing: (isOptimizing) => set({ isOptimizing }),
  setIsRescoring: (isRescoring) => set({ isRescoring }),
  setOptimizationProgress: (optimizationProgress) => set({ optimizationProgress }),
  setBaselineScore: (baselineScore) => set({ baselineScore }),
  setOptimizedScore: (optimizedScore) => set({ optimizedScore }),
  setCurrentScore: (currentScore) => set({ currentScore }),
  setMapContainer: (mapContainer) => set({ mapContainer }),
  reset: () =>
    set({
      // Preserve selectedCity and location config
      baselineNodes: [],
      optimizedNodes: [],
      existingPois: [],
      suggestions: [],
      selectedSuggestionIds: new Set(),
      markovHexagons: [],
      isOptimizing: false,
      isRescoring: false,
      optimizationProgress: '',
      baselineScore: 0,
      optimizedScore: 0,
      currentScore: 0,
    }),
}));
