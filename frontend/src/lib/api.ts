import apiClient from './api-client';
import type {
  ActionItem,
  AgentRunRequest,
  AgentRunResponse,
  AuthTokenResponse,
  DecisionItem,
  EmailItem,
  PersistedDashboardResponse,
  PipelineItem,
  PrioritizeRFPsRequest,
  PrioritizeRFPsResponse,
  RFPOpportunity,
  RFPOpportunitySummary,
  PaginatedResponse,
  SearchResult,
  AnalysisResult,
  ProposalDraft,
  QueryRunResponse,
  PipelineRunResponse,
  PipelineStatus,
  TaskResponse,
  SystemHealth,
  RecommendationsResponse,
  UserOpportunityItem,
  Trajectory2Deliverables,
  Trajectory2EventsResponse,
  Trajectory2RecommendationResponse,
  Trajectory2RecommendRequest,
  Trajectory2ExecuteRequest,
} from '@/types';

// ── RFPs ──────────────────────────────────────────────────────────────────────

export const rfpApi = {
  list: (params?: Record<string, unknown>) =>
    apiClient.get<PaginatedResponse<RFPOpportunitySummary>>('/api/rfps', { params }).then((r) => r.data),

  get: (id: string) =>
    apiClient.get<RFPOpportunity>(`/api/rfps/${id}`).then((r) => r.data),

  create: (data: Partial<RFPOpportunity>) =>
    apiClient.post<RFPOpportunity>('/api/rfps', data).then((r) => r.data),

  update: (id: string, data: Partial<RFPOpportunity>) =>
    apiClient.patch<RFPOpportunity>(`/api/rfps/${id}`, data).then((r) => r.data),

  analyze: (rfp_id: string, force_reanalysis = false) =>
    apiClient
      .post<TaskResponse>('/api/rfps/analyze', { rfp_id, force_reanalysis })
      .then((r) => r.data),

  generateProposal: (rfp_id: string, options?: {
    include_cost_template?: boolean;
    include_timeline?: boolean;
    company_strengths?: string[];
  }) =>
    apiClient
      .post<TaskResponse>('/api/rfps/generate-proposal', { rfp_id, ...options })
      .then((r) => r.data),

  getProposals: (rfp_id: string) =>
    apiClient.get<ProposalDraft[]>(`/api/rfps/${rfp_id}/proposals`).then((r) => r.data),

  recommendations: (params?: { limit?: number; min_score?: number; domain?: string }) =>
    apiClient
      .get<RecommendationsResponse>('/api/rfps/recommendations', { params })
      .then((r) => r.data),

  prioritize: (payload: PrioritizeRFPsRequest) =>
    apiClient
      .post<PrioritizeRFPsResponse>('/api/rfps/prioritize', payload)
      .then((r) => r.data),
};

// ── Search ────────────────────────────────────────────────────────────────────

export const searchApi = {
  search: (params: {
    q?: string;
    domain?: string;
    agency?: string;
    status?: string;
    procurement_type?: string;
    min_score?: number;
    page?: number;
    size?: number;
  }) => apiClient.get<SearchResult>('/api/rfps/search', { params }).then((r) => r.data),
};

// ── Proposals ─────────────────────────────────────────────────────────────────

export const proposalApi = {
  list: () => apiClient.get<ProposalDraft[]>('/api/proposals').then((r) => r.data),

  get: (id: string) => apiClient.get<ProposalDraft>(`/api/proposals/${id}`).then((r) => r.data),

  update: (id: string, data: Partial<ProposalDraft>) =>
    apiClient.patch<ProposalDraft>(`/api/proposals/${id}`, data).then((r) => r.data),

  delete: (id: string) =>
    apiClient.delete(`/api/proposals/${id}`).then((r) => r.data),
};

// ── Tasks ─────────────────────────────────────────────────────────────────────

export const taskApi = {
  status: (taskId: string) =>
    apiClient.get<TaskResponse>(`/api/tasks/${taskId}`).then((r) => r.data),

  triggerCrawlAll: () =>
    apiClient.post<TaskResponse>('/api/tasks/trigger/crawl-all').then((r) => r.data),

  triggerCrawlSam: () =>
    apiClient.post<TaskResponse>('/api/tasks/trigger/crawl-sam').then((r) => r.data),

  triggerAnalyzeAll: () =>
    apiClient.post<TaskResponse>('/api/tasks/trigger/analyze-all').then((r) => r.data),

  triggerEsSync: () =>
    apiClient.post<TaskResponse>('/api/tasks/trigger/sync-elasticsearch').then((r) => r.data),
};

