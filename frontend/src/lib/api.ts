import apiClient from './api-client';
import type {
  AgentRunRequest,
  AgentRunResponse,
  DemoAnalyzeUrlRequest,
  DemoAnalyzeUrlResponse,
  PrioritizeRFPsRequest,
  PrioritizeRFPsResponse,
  RFPOpportunity,
  RFPOpportunitySummary,
  PaginatedResponse,
  SearchResult,
  AnalysisResult,
  ProposalDraft,
  TaskResponse,
  SystemHealth,
  RecommendationsResponse,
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

  demoAnalyzeUrl: (payload: DemoAnalyzeUrlRequest) =>
    apiClient
      .post<DemoAnalyzeUrlResponse>('/api/rfps/demo/analyze-url', payload)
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

// ── Agent ─────────────────────────────────────────────────────────────────────

export const agentApi = {
  run: (payload: AgentRunRequest) =>
    apiClient.post<AgentRunResponse>('/api/agent/run', payload).then((r) => r.data),
  runAgent: (payload: AgentRunRequest) =>
    apiClient.post<AgentRunResponse>('/api/agent/run', payload).then((r) => r.data),
};
