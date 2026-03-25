"use client";

import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Activity, TrendingUp, Zap, Info, ArrowLeftRight } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { pathLensAPI, MarkovData, MarkovHexagon } from "@/lib/api";
import { cn } from "@/lib/utils";

interface MarkovInsightsProps {
  onToggleLayer?: (show: boolean, hexagons: MarkovHexagon[]) => void;
  type?: 'baseline' | 'optimized';
  mode?: string;
}

export function MarkovInsights({ onToggleLayer, type = 'baseline', mode }: MarkovInsightsProps) {
  const [data, setData] = useState<MarkovData | null>(null);
  const [loading, setLoading] = useState(true);
  const [showLayer, setShowLayer] = useState(false);
  const [activeView, setActiveView] = useState<'baseline' | 'optimized'>(type);

  useEffect(() => {
    const fetchData = async () => {
      try {
        setLoading(true);
        const result = await pathLensAPI.getMarkovDemand(undefined, activeView, mode);
        setData(result);
        
        // If the layer is already showing, update the hexagons on the map immediately
        if (showLayer && onToggleLayer && result.available) {
          onToggleLayer(true, result.hexagons);
        }
      } catch (err) {
        console.warn("Failed to load Markov demand data:", err);
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [activeView, mode]);

  // Sync activeView with type prop if it changes from outside
  useEffect(() => {
    setActiveView(type);
  }, [type]);

  if (loading && !data) {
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
        <div className="flex flex-col gap-1">
          <h3 className="font-semibold flex items-center gap-2">
            <Zap className="h-4 w-4 text-amber-400" />
            Markov Mobility
          </h3>
          <p className="text-[10px] text-gray-500">Service gap analysis</p>
        </div>
        <Badge
          variant="outline"
          className={cn(
            "text-[10px] px-2 py-0 h-5",
            summary.converged
              ? "border-green-500/50 text-green-400 bg-green-500/10"
              : "border-red-500/50 text-red-400 bg-red-500/10"
          )}
        >
          {summary.converged ? "Converged" : "Not Converged"}
        </Badge>
      </div>

      {/* Comparison Switch (Only show in Optimized mode or if initialized as optimized) */}
      {type === 'optimized' && (
        <div className="mb-4 pb-4 border-b border-white/5">
          <Tabs 
            value={activeView} 
            onValueChange={(val) => setActiveView(val as 'baseline' | 'optimized')}
            className="w-full"
          >
            <TabsList className="grid grid-cols-2 w-full bg-[#161e23] h-8 p-1">
              <TabsTrigger 
                value="baseline" 
                className="text-[10px] h-6 data-[state=active]:bg-[#1b2328] data-[state=active]:text-amber-400"
              >
                Baseline
              </TabsTrigger>
              <TabsTrigger 
                value="optimized" 
                className="text-[10px] h-6 data-[state=active]:bg-[#1b2328] data-[state=active]:text-amber-400"
              >
                Optimized
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
      )}

      <div className={cn(
        "bg-amber-400/5 border border-amber-400/10 rounded-lg p-3 mb-4 flex items-center justify-between transition-colors",
        showLayer && "bg-amber-400/10 border-amber-400/30"
      )}>
        <div className="flex flex-col gap-0.5">
          <Label htmlFor="markov-layer" className="text-xs font-bold text-amber-200 cursor-pointer flex items-center gap-1.5">
            Visualize Potential Demand
          </Label>
          <p className="text-[10px] text-amber-400/60 leading-tight">
            Showing {activeView} demand layer.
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

      <div className={cn("space-y-3 transition-opacity", loading && "opacity-50")}>
        <div className="grid grid-cols-2 gap-3">
          <div className="bg-[#161e23] border border-white/5 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider mb-1">
              Hexagons
            </p>
            <p className="text-lg font-bold">
              {summary.n_hexagons?.toLocaleString()}
            </p>
          </div>
          <div className="bg-[#161e23] border border-white/5 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider mb-1">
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
            description="The most underserved high-movement hub."
          />
        </div>

        <div className="flex justify-between items-center text-xs pt-1 border-t border-white/5 group relative">
          <div className="flex items-center gap-1.5 cursor-help">
            <span className="text-gray-500 text-[10px]">Flow Entropy</span>
            <Info className="h-3 w-3 text-gray-600" />
            <div className="absolute bottom-full left-0 mb-2 w-48 p-2 bg-[#1b2328] border border-white/10 rounded shadow-xl opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-50 text-[10px] text-gray-300">
              Measures how spread out traffic flow is. Higher means more uniform flow.
            </div>
          </div>
          <span className="font-mono text-[10px]">
            {summary.entropy?.toFixed(2)}
          </span>
        </div>

        {activeView === 'optimized' && summary.improvement_pct && (
          <div className="text-[10px] p-2 bg-green-500/10 border border-green-500/20 rounded text-green-400 flex items-center gap-2">
            <ArrowLeftRight className="h-3 w-3" />
            <span>Demand coverage improved by {summary.improvement_pct}% in hotspots.</span>
          </div>
        )}

        {summary.top_demand_hexes && summary.top_demand_hexes.length > 0 && (
          <div className="pt-2 border-t border-white/5">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider mb-2">
              Top Demand Zones
            </p>
            <div className="space-y-1.5">
              {summary.top_demand_hexes.slice(0, 5).map((hex: any, i: number) => (
                <div key={hex.h3} className="flex items-center justify-between text-[10px]">
                  <div className="flex items-center gap-2">
                    <span className="text-amber-400/70 font-mono w-4">#{i + 1}</span>
                    <span className="text-gray-400 font-mono truncate max-w-[120px]">{hex.h3}</span>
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
          <span className="text-[10px] text-gray-400">{label}</span>
          <Info className="h-2.5 w-2.5 text-gray-600 opacity-0 group-hover:opacity-100 transition-opacity" />
        </div>
        <span className={cn("text-[10px] font-bold", color)}>{value?.toFixed(3)}</span>
      </div>
      {description && (
        <div className="absolute bottom-full left-0 mb-2 w-48 p-2 bg-[#1b2328] border border-white/10 rounded shadow-xl opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-50 text-[10px] text-gray-300">
          {description}
        </div>
      )}
      <div className="w-full h-1 bg-[#27333a] rounded-full overflow-hidden">
        <div
          className={cn("h-full transition-all rounded-full", color.replace("text-", "bg-"))}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  );
}
