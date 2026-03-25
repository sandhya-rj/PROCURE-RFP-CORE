'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { rfpApi } from '@/lib/api';
import type { RFPOpportunitySummary } from '@/types';

const DOMAIN_COLORS: Record<string, string> = {
  AI: 'bg-purple-100 text-purple-700',
  'Cloud Computing': 'bg-blue-100 text-blue-700',
  Cybersecurity: 'bg-red-100 text-red-700',
  'Data Analytics': 'bg-green-100 text-green-700',
  GovTech: 'bg-yellow-100 text-yellow-700',
  'Digital Transformation': 'bg-indigo-100 text-indigo-700',
  Other: 'bg-gray-100 text-gray-600',
};

function ScoreBar({ score }: { score: number }) {
  const pct = (score / 10) * 100;
  const color = score >= 7.5 ? 'bg-emerald-500' : score >= 5 ? 'bg-amber-400' : 'bg-red-400';
  return (
    <div className="flex items-center gap-3">
      <div className="flex-1 bg-gray-200 rounded-full h-2.5">
        <div className={`${color} h-2.5 rounded-full`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-sm font-bold text-gray-700 w-10 text-right">{score.toFixed(1)}</span>
    </div>
  );
}

export default function RecommendationsPage() {
  const [recommendations, setRecommendations] = useState<RFPOpportunitySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [minScore, setMinScore] = useState(7.0);
  const [domain, setDomain] = useState('');

  useEffect(() => { loadRecommendations(); }, [minScore, domain]);

  async function loadRecommendations() {
    setLoading(true);
    try {
      const data = await rfpApi.recommendations({
        limit: 50,
        min_score: minScore,
        domain: domain || undefined,
      });
      setRecommendations(data.items);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }

  const formatValue = (v?: number) => {
    if (!v) return 'N/A';
    if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
    return `$${v.toLocaleString()}`;
  };

  const daysLeft = (d?: string) => {
    if (!d) return null;
    const diff = Math.floor((new Date(d).getTime() - Date.now()) / 86400000);
    if (diff < 0) return null;
    return `${diff}d`;
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Bid Recommendations</h1>
        <p className="text-gray-500 mt-1">AI-scored opportunities recommended for bidding</p>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap gap-4 items-center">
        <div className="flex items-center gap-2">
          <label className="text-sm text-gray-600">Min Score:</label>
          <input
            type="range"
            min={0}
            max={10}
            step={0.5}
            value={minScore}
            onChange={(e) => setMinScore(parseFloat(e.target.value))}
            className="w-32"
          />
          <span className="text-sm font-semibold text-gray-700 w-8">{minScore}</span>
        </div>
        <select
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          className="border border-gray-200 rounded-lg px-3 py-2 text-sm"
        >
          <option value="">All Domains</option>
          {['AI', 'Cloud Computing', 'Cybersecurity', 'Data Analytics', 'GovTech', 'Digital Transformation'].map((d) => (
            <option key={d}>{d}</option>
          ))}
        </select>
        <span className="text-sm text-gray-400 ml-auto">{recommendations.length} opportunities</span>
      </div>

      {/* Results */}
      {loading ? (
        <div className="text-center py-16 text-gray-400">
          <div className="animate-spin text-3xl mb-2">⟳</div>
          Loading recommendations...
        </div>
      ) : recommendations.length === 0 ? (
        <div className="bg-white rounded-xl border border-gray-200 p-16 text-center text-gray-400">
          <div className="text-5xl mb-4">🎯</div>
          <p className="text-lg font-medium">No recommendations found</p>
          <p className="text-sm mt-1">Try lowering the minimum score or run AI analysis on opportunities.</p>
          <Link href="/" className="text-blue-600 hover:underline text-sm mt-3 block">
            Go to dashboard →
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {recommendations.map((rec) => (
            <Link
              key={rec.id}
              href={`/rfps/${rec.id}`}
              className="bg-white rounded-xl border border-gray-200 hover:border-blue-200 hover:shadow-md p-6 transition-all block"
            >
              <div className="flex items-start justify-between gap-3 mb-3">
                <div className="flex-1 min-w-0">
                  <h3 className="font-semibold text-gray-800 line-clamp-2 leading-snug">{rec.title}</h3>
                  <p className="text-sm text-gray-500 mt-1">{rec.agency}</p>
                </div>
                <div className="flex flex-col items-end shrink-0 gap-1">
                  {rec.recommendation && (
                    <span className={`text-xs px-2.5 py-1 rounded-full font-semibold border ${
                      rec.recommendation === 'BID' ? 'bg-emerald-100 text-emerald-700 border-emerald-200' :
                      rec.recommendation === 'REVIEW' ? 'bg-amber-100 text-amber-700 border-amber-200' :
                      'bg-red-100 text-red-700 border-red-200'
                    }`}>
                      {rec.recommendation}
                    </span>
                  )}
                </div>
              </div>

              {rec.relevance_score != null && (
                <div className="mb-4">
                  <ScoreBar score={rec.relevance_score} />
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                {rec.domain && (
                  <span className={`text-xs px-2 py-0.5 rounded-full ${DOMAIN_COLORS[rec.domain] || DOMAIN_COLORS.Other}`}>
                    {rec.domain}
                  </span>
                )}
                <span className="text-xs bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full">{rec.procurement_type}</span>
                <span className="text-xs text-gray-400">{formatValue(rec.estimated_value)}</span>
                {rec.submission_deadline && daysLeft(rec.submission_deadline) && (
                  <span className="text-xs text-gray-400 ml-auto">⏰ {daysLeft(rec.submission_deadline)}</span>
                )}
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
