'use client';

import { DragEvent, FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { authApi, persistentApi, queryApi, trajectoryApi } from '@/lib/api';
import { clearAuthToken, getAuthToken, setAuthToken } from '@/lib/api-client';
import type {
  AgentIntelligenceOutput,
  AgentOpportunity,
  AgentRunRequest,
  AuthTokenResponse,
  PersistedDashboardResponse,
  PipelineItem,
  Trajectory2Deliverables,
  Trajectory2ExecutionEvent,
  Trajectory2RecommendationResponse,
} from '@/types';

type CompanyProfileInput = {
  services: string;
  capabilities: string;
  certifications: string;
  targetAgencies: string;
};

type ConsoleState = 'idle' | 'loading' | 'success' | 'empty' | 'error';

type AnalyticsState = {
  queries: number;
  decisionClicks: number;
  emailCopies: number;
  actionStarts: number;
};

type AuthMode = 'login' | 'signup';

type AuthForm = {
  name: string;
  email: string;
  password: string;
};

type RuntimePipelineState = 'IDLE' | 'NEW' | 'REVIEWING' | 'PURSUING';

type TrajectoryEvent = {
  label: string;
  at: string;
  stage?: string;
  level?: string;
};

const PIPELINE_COLUMNS = ['NEW', 'REVIEWING', 'PURSUING', 'SUBMITTED'] as const;

const DEFAULT_QUERY = '';

function decisionBadgeClass(decision: string): string {
  const d = decision.toUpperCase();
  if (d === 'BID') return 'bg-emerald-600 text-white';
  if (d === 'SKIP') return 'bg-red-600 text-white';
  return 'bg-amber-500 text-white';
}

function prioritySort(items: AgentOpportunity[]): AgentOpportunity[] {
  return [...items].sort((a, b) => (b.match_score || 0) - (a.match_score || 0));
}

function asList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((x) => String(x)).filter((x) => x.trim().length > 0);
}

function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

function toCompanyDescription(profile: CompanyProfileInput): string {
  const parts = [
    profile.services.trim() ? `Services: ${profile.services.trim()}` : '',
    profile.capabilities.trim() ? `Capabilities: ${profile.capabilities.trim()}` : '',
    profile.certifications.trim() ? `Certifications: ${profile.certifications.trim()}` : '',
    profile.targetAgencies.trim() ? `Target agencies: ${profile.targetAgencies.trim()}` : '',
  ].filter(Boolean);
  return parts.length ? parts.join(' | ') : 'No company profile provided.';
}

function trajectoryStageBadgeClass(stage?: string): string {
  const value = String(stage || '').toLowerCase();
  if (value.includes('error')) return 'bg-red-100 text-red-700';
  if (value.includes('retrieve')) return 'bg-blue-100 text-blue-700';
  if (value.includes('select')) return 'bg-emerald-100 text-emerald-700';
  if (value.includes('pipeline') || value.includes('agent')) return 'bg-violet-100 text-violet-700';
  if (value.includes('artifact') || value.includes('packaging')) return 'bg-amber-100 text-amber-700';
  if (value.includes('validation')) return 'bg-rose-100 text-rose-700';
  if (value.includes('complete')) return 'bg-slate-900 text-white';
  return 'bg-slate-100 text-slate-700';
}

