'use client';

import { useEffect, useState } from 'react';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { pathLensAPI } from '@/lib/api';
import { Loader2 } from 'lucide-react';

interface MarkovHex {
  h3: string;
  stationary_prob: number | null;
  mean_accessibility: number | null;
  demand_shift_ratio: number | null;
  demand_shift_score: number | null;
}

interface MarkovSummary {
  n_hexagons: number;
  convergence_iterations: number;
  convergence_residual: number;
  stationary_entropy: number;
  demand_shift_mean: number;
  self_loop_weight?: number;
  damping?: number;
  stationary_max?: number;
  stationary_min?: number;
  top_demand_hexagons?: string[];
}

interface MarkovInsightsProps {
  type: 'baseline' | 'optimized';
}

export function MarkovInsights({ type }: MarkovInsightsProps) {
  const [hexagons, setHexagons] = useState<MarkovHex[]>([]);
  const [summary, setSummary] = useState<MarkovSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    const load = async () => {
      try {
        setLoading(true);
        setError(false);
        const data = await pathLensAPI.getMarkovDemand(type);
        setHexagons(data.hexagons || []);
        setSummary(data.summary || null);
      } catch (e) {
        console.error('Failed to load Markov data:', e);
        setError(true);
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [type]);

  if (loading) {
    return (
      <Card className="bg-[#1b2328] border-white/10 p-4">
        <div className="flex items-center justify-center h-32">
          <Loader2 className="h-6 w-6 animate-spin text-[#8fd6ff]" />
        </div>
      </Card>
    );
  }

  if (error || (!summary && hexagons.length === 0)) {
    return null; // Silently hide if no Markov data
  }

  // Sort hexagons by demand shift score descending to show top underserved
  const topDemandHexes = [...hexagons]
    .filter(h => h.demand_shift_score !== null)
    .sort((a, b) => (b.demand_shift_score ?? 0) - (a.demand_shift_score ?? 0))
    .slice(0, 5);

  // Distribution buckets for demand shift
  const buckets = [
    { label: 'Low', min: 0, max: 0.2, color: 'bg-green-500', textColor: 'text-green-400' },
    { label: 'Moderate', min: 0.2, max: 0.5, color: 'bg-yellow-500', textColor: 'text-yellow-400' },
    { label: 'High', min: 0.5, max: 0.8, color: 'bg-orange-500', textColor: 'text-orange-400' },
    { label: 'Critical', min: 0.8, max: 1.01, color: 'bg-red-500', textColor: 'text-red-400' },
  ];

  const bucketCounts = buckets.map(b => ({
    ...b,
    count: hexagons.filter(h => {
      const s = h.demand_shift_score ?? 0;
      return s >= b.min && s < b.max;
    }).length,
  }));

  const totalHexes = hexagons.length || 1;

  return (
    <div className="space-y-3">
      {/* Header */}
      <Card className="bg-[#1b2328] border-white/5 p-4">
        <div className="flex items-center justify-between mb-3">
          <h4 className="text-sm font-bold text-white flex items-center gap-2">
            <svg className="h-4 w-4 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
            </svg>
            Markov Mobility Model
          </h4>
          <Badge variant="outline" className="border-purple-500/50 text-purple-400 bg-purple-500/10 text-[10px]">
            {summary?.n_hexagons ?? hexagons.length} regions
          </Badge>
        </div>

        {/* Convergence info */}
        {summary && (
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="bg-[#101518] rounded-lg p-3">
              <p className="text-[10px] text-gray-400 uppercase tracking-wider font-semibold">Convergence</p>
              <div className="flex items-baseline gap-1 mt-1">
                <span className="text-lg font-bold text-white">{summary.convergence_iterations}</span>
                <span className="text-xs text-gray-400">iters</span>
              </div>
            </div>
            <div className="bg-[#101518] rounded-lg p-3">
              <p className="text-[10px] text-gray-400 uppercase tracking-wider font-semibold">Entropy</p>
              <div className="flex items-baseline gap-1 mt-1">
                <span className="text-lg font-bold text-white">{summary.stationary_entropy.toFixed(2)}</span>
                <span className="text-xs text-gray-400">nats</span>
              </div>
            </div>
          </div>
        )}

        {/* Demand Shift Distribution Bar */}
        <div>
          <p className="text-[10px] text-gray-400 uppercase tracking-wider font-semibold mb-2">
            Demand Shift Distribution
          </p>
          <div className="flex w-full h-6 rounded-md overflow-hidden gap-[2px]">
            {bucketCounts.map((b) => {
              const pct = (b.count / totalHexes) * 100;
              if (pct < 1) return null;
              return (
                <div
                  key={b.label}
                  className={`${b.color} opacity-70 hover:opacity-100 transition-opacity relative group`}
                  style={{ width: `${pct}%` }}
                >
                  <div className="hidden group-hover:block absolute -top-10 left-1/2 -translate-x-1/2 bg-black/90 text-white text-[10px] px-2 py-1 rounded whitespace-nowrap z-10">
                    {b.label}: {b.count} ({pct.toFixed(0)}%)
                  </div>
                </div>
              );
            })}
          </div>
          <div className="flex justify-between mt-1">
            {bucketCounts.map(b => (
              <div key={b.label} className="flex items-center gap-1">
                <span className={`size-2 rounded-full ${b.color}`}></span>
                <span className="text-[10px] text-gray-400">{b.label}</span>
              </div>
            ))}
          </div>
        </div>
      </Card>

      {/* Top Underserved Regions */}
      {topDemandHexes.length > 0 && (
        <Card className="bg-[#1b2328] border-white/5 p-4">
          <h4 className="text-sm font-bold text-white mb-3 flex items-center gap-2">
            <svg className="h-4 w-4 text-red-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-2.5L13.732 4c-.77-.833-1.964-.833-2.732 0L4.082 16.5c-.77.833.192 2.5 1.732 2.5z" />
            </svg>
            Top Underserved Regions
          </h4>
          <div className="space-y-2">
            {topDemandHexes.map((hex, i) => {
              const score = hex.demand_shift_score ?? 0;
              const barColor = score > 0.8 ? 'bg-red-500' : score > 0.5 ? 'bg-orange-500' : 'bg-yellow-500';
              return (
                <div key={hex.h3} className="bg-[#101518] rounded-lg p-2.5">
                  <div className="flex justify-between items-center mb-1.5">
                    <span className="text-xs text-gray-300 font-mono truncate max-w-[140px]" title={hex.h3}>
                      {hex.h3.slice(0, 4)}...{hex.h3.slice(-4)}
                    </span>
                    <span className="text-xs font-bold text-white">
                      {(score * 100).toFixed(0)}%
                    </span>
                  </div>
                  <div className="w-full h-1.5 bg-white/10 rounded-full overflow-hidden">
                    <div
                      className={`h-full rounded-full ${barColor}`}
                      style={{ width: `${score * 100}%` }}
                    />
                  </div>
                  <div className="flex justify-between mt-1">
                    <span className="text-[10px] text-gray-500">
                      π = {(hex.stationary_prob ?? 0).toExponential(2)}
                    </span>
                    <span className="text-[10px] text-gray-500">
                      Access: {((hex.mean_accessibility ?? 0) * 100).toFixed(1)}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}
    </div>
  );
}
