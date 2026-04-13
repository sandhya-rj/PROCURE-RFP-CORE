// ── Core Types ────────────────────────────────────────────────────────────────

export type ProcurementType = 'RFP' | 'RFQ' | 'RFI' | 'IDIQ' | 'BPA' | 'GRANT' | 'OTHER';
export type OpportunityStatus = 'ACTIVE' | 'EXPIRED' | 'AWARDED' | 'CANCELLED' | 'PENDING';
export type ContractDomain =
  | 'AI'
  | 'Cloud Computing'
  | 'Cybersecurity'
  | 'Data Analytics'
  | 'GovTech'
  | 'Digital Transformation'
  | 'IT Services'
  | 'Professional Services'
  | 'Infrastructure'
  | 'Other';
export type CrawlSource = 'sam.gov' | 'naspo' | 'sourcewell' | 'bidnet' | 'demandstar' | 'manual';
export type Recommendation = 'BID' | 'REVIEW' | 'NO_BID';

// ── Analysis ──────────────────────────────────────────────────────────────────

export interface RFPAnalysis {
  id: string;
  opportunity_id: string;
  model_name?: string;
  analysis_duration_seconds?: number;
  contract_summary?: string;
  technical_requirements?: string[];
  compliance_standards?: string[];
  evaluation_criteria?: string[];
  deliverables?: string[];
  key_dates?: Record<string, string>;
  contract_domain?: ContractDomain;
  domain_confidence?: number;
  service_alignment_score?: number;
  compliance_score?: number;
  value_score?: number;
  deadline_score?: number;
  overall_relevance_score?: number;
  recommendation?: Recommendation;
  scoring_rationale?: string;
  key_strengths?: string[];
  key_risks?: string[];
  created_at?: string;
}

// ── Documents ─────────────────────────────────────────────────────────────────

export interface RFPDocument {
  id: string;
  opportunity_id: string;
  filename: string;
  original_url?: string;
  local_path?: string;
  file_size_bytes?: number;
  mime_type?: string;
  page_count?: number;
  downloaded: boolean;
  text_extracted: boolean;
  chunk_count?: number;
  created_at?: string;
}

// ── Opportunities ─────────────────────────────────────────────────────────────

export interface RFPOpportunitySummary {
  id: string;
  opportunity_id: string;
  title: string;
  agency: string;
  sub_agency?: string;
  source: CrawlSource;
  procurement_type: ProcurementType;
  status: OpportunityStatus;
  domain?: ContractDomain;
  published_date?: string;
  submission_deadline?: string;
  estimated_value?: number;
  place_of_performance?: string;
  state?: string;
  naics_code?: string;
  set_aside_code?: string;
  relevance_score?: number;
  recommendation?: Recommendation;
  ai_analyzed: boolean;
  documents_downloaded: boolean;
  document_processed: boolean;
  created_at?: string;
}

export interface RFPOpportunity extends RFPOpportunitySummary {
  description?: string;
  opportunity_url?: string;
  document_urls?: string[];
  primary_contact_name?: string;
  primary_contact_email?: string;
  primary_contact_phone?: string;
  psc_code?: string;
  contract_ceiling?: number;
  award_date?: string;
  indexed_in_es: boolean;
  indexed_in_chroma: boolean;
  last_crawled_at?: string;
  updated_at?: string;
  documents: RFPDocument[];
  analysis?: RFPAnalysis;
}

// ── Proposals ─────────────────────────────────────────────────────────────────

export interface TimelinePhase {
  phase: string;
  duration: string;
  deliverables: string[];
  milestones: string[];
}

export interface CostCategory {
  category: string;
  description?: string;
  unit: string;
  estimated_range: string;
}

export interface CostStructure {
  pricing_approach: string;
  categories: CostCategory[];
  total_estimated_range?: string;
  notes?: string;
  contract_vehicles?: string[];
}

