export type UserRole = "admin" | "operator" | "viewer";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  must_change_password: boolean;
  failed_login_count: number;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SessionInfo {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
}

export interface MeResponse {
  user: User;
  session: SessionInfo;
  csrf_token: string;
}

export interface ApiErrorBody {
  error?: { code?: string; message?: string; request_id?: string; details?: unknown };
}
export interface Opportunity {
  id: string;
  domain_id: string;
  domain: string;
  source_url: string;
  normalized_url: string;
  page_title: string | null;
  page_description: string | null;
  language: string | null;
  category: string | null;
  opportunity_type: string;
  discovery_source: string;
  discovery_query: string | null;
  source_evidence: Record<string, unknown>;
  page_status: string;
  review_status: string;
  hard_block_reason: string | null;
  quality_score: number | null;
  score_breakdown: Record<string, unknown>;
  risk_flags: string[];
  free_status: string;
  exchange_status: string;
  automation_policy: string;
  submission_method: string | null;
  policy_verification: Record<string, PolicyVerificationRecord>;
  reviewer_id: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  discovered_at: string;
  created_at: string;
  updated_at: string;
}

export interface PolicyVerificationRecord {
  value: string;
  verified_by: string;
  verified_at: string;
  evidence_url: string;
  evidence_note: string;
}

export interface PolicyAssessmentItem {
  value: string;
  status: string;
  confidence: string;
  basis: string;
  source: string;
}

export interface PolicyAssessment {
  version?: string;
  decision?: string;
  items?: Record<string, PolicyAssessmentItem>;
  uncertainties?: string[];
  notes?: string[];
}

export interface PageSnapshot {
  id: string;
  url: string;
  final_url: string | null;
  http_status: number | null;
  fetch_status: string;
  title: string | null;
  description: string | null;
  language: string | null;
  fetched_at: string;
}

export interface OpportunityDetail extends Opportunity {
  domain_detail: Record<string, unknown>;
  discoveries: Array<{
    run_id: string;
    provider: string;
    query: string | null;
    started_at: string;
    position: number | null;
    normalized_url: string;
    is_new: boolean;
    raw_url: string | null;
  }>;
  evaluations: Array<{
    id: string;
    provider: string;
    model: string | null;
    prompt_version: string;
    status: string;
    confidence: number | null;
    suggestions: Record<string, unknown>;
    created_at: string;
  }>;
  snapshots: PageSnapshot[];
}

export interface OpportunityListResponse {
  items: Opportunity[];
  page: number;
  page_size: number;
  total: number;
}

export type KeywordRunFrequency = "daily" | "weekly" | "manual";

