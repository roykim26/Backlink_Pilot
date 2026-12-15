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
  error?: { code?: string; message?: string; request_id?: string };
}