export interface ProposalDraft {
  id: string;
  opportunity_id: string;
  version: string;
  status: 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'SUBMITTED' | 'WON' | 'LOST' | 'WITHDRAWN';
  model_name?: string;
  generation_duration_seconds?: number;
  word_count?: string;
  executive_summary?: string;
  technical_approach?: string;
  compliance_statement?: string;
  risk_mitigation?: string;
  implementation_timeline?: TimelinePhase[];
  cost_structure_template?: CostStructure;
  reviewer_notes?: string;
  approved_by?: string;
  submitted_at?: string;
  created_at?: string;
  updated_at?: string;
}

// ── Pagination & Responses ───────────────────────────────────────────────────

export interface PaginatedResponse<T> {
  total: number;
  page: number;
  size: number;
  pages: number;
  items: T[];
}

export interface RecommendationsResponse {
  total: number;
  items: RFPOpportunitySummary[];
  generated_at: string;
}

export interface DemoAnalyzeUrlRequest {
  rfp_url: string;
  title?: string;
  agency?: string;
  description?: string;
  company_domain?: string;
  company_size_tier?: 'small' | 'medium' | 'large';
}

export interface DemoAnalyzeUrlResponse {
  rfp_id: string;
  source_url: string;
  summary: string;
  key_requirements: string[];
  recommendation: string;
  bid_decision: string;
  match_score: number;
  win_probability: number;
  confidence?: number;
  roi_score?: number;
  priority_rank?: number;
  effort_hours?: string;
  hard_blockers?: string[];
  soft_blockers?: string[];
  rejection_reasons?: string[];
  estimated_effort?: Record<string, unknown>;
  strategy?: string;
}

export interface TeamMemberInput {
  role: 'engineer' | 'proposal_writer' | 'compliance_specialist';
  availability_hours_per_week: number;
  specializations: string[];
}

export interface PrioritizeRFPsRequest {
  rfp_ids: string[];
  company_domain?: string;
  company_size_tier?: 'small' | 'medium' | 'large';
  number_of_bids_team_can_handle?: number;
  number_of_engineers?: number;
  number_of_proposal_writers?: number;
  number_of_compliance_specialists?: number;
  planning_horizon_weeks?: number;
  team_members?: TeamMemberInput[];
}

export interface PrioritizedOpportunity {
  rfp_id: string;
  title: string;
  agency: string;
  decision: 'BID' | 'NO_BID' | 'CONDITIONAL_BID' | string;
  win_probability: number;
  effort_hours: string;
  roi_score: number;
  strategic_score: number;
  priority_rank: number;
  focus: boolean;
  why_selected: string[];
  why_not_others: string[];
  next_steps: string[];
  compliance_steps: string[];
  proposal_sections: string[];
  agency_interaction_steps: string[];
  estimated_timeline: string;
  team_required: Record<string, number>;
  timeline_weeks: Record<string, number>;
  extraction_reliability: number;
  fallback_usage: number;
  confidence: number;
  recommendation: string;
  match_score: number;
  priority_score: number;
  risk_level: string;
  hard_blockers: string[];
  soft_blockers: string[];
}

export interface RecommendedFocusItem {
  rfp_id: string;
  title: string;
  priority_rank: number;
  recommendation: string;
}

export interface PrioritizeRFPsResponse {
  total: number;
  capacity: number;
  focus_mode_recommendation: string;
  ignored_count: number;
  portfolio_feasibility: Record<string, unknown>;
  conflict_report: Record<string, unknown>;
  adjusted_feasible_portfolio: string[];
  top_opportunities: PrioritizedOpportunity[];
  recommended_focus_list: RecommendedFocusItem[];
}

export interface SearchFacets {
  domains: Record<string, number>;
  agencies: Record<string, number>;
  procurement_types: Record<string, number>;
  sources: Record<string, number>;
  statuses: Record<string, number>;
}

export interface SearchResultItem extends Record<string, unknown> {
  id: string;
  title: string;
  agency: string;
  domain?: string;
  status?: string;
  relevance_score?: number;
  submission_deadline?: string;
  _es_score?: number;
  _highlights?: Record<string, string[]>;
}

