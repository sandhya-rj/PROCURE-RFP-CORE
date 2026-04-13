'use client';

import { useEffect, useMemo, useState } from 'react';
import { pipelineApi, rfpApi, systemApi } from '@/lib/api';
import type {
  PipelineStatus,
  PrioritizeRFPsResponse,
  PrioritizedOpportunity,
  RFPOpportunitySummary,
  SystemHealth,
} from '@/types';

function decisionStyle(decision?: string) {
  if (decision === 'BID') return 'bg-emerald-600 text-white';
  if (decision === 'CONDITIONAL_BID' || decision === 'REVIEW') return 'bg-amber-500 text-white';
  return 'bg-red-600 text-white';
}

function decisionText(decision?: string) {
  if (!decision) return 'NO DECISION';
  return decision.replace('_', ' ');
}

function asPercent(value?: number) {
  if (value == null) return '0%';
  if (value <= 1) return `${Math.round(value * 100)}%`;
  return `${Math.round(value)}%`;
}

function metricCard(label: string, value: string, tone: 'default' | 'strong' = 'default') {
  return (
    <div className={`rounded-xl border ${tone === 'strong' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-white text-slate-900'} p-4`}>
      <div className={`text-xs uppercase tracking-wide ${tone === 'strong' ? 'text-slate-300' : 'text-slate-500'}`}>{label}</div>
      <div className="mt-2 text-2xl font-semibold">{value}</div>
    </div>
  );
}

function listOrFallback(values: string[], fallback: string) {
  if (!values.length) return <p className="text-sm text-slate-500">{fallback}</p>;
  return (
    <ul className="space-y-2">
      {values.map((item) => (
        <li key={item} className="text-sm text-slate-700 leading-6">• {item}</li>
      ))}
    </ul>
  );
}

