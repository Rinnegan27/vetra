/** API types and calls for the Vetra frontend. */

export type ScanStatus = "queued" | "running" | "completed" | "failed" | "canceled";
export type SourceType = "github" | "gitlab" | "zip";

export interface ScanRecord {
  id: string;
  source_type: SourceType;
  repository_url?: string | null;
  branch?: string | null;
  status: ScanStatus;
  created_at: string;
  updated_at: string;
  progress: number;
  message: string;
  report_path?: string | null;
}

export interface Evidence {
  file_path: string;
  line_start: number;
  line_end: number;
  snippet: string;
  rule_id?: string | null;
}

export interface Finding {
  id: string;
  category: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  confidence: number;
  source: string;
  title: string;
  description: string;
  impact: string;
  remediation: string;
  evidence: Evidence[];
}

export interface Report {
  report_schema_version: string;
  scan: {
    scan_id: string;
    source_type: string;
    repository?: string | null;
    commit_sha?: string | null;
    scanned_at: string;
    duration_seconds: number;
  };
  scores: {
    health: number;
    slop: number;
    categories: { category: string; score: number; findings: number }[];
  };
  summary: {
    executive_summary: string;
    key_risks: string[];
    fix_first: string[];
  };
  findings: Finding[];
  hotspots: { file_path: string; churn: number; complexity: number; score: number }[];
  methodology: Record<string, string[]>;
}

const API_BASE = "/api";

export async function createScan(formData: FormData): Promise<ScanRecord> {
  const response = await fetch(`${API_BASE}/scans`, { method: "POST", body: formData });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Scan creation failed.");
  }
  return response.json();
}

export async function getScan(scanId: string): Promise<ScanRecord> {
  const response = await fetch(`${API_BASE}/scans/${scanId}`);
  if (!response.ok) throw new Error("Scan not found.");
  return response.json();
}

export async function getReport(scanId: string): Promise<Report> {
  const response = await fetch(`${API_BASE}/scans/${scanId}/report`);
  if (!response.ok) throw new Error("Report not ready.");
  return response.json();
}
