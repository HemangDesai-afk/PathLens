"use client";

import { useEffect, useState } from "react";
import { usePathLensStore } from "@/lib/store";
import { pathLensAPI } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Loader2, Activity, AlertTriangle, Fingerprint } from "lucide-react";
import { motion } from "framer-motion";

interface MarkovSummary {
  n_hexagons: number;
  iterations: number;
  converged: boolean;
  final_residual: number;
  stationary_entropy: number;
  damping_factor: number;
  self_loop_weight: number;
  city: string;
}

interface MarkovHexagon {
  h3: string;
  stationary_prob: number;
  mean_accessibility: number;
  demand_shift_ratio: number;
  demand_shift_score: number;
}

interface MarkovData {
  summary: MarkovSummary;
  hexagons: MarkovHexagon[];
}

export function MarkovInsights({ type = "baseline" }: { type?: "baseline" | "optimized" }) {
  const { selectedCity, demoMode, location } = usePathLensStore();
  const [data, setData] = useState<MarkovData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchMarkovData = async () => {
      try {
        setLoading(true);
        setError(null);
        
        if (demoMode) {
          // Dummy data for demo mode
          setData({
            summary: {
              n_hexagons: 1540,
              iterations: 124,
              converged: true,
              final_residual: 8.4e-11,
              stationary_entropy: 9.87,
              damping_factor: 0.05,
              self_loop_weight: 2.0,
              city: selectedCity
            },
            hexagons: [
              { h3: "8861892525fffff", demand_shift_score: 0.95, mean_accessibility: 12.4, demand_shift_ratio: 0.04, stationary_prob: 0.005 },
              { h3: "8861892527fffff", demand_shift_score: 0.88, mean_accessibility: 15.2, demand_shift_ratio: 0.035, stationary_prob: 0.004 },
              { h3: "8861892529fffff", demand_shift_score: 0.82, mean_accessibility: 18.1, demand_shift_ratio: 0.032, stationary_prob: 0.0045 },
              { h3: "8861892521fffff", demand_shift_score: 0.79, mean_accessibility: 20.4, demand_shift_ratio: 0.029, stationary_prob: 0.0055 },
              { h3: "8861892523fffff", demand_shift_score: 0.75, mean_accessibility: 22.8, demand_shift_ratio: 0.027, stationary_prob: 0.006 },
            ]
          });
          setLoading(false);
          return;
        }

        // Always query API
        const json = await pathLensAPI.getMarkovDemand(type, selectedCity, "ga_milp_pnmlr");
        
        if (!json.summary || Object.keys(json.summary).length === 0) {
          throw new Error("No Markov model data available for this city");
        }
        
        // Sort hexagons by demand shift score descending for the top 5 list
        if (json.hexagons && Array.isArray(json.hexagons)) {
          json.hexagons.sort((a: MarkovHexagon, b: MarkovHexagon) => b.demand_shift_score - a.demand_shift_score);
        }
        
        setData(json);
      } catch (err: any) {
        console.error("Markov data error:", err);
        setError(err.message || "Failed to load insights");
      } finally {
        setLoading(false);
      }
    };

    fetchMarkovData();
  }, [type, selectedCity, demoMode]);

  if (loading) {
    return (
      <Card className="bg-[#1b2328] border-white/5 p-4 flex flex-col items-center justify-center min-h-[200px]">
        <Loader2 className="h-6 w-6 animate-spin text-[#8fd6ff] mb-2" />
        <span className="text-sm text-gray-400">Computing Markov insights...</span>
      </Card>
    );
  }

  if (error || !data) {
    return (
      <Card className="bg-[#1b2328] border-white/5 p-4">
        <h3 className="font-semibold mb-2 flex items-center gap-2 text-white">
          <Activity className="h-4 w-4 text-[#8fd6ff]" />
          Markov Mobility Demand
        </h3>
        <div className="p-3 bg-white/5 rounded-lg border border-white/10 text-center">
          <p className="text-sm text-gray-400">Model data not available yet.</p>
          <p className="text-xs text-gray-500 mt-1">Run the data pipeline to generate predictions.</p>
        </div>
      </Card>
    );
  }

  const topHexagons = data.hexagons.slice(0, 5);
  
  // Calculate distribution for the bar (low, med, high demand shift)
  const total = data.hexagons.length || 1;
  const highDemand = data.hexagons.filter(h => h.demand_shift_score >= 0.7).length;
  const medDemand = data.hexagons.filter(h => h.demand_shift_score >= 0.3 && h.demand_shift_score < 0.7).length;
  const lowDemand = data.hexagons.filter(h => h.demand_shift_score < 0.3).length;

  return (
    <Card className="bg-[#1b2328] border-white/5 p-4 space-y-4">
      <h3 className="font-semibold flex items-center gap-2 text-white border-b border-white/5 pb-2">
        <Activity className="h-4 w-4 text-[#8fd6ff]" />
        Markov Mobility Demand
      </h3>

      {/* Summary Stats */}
      <div className="grid grid-cols-2 gap-3 text-sm">
        <div className="bg-black/20 p-2 rounded-md">
          <div className="text-gray-400 text-xs mb-1">Stationary Entropy</div>
          <div className="text-white font-mono">{data.summary.stationary_entropy.toFixed(2)}</div>
        </div>
        <div className="bg-black/20 p-2 rounded-md">
          <div className="text-gray-400 text-xs mb-1">Model Iterations</div>
          <div className="text-white font-mono">{data.summary.iterations} <span className="text-xs text-gray-500">({data.summary.converged ? 'converged' : 'maxed'})</span></div>
        </div>
      </div>

      <Separator className="bg-white/5" />

      {/* Distribution Bar */}
      <div>
        <div className="flex justify-between text-xs mb-1.5">
          <span className="text-gray-400">Demand Shift Distribution</span>
        </div>
        <div className="w-full h-3 flex overflow-hidden rounded-full mb-1">
          <div style={{ width: `${(highDemand / total) * 100}%` }} className="bg-red-500" title="High Shift" />
          <div style={{ width: `${(medDemand / total) * 100}%` }} className="bg-yellow-500" title="Medium Shift" />
          <div style={{ width: `${(lowDemand / total) * 100}%` }} className="bg-green-500" title="Low Shift" />
        </div>
        <div className="flex justify-between text-[10px] text-gray-500">
          <span>High ({((highDemand / total) * 100).toFixed(1)}%)</span>
          <span>Med ({((medDemand / total) * 100).toFixed(1)}%)</span>
          <span>Low ({((lowDemand / total) * 100).toFixed(1)}%)</span>
        </div>
      </div>

      <Separator className="bg-white/5" />

      {/* Top Underserved Hexagons */}
      <div>
        <h4 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-2 flex items-center gap-1.5">
          <AlertTriangle className="h-3 w-3 text-yellow-500" />
          Top Underserved Regions (H3)
        </h4>
        <div className="space-y-2">
          {topHexagons.map((hex, i) => (
            <motion.div 
              key={hex.h3}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: i * 0.1 }}
              className="flex items-center justify-between p-2 rounded bg-black/20 border border-white/5 hover:border-white/10 transition-colors"
            >
              <div className="flex items-center gap-2">
                <div className="w-5 text-center text-xs font-bold text-gray-600">#{i + 1}</div>
                <div>
                  <div className="text-xs text-white font-mono">{hex.h3.substring(0, 9)}...</div>
                  <div className="text-[10px] text-gray-500">Access: {hex.mean_accessibility.toFixed(1)}</div>
                </div>
              </div>
              <div className="text-right">
                <div className="text-xs font-bold text-red-400">{(hex.demand_shift_score * 100).toFixed(0)}% Shift</div>
                <div className="text-[10px] text-gray-500">P(st) = {(hex.stationary_prob * 100).toFixed(2)}%</div>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </Card>
  );
}