export default function DashboardOverview() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [rfps, setRfps] = useState<RFPOpportunitySummary[]>([]);
  const [decisionData, setDecisionData] = useState<PrioritizeRFPsResponse | null>(null);
  const [selectedId, setSelectedId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [pipelineStatus, setPipelineStatus] = useState<PipelineStatus | null>(null);
  const [pipelineLogs, setPipelineLogs] = useState<string[]>([]);
  const [pipelineBusy, setPipelineBusy] = useState(false);

  const selectedOpportunity = useMemo<PrioritizedOpportunity | null>(() => {
    const items = decisionData?.top_opportunities || [];
    if (!items.length) return null;
    return items.find((item) => item.rfp_id === selectedId) || items[0];
  }, [decisionData, selectedId]);

  async function loadDashboard() {
    setLoading(true);
    try {
      const [healthResp, rfpResp] = await Promise.all([
        systemApi.health(),
        rfpApi.list({ page: 1, size: 40, status: 'ACTIVE', sort_by: 'relevance_score', sort_order: 'desc' }),
      ]);

      setHealth(healthResp);
      setRfps(rfpResp.items);

      const ids = rfpResp.items.map((r) => r.id).slice(0, 20);
      if (!ids.length) {
        setDecisionData(null);
        setSelectedId('');
        return;
      }

      try {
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
        setSelectedId((current) => current || prioritized.top_opportunities[0]?.rfp_id || '');
      } catch {
        setDecisionData(null);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDashboard();
  }, []);

  useEffect(() => {
    let active = true;

    async function pollStatus() {
      try {
        const status = await pipelineApi.status();
        if (!active) return;
        setPipelineStatus(status);
        setPipelineLogs((prev) => {
          const next = [
            `${new Date().toISOString()} status=${status.status} notices=${status.total_notices} page=${status.current_page} failures=${status.failures}`,
            ...prev,
          ];
          return next.slice(0, 20);
        });
      } catch {
        if (!active) return;
      }
    }

    pollStatus();
    const interval = setInterval(pollStatus, 5000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, []);

  async function runPipeline() {
    setPipelineBusy(true);
    try {
      await pipelineApi.run();
      const status = await pipelineApi.status();
      setPipelineStatus(status);
      setPipelineLogs((prev) => [`${new Date().toISOString()} triggered run-pipeline`, ...prev].slice(0, 20));
    } finally {
      setPipelineBusy(false);
    }
  }

  const hardBlockers = selectedOpportunity?.hard_blockers || [];
  const softBlockers = selectedOpportunity?.soft_blockers || [];
  const missingCapabilities = [...hardBlockers, ...softBlockers].filter(
    (x) => x.toLowerCase().includes('missing') || x.toLowerCase().includes('gap')
  );

  return (
    <div className="space-y-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold text-slate-900">RFP OS CORE</h1>
            <p className="mt-2 text-sm text-slate-600">Decision intelligence workspace for bid / no-bid execution.</p>
          </div>
          <div className="text-right">
            <p className="text-xs uppercase tracking-wide text-slate-500">System Status</p>
            <p className="mt-1 text-sm font-semibold text-slate-900">{health?.status || 'Checking'}</p>
            <button
              onClick={runPipeline}
              disabled={pipelineBusy}
              className="mt-3 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              {pipelineBusy ? 'Starting...' : 'Run Pipeline'}
            </button>
          </div>
        </div>
      </header>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          {metricCard('Total Notices', String(pipelineStatus?.total_notices ?? 0))}
          {metricCard('Current Page', String(pipelineStatus?.current_page ?? 0))}
          {metricCard('Attachments', String(pipelineStatus?.attachments ?? 0))}
          {metricCard('Failures', String(pipelineStatus?.failures ?? 0))}
          {metricCard('Pipeline', String(pipelineStatus?.status ?? 'idle'))}
        </div>
        <div className="mt-4 rounded-lg bg-slate-50 p-3">
          <p className="text-xs uppercase tracking-wide text-slate-500">Runtime Logs</p>
          <div className="mt-2 max-h-36 overflow-auto space-y-1">
            {pipelineLogs.length ? pipelineLogs.map((row) => (
              <p key={row} className="text-xs text-slate-700">{row}</p>
            )) : <p className="text-xs text-slate-500">No runtime logs yet.</p>}
          </div>
        </div>
      </section>

      {loading ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-slate-500">Loading decision intelligence...</section>
      ) : !selectedOpportunity ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-8">
          <h2 className="text-xl font-semibold text-slate-900">No analyzable opportunities yet</h2>
          <p className="mt-2 text-sm text-slate-600">
            The dashboard needs analyzed opportunities to generate bid decisions. Run ingestion and analysis pipelines to populate the decision engine.
          </p>
        </section>
      ) : (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <aside className="xl:col-span-3 rounded-2xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Focus Candidates</h3>
            <p className="mt-1 text-xs text-slate-500">Select an RFP to inspect bid rationale.</p>
            <div className="mt-4 space-y-2">
              {(decisionData?.top_opportunities || []).slice(0, 8).map((item) => (
                <button
                  key={item.rfp_id}
                  onClick={() => setSelectedId(item.rfp_id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${selectedOpportunity.rfp_id === item.rfp_id ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-white hover:border-slate-400'}`}
                >
                  <p className="text-xs uppercase tracking-wide opacity-80">Priority #{item.priority_rank}</p>
                  <p className="mt-1 line-clamp-2 text-sm font-semibold">{item.title}</p>
                  <p className="mt-1 text-xs opacity-80">{item.agency}</p>
                </button>
              ))}
            </div>
          </aside>

          <div className="xl:col-span-9 space-y-6">
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-wide text-slate-500">Selected RFP</p>
                  <h2 className="mt-1 text-2xl font-semibold text-slate-900">{selectedOpportunity.title}</h2>
                  <p className="mt-1 text-sm text-slate-600">{selectedOpportunity.agency}</p>
                </div>
                <span className={`rounded-full px-4 py-2 text-sm font-semibold ${decisionStyle(selectedOpportunity.decision)}`}>
                  {decisionText(selectedOpportunity.decision)}
                </span>
              </div>
              <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {metricCard('Win Probability', asPercent(selectedOpportunity.win_probability), 'strong')}
                {metricCard('Confidence Score', asPercent(selectedOpportunity.confidence))}
                {metricCard('Match Score', `${selectedOpportunity.match_score?.toFixed?.(1) ?? selectedOpportunity.match_score}`)}
                {metricCard('Priority Score', `${selectedOpportunity.priority_score?.toFixed?.(1) ?? selectedOpportunity.priority_score}`)}
              </div>
            </section>

            <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <h3 className="text-lg font-semibold text-slate-900">Blockers & Risks</h3>
                <div className="mt-4 space-y-4">
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Hard Blockers</p>
                    <div className="flex flex-wrap gap-2">
                      {hardBlockers.length ? hardBlockers.map((b) => (
                        <span key={b} className="rounded-full bg-red-100 px-3 py-1 text-xs font-medium text-red-700">{b}</span>
                      )) : <span className="text-sm text-slate-500">No hard blockers detected.</span>}
                    </div>
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Soft Blockers</p>
                    <div className="flex flex-wrap gap-2">
                      {softBlockers.length ? softBlockers.map((b) => (
                        <span key={b} className="rounded-full bg-amber-100 px-3 py-1 text-xs font-medium text-amber-800">{b}</span>
                      )) : <span className="text-sm text-slate-500">No soft blockers detected.</span>}
                    </div>
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Missing Capabilities</p>
                    {listOrFallback(missingCapabilities, 'No explicit capability gaps surfaced by the decision engine.')}
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <h3 className="text-lg font-semibold text-slate-900">Strategic Insight</h3>
                <div className="mt-4 grid grid-cols-2 gap-3">
                  {metricCard('ROI Score', `${selectedOpportunity.roi_score?.toFixed?.(1) ?? selectedOpportunity.roi_score}`)}
                  {metricCard('Strategic Score', `${selectedOpportunity.strategic_score?.toFixed?.(1) ?? selectedOpportunity.strategic_score}`)}
                  {metricCard('Time-to-Cash', selectedOpportunity.estimated_timeline || '2-4 weeks')}
                  {metricCard('Priority Rank', `#${selectedOpportunity.priority_rank}`)}
                </div>
              </div>
            </section>

            <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <h3 className="text-lg font-semibold text-slate-900">Why This Decision</h3>
                <div className="mt-4 space-y-4">
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Why Selected</p>
                    {listOrFallback(selectedOpportunity.why_selected || [], 'Selection rationale will appear after multiple analyzed opportunities exist.')}
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Why Not Others</p>
                    {listOrFallback(selectedOpportunity.why_not_others || [], 'Comparative reasons become available when portfolio ranking has alternatives.')}
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Risk Explanation</p>
                    <p className="text-sm text-slate-700">Risk level is <span className="font-semibold">{selectedOpportunity.risk_level}</span> with fallback usage at {(selectedOpportunity.fallback_usage * 100).toFixed(0)}% and extraction reliability {(selectedOpportunity.extraction_reliability * 100).toFixed(0)}%.</p>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <h3 className="text-lg font-semibold text-slate-900">Execution Plan</h3>
                <div className="mt-4 space-y-4">
                  <div className="grid grid-cols-2 gap-3">
                    {metricCard('Estimated Effort', selectedOpportunity.effort_hours || '40-80')}
                    {metricCard('Timeline', selectedOpportunity.estimated_timeline || '2-4 weeks')}
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Team Required</p>
                    <div className="grid grid-cols-1 gap-2 text-sm text-slate-700 sm:grid-cols-3">
                      <div className="rounded-lg bg-slate-50 p-2">Engineers: {selectedOpportunity.team_required?.engineers_hours ?? 0}h</div>
                      <div className="rounded-lg bg-slate-50 p-2">Proposal: {selectedOpportunity.team_required?.proposal_writers_hours ?? 0}h</div>
                      <div className="rounded-lg bg-slate-50 p-2">Compliance: {selectedOpportunity.team_required?.compliance_specialists_hours ?? 0}h</div>
                    </div>
                  </div>
                  <div>
                    <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Next Steps</p>
                    {listOrFallback(selectedOpportunity.next_steps || [], 'Next steps will appear when a ranked execution plan is generated.')}
                  </div>
                </div>
              </div>
            </section>
          </div>
        </div>
      )}

      {!loading && !!rfps.length && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs uppercase tracking-wide text-slate-500">Portfolio Coverage</p>
          <p className="mt-2 text-sm text-slate-700">Analyzed against {rfps.length} active opportunities. Focus recommendation: <span className="font-semibold">{decisionData?.focus_mode_recommendation || 'FOCUS ON THESE - IGNORE OTHERS'}</span>.</p>
        </section>
      )}
    </div>
  );
}