export interface Keyword {
  id: string;
  keyword: string;
  language: string;
  country_code: string;
  category: string | null;
  run_frequency: KeywordRunFrequency;
  priority: number;
  enabled: boolean;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface KeywordListResponse {
  items: Keyword[];
  page: number;
  page_size: number;
  total: number;
}

export type DiscoveryProviderKind = "seed" | "csv" | "rss" | "search_api";

export interface DiscoveryFeedStatus {
  feed_url?: string;
  success?: boolean;
  entries?: number;
  matched?: number;
  error_code?: string;
  error_message?: string;
}

export interface DiscoveryRun {
  id: string;
  provider: string;
  provider_detail: string;
  query: string | null;
  language: string | null;
  country_code: string | null;
  status: string;
  started_at: string;
  finished_at: string | null;
  found_count: number;
  new_count: number;
  duplicate_count: number;
  error_message: string | null;
  keyword_id: string | null;
  truncated_count: number;
  invalid_count: number;
  feeds: DiscoveryFeedStatus[] | null;
  warnings: string[] | null;
  external_request_count?: number;
  attempt_count?: number;
  successful_request_count?: number;
  billed_request_count?: number;
  billing_rule?: string | null;
  billing?: Record<string, unknown> | null;
}

export interface DiscoveryRunListResponse {
  items: DiscoveryRun[];
  page: number;
  page_size: number;
  total: number;
}

export interface Submission {
  id: string;
  opportunity_id: string;
  domain: string | null;
  opportunity_url: string | null;
  opportunity_title: string | null;
  submission_status: string;
  submission_method: string;
  target_submission_url: string | null;
  contact_name: string | null;
  contact_email: string | null;
  subject: string | null;
  message_body: string | null;
  language: string;
  approved_by: string | null;
  approved_at: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  follow_up_at: string | null;
  response_status: string;
  response_note: string | null;
  evidence_urls: string[];
  execution_note: string | null;
  template_version: string | null;
  model_version: string | null;
  form_fields: Array<{ key?: string; label?: string; value?: string | null; auto_filled?: boolean; note?: string }>;
  created_at: string;
  updated_at: string;
}

export interface SubmissionRevision {
  id: string;
  version: number;
  subject: string | null;
  message_body: string | null;
  edited_by: string | null;
  created_at: string;
  change_note: string | null;
}

export interface SubmissionDetail extends Submission {
  opportunity: Opportunity;
  revisions: SubmissionRevision[];
}

export interface SubmissionListResponse {
  items: Submission[];
  page: number;
  page_size: number;
  total: number;
}

export interface SubmissionTemplate {
  language: string;
  version: string;
  model_version: string;
  site: { name: string; url: string; language: string; category: string };
  introduction: string;
  subject: string;
  message_template: string;
  form_fields: Array<{ key?: string; label?: string; value?: string | null; auto_filled?: boolean; note?: string }>;
  notes: string[];
}

export interface SubmissionTemplateListResponse {
  items: SubmissionTemplate[];
}

export interface BlacklistDomain {
  id: string;
  domain: string;
  reason_code: string;
  reason_note: string | null;
  created_by: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface WhitelistDomain {
  id: string;
  domain: string;
  reason_code: string | null;
  reason_note: string | null;
  created_by: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface DomainListResponse<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

export interface AuditLog {
  id: string;
  actor_id: string | null;
  actor_label: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before_data: Record<string, unknown> | null;
  after_data: Record<string, unknown> | null;
  ip_address: string | null;
  request_id: string | null;
  created_at: string;
}

export interface AuditLogListResponse {
  items: AuditLog[];
  page: number;
  page_size: number;
  total: number;
}

export interface Backlink {
  id: string;
  opportunity_id: string;
  submission_id: string | null;
  domain: string | null;
  opportunity_url: string | null;
  opportunity_title: string | null;
  referring_page_url: string;
  target_url: string;
  anchor_text: string | null;
  rel_values: string[];
  link_status: string;
  indexability: string;
  first_verified_at: string | null;
  last_checked_at: string | null;
  last_http_status: number | null;
  canonical_url: string | null;
  risk_flags: string[];
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface BacklinkListResponse {
  items: Backlink[];
  page: number;
  page_size: number;
  total: number;
}

export interface BacklinkCheckQueuedResponse {
  backlink_id: string;
  job_id: string;
  status: string;
}

export interface LinkCheck {
  id: string;
  backlink_id: string;
  checked_at: string;
  fetch_status: string;
  http_status: number | null;
  final_url: string | null;
  link_found: boolean;
  actual_href: string | null;
  anchor_text: string | null;
  rel_values: string[];
  page_noindex: boolean | null;
  robots_allowed: boolean | null;
  response_hash: string | null;
  error_message: string | null;
}

export interface LinkCheckListResponse {
  items: LinkCheck[];
  page: number;
  page_size: number;
  total: number;
}

export interface NotificationLog {
  id: string;
  channel: string;
  target: string | null;
  event_type: string;
  payload_summary: Record<string, unknown>;
  status: string;
  error: string | null;
  created_at: string;
}

export interface NotificationListResponse {
  items: NotificationLog[];
  page: number;
  page_size: number;
  total: number;
}

export interface WeeklyTrendPoint {
  date: string;
  count: number;
}

export interface ChannelConversionStat {
  discovery_source: string;
  total: number;
  approved: number;
  rejected: number;
  pending: number;
  approval_rate: number;
}

export interface DashboardSummaryResponse {
  generated_at: string;
  new_opportunities_7d: number;
  total_opportunities: number;
  pending_review_count: number;
  approved_awaiting_prep_count: number;
  submitted_awaiting_feedback_count: number;
  verified_active_links: number;
  missing_links: number;
  uncertain_links: number;
  invalid_or_uncertain_links: number;
  total_backlinks: number;
  weekly_new_trend: WeeklyTrendPoint[];
  channel_conversion: ChannelConversionStat[];
  applications_total: number;
  applications_submitted: number;
  applications_accepted: number;
  application_success_rate: number;
  failed_jobs_7d: number;
  unread_notifications: number;
}


export interface WorkflowExecution {
  id: string;
  workflow_id: string;
  trigger: "scheduled" | "manual" | string;
  scheduled_for: string;
  timezone: string;
  status: "running" | "success" | "failed" | string;
  idempotency_key: string;
  started_at: string;
  finished_at: string | null;
  result_summary: Record<string, unknown>;
  error: string | null;
  triggered_by: string | null;
  created_at: string;
}

export interface WorkflowStatusItem {
  workflow_id: string;
  name: string;
  description: string;
  schedule_type: string;
  schedule_label: string;
  catch_up_window_minutes: number;
  next_run_at: string;
  last_execution: WorkflowExecution | null;
  last_success_at: string | null;
}

export interface WorkflowListResponse {
  timezone: string;
  generated_at: string;
  items: WorkflowStatusItem[];
  recent_executions: WorkflowExecution[];
}

export interface WorkflowRunResponse {
  execution: WorkflowExecution;
  result: Record<string, unknown>;
}