// ── System ────────────────────────────────────────────────────────────────────

export const systemApi = {
  health: () => apiClient.get<SystemHealth>('/api/health/full').then((r) => r.data),
};

export const pipelineApi = {
  run: () => apiClient.post<PipelineRunResponse>('/api/run-pipeline').then((r) => r.data),
  status: () => apiClient.get<PipelineStatus>('/api/status').then((r) => r.data),
  search: (q: string, limit = 20) =>
    apiClient.get('/api/search', { params: { q, limit } }).then((r) => r.data),
};

// ── Agent ─────────────────────────────────────────────────────────────────────

export const agentApi = {
  run: (payload: AgentRunRequest) =>
    apiClient.post<AgentRunResponse>('/api/agent/run', payload).then((r) => r.data),
  runAgent: (payload: AgentRunRequest) =>
    apiClient.post<AgentRunResponse>('/api/agent/run', payload).then((r) => r.data),
};

export const queryApi = {
  run: (payload: AgentRunRequest) =>
    apiClient.post<QueryRunResponse>('/api/query/run', payload).then((r) => r.data),
};

// ── Phase 5 Persistent Product ──────────────────────────────────────────────

export const authApi = {
  signup: (payload: { email: string; name: string; password: string }) =>
    apiClient.post<AuthTokenResponse>('/api/auth/signup', payload).then((r) => r.data),

  login: (payload: { email: string; password: string }) =>
    apiClient.post<AuthTokenResponse>('/api/auth/login', payload).then((r) => r.data),

  me: () => apiClient.get<AuthTokenResponse>('/api/auth/me').then((r) => r.data),
};

export const persistentApi = {
  listOpportunities: () =>
    apiClient.get<UserOpportunityItem[]>('/api/opportunities').then((r) => r.data),

  dashboard: () =>
    apiClient.get<PersistedDashboardResponse>('/api/opportunities/dashboard').then((r) => r.data),

  listPipeline: () => apiClient.get<PipelineItem[]>('/api/pipeline').then((r) => r.data),

  updatePipelineStage: (payload: { opportunity_id: string; stage: string }) =>
    apiClient.patch<PipelineItem>('/api/pipeline', payload).then((r) => r.data),

  listDecisions: () => apiClient.get<DecisionItem[]>('/api/decisions').then((r) => r.data),

  saveDecision: (payload: { opportunity_id: string; decision: string }) =>
    apiClient.post<DecisionItem>('/api/decisions', payload).then((r) => r.data),

  listActions: () => apiClient.get<ActionItem[]>('/api/actions').then((r) => r.data),

  createAction: (payload: { opportunity_id: string; action_type: string; completed?: boolean }) =>
    apiClient.post<ActionItem>('/api/actions', payload).then((r) => r.data),

  updateAction: (actionId: string, payload: { completed: boolean }) =>
    apiClient.patch<ActionItem>(`/api/actions/${actionId}`, payload).then((r) => r.data),

  listEmails: () => apiClient.get<EmailItem[]>('/api/emails').then((r) => r.data),

  createEmail: (payload: { opportunity_id: string; subject: string; body: string }) =>
    apiClient.post<EmailItem>('/api/emails', payload).then((r) => r.data),

  updateEmail: (emailId: string, payload: { subject?: string; body?: string; sent?: boolean }) =>
    apiClient.patch<EmailItem>(`/api/emails/${emailId}`, payload).then((r) => r.data),
};

export const trajectoryApi = {
  recommend: (payload: Trajectory2RecommendRequest) =>
    apiClient.post<Trajectory2RecommendationResponse>('/api/trajectory2/recommend', payload, { timeout: 120000 }).then((r) => r.data),
  execute: (payload: Trajectory2ExecuteRequest) =>
    apiClient.post<Trajectory2Deliverables>('/api/trajectory2/execute', payload, { timeout: 300000 }).then((r) => r.data),
  events: (noticeId: string, since = 0) =>
    apiClient
      .get<Trajectory2EventsResponse>(`/api/trajectory2/events/${noticeId}`, { params: { since }, timeout: 30000 })
      .then((r) => r.data),
  downloadExport: (noticeId: string) =>
    apiClient.get(`/api/trajectory2/export/${noticeId}`, { responseType: 'blob', timeout: 120000 }).then((r) => r.data as Blob),
};