export interface SearchResult {
  total: number;
  page: number;
  size: number;
  pages: number;
  items: SearchResultItem[];
  facets: SearchFacets;
}

// ── Tasks ─────────────────────────────────────────────────────────────────────

export interface TaskResponse {
  task_id: string;
  status: string;
  message?: string;
  result?: unknown;
  error?: string;
}

// ── Filters & Stats ───────────────────────────────────────────────────────

export interface SearchFilters {
  query?: string;
  domain?: ContractDomain | '';
  status?: OpportunityStatus | '';
  procurement_type?: ProcurementType | '';
  source?: CrawlSource | '';
  min_score?: number;
  max_score?: number;
  page: number;
  size: number;
  sort_by?: string;
  sort_order?: 'asc' | 'desc';
}

export interface PlatformStats {
  total_opportunities: number;
  active_opportunities: number;
  analyzed_opportunities: number;
  bid_recommendations: number;
  proposals_generated: number;
  last_crawl_at?: string;
  domains_breakdown: Record<string, number>;
  sources_breakdown: Record<string, number>;
}

// ── Analysis Result (API response alias) ─────────────────────────────────

export type AnalysisResult = RFPAnalysis;

// ── System ────────────────────────────────────────────────────────────────────

export interface ServiceHealth {
  status: string;
  error?: string;
  [key: string]: unknown;
}

export interface SystemHealth {
  status: string;
  app: string;
  version: string;
  timestamp: string;
  uptime_seconds: number;
  services: {
    database?: ServiceHealth;
    elasticsearch?: ServiceHealth;
    chromadb?: ServiceHealth;
    celery?: ServiceHealth;
    ollama?: ServiceHealth;
  };
}

export interface PipelineStatus {
  total_notices: number;
  current_page: number;
  attachments: number;
  failures: number;
  status: string;
  last_update: string;
  duplicates_skipped: number;
  disk_usage_gb: number;
  log_file?: string;
}

export interface PipelineRunResponse {
  status: string;
  pid?: number;
  command?: string;
}

// ── Agent ─────────────────────────────────────────────────────────────────────

export interface AgentRunRequest {
  query: string;
  company_domain?: string;
  company_description?: string;
  skill_id?: string;
}

export interface AgentContact {
  name: string;
  email: string;
  phone: string;
  priority: 'HIGH' | 'MEDIUM' | 'LOW' | string;
}

export interface AgentIntelligenceOutput {
  market_insight: string;
  top_agencies: string[];
  demand_trends: string[];
  capability_gaps: string[];
  recommended_actions: string[];
}

export interface AgentOpportunity {
  id: string;
  opportunity_id?: string;
  title: string;
  agency: string;
  source?: string;
  source_url?: string;
  posted_date?: string;
  response_deadline?: string;
  match_score: number;
  decision: 'BID' | 'REVIEW' | 'SKIP' | string;
  reasoning?: string[];
  confidence_score: number;
  uncertainty_reason: string;
  win_probability: number;
  complexity: 'EASY' | 'MODERATE' | 'HARD' | string;
  summary: string;
  why: string[];
  risks: string[];
  capability_gaps: string[];
  suggested_positioning: string[];
  competitor_insight?: Array<{ name: string; reason: string }>;
  positioning_strategy?: string[];
  win_explanation?: string[];
  prediction_features?: string[];
  score_components?: Record<string, number>;
  prediction_weights?: Record<string, number>;
  requirements: string[];
  contact: AgentContact;
  next_steps: string[];
  suggested_email: string;
}

export interface AgentRunResponse {
  message?: string;
  query?: string;
  company_profile?: Record<string, unknown>;
  opportunities?: AgentOpportunity[];
  intelligence_output?: AgentIntelligenceOutput;
  pipeline?: Record<string, unknown>;
  skill_id?: string;
  skill_output?: unknown;
}

