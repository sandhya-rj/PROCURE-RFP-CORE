'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { rfpApi } from '@/lib/api';
import type { PrioritizedOpportunity, PrioritizeRFPsResponse, RFPOpportunitySummary } from '@/types';

function decisionBadge(decision?: string) {
  if (decision === 'BID') return 'bg-emerald-100 text-emerald-700 border-emerald-200';
  if (decision === 'CONDITIONAL_BID' || decision === 'REVIEW') return 'bg-amber-100 text-amber-800 border-amber-200';
  return 'bg-red-100 text-red-700 border-red-200';
}

function effortLevel(effortHours?: string) {
  if (!effortHours) return 'Medium';
  const low = Number((effortHours.split('-')[0] || '').trim());
  if (!Number.isFinite(low)) return 'Medium';
  if (low >= 120) return 'High';
  if (low >= 60) return 'Medium';
  return 'Low';
}

function asPercent(value?: number) {
  if (value == null) return '0%';
  if (value <= 1) return `${Math.round(value * 100)}%`;
  return `${Math.round(value)}%`;
}

export default function RFPsPage() {
  const [loading, setLoading] = useState(true);
  const [focusMode, setFocusMode] = useState(false);
  const [decisionData, setDecisionData] = useState<PrioritizeRFPsResponse | null>(null);
  const [items, setItems] = useState<PrioritizedOpportunity[]>([]);

  async function loadData() {
    setLoading(true);
    try {
      const rfpData = await rfpApi.list({ page: 1, size: 60, status: 'ACTIVE', sort_by: 'relevance_score', sort_order: 'desc' });
      const ids = rfpData.items.map((r: RFPOpportunitySummary) => r.id).slice(0, 40);

      if (!ids.length) {
        setDecisionData(null);
        setItems([]);
        return;
      }

      const prioritized = await rfpApi.prioritize({
        rfp_ids: ids,
        company_domain: 'example.com',
        company_size_tier: 'medium',
        number_of_bids_team_can_handle: 5,
        number_of_engineers: 2,
        number_of_proposal_writers: 1,
        number_of_compliance_specialists: 1,
        planning_horizon_weeks: 4,
      });
      setDecisionData(prioritized);
      setItems(prioritized.top_opportunities || []);
    } catch {
      setDecisionData(null);
      setItems([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, []);

  const ranked = useMemo(() => {
    const copy = [...items];
    copy.sort((a, b) => b.priority_rank - a.priority_rank);
    if (!focusMode) return copy;
    const capacity = decisionData?.capacity || 5;
    return copy.filter((x) => x.focus).slice(0, capacity);
  }, [items, focusMode, decisionData]);

  return (
    <div className="space-y-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-3xl font-semibold text-slate-900">Opportunity Decision Queue</h1>
            <p className="mt-2 text-sm text-slate-600">Ranked opportunities sorted by decision priority. Every card answers bid viability.</p>
          </div>
          <button
            onClick={() => setFocusMode((v) => !v)}
            className={`rounded-lg px-4 py-2 text-sm font-semibold ${focusMode ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-700'}`}
          >
            {focusMode ? 'Focus Mode: ON' : 'Focus Mode: OFF'}
          </button>
        </div>
      </header>

      {focusMode && (
        <section className="rounded-2xl border border-amber-300 bg-amber-50 p-5">
          <p className="text-xs uppercase tracking-wide text-amber-700">FOCUS MODE</p>
          <h2 className="mt-1 text-2xl font-semibold text-amber-900">FOCUS ON THESE - IGNORE OTHERS</h2>
          <p className="mt-1 text-sm text-amber-800">
            Showing top {decisionData?.capacity || 5} capacity-aware opportunities from the decision engine.
          </p>
        </section>
      )}

      {loading ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-slate-500">Loading ranked opportunities...</section>
      ) : !ranked.length ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-8">
          <h2 className="text-xl font-semibold text-slate-900">No ranked opportunities available</h2>
          <p className="mt-2 text-sm text-slate-600">
            Decision ranking requires analyzed opportunities. Run analysis from Dashboard and return to this queue.
          </p>
          <Link href="/" className="mt-4 inline-block text-sm font-semibold text-slate-900 underline">Go to Dashboard</Link>
        </section>
      ) : (
        <div className="space-y-4">
          {ranked.map((item) => (
            <Link
              key={item.rfp_id}
              href={`/rfps/${item.rfp_id}`}
              className="block rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-slate-400 hover:shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-wide text-slate-500">Priority Rank #{item.priority_rank}</p>
                  <h3 className="mt-1 text-lg font-semibold text-slate-900">{item.title}</h3>
                  <p className="mt-1 text-sm text-slate-500">{item.agency}</p>
                </div>
                <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${decisionBadge(item.decision)}`}>
                  {item.decision.replace('_', ' ')}
                </span>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-6">
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">Win Prob.</p>
                  <p className="mt-1 font-semibold text-slate-900">{asPercent(item.win_probability)}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">ROI</p>
                  <p className="mt-1 font-semibold text-slate-900">{item.roi_score.toFixed(1)}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">Effort</p>
                  <p className="mt-1 font-semibold text-slate-900">{effortLevel(item.effort_hours)}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">Hours</p>
                  <p className="mt-1 font-semibold text-slate-900">{item.effort_hours}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">Strategic</p>
                  <p className="mt-1 font-semibold text-slate-900">{item.strategic_score.toFixed(1)}</p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-500">Confidence</p>
                  <p className="mt-1 font-semibold text-slate-900">{asPercent(item.confidence)}</p>
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
