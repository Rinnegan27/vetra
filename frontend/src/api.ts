/** API types and calls for the Vetra frontend. */

export type ScanStatus = "queued" | "running" | "completed" | "failed" | "canceled";
export type SourceType = "github" | "gitlab" | "zip";

export interface ScanRecord {
  id: string;
  source_type: SourceType;
  repository_url?: string | null;
  branch?: string | null;
  status: ScanStatus;
  stage: string;
  progress: number;
  message: string;
  created_at: string;
  updated_at: string;
  report_path?: string | null;
  commit_sha?: string | null;
  files_scanned: number;
  lines_scanned: number;
  duration_seconds: number;
}

export interface ScanEvent {
  scan_id: string;
  timestamp: string;
  stage: string;
  progress: number;
  message: string;
}

export interface LlmStatus {
  available: boolean;
  base_url: string;
  models: string[];
  model: string;
  model_installed?: boolean;
  reason?: string;
  provider: string;
  configured_model: string;
  budget_seconds: number;
}

export interface AuthUser { email: string; }
export interface AuthConfig { demo_hint: boolean; }

export interface Evidence { file_path: string; line_start: number; line_end: number; snippet: string; rule_id?: string | null; }
export interface Finding {
  id: string; category: string; severity: "critical" | "high" | "medium" | "low" | "info"; confidence: number;
  source: string; title: string; description: string; impact: string; remediation: string; evidence: Evidence[]; blast_radius: number;
}
export interface GraphNode { id: string; label: string; kind: string; risk: "low" | "medium" | "high" | "critical"; x: number; y: number; }
export interface GraphEdge { source: string; target: string; kind: string; }
export interface Hotspot { file_path: string; churn: number; complexity: number; health: number; owner: string; }
export interface Rating { area: string; grade: "A"|"B"|"C"|"D"|"E"; value: string; }
export interface QualityGateCondition { name: string; status: "pass" | "fail"; actual: string; target: string; }

export interface DealCostEstimate {
  effort_hours_low: number; effort_hours_high: number;
  cost_low_usd: number; cost_high_usd: number;
  timeline_weeks_low: number; timeline_weeks_high: number;
  rate_low_usd_per_hour: number; rate_high_usd_per_hour: number;
  basis: string;
}
export interface DealRedFlag {
  title: string; severity: "critical" | "high" | "medium" | "low" | "info"; category: string;
  treatment: string; reference: string; why: string;
}
export interface DealPlanPhase { phase: string; focus: string; actions: string[]; }
export interface DealReadiness {
  verdict: "proceed" | "proceed_with_conditions" | "remediate_before_close" | "high_risk";
  risk_level: "low" | "moderate" | "elevated" | "high";
  risk_score: number; headline: string;
  cost_estimate: DealCostEstimate;
  red_flags: DealRedFlag[];
  plan_100_days: DealPlanPhase[];
  verified: string[]; not_verified: string[];
  evidence: Record<string, number>;
  disclaimer: string;
}

export interface Report {
  report_schema_version: string;
  scan: { scan_id: string; source_type: string; repository?: string | null; commit_sha?: string | null; scanned_at: string; duration_seconds: number; files_scanned: number; lines_scanned: number; };
  scores: { health: number; slop: number; technical_debt_hours: number; duplication_pct: number; coverage_pct: number; categories: { category: string; score: number; findings: number }[]; };
  ratings: Rating[];
  quality_gate: QualityGateCondition[];
  summary: { executive_summary: string; key_risks: string[]; fix_first: string[]; };
  deal_readiness?: DealReadiness | null;
  findings: Finding[];
  hotspots: Hotspot[];
  graph: { nodes: GraphNode[]; edges: GraphEdge[] };
  methodology: Record<string, string[]>;
}

const API_BASE = "/api";

async function readError(response: Response, fallback: string): Promise<Error> {
  const data = await response.json().catch(() => ({}));
  const detail = typeof data.detail === "string" ? data.detail : fallback;
  return new Error(detail);
}

export async function getAuthConfig(): Promise<AuthConfig> {
  const response = await fetch(`${API_BASE}/auth/config`);
  if (!response.ok) throw await readError(response, "Could not load sign-in options.");
  return response.json();
}

/** Return the signed-in user, or null when there is no valid session. */
export async function getMe(): Promise<AuthUser | null> {
  const response = await fetch(`${API_BASE}/auth/me`);
  if (response.status === 401) return null;
  if (!response.ok) throw await readError(response, "Could not check your session.");
  return response.json();
}

export async function login(email: string, password: string): Promise<AuthUser> {
  const response = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) throw await readError(response, "Sign in failed.");
  return response.json();
}

export async function logout(): Promise<void> {
  const response = await fetch(`${API_BASE}/auth/logout`, { method: "POST" });
  if (!response.ok) throw await readError(response, "Sign out failed.");
}

export async function createScan(formData: FormData): Promise<ScanRecord> {
  const response = await fetch(`${API_BASE}/scans`, { method: "POST", body: formData });
  if (!response.ok) throw await readError(response, "Scan creation failed.");
  return response.json();
}

export async function getScan(scanId: string): Promise<ScanRecord> {
  const response = await fetch(`${API_BASE}/scans/${scanId}`);
  if (!response.ok) throw await readError(response, "Scan not found.");
  return response.json();
}

export async function listScans(): Promise<ScanRecord[]> {
  const response = await fetch(`${API_BASE}/scans`);
  if (!response.ok) throw await readError(response, "Could not load recent scans.");
  return response.json();
}

export async function getLlmStatus(): Promise<LlmStatus> {
  const response = await fetch(`${API_BASE}/scans/llm/status`);
  if (!response.ok) throw await readError(response, "Could not check LLM status.");
  return response.json();
}

export async function getReport(scanId: string): Promise<Report> {
  const response = await fetch(`${API_BASE}/scans/${scanId}/report`);
  if (!response.ok) throw await readError(response, "Report is not ready yet.");
  return response.json();
}

export interface MergeabilitySide {
  scan_id: string; repository?: string | null; commit_sha?: string | null;
  files_scanned: number; lines_scanned: number;
  health: number; slop: number; technical_debt_hours: number; findings: number;
  languages: Record<string, number>; frameworks: string[]; dependencies_count: number;
  fingerprint_version: string;
}
export interface MergeabilityDimension {
  key: string; label: string; score: number; weight: number; weighted: number; detail: string;
}
export interface MergeabilityReport {
  mergeability_score: number; grade: "A" | "B" | "C" | "D" | "E"; verdict: string; verdict_label: string; headline: string;
  source: MergeabilitySide; target: MergeabilitySide;
  dimensions: MergeabilityDimension[];
  shared: { languages: string[]; frameworks: string[]; dependencies: string[]; python_dependencies: string[]; js_dependencies: string[]; top_level_dirs: string[] };
  conflicts: { path_collisions: string[]; collision_count: number; compared_paths: number; collision_ratio_pct: number };
  effort: { engineer_weeks_low: number; engineer_weeks_high: number; basis: string };
  strengths: string[]; risks: string[]; recommendations: string[];
  dimension_weights: Record<string, number>; methodology: string[]; limitations: string[];
  fingerprints_complete: boolean;
}

export async function getMergeability(sourceScanId: string, targetScanId: string): Promise<MergeabilityReport> {
  const query = new URLSearchParams({ source: sourceScanId, target: targetScanId });
  const response = await fetch(`${API_BASE}/scans/mergeability/compare?${query.toString()}`);
  if (!response.ok) throw await readError(response, "Could not compare these scans.");
  return response.json();
}