// ── Phase 5 Persistent Product ──────────────────────────────────────────────

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user_id: string;
  email: string;
  name: string;
}

export interface QueryRunResponse {
  query_id: string;
  pipeline_run: AgentRunResponse;
}

export interface QueryHistoryItem {
  id: string;
  query_text: string;
  created_at: string;
}

export interface UserOpportunityItem {
  id: string;
  user_id: string;
  opportunity_id: string;
  match_score: number;
  decision: string;
  saved_at: string;
}

export interface PipelineItem {
  id: string;
  user_id: string;
  opportunity_id: string;
  stage: 'NEW' | 'REVIEWING' | 'PURSUING' | 'SUBMITTED' | 'WON' | 'LOST' | string;
  updated_at: string;
}

export interface DecisionItem {
  id: string;
  user_id: string;
  opportunity_id: string;
  decision: string;
  timestamp: string;
}

export interface ActionItem {
  id: string;
  user_id: string;
  opportunity_id: string;
  action_type: string;
  completed: boolean;
  timestamp: string;
}

export interface EmailItem {
  id: string;
  user_id: string;
  opportunity_id: string;
  subject: string;
  body: string;
  sent: boolean;
  timestamp: string;
}

export interface UserProfileMemory {
  user_id: string;
  inferred_services: string[];
  inferred_capabilities: string[];
  inferred_agencies: string[];
  updated_at: string;
}

export interface ProductAnalytics {
  queries_per_user: number;
  decisions_per_user: number;
  actions_completed: number;
  emails_sent: number;
  pipeline_conversion_rate: number;
}

export interface PersistedDashboardResponse {
  queries: QueryHistoryItem[];
  user_opportunities: UserOpportunityItem[];
  pipeline_items: PipelineItem[];
  decisions: DecisionItem[];
  actions: ActionItem[];
  emails: EmailItem[];
  memory?: UserProfileMemory;
  analytics: ProductAnalytics;
}

export interface Trajectory2RecommendRequest {
  query: string;
}

export interface Trajectory2ExecuteRequest {
  query: string;
  selected_notice_id: string;
  top_10_notice_ids?: string[];
  top_2_notice_ids?: string[];
}

export interface TrajectoryOpportunitySummary {
  rank?: number;
  opportunity_id: string;
  title: string;
  agency: string;
  relevance_score: number;
  confidence_score: number;
  semantic_score?: number;
  token_overlap?: number;
  domain_match?: number;
  software_relevance_score?: number;
  software_positive_hits?: string[];
  software_negative_hits?: string[];
  software_is_relevant?: boolean;
  ranking_rationale?: string;
  recommendation_reason?: string;
  source_url: string;
}

export interface Trajectory2RecommendationResponse {
  query: string;
  top_10: TrajectoryOpportunitySummary[];
  top_2_recommended: TrajectoryOpportunitySummary[];
  selection_required: boolean;
  selection_rule: string;
  retrieval_diagnostics?: Record<string, unknown>;
}

export interface Trajectory2Deliverables {
  notice_id: string;
  query?: string;
  selected_notice_id: string;
  used_fallback: boolean;
  selection_required?: boolean;
  selection_audit?: Record<string, unknown>;
  top_10?: TrajectoryOpportunitySummary[];
  top_2_recommended?: TrajectoryOpportunitySummary[];
  retrieval_diagnostics?: Record<string, unknown>;
  requirements: Record<string, unknown>;
  prd: Record<string, unknown>;
  architecture: Record<string, unknown>;
  agents: Record<string, unknown>;
  solution: Record<string, unknown>;
  validation: Record<string, unknown>;
  hardening?: Record<string, unknown>;
  traceability: Record<string, unknown>;
  export_files: string[];
}

export interface Trajectory2ExecutionEvent {
  at: string;
  stage: string;
  label: string;
  level: 'info' | 'error' | string;
}

export interface Trajectory2EventsResponse {
  notice_id: string;
  events: Trajectory2ExecutionEvent[];
  next_cursor: number;
}
