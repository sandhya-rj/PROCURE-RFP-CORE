'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { rfpApi, taskApi, systemApi } from '@/lib/api';
import type { RFPOpportunitySummary, RecommendationsResponse, SystemHealth } from '@/types';

const DOMAIN_COLORS: Record<string, string> = {
  AI: 'bg-purple-100 text-purple-800',
  'Cloud Computing': 'bg-blue-100 text-blue-800',
  Cybersecurity: 'bg-red-100 text-red-800',
  'Data Analytics': 'bg-green-100 text-green-800',
  GovTech: 'bg-yellow-100 text-yellow-800',
  'Digital Transformation': 'bg-indigo-100 text-indigo-800',
  'IT Services': 'bg-gray-100 text-gray-800',
  Other: 'bg-slate-100 text-slate-600',
};

const REC_COLORS: Record<string, string> = {
  BID: 'bg-emerald-100 text-emerald-800 border border-emerald-200',
  REVIEW: 'bg-amber-100 text-amber-800 border border-amber-200',
  NO_BID: 'bg-red-100 text-red-700 border border-red-200',
};

function ScoreBar({ score }: { score?: number }) {
  const s = score ?? 0;
  const pct = (s / 10) * 100;
  const color = s >= 7.5 ? 'bg-emerald-500' : s >= 5 ? 'bg-amber-400' : 'bg-red-400';
  return (
    <div className="flex items-center gap-2">
      <div className="flex-1 bg-gray-200 rounded-full h-2">
        <div className={`${color} h-2 rounded-full transition-all`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-semibold text-gray-700 w-8 text-right">{s.toFixed(1)}</span>
    </div>
  );
}

function StatCard({ title, value, icon, color }: {
  title: string; value: string | number; icon: string; color: string;
}) {
  return (
    <div className={`${color} rounded-xl p-6 shadow-sm border border-white/20`}>
      <div className="flex items-center justify-between mb-3">
        <span className="text-2xl">{icon}</span>
      </div>
      <div className="text-3xl font-bold text-gray-800">{value}</div>
      <div className="text-sm text-gray-600 mt-1">{title}</div>
    </div>
  );
}

export default function DashboardOverview() {
  const [rfps, setRfps] = useState<RFPOpportunitySummary[]>([]);
  const [recommendations, setRecommendations] = useState<RFPOpportunitySummary[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [crawling, setCrawling] = useState(false);
  const [stats, setStats] = useState({
    total: 0, active: 0, analyzed: 0, bid_recommendations: 0,
  });

  useEffect(() => {
    loadDashboard();
  }, []);

  async function loadDashboard() {
    setLoading(true);
    try {
      const [rfpData, recData, healthData] = await Promise.allSettled([
        rfpApi.list({ page: 1, size: 50, sort_by: 'created_at', sort_order: 'desc' }),
        rfpApi.recommendations({ limit: 10, min_score: 6.0 }),
        systemApi.health(),
      ]);

      if (rfpData.status === 'fulfilled') {
        setRfps(rfpData.value.items);
        const items = rfpData.value.items;
        setStats({
          total: rfpData.value.total,
          active: items.filter((r) => r.status === 'ACTIVE').length,
          analyzed: items.filter((r) => r.ai_analyzed).length,
          bid_recommendations: items.filter((r) => r.recommendation === 'BID').length,
        });
      }
      if (recData.status === 'fulfilled') setRecommendations(recData.value.items);
      if (healthData.status === 'fulfilled') setHealth(healthData.value);
    } catch (e) {
      console.error('Dashboard load error:', e);
    } finally {
      setLoading(false);
    }
  }

  async function handleTriggerCrawl() {
    setCrawling(true);
    try {
      await taskApi.triggerCrawlAll();
      setTimeout(loadDashboard, 3000);
    } catch (e) {
      console.error('Crawl trigger error:', e);
    } finally {
      setTimeout(() => setCrawling(false), 5000);
    }
  }

  const formatValue = (v?: number) => {
    if (!v) return 'N/A';
    if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
    if (v >= 1_000) return `$${(v / 1_000).toFixed(0)}K`;
    return `$${v.toLocaleString()}`;
  };

  const daysLeft = (d?: string) => {
    if (!d) return null;
    const diff = Math.floor((new Date(d).getTime() - Date.now()) / 86400000);
    if (diff < 0) return 'Expired';
    if (diff === 0) return 'Today';
    return `${diff}d`;
  };

  const serviceStatus = (name: string) => {
    const svc = health?.services?.[name as keyof typeof health.services];
    return svc?.status === 'healthy' || svc?.status === 'green' || svc?.status === 'yellow';
  };

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">Procurement Intelligence</h1>
          <p className="text-gray-500 mt-1">AI-powered government contract discovery and analysis</p>
        </div>
        <div className="flex gap-3">
          <button
            onClick={handleTriggerCrawl}
            disabled={crawling}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg font-medium transition-colors"
          >
            {crawling ? (
              <><span className="animate-spin">⟳</span> Crawling...</>
            ) : (
              <><span>⟳</span> Run Crawlers</>
            )}
          </button>
          <button
            onClick={loadDashboard}
            className="flex items-center gap-2 bg-white hover:bg-gray-50 border border-gray-200 text-gray-700 px-4 py-2 rounded-lg font-medium transition-colors"
          >
            ↻ Refresh
          </button>
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard title="Total Opportunities" value={stats.total} icon="📋" color="bg-blue-50" />
        <StatCard title="Active RFPs" value={stats.active} icon="✅" color="bg-green-50" />
        <StatCard title="AI Analyzed" value={stats.analyzed} icon="🤖" color="bg-purple-50" />
        <StatCard title="Bid Recommendations" value={stats.bid_recommendations} icon="🎯" color="bg-emerald-50" />
      </div>

      {/* Service Health */}
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <h2 className="font-semibold text-gray-800 mb-3 flex items-center gap-2">
          <span>🔧</span> System Services
          <span className={`ml-auto text-xs px-2 py-1 rounded-full ${health?.status === 'healthy' ? 'bg-green-100 text-green-700' : 'bg-yellow-100 text-yellow-700'}`}>
            {health?.status || 'checking...'}
          </span>
        </h2>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          {(['database', 'elasticsearch', 'chromadb', 'celery', 'ollama'] as const).map((svc) => (
            <div key={svc} className="flex items-center gap-2 p-2 bg-gray-50 rounded-lg">
              <span className={`w-2 h-2 rounded-full ${serviceStatus(svc) ? 'bg-green-400' : 'bg-red-400'}`} />
              <span className="text-xs text-gray-600 capitalize">{svc}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
        {/* Top Recommendations */}
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
            <h2 className="font-semibold text-gray-800 flex items-center gap-2">
              <span>🎯</span> Top Bid Recommendations
            </h2>
            <Link href="/recommendations" className="text-xs text-blue-600 hover:underline">
              View all →
            </Link>
          </div>
          {loading ? (
            <div className="p-8 text-center text-gray-400">Loading...</div>
          ) : recommendations.length === 0 ? (
            <div className="p-8 text-center text-gray-400">
              <div className="text-3xl mb-2">🤖</div>
              <p>No recommendations yet. Run AI analysis first.</p>
            </div>
          ) : (
            <div className="divide-y divide-gray-50">
              {recommendations.slice(0, 6).map((rec) => (
                <Link key={rec.id} href={`/rfps/${rec.id}`} className="block px-6 py-4 hover:bg-gray-50 transition-colors">
                  <div className="flex items-start justify-between gap-3 mb-2">
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-gray-800 text-sm line-clamp-1">{rec.title}</p>
                      <p className="text-xs text-gray-500 mt-0.5">{rec.agency}</p>
                    </div>
                    {rec.recommendation && (
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium shrink-0 ${REC_COLORS[rec.recommendation]}`}>
                        {rec.recommendation}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    {rec.domain && (
                      <span className={`text-xs px-2 py-0.5 rounded-full ${DOMAIN_COLORS[rec.domain] || DOMAIN_COLORS.Other}`}>
                        {rec.domain}
                      </span>
                    )}
                    <span className="text-xs text-gray-400">{formatValue(rec.estimated_value)}</span>
                    {rec.submission_deadline && (
                      <span className="text-xs text-gray-400 ml-auto">
                        ⏰ {daysLeft(rec.submission_deadline)}
                      </span>
                    )}
                  </div>
                  {rec.relevance_score != null && (
                    <div className="mt-2">
                      <ScoreBar score={rec.relevance_score} />
                    </div>
                  )}
                </Link>
              ))}
            </div>
          )}
        </div>

        {/* Recent Opportunities */}
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
            <h2 className="font-semibold text-gray-800 flex items-center gap-2">
              <span>📋</span> Recent Opportunities
            </h2>
            <Link href="/rfps" className="text-xs text-blue-600 hover:underline">
              View all →
            </Link>
          </div>
          {loading ? (
            <div className="p-8 text-center text-gray-400">Loading...</div>
          ) : rfps.length === 0 ? (
            <div className="p-8 text-center text-gray-400">
              <div className="text-3xl mb-2">📭</div>
              <p>No opportunities yet. Run crawlers to discover contracts.</p>
              <button
                onClick={handleTriggerCrawl}
                className="mt-3 text-blue-600 text-sm hover:underline"
              >
                Run crawlers now →
              </button>
            </div>
          ) : (
            <div className="divide-y divide-gray-50">
              {rfps.slice(0, 8).map((rfp) => (
                <Link key={rfp.id} href={`/rfps/${rfp.id}`} className="block px-6 py-3 hover:bg-gray-50 transition-colors">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-gray-800 line-clamp-1">{rfp.title}</p>
                      <p className="text-xs text-gray-500">{rfp.agency}</p>
                    </div>
                    <div className="flex flex-col items-end gap-1 shrink-0">
                      <span className={`text-xs px-2 py-0.5 rounded-full ${
                        rfp.status === 'ACTIVE' ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500'
                      }`}>
                        {rfp.status}
                      </span>
                      {rfp.ai_analyzed ? (
                        <span className="text-xs text-purple-600">🤖 analyzed</span>
                      ) : (
                        <span className="text-xs text-gray-400">pending</span>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 mt-1">
                    <span className="text-xs text-gray-400">{rfp.procurement_type}</span>
                    <span className="text-gray-300">·</span>
                    <span className="text-xs text-gray-400">{formatValue(rfp.estimated_value)}</span>
                    {rfp.submission_deadline && (
                      <>
                        <span className="text-gray-300">·</span>
                        <span className="text-xs text-gray-400">due {daysLeft(rfp.submission_deadline)}</span>
                      </>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
