// API Response Types
export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

// Auth Types
export interface LoginCredentials {
  username: string;
  password: string;
}

export interface TokenResponse {
  access: string;
  refresh: string;
}

export interface User {
  id: number;
  username: string;
  email: string;
}

// Scan Types
export type ScanType =
  | 'org_repos'
  | 'org_users'
  | 'search_code'
  | 'search_commits'
  | 'search_issues'
  | 'search_repos'
  | 'search_users'
  | 'js_bundles'
  | 'js_domain'
  | 'gitlab_group'
  | 'gitlab_instance'
  | 'gitlab_search_projects'
  | 'domain_hosts'
  | 'domain_exposures'
  | 'postman_search'
  | 'postman_workspace';

export type ScanStatus = 'queued' | 'in_progress' | 'completed' | 'failed';

export interface Scan {
  id: number;
  user: string; // username, not user id
  type: ScanType;
  value: string;
  status: ScanStatus;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  total_repositories: number;
  total_findings: number;
  ignored_repositories: number;
  ignored_findings: number;
  scanned_repositories: number;
}

export interface CreateScanRequest {
  type: ScanType;
  value: string;
}

// Finding Types
export type FindingKind = 'secret' | 'exposure';
// Empty for a secret: only exposures are rated.
export type FindingSeverity = '' | 'info' | 'low' | 'medium' | 'high' | 'critical';

export interface Finding {
  id: number;
  scan: number;
  // The type of the scan that found it. Missing from an older API.
  scan_type?: ScanType;
  kind: FindingKind;
  severity: FindingSeverity;
  repository: string;
  type: string;
  value: string;
  description: string;
  file: string;
  line: number | null;
  email: string;
  commit_hash: string;
  commit_url: string | null;
  validated: boolean;
  created_at: string;
  updated_at: string;
}

// One place findings were found in (a repository, site, workspace or host).
export interface FindingSourceRow {
  repository: string;
  scan_type: ScanType;
  total: number;
  unvalidated: number;
  secrets: number;
  exposures: number;
  last_found: string;
}

// Asset Types
export type AssetState = 'unprobed' | 'live' | 'unreachable' | 'unresolved' | 'internal';

export interface Asset {
  id: number;
  scan: number | null;
  domain: string;
  host: string;
  state: AssetState;
  ip: string | null;
  http_status: number | null;
  // Text taken from DNS or the host's own response. Display only.
  cname: string;
  title: string;
  server: string;
  redirect_to: string;
  error: string;
  first_seen: string;
  last_seen: string;
  last_probed_at: string | null;
}

export interface AssetDomain {
  domain: string;
  total: number;
  live: number;
  unreachable: number;
  unresolved: number;
  internal: number;
  unprobed: number;
  last_seen: string;
}

// Ignore Types
export interface IgnoreFindingType {
  id: number;
  type: string;
  created_at: string;
}

export interface IgnoreFindingDomain {
  id: number;
  domain: string;
  created_at: string;
}

export interface CreateIgnoreTypeRequest {
  type: string;
}

export interface CreateIgnoreDomainRequest {
  domain: string;
}

// Integration Types
export type IntegrationType = 'github' | 'gitlab' | 'slack' | 'postman';
export type IntegrationStatus = 'connected' | 'disconnected' | 'pending' | 'failed';

export interface UserIntegration {
  id: number;
  user: string;
  provider: IntegrationType;
  status: IntegrationStatus;
  last_validated_at: string | null;
  error_message: string;
  created_at: string;
  updated_at: string;
}

export interface CreateIntegrationRequest {
  provider: IntegrationType;
  token: string;
}

// System Settings Types
export interface SystemSettings {
  id: number;
  skip_recent_days: number;
  verified_only: boolean;
  org_repos_only: boolean;
  updated_at: string;
}

export interface UpdateSystemSettingsRequest {
  skip_recent_days?: number;
  verified_only?: boolean;
  org_repos_only?: boolean;
}
