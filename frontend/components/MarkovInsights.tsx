"use client";

import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Activity, TrendingUp, Zap, Info } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { pathLensAPI, MarkovData, MarkovHexagon } from "@/lib/api";

interface MarkovInsightsProps {
  onToggleLayer?: (show: boolean, hexagons: MarkovHexagon[]) => void;
  type?: 'baseline' | 'optimized';
  mode?: string;
}

export function MarkovInsights({ onToggleLayer, type = 'baseline', mode }: MarkovInsightsProps) {
  const [data, setData] = useState<MarkovData | null>(null);
  const [loading, setLoading] = useState(true);
  const [showLayer, setShowLayer] = useState(false);

  useEffect(() => {
    const fetchData = async () => {
      try {
        const result = await pathLensAPI.getMarkovDemand(undefined, type, mode);
        setData(result);
      } catch (err) {
        console.warn("Failed to load Markov demand data:", err);
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [type, mode]);

  if (loading) {
    return (
      <Card className="bg-[#1b2328] border-white/5 p-4 animate-pulse">
        <div className="h-4 bg-white/10 rounded w-3/4 mb-3"></div>
        <div className="h-3 bg-white/10 rounded w-1/2"></div>
      </Card>
    );
  }

  if (!data?.available || !data.summary) {
    return null;
  }

  const { summary } = data;

  return (
    <Card className="bg-[#1b2328] border-white/5 p-4 text-white">
      <div className="flex items-center justify-between mb-4">
        <h3 className="font-semibold flex items-center gap-2">
          <Zap className="h-4 w-4 text-amber-400" />
          Markov Mobility
        </h3>
        <Badge
          variant="outline"
          className={
            summary.converged
              ? "border-green-500/50 text-green-400 bg-green-500/10 text-[10px]"
              : "border-red-500/50 text-red-400 bg-red-500/10 text-[10px]"
          }
        >
          {summary.converged ? "Converged" : "Not Converged"}
        </Badge>
      </div>

      <div className="bg-amber-400/5 border border-amber-400/10 rounded-lg p-3 mb-4 flex items-center justify-between">
        <div className="flex flex-col gap-0.5">
          <Label htmlFor="markov-layer" className="text-xs font-medium text-amber-200 cursor-pointer">
            Visualize Potential Demand
          </Label>
          <p className="text-[10px] text-amber-400/60 leading-tight">
            Shows underserved high-flow corridors on map.
          </p>
        </div>
        <Switch 
          id="markov-layer"
          checked={showLayer}
          onCheckedChange={(checked) => {
            setShowLayer(checked);
            if (onToggleLayer && data) {
              onToggleLayer(checked, data.hexagons);
            }
          }}
          className="data-[state=checked]:bg-amber-500"
        />
      </div>

      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div className="bg-[#161e23] rounded-lg p-3">
            <p className="text-[10px] text-gray-400 uppercase tracking-wider mb-1">
              Hexagons
            </p>
            <p className="text-lg font-bold">
              {summary.n_hexagons?.toLocaleString()}
            </p>
          </div>
          <div className="bg-[#161e23] rounded-lg p-3">
            <p className="text-[10px] text-gray-400 uppercase tracking-wider mb-1">
              Iterations
            </p>
            <p className="text-lg font-bold">
              {summary.iterations}
            </p>
          </div>
        </div>

        <div className="space-y-2">
          <DemandBar
            label="Mean Demand Shift"
            value={summary.mean_demand_shift}
            icon={<Activity className="h-3 w-3" />}
            color="text-[#8fd6ff]"
            description="Average service gap across the city hubs."
          />
          <DemandBar
            label="Max Demand Shift"
            value={summary.max_demand_shift}
            icon={<TrendingUp className="h-3 w-3" />}
            color="text-amber-400"
            description="The most underserved high-movement hub (normalized to 1.0)."
          />
        </div>

        <div className="flex justify-between items-center text-xs pt-1 border-t border-white/5 group relative">
          <div className="flex items-center gap-1.5 cursor-help">
            <span className="text-gray-500">Distribution Entropy</span>
            <Info className="h-3 w-3 text-gray-600" />
            <div className="absolute bottom-full left-0 mb-2 w-48 p-2 bg-[#1b2328] border border-white/10 rounded shadow-xl opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-50 text-[10px] text-gray-300">
              Measures how spread out or concentrated traffic flow is. Higher means more uniform flow.
            </div>
          </div>
          <span className="font-mono">
            {summary.entropy?.toFixed(2)}
          </span>
        </div>

        {summary.top_demand_hexes && summary.top_demand_hexes.length > 0 && (
          <div className="pt-2 border-t border-white/5">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider mb-2">
              Top Demand Zones
            </p>
            <div className="space-y-1.5">
              {summary.top_demand_hexes.slice(0, 5).map((hex: any, i: number) => (
                <div key={hex.h3} className="flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2">
                    <span className="text-amber-400/70 font-mono text-[10px] w-4">#{i + 1}</span>
                    <span className="text-gray-400 font-mono text-[10px] truncate max-w-[120px]">{hex.h3}</span>
                  </div>
                  <span className="font-mono">{hex.demand_shift.toFixed(3)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}

function DemandBar({ label, value, icon, color, description }: { label: string; value: number; icon: React.ReactNode; color: string; description?: string; }) {
  const percentage = Math.min(value * 100, 100);
  return (
    <div className="group relative">
      <div className="flex justify-between items-center mb-1">
        <div className="flex items-center gap-1.5 cursor-help">
          <span className={color}>{icon}</span>
          <span className="text-xs text-gray-400">{label}</span>
          <Info className="h-2.5 w-2.5 text-gray-600 opacity-0 group-hover:opacity-100 transition-opacity" />
        </div>
        <span className={`text-xs font-bold ${color}`}>{value?.toFixed(3)}</span>
      </div>
      {description && (
        <div className="absolute bottom-full left-0 mb-2 w-48 p-2 bg-[#1b2328] border border-white/10 rounded shadow-xl opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-50 text-[10px] text-gray-300">
          {description}
        </div>
      )}
      <div className="w-full h-1.5 bg-[#27333a] rounded-full overflow-hidden">
        <div
          className={`h-full ${color.replace("text-", "bg-")} transition-all rounded-full`}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  );
}