export default function IntelligenceConsole() {
  const [authMode, setAuthMode] = useState<AuthMode>('login');
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState('');
  const [user, setUser] = useState<AuthTokenResponse | null>(null);
  const [authForm, setAuthForm] = useState<AuthForm>({ name: '', email: '', password: '' });

  const [query, setQuery] = useState(DEFAULT_QUERY);
  const [profile, setProfile] = useState<CompanyProfileInput>({
    services: '',
    capabilities: '',
    certifications: '',
    targetAgencies: '',
  });

  const [state, setState] = useState<ConsoleState>('idle');
  const [errorMessage, setErrorMessage] = useState<string>('');
  const [opportunities, setOpportunities] = useState<AgentOpportunity[]>([]);
  const [intelligence, setIntelligence] = useState<AgentIntelligenceOutput | null>(null);
  const [pipelineStatus, setPipelineStatus] = useState<RuntimePipelineState>('IDLE');
  const [pipelineStageByOpportunity, setPipelineStageByOpportunity] = useState<Record<string, string>>({});
  const [dashboard, setDashboard] = useState<PersistedDashboardResponse | null>(null);
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [dragOppId, setDragOppId] = useState<string>('');
  const [analytics, setAnalytics] = useState<AnalyticsState>({
    queries: 0,
    decisionClicks: 0,
    emailCopies: 0,
    actionStarts: 0,
  });
  const [trajectoryState, setTrajectoryState] = useState<'idle' | 'retrieving' | 'selecting' | 'running' | 'ready' | 'error'>('idle');
  const [trajectoryError, setTrajectoryError] = useState('');
  const [trajectoryDeliverables, setTrajectoryDeliverables] = useState<Trajectory2Deliverables | null>(null);
  const [trajectoryRecommendations, setTrajectoryRecommendations] = useState<Trajectory2RecommendationResponse | null>(null);
  const [trajectorySelectedNoticeId, setTrajectorySelectedNoticeId] = useState('');
  const [trajectoryEvents, setTrajectoryEvents] = useState<TrajectoryEvent[]>([]);
  const [trajectoryDownloadPending, setTrajectoryDownloadPending] = useState(false);
  const trajectoryEventCursorRef = useRef(0);
  const trajectoryPollingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const trajectoryPollBusyRef = useRef(false);

  const rankedOpportunities = useMemo(() => prioritySort(opportunities), [opportunities]);

  const pipelineByStage = useMemo(() => {
    const map: Record<string, PipelineItem[]> = {
      NEW: [],
      REVIEWING: [],
      PURSUING: [],
      SUBMITTED: [],
    };

    for (const item of dashboard?.pipeline_items || []) {
      if (map[item.stage]) map[item.stage].push(item);
    }

    // Always reflect current run output even before persistence refresh returns.
    const existing = new Set((dashboard?.pipeline_items || []).map((item) => item.opportunity_id));
    for (const opp of rankedOpportunities) {
      const oppId = String(opp.opportunity_id || opp.id || '').trim();
      if (!oppId || existing.has(oppId)) continue;
      const defaultStage = String(opp.decision || '').toUpperCase() === 'BID' ? 'PURSUING' : 'REVIEWING';
      const stage = pipelineStageByOpportunity[oppId] || defaultStage;
      if (!map[stage]) continue;
      map[stage].push({
        id: `runtime-${oppId}`,
        user_id: user?.user_id || 'runtime',
        opportunity_id: oppId,
        stage,
        updated_at: new Date().toISOString(),
      });
    }

    return map;
  }, [dashboard, pipelineStageByOpportunity, rankedOpportunities, user?.user_id]);

  const scoreByOpportunity = useMemo(() => {
    const map: Record<string, number> = {};
    for (const item of dashboard?.user_opportunities || []) {
      map[item.opportunity_id] = item.match_score;
    }
    return map;
  }, [dashboard]);

  const titleByOpportunity = useMemo(() => {
    const map: Record<string, string> = {};
    for (const opp of rankedOpportunities) {
      const key = String(opp.opportunity_id || opp.id || '');
      if (key) map[key] = opp.title;
    }
    return map;
  }, [rankedOpportunities]);

  const hasIntelligence = useMemo(() => {
    if (!intelligence) return false;
    return Boolean(
      (intelligence.market_insight && intelligence.market_insight.trim().length > 0) ||
        (intelligence.top_agencies && intelligence.top_agencies.length > 0) ||
        (intelligence.demand_trends && intelligence.demand_trends.length > 0) ||
        (intelligence.capability_gaps && intelligence.capability_gaps.length > 0) ||
        (intelligence.recommended_actions && intelligence.recommended_actions.length > 0)
    );
  }, [intelligence]);

  function stopTrajectoryEventPolling() {
    if (trajectoryPollingTimerRef.current) {
      clearInterval(trajectoryPollingTimerRef.current);
      trajectoryPollingTimerRef.current = null;
    }
    trajectoryPollBusyRef.current = false;
  }

  function mergeBackendEvents(events: Trajectory2ExecutionEvent[]) {
    if (!events.length) return;
    const mapped = events.map((event) => ({
      label: event.label,
      at: event.at,
      stage: event.stage,
      level: event.level,
    }));
    setTrajectoryEvents((prev) => {
      const combined = [...prev, ...mapped];
      if (combined.length > 500) {
        return combined.slice(combined.length - 500);
      }
      return combined;
    });
  }

  async function pollTrajectoryEvents(noticeId: string) {
    if (!noticeId || trajectoryPollBusyRef.current) return;
    trajectoryPollBusyRef.current = true;
    try {
      const data = await trajectoryApi.events(noticeId, trajectoryEventCursorRef.current);
      trajectoryEventCursorRef.current = data.next_cursor || trajectoryEventCursorRef.current;
      mergeBackendEvents(data.events || []);
    } catch {
      // Ignore transient polling failures while execute call is in-flight.
    } finally {
      trajectoryPollBusyRef.current = false;
    }
  }

  function startTrajectoryEventPolling(noticeId: string) {
    stopTrajectoryEventPolling();
    trajectoryEventCursorRef.current = 0;
    void pollTrajectoryEvents(noticeId);
    trajectoryPollingTimerRef.current = setInterval(() => {
      void pollTrajectoryEvents(noticeId);
    }, 1200);
  }

  useEffect(() => {
    return () => {
      stopTrajectoryEventPolling();
    };
  }, []);

  const trajectoryTop10 = trajectoryRecommendations?.top_10 || trajectoryDeliverables?.top_10 || [];
  const trajectoryTop2 = trajectoryRecommendations?.top_2_recommended || trajectoryDeliverables?.top_2_recommended || [];

  useEffect(() => {
    if (state !== 'success' && state !== 'empty') return;
    const cardsRendered = opportunities.length + (hasIntelligence ? 1 : 0) + opportunities.length;
    // Required debug output.
    console.info(
      JSON.stringify({
        cards_rendered: cardsRendered,
        opportunities_count: opportunities.length,
        intelligence_present: hasIntelligence,
      })
    );
  }, [state, opportunities.length, hasIntelligence]);

  useEffect(() => {
    async function bootstrapUserSession() {
      const token = getAuthToken();
      if (!token) return;
      try {
        const me = await authApi.me();
        setUser(me);
        await loadDashboard();
      } catch {
        clearAuthToken();
      }
    }
    void bootstrapUserSession();
  }, []);

  async function loadDashboard() {
    const data = await persistentApi.dashboard();
    setDashboard(data);
    setAnalytics((prev) => ({
      ...prev,
      queries: data.analytics.queries_per_user,
      decisionClicks: data.analytics.decisions_per_user,
      emailCopies: data.analytics.emails_sent,
      actionStarts: data.analytics.actions_completed,
    }));
  }

  async function submitAuth(event: FormEvent) {
    event.preventDefault();
    setAuthLoading(true);
    setAuthError('');

    const email = authForm.email.trim();
    const password = authForm.password;
    const name = authForm.name.trim() || 'User';
    if (!email || !password) {
      setAuthError('Email and password are required');
      setAuthLoading(false);
      return;
    }

    if (password.length < 8) {
      setAuthError('Password must be at least 8 characters');
      setAuthLoading(false);
      return;
    }

    const authPayload = authMode === 'signup' ? { email, name, password: '[REDACTED]' } : { email, password: '[REDACTED]' };
    console.info('AUTH_REQUEST:', { mode: authMode, payload: authPayload });

    try {
      const result =
        authMode === 'signup'
          ? await authApi.signup({ email, name, password })
          : await authApi.login({ email, password });

      setAuthToken(result.access_token);
      setUser(result);
      console.info('AUTH_SUCCESS:', { login_status: 'success', token_received: Boolean(result.access_token) });
      await loadDashboard();
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : 'Authentication failed');
    } finally {
      setAuthLoading(false);
    }
  }

  async function logout() {
    clearAuthToken();
    setUser(null);
    setDashboard(null);
    setOpportunities([]);
    setIntelligence(null);
    setPipelineStatus('IDLE');
    setPipelineStageByOpportunity({});
    setState('idle');
    setTrajectoryState('idle');
    setTrajectoryRecommendations(null);
    setTrajectorySelectedNoticeId('');
    setTrajectoryDeliverables(null);
    setTrajectoryEvents([]);
    setTrajectoryError('');
  }

  async function runPipeline(event: FormEvent) {
    event.preventDefault();
    if (!user) {
      setState('error');
      setErrorMessage('Please sign in before running the pipeline');
      return;
    }

    if (!query.trim()) {
      setState('error');
      setErrorMessage('Query is required');
      return;
    }

    const payload: AgentRunRequest = {
      query: query.trim(),
      company_description: toCompanyDescription(profile),
    };

    console.info('API_REQUEST:', { endpoint: '/api/query/run', payload });

    setState('loading');
    setPipelineStatus('NEW');
    setErrorMessage('');
    setOpportunities([]);
    setIntelligence(null);
    setTrajectoryState('idle');
    setTrajectoryRecommendations(null);
    setTrajectorySelectedNoticeId('');
    setTrajectoryDeliverables(null);
    setTrajectoryEvents([]);
    setTrajectoryError('');

    try {
      const queryRun = await queryApi.run(payload);
      const run = queryRun.pipeline_run;
      const nextOpportunities = (run.opportunities || []).filter((opp) => {
        const hasTitle = Boolean(String(opp.title || '').trim());
        const hasAgency = Boolean(String(opp.agency || '').trim());
        const hasSourceUrl = Boolean(String(opp.source_url || '').trim());
        const hasDecision = Boolean(String(opp.decision || '').trim());
        const hasReasoning = Array.isArray(opp.reasoning) && opp.reasoning.some((reason) => String(reason).trim().length > 0);
        const hasMatchScore = typeof opp.match_score === 'number' && Number.isFinite(opp.match_score);
        return hasTitle && hasAgency && hasSourceUrl && hasDecision && hasReasoning && hasMatchScore;
      });

      setOpportunities(nextOpportunities);
      setIntelligence(run.intelligence_output || null);
      setPipelineStatus('REVIEWING');
      setPipelineStageByOpportunity(
        Object.fromEntries(
          nextOpportunities
            .map((opp) => String(opp.opportunity_id || opp.id || '').trim())
            .filter((oppId) => oppId)
            .map((oppId) => [oppId, 'REVIEWING'])
        )
      );

      console.info('API_RESPONSE:', {
        opportunities_count: nextOpportunities.length,
        intelligence_present: Boolean(run.intelligence_output),
      });

      await loadDashboard();

      if (nextOpportunities.length > 0) {
        setState('success');
      } else if (run.intelligence_output) {
        setState('empty');
      } else {
        setState('error');
        setErrorMessage('No valid opportunities returned by backend');
      }
    } catch (error) {
      setState('error');
      setPipelineStatus('IDLE');
      setErrorMessage(error instanceof Error ? error.message : 'Data source failed. No results available.');
    }
  }

  async function copyEmail(emailBody: string, opportunityId: string) {
    try {
      await navigator.clipboard.writeText(emailBody);
      if (user && emailBody.trim() && opportunityId.trim()) {
        await persistentApi.createEmail({
          opportunity_id: opportunityId,
          subject: 'Contract opportunity follow-up',
          body: emailBody,
        });
        await loadDashboard();
      }
    } catch {
      // Intentionally no fallback data behavior.
    }
  }

  async function onDecisionClick(opportunityId: string, decision: string) {
    if (!user) return;
    await persistentApi.saveDecision({ opportunity_id: opportunityId, decision });
    const nextStage = decision === 'BID' ? 'PURSUING' : decision === 'REVIEW' ? 'REVIEWING' : 'NEW';
    setPipelineStageByOpportunity((prev) => ({ ...prev, [opportunityId]: nextStage }));
    setPipelineStatus(nextStage === 'PURSUING' ? 'PURSUING' : 'REVIEWING');
    await persistentApi.updatePipelineStage({ opportunity_id: opportunityId, stage: nextStage });
    await loadDashboard();
  }

  async function onStartExecution(opportunityId: string) {
    if (!user) return;
    await persistentApi.createAction({
      opportunity_id: opportunityId,
      action_type: 'execution_started',
      completed: false,
    });
    await loadDashboard();
  }

  async function requestTrajectoryRecommendations(preferredNoticeId?: string) {
    if (!user) return;
    const trimmedQuery = query.trim();
    if (!trimmedQuery) {
      setTrajectoryState('error');
      setTrajectoryError('Query is required before deep analysis.');
      return;
    }

    setTrajectoryState('retrieving');
    setTrajectoryError('');
    setTrajectoryDeliverables(null);
    setTrajectoryRecommendations(null);
    setTrajectorySelectedNoticeId('');
    setTrajectoryEvents([{ label: 'Top-10 retrieval started', at: new Date().toISOString() }]);
    try {
      const recommendation = await trajectoryApi.recommend({ query: trimmedQuery });
      const top2Ids = new Set((recommendation.top_2_recommended || []).map((item) => item.opportunity_id));
      const selectedId = preferredNoticeId && top2Ids.has(preferredNoticeId) ? preferredNoticeId : '';

      setTrajectoryRecommendations(recommendation);
      setTrajectorySelectedNoticeId(selectedId);
      setTrajectoryEvents([
        { label: 'Top-10 retrieval completed', at: new Date().toISOString() },
        { label: `Top-10 ranked opportunities ready: ${(recommendation.top_10 || []).length}`, at: new Date().toISOString() },
        { label: `Top-2 recommendation generated: ${(recommendation.top_2_recommended || []).length}`, at: new Date().toISOString() },
        { label: 'User selection required before execution', at: new Date().toISOString() },
      ]);
      setTrajectoryState('selecting');
    } catch (error) {
      setTrajectoryState('error');
      setTrajectoryError(error instanceof Error ? error.message : 'Failed to retrieve top opportunities.');
      setTrajectoryEvents((prev) => [...prev, { label: 'Top-10 retrieval failed', at: new Date().toISOString() }]);
    }
  }

  async function executeTrajectorySelection() {
    if (!user) return;
    const recommendation = trajectoryRecommendations;
    if (!recommendation) {
      setTrajectoryState('error');
      setTrajectoryError('Run recommendation first, then select one of the top-2 opportunities.');
      return;
    }
    if (!trajectorySelectedNoticeId) {
      setTrajectoryState('error');
      setTrajectoryError('Please select one of the Top-2 recommended RFPs before execution.');
      return;
    }

    setTrajectoryState('running');
    setTrajectoryError('');
    setTrajectoryDeliverables(null);
    setTrajectoryEvents([{ label: `Execution requested for ${trajectorySelectedNoticeId}`, at: new Date().toISOString(), stage: 'execute' }]);
    startTrajectoryEventPolling(trajectorySelectedNoticeId);

    try {
      const data = await trajectoryApi.execute({
        query: recommendation.query,
        selected_notice_id: trajectorySelectedNoticeId,
        top_10_notice_ids: (recommendation.top_10 || []).map((item) => item.opportunity_id),
        top_2_notice_ids: (recommendation.top_2_recommended || []).map((item) => item.opportunity_id),
      });
      await pollTrajectoryEvents(trajectorySelectedNoticeId);
      stopTrajectoryEventPolling();
      setTrajectoryDeliverables(data);
      setTrajectoryState('ready');
    } catch (error) {
      stopTrajectoryEventPolling();
      setTrajectoryState('error');
      setTrajectoryError(error instanceof Error ? error.message : 'Failed to generate deep analysis deliverables.');
      setTrajectoryEvents((prev) => [...prev, { label: 'Deep analysis execution failed', at: new Date().toISOString() }]);
    }
  }

  async function downloadTrajectoryPackage() {
    if (!trajectoryDeliverables?.selected_notice_id) return;
    setTrajectoryDownloadPending(true);
    try {
      const blob = await trajectoryApi.downloadExport(trajectoryDeliverables.selected_notice_id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `trajectory2_package_${trajectoryDeliverables.selected_notice_id}.zip`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setTrajectoryState('error');
      setTrajectoryError(error instanceof Error ? error.message : 'Failed to download trajectory package.');
    } finally {
      setTrajectoryDownloadPending(false);
    }
  }

  function exportDeliverables() {
    if (!trajectoryDeliverables) return;
    const blob = new Blob([JSON.stringify(trajectoryDeliverables, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `trajectory2_deliverables_${trajectoryDeliverables.selected_notice_id || 'export'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function toggleExpanded(oppId: string) {
    setExpandedIds((prev) => ({ ...prev, [oppId]: !prev[oppId] }));
  }

  function onDragStart(event: DragEvent<HTMLDivElement>, opportunityId: string) {
    event.dataTransfer.setData('text/plain', opportunityId);
    setDragOppId(opportunityId);
  }

  async function onDropToStage(event: DragEvent<HTMLDivElement>, stage: string) {
    event.preventDefault();
    const oppId = event.dataTransfer.getData('text/plain') || dragOppId;
    if (!oppId) return;
    await persistentApi.updatePipelineStage({ opportunity_id: oppId, stage });
    await loadDashboard();
    setDragOppId('');
  }

  function onDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
  }

  function renderIntelligenceCard(intel: AgentIntelligenceOutput) {
    return (
      <article className="rounded-2xl border border-indigo-200 bg-indigo-50 p-5">
        <h3 className="text-lg font-semibold text-indigo-900">Intelligence Card</h3>
        {intel.market_insight && <p className="mt-2 text-sm text-indigo-900">{intel.market_insight}</p>}
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {!!intel.top_agencies?.length && (
            <section>
              <p className="text-xs font-semibold uppercase tracking-wide text-indigo-700">Agency demand</p>
              <ul className="mt-1 list-disc pl-5 text-sm text-indigo-900">
                {intel.top_agencies.slice(0, 5).map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
          {!!intel.demand_trends?.length && (
            <section>
              <p className="text-xs font-semibold uppercase tracking-wide text-indigo-700">Market trends</p>
              <ul className="mt-1 list-disc pl-5 text-sm text-indigo-900">
                {intel.demand_trends.slice(0, 5).map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
          {!!intel.capability_gaps?.length && (
            <section>
              <p className="text-xs font-semibold uppercase tracking-wide text-indigo-700">Capability gaps</p>
              <ul className="mt-1 list-disc pl-5 text-sm text-indigo-900">
                {intel.capability_gaps.slice(0, 5).map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
          {!!intel.recommended_actions?.length && (
            <section>
              <p className="text-xs font-semibold uppercase tracking-wide text-indigo-700">Strategic actions</p>
              <ul className="mt-1 list-disc pl-5 text-sm text-indigo-900">
                {intel.recommended_actions.slice(0, 5).map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </article>
    );
  }

  return (
    <main className="min-h-screen bg-slate-100 p-4 md:p-6">
      {!user && (
        <section className="mx-auto mb-4 max-w-7xl rounded-2xl border border-slate-300 bg-white p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold text-slate-900">User Access</h2>
            <div className="flex gap-2">
              <button className={`rounded-md px-3 py-1 text-sm ${authMode === 'login' ? 'bg-slate-900 text-white' : 'bg-slate-200 text-slate-800'}`} onClick={() => setAuthMode('login')}>
                Login
              </button>
              <button className={`rounded-md px-3 py-1 text-sm ${authMode === 'signup' ? 'bg-slate-900 text-white' : 'bg-slate-200 text-slate-800'}`} onClick={() => setAuthMode('signup')}>
                Sign Up
              </button>
            </div>
          </div>
          <form className="mt-4 grid gap-3 md:grid-cols-3" onSubmit={submitAuth}>
            {authMode === 'signup' && (
              <input
                className="rounded-lg border border-slate-300 p-2 text-sm"
                value={authForm.name}
                onChange={(e) => setAuthForm((prev) => ({ ...prev, name: e.target.value }))}
                placeholder="Name"
              />
            )}
            <input
              className="rounded-lg border border-slate-300 p-2 text-sm"
              value={authForm.email}
              onChange={(e) => setAuthForm((prev) => ({ ...prev, email: e.target.value }))}
              placeholder="Email"
              type="email"
            />
            <input
              className="rounded-lg border border-slate-300 p-2 text-sm"
              value={authForm.password}
              onChange={(e) => setAuthForm((prev) => ({ ...prev, password: e.target.value }))}
              placeholder="Password"
              type="password"
            />
            <button className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" disabled={authLoading} type="submit">
              {authLoading ? 'Please wait...' : authMode === 'signup' ? 'Create Account' : 'Sign In'}
            </button>
          </form>
          {authError && <p className="mt-2 text-sm text-red-700">{authError}</p>}
        </section>
      )}

      <section className="mx-auto grid max-w-7xl gap-4 lg:grid-cols-[360px_1fr]">
        <aside className="rounded-2xl border border-slate-200 bg-white p-5">
          <h1 className="text-xl font-bold text-slate-900">Intelligence Console</h1>
          <p className="mt-1 text-sm text-slate-600">Decision-first procurement workflow with persistent user memory</p>
          {user && (
            <div className="mt-2 rounded-lg bg-slate-50 p-2 text-xs text-slate-700">
              <p>signed_in_as: {user.email}</p>
              <button className="mt-2 rounded bg-slate-900 px-2 py-1 text-white" onClick={logout}>Logout</button>
            </div>
          )}

          <form className="mt-5 space-y-4" onSubmit={runPipeline}>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">Query Input</label>
              <textarea
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm"
                rows={3}
                disabled={!user}
              />
            </div>

            <div>
              <p className="block text-xs font-semibold uppercase tracking-wide text-slate-600">Company Profile</p>
              <div className="mt-2 space-y-2">
                <input
                  value={profile.services}
                  onChange={(e) => setProfile((prev) => ({ ...prev, services: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 p-2 text-sm"
                  placeholder="Services"
                />
                <input
                  value={profile.capabilities}
                  onChange={(e) => setProfile((prev) => ({ ...prev, capabilities: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 p-2 text-sm"
                  placeholder="Capabilities"
                />
                <input
                  value={profile.certifications}
                  onChange={(e) => setProfile((prev) => ({ ...prev, certifications: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 p-2 text-sm"
                  placeholder="Certifications"
                />
                <input
                  value={profile.targetAgencies}
                  onChange={(e) => setProfile((prev) => ({ ...prev, targetAgencies: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 p-2 text-sm"
                  placeholder="Target agencies"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={state === 'loading' || !user}
              className="w-full rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {state === 'loading' ? 'Analyzing opportunities...' : 'Run Full Pipeline'}
            </button>
          </form>

          <div className="mt-5 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
            <p className="font-semibold">Session analytics</p>
            <p>queries: {analytics.queries}</p>
            <p>decision_clicks: {analytics.decisionClicks}</p>
            <p>email_copies: {analytics.emailCopies}</p>
            <p>action_starts: {analytics.actionStarts}</p>
            <p>pipeline_conversion_rate: {(dashboard?.analytics.pipeline_conversion_rate || 0).toFixed(2)}</p>
          </div>

          <div className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
            <p className="font-semibold">History Panel</p>
            <ul className="mt-2 max-h-40 space-y-1 overflow-auto">
              {(dashboard?.queries || []).slice(0, 12).map((item) => (
                <li key={item.id} className="rounded bg-white p-2">
                  <p className="line-clamp-2">{item.query_text}</p>
                  <p className="text-[10px] text-slate-500">{new Date(item.created_at).toLocaleString()}</p>
                </li>
              ))}
            </ul>
          </div>

          <div className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
            <p className="font-semibold">Saved Opportunities</p>
            <ul className="mt-2 max-h-40 space-y-1 overflow-auto">
              {(dashboard?.user_opportunities || []).slice(0, 12).map((item) => (
                <li key={item.id} className="rounded bg-white p-2">
                  <p>opportunity_id: {item.opportunity_id}</p>
                  <p>score: {Math.round(item.match_score)} | decision: {item.decision}</p>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <section className="space-y-4">
          <article className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="text-base font-semibold text-slate-900">Pipeline View</h3>
            <p className="mt-1 text-xs text-slate-600">runtime_state: {pipelineStatus}</p>
            <div className="mt-3 grid gap-3 md:grid-cols-4">
              {PIPELINE_COLUMNS.map((column) => (
                <div key={column} className="rounded-lg border border-slate-200 bg-slate-50 p-2" onDrop={(e) => void onDropToStage(e, column)} onDragOver={onDragOver}>
                  <p className="text-xs font-bold tracking-wide text-slate-700">{column}</p>
                  <div className="mt-2 space-y-2">
                    {(pipelineByStage[column] || []).map((item) => (
                      <div
                        key={item.id}
                        className="cursor-grab rounded border border-slate-300 bg-white p-2 text-xs"
                        draggable
                        onDragStart={(e) => onDragStart(e, item.opportunity_id)}
                      >
                        <p>{titleByOpportunity[item.opportunity_id] || item.opportunity_id}</p>
                        <p className="text-slate-500">score: {Math.round(scoreByOpportunity[item.opportunity_id] || 0)}</p>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </article>

          {state === 'loading' && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-700">Analyzing opportunities...</div>
          )}

          {state === 'error' && (
            <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800">{errorMessage || 'Data source failed. No results available.'}</div>
          )}

          {(state === 'success' || state === 'empty') && hasIntelligence && intelligence && renderIntelligenceCard(intelligence)}

          {state !== 'idle' && state !== 'loading' && opportunities.length === 0 && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-700">No results</div>
          )}

          {state === 'empty' && !opportunities.length && hasIntelligence && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-700">
              No direct opportunities matched. Intelligence output is shown for next best market actions.
            </div>
          )}

          {rankedOpportunities.map((opp) => {
            const oppId = String(opp.opportunity_id || opp.id || '');
            const decision = String(opp.decision || 'REVIEW');
            const risks = asList(opp.risks);
            const gaps = asList(opp.capability_gaps);
            const nextSteps = asList(opp.next_steps);
            const winExplanation = asList(opp.win_explanation);
            const positioning = asList(opp.positioning_strategy || opp.suggested_positioning);
            const competitors = Array.isArray(opp.competitor_insight) ? opp.competitor_insight : [];
            const emailBody = String(opp.suggested_email || '');
            const sourceUrl = String(opp.source_url || '');
            const isExpanded = Boolean(expandedIds[oppId]);
            const winProbability = clamp01(Number(opp.win_probability || 0));
            const confidence = clamp01(Number(opp.confidence_score || 0));

            return (
              <div key={oppId || opp.id} className="space-y-3">
                <article className="rounded-2xl border border-slate-200 bg-white p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="text-lg font-semibold text-slate-900">{opp.title}</h3>
                      <p className="text-sm text-slate-600">{opp.agency}</p>
                    </div>
                    <div className="text-right">
                      <p className="text-xs uppercase tracking-wide text-slate-500">Match score</p>
                      <p className="text-3xl font-black text-slate-900">{Math.round(opp.match_score || 0)}</p>
                      <p className="mt-1 text-xs uppercase tracking-wide text-slate-500">Win probability</p>
                      <p className="text-xl font-bold text-slate-900">{Math.round(winProbability * 100)}%</p>
                      <span className={`mt-1 inline-flex rounded-full px-3 py-1 text-xs font-semibold ${decisionBadgeClass(decision)}`}>
                        {decision}
                      </span>
                    </div>
                  </div>

                  <div className="mt-4 space-y-2">
                    <div>
                      <div className="mb-1 flex items-center justify-between text-xs text-slate-600">
                        <span>Win Probability</span>
                        <span>{Math.round(winProbability * 100)}%</span>
                      </div>
                      <div className="h-2 w-full rounded bg-slate-200">
                        <div className="h-2 rounded bg-emerald-500" style={{ width: `${Math.round(winProbability * 100)}%` }} />
                      </div>
                    </div>
                    <div>
                      <div className="mb-1 flex items-center justify-between text-xs text-slate-600">
                        <span>Confidence</span>
                        <span>{Math.round(confidence * 100)}%</span>
                      </div>
                      <div className="h-2 w-full rounded bg-slate-200">
                        <div className="h-2 rounded bg-blue-500" style={{ width: `${Math.round(confidence * 100)}%` }} />
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 grid gap-3 md:grid-cols-2">
                    <section>
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Why this matters</p>
                      <ul className="mt-1 list-disc pl-5 text-sm text-slate-700">
                        {asList(opp.why).slice(0, 4).map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </section>
                    <section>
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Risk flags</p>
                      <ul className="mt-1 list-disc pl-5 text-sm text-slate-700">
                        {risks.map((risk) => (
                          <li key={risk}>{risk}</li>
                        ))}
                      </ul>
                    </section>
                  </div>

                  {!!winExplanation.length && (
                    <section className="mt-4">
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Why This Will Win</p>
                      <ul className="mt-1 list-disc pl-5 text-sm text-slate-700">
                        {winExplanation.slice(0, 4).map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </section>
                  )}

                  <div className="mt-4 grid gap-3 text-sm text-slate-700 md:grid-cols-3">
                    <p>Contact: {opp.contact?.name || ''}</p>
                    <p>Email: {opp.contact?.email || ''}</p>
                    <p>Deadline: {String(opp.response_deadline || '')}</p>
                  </div>

                  {isExpanded && (
                    <div className="mt-4 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                      <p>source_url: {sourceUrl}</p>
                      <p className="mt-2 font-semibold">Capability gaps</p>
                      <ul className="list-disc pl-5">
                        {gaps.map((gap) => (
                          <li key={gap}>{gap}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div className="mt-4 flex flex-wrap gap-2">
                    <button className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white" onClick={() => void onDecisionClick(oppId, 'BID')}>
                      Pursue
                    </button>
                    <button className="rounded-lg bg-amber-500 px-3 py-1 text-xs font-semibold text-white" onClick={() => void onDecisionClick(oppId, 'REVIEW')}>
                      Review
                    </button>
                    <button className="rounded-lg bg-red-600 px-3 py-1 text-xs font-semibold text-white" onClick={() => void onDecisionClick(oppId, 'SKIP')}>
                      Skip
                    </button>
                    <button className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700" onClick={() => toggleExpanded(oppId)}>
                      {isExpanded ? 'Hide details' : 'Expand details'}
                    </button>
                  </div>
                </article>

                <article className="rounded-2xl border border-cyan-200 bg-cyan-50 p-5">
                  <h4 className="text-base font-semibold text-cyan-900">Action Card</h4>
                  <div className="mt-3 grid gap-4 md:grid-cols-2">
                    <section>
                      <p className="text-xs font-semibold uppercase tracking-wide text-cyan-700">Recommended actions</p>
                      <ol className="mt-1 list-decimal pl-5 text-sm text-cyan-900">
                        {nextSteps.slice(0, 6).map((step) => (
                          <li key={step}>{step}</li>
                        ))}
                      </ol>
                    </section>
                    <section>
                      <p className="text-xs font-semibold uppercase tracking-wide text-cyan-700">Execution checklist</p>
                      <ul className="mt-1 list-disc pl-5 text-sm text-cyan-900">
                        {nextSteps.slice(0, 6).map((step) => (
                          <li key={`check-${step}`}>{step}</li>
                        ))}
                      </ul>
                    </section>
                  </div>

                  <div className="mt-3 text-sm text-cyan-900">
                    <p className="text-xs font-semibold uppercase tracking-wide text-cyan-700">Contact strategy</p>
                    <p>Target: Contracting Officer, Program Manager</p>
                    <p>Why: clarify scope and evaluation priorities for this opportunity</p>
                    <p>When: {decision.toUpperCase() === 'BID' ? 'within 48 hours' : 'within 3 business days'}</p>
                  </div>

                  <div className="mt-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-cyan-700">Suggested email</p>
                    <pre className="mt-1 overflow-auto rounded-lg bg-white p-3 text-xs text-slate-800">{emailBody}</pre>
                  </div>

                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      className="rounded-lg bg-slate-900 px-3 py-1 text-xs font-semibold text-white"
                      onClick={() => void copyEmail(emailBody, oppId)}
                    >
                      Copy Email
                    </button>
                    <button
                      className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700"
                      onClick={() => void onStartExecution(oppId)}
                    >
                      Start Execution
                    </button>
                    <button
                      className="rounded-lg bg-indigo-700 px-3 py-1 text-xs font-semibold text-white"
                      onClick={() => void requestTrajectoryRecommendations(oppId)}
                    >
                      Prepare Deep RFP Analysis
                    </button>
                  </div>
                </article>

                <article className="rounded-2xl border border-violet-200 bg-violet-50 p-5">
                  <h4 className="text-base font-semibold text-violet-900">Strategy Card</h4>

                  <section className="mt-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-violet-700">Positioning strategy</p>
                    <ul className="mt-1 list-disc pl-5 text-sm text-violet-900">
                      {positioning.slice(0, 5).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </section>

                  <section className="mt-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-violet-700">Competitor insight</p>
                    <ul className="mt-1 list-disc pl-5 text-sm text-violet-900">
                      {competitors.slice(0, 4).map((item) => (
                        <li key={`${item.name}-${item.reason}`}>
                          <span className="font-semibold">{item.name}</span>: {item.reason}
                        </li>
                      ))}
                    </ul>
                  </section>

                  {!!winExplanation.length && (
                    <section className="mt-3">
                      <p className="text-xs font-semibold uppercase tracking-wide text-violet-700">Win probability explanation</p>
                      <ul className="mt-1 list-disc pl-5 text-sm text-violet-900">
                        {winExplanation.slice(0, 4).map((item) => (
                          <li key={`w-${item}`}>{item}</li>
                        ))}
                      </ul>
                    </section>
                  )}
                </article>
              </div>
            );
          })}

          {trajectoryState === 'retrieving' && (
            <article className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
              <h4 className="text-base font-semibold text-blue-900">Retrieving Top 10 / Top 2</h4>
              <p className="mt-2 text-sm text-blue-900">Running software-domain retrieval and ranking explainability analysis.</p>
              {!!trajectoryEvents.length && (
                <ul className="mt-3 space-y-1 text-xs text-blue-900">
                  {trajectoryEvents.map((event, idx) => (
                    <li key={`retrieving-${event.label}-${idx}`} className="flex items-center gap-2">
                      <span>[{new Date(event.at).toLocaleTimeString()}]</span>
                      {!!event.stage && <span className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${trajectoryStageBadgeClass(event.stage)}`}>{event.stage}</span>}
                      <span>{event.label}</span>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          )}

          {trajectoryState === 'selecting' && trajectoryRecommendations && (
            <article className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
              <h4 className="text-base font-semibold text-emerald-900">Selection Required</h4>
              <p className="mt-2 text-sm text-emerald-900">
                Review the Top-2 recommendations and select one before execution. This step is mandatory.
              </p>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {trajectoryTop2.map((item) => (
                  <button
                    key={`select-${item.opportunity_id}`}
                    className={`rounded-lg border bg-white p-3 text-left text-sm ${
                      trajectorySelectedNoticeId === item.opportunity_id ? 'border-emerald-700 ring-2 ring-emerald-400' : 'border-emerald-200'
                    }`}
                    onClick={() => setTrajectorySelectedNoticeId(item.opportunity_id)}
                  >
                    <p className="font-semibold text-emerald-900">{item.title}</p>
                    <p className="text-emerald-900">{item.agency}</p>
                    <p className="mt-1 text-xs text-emerald-800">
                      relevance {(item.relevance_score || 0).toFixed(3)} | confidence {(item.confidence_score || 0).toFixed(3)} | software {(item.software_relevance_score || 0).toFixed(3)}
                    </p>
                    <p className="mt-1 text-xs text-emerald-700">{item.recommendation_reason || item.ranking_rationale}</p>
                  </button>
                ))}
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2">
                <button
                  className="rounded bg-emerald-700 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50"
                  disabled={!trajectorySelectedNoticeId}
                  onClick={() => void executeTrajectorySelection()}
                >
                  Execute Deep Analysis
                </button>
                <button
                  className="rounded border border-emerald-300 bg-white px-3 py-1 text-xs font-semibold text-emerald-900"
                  onClick={() => void requestTrajectoryRecommendations()}
                >
                  Refresh Recommendations
                </button>
                {!!trajectorySelectedNoticeId && (
                  <p className="text-xs text-emerald-900">selected_notice_id: {trajectorySelectedNoticeId}</p>
                )}
              </div>
              {!!trajectoryEvents.length && (
                <ul className="mt-3 space-y-1 text-xs text-emerald-900">
                  {trajectoryEvents.map((event, idx) => (
                    <li key={`selecting-${event.label}-${idx}`} className="flex items-center gap-2">
                      <span>[{new Date(event.at).toLocaleTimeString()}]</span>
                      {!!event.stage && <span className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${trajectoryStageBadgeClass(event.stage)}`}>{event.stage}</span>}
                      <span>{event.label}</span>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          )}

          {trajectoryState === 'selecting' && !!trajectoryTop10.length && (
            <article className="rounded-2xl border border-cyan-200 bg-cyan-50 p-5">
              <h4 className="text-base font-semibold text-cyan-900">Top 10 Ranked Opportunities</h4>
              <p className="mt-1 text-xs text-cyan-900">Selection is gated to Top-2, but Top-10 context is shown for transparency.</p>
              <div className="mt-3 overflow-auto rounded bg-white p-3">
                <table className="min-w-full text-left text-xs text-cyan-900">
                  <thead>
                    <tr>
                      <th className="px-2 py-1">Rank</th>
                      <th className="px-2 py-1">Opportunity</th>
                      <th className="px-2 py-1">Agency</th>
                      <th className="px-2 py-1">Relevance</th>
                      <th className="px-2 py-1">Confidence</th>
                      <th className="px-2 py-1">Software</th>
                      <th className="px-2 py-1">Rationale</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trajectoryTop10.map((item) => (
                      <tr key={`selecting-top10-${item.opportunity_id}`}>
                        <td className="px-2 py-1">{item.rank || '-'}</td>
                        <td className="px-2 py-1">{item.title || item.opportunity_id}</td>
                        <td className="px-2 py-1">{item.agency}</td>
                        <td className="px-2 py-1">{(item.relevance_score || 0).toFixed(3)}</td>
                        <td className="px-2 py-1">{(item.confidence_score || 0).toFixed(3)}</td>
                        <td className="px-2 py-1">{(item.software_relevance_score || 0).toFixed(3)}</td>
                        <td className="px-2 py-1">{item.ranking_rationale || '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          )}

          {trajectoryState === 'running' && (
            <article className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
              <h4 className="text-base font-semibold text-blue-900">Pipeline Running</h4>
              <p className="mt-2 text-sm text-blue-900">Executing selected RFP through Agent 1/2/3 orchestration and artifact generation.</p>
              {!!trajectoryEvents.length && (
                <ul className="mt-3 space-y-1 text-xs text-blue-900">
                  {trajectoryEvents.map((event, idx) => (
                    <li key={`${event.label}-${idx}`} className="flex items-center gap-2">
                      <span>[{new Date(event.at).toLocaleTimeString()}]</span>
                      {!!event.stage && <span className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${trajectoryStageBadgeClass(event.stage)}`}>{event.stage}</span>}
                      <span>{event.label}</span>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          )}

          {trajectoryState === 'error' && (
            <article className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm text-red-800">{trajectoryError || 'Trajectory 2 execution failed.'}</article>
          )}

          {trajectoryState === 'ready' && trajectoryDeliverables && (
            <div className="space-y-4">
              <article className="rounded-2xl border border-sky-200 bg-sky-50 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-base font-semibold text-sky-900">Trajectory Transparency</h4>
                  <button className="rounded bg-sky-900 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50" onClick={() => void downloadTrajectoryPackage()} disabled={trajectoryDownloadPending}>
                    {trajectoryDownloadPending ? 'Preparing ZIP...' : 'Download ZIP Package'}
                  </button>
                </div>
                <p className="mt-2 text-xs text-sky-900">selected_notice_id: {trajectoryDeliverables.selected_notice_id}</p>
                {!!trajectoryEvents.length && (
                  <ul className="mt-2 space-y-1 text-xs text-sky-900">
                    {trajectoryEvents.map((event, idx) => (
                      <li key={`ready-${event.label}-${idx}`} className="flex items-center gap-2">
                        <span>[{new Date(event.at).toLocaleTimeString()}]</span>
                        {!!event.stage && <span className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${trajectoryStageBadgeClass(event.stage)}`}>{event.stage}</span>}
                        <span>{event.label}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </article>

              {!!trajectoryTop2.length && (
                <article className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
                  <h4 className="text-base font-semibold text-emerald-900">Top 2 Recommended RFPs</h4>
                  <div className="mt-3 space-y-2 text-sm text-emerald-900">
                    {trajectoryTop2.map((item) => (
                      <div key={item.opportunity_id} className="rounded-lg bg-white p-3">
                        <p className="font-semibold">{item.title}</p>
                        <p>{item.agency}</p>
                        <p>relevance: {(item.relevance_score || 0).toFixed(3)} | confidence: {(item.confidence_score || 0).toFixed(3)} | software: {(item.software_relevance_score || 0).toFixed(3)}</p>
                        <p className="text-xs">{item.recommendation_reason || item.ranking_rationale}</p>
                      </div>
                    ))}
                  </div>
                </article>
              )}

              {!!trajectoryTop10.length && (
                <article className="rounded-2xl border border-cyan-200 bg-cyan-50 p-5">
                  <h4 className="text-base font-semibold text-cyan-900">Top 10 Ranked Opportunities</h4>
                  <div className="mt-3 overflow-auto rounded bg-white p-3">
                    <table className="min-w-full text-left text-xs text-cyan-900">
                      <thead>
                        <tr>
                          <th className="px-2 py-1">Rank</th>
                          <th className="px-2 py-1">Opportunity</th>
                          <th className="px-2 py-1">Agency</th>
                          <th className="px-2 py-1">Relevance</th>
                          <th className="px-2 py-1">Confidence</th>
                          <th className="px-2 py-1">Software</th>
                          <th className="px-2 py-1">Rationale</th>
                        </tr>
                      </thead>
                      <tbody>
                        {trajectoryTop10.map((item) => (
                          <tr key={item.opportunity_id}>
                            <td className="px-2 py-1">{item.rank || '-'}</td>
                            <td className="px-2 py-1">{item.title || item.opportunity_id}</td>
                            <td className="px-2 py-1">{item.agency}</td>
                            <td className="px-2 py-1">{(item.relevance_score || 0).toFixed(3)}</td>
                            <td className="px-2 py-1">{(item.confidence_score || 0).toFixed(3)}</td>
                            <td className="px-2 py-1">{(item.software_relevance_score || 0).toFixed(3)}</td>
                            <td className="px-2 py-1">{item.ranking_rationale || '-'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </article>
              )}

              <article className="rounded-2xl border border-indigo-200 bg-indigo-50 p-5">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-base font-semibold text-indigo-900">PRD</h4>
                  <button className="rounded bg-indigo-900 px-3 py-1 text-xs font-semibold text-white" onClick={exportDeliverables}>Export Deliverables</button>
                </div>
                <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.prd, null, 2)}</pre>
              </article>

              <article className="rounded-2xl border border-violet-200 bg-violet-50 p-5">
                <h4 className="text-base font-semibold text-violet-900">Architecture</h4>
                <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.architecture, null, 2)}</pre>
              </article>

              <article className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
                <h4 className="text-base font-semibold text-emerald-900">Solution</h4>
                <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.solution, null, 2)}</pre>
              </article>

              <article className="rounded-2xl border border-amber-200 bg-amber-50 p-5">
                <h4 className="text-base font-semibold text-amber-900">Validation Report</h4>
                <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.validation, null, 2)}</pre>
              </article>

              {!!trajectoryDeliverables.hardening && (
                <article className="rounded-2xl border border-rose-200 bg-rose-50 p-5">
                  <h4 className="text-base font-semibold text-rose-900">Ship Hardening Report</h4>
                  <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.hardening, null, 2)}</pre>
                </article>
              )}

              <article className="rounded-2xl border border-slate-300 bg-slate-50 p-5">
                <h4 className="text-base font-semibold text-slate-900">Traceability Matrix</h4>
                <pre className="mt-2 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(trajectoryDeliverables.traceability, null, 2)}</pre>
              </article>
            </div>
          )}
        </section>
      </section>
    </main>
  );
}
