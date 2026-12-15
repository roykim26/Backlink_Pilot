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
  reviewer_id: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  discovered_at: string;
  created_at: string;
  updated_at: string;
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
