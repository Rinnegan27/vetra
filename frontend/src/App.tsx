import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart as RechartsPieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bug,
  Building2,
  CheckCircle2,
  CircleDollarSign,
  Clock3,
  Copy,
  Download,
  FileCheck2,
  FileCode2,
  FileSearch,
  FileText,
  Flame,
  FolderArchive,
  FolderGit2,
  Gauge,
  GitBranch,
  Github,
  Gitlab,
  ChevronLeft,
  Printer,
  ChevronRight,
  Cpu,
  History,
  KeyRound,
  Layers,
  LayoutDashboard,
  LayoutGrid,
  Link2,
  ListChecks,
  Loader2,
  Lock,
  LogIn,
  LogOut,
  Network,
  PieChart,
  Radar,
  ScanLine,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  UserRound,
  Wrench,
  XCircle,
  Zap,
} from "lucide-react";
import {
  createScan,
  getAuthConfig,
  getLlmStatus,
  getMe,
  getMergeability,
  getReport,
  getScan,
  listScans,
  login as loginRequest,
  logout as logoutRequest,
  type AuthUser,
  type Finding,
  type GraphEdge,
  type GraphNode,
  type LlmStatus,
  type MergeabilityReport,
  type Report,
  type ScanRecord,
  type SourceType,
} from "./api";

type View = "overview" | "dashboard" | "report";

/** Sample report shown before the first scan completes. */
const DEMO: Report = {
  report_schema_version: "1.2",
  scan: { scan_id: "demo", source_type: "github", repository: "github.com/acme/payments-api", commit_sha: "a3f91c2", scanned_at: new Date().toISOString(), duration_seconds: 42, files_scanned: 128, lines_scanned: 18420 },
  scores: {
    health: 74, slop: 31, technical_debt_hours: 18.5, duplication_pct: 4.2, coverage_pct: 62,
    categories: [
      { category: "security", score: 61, findings: 1 },
      { category: "reliability", score: 72, findings: 1 },
      { category: "maintainability", score: 70, findings: 1 },
      { category: "architecture", score: 76, findings: 1 },
      { category: "ai_slop", score: 69, findings: 2 },
      { category: "hygiene", score: 85, findings: 0 },
    ],
  },
  ratings: [
    { area: "Reliability", grade: "C", value: "1 bug risk" },
    { area: "Security", grade: "D", value: "1 critical exposure" },
    { area: "Maintainability", grade: "B", value: "18.5h debt" },
    { area: "AI code", grade: "C", value: "31/100" },
  ],
  quality_gate: [
    { name: "No critical security issue", status: "fail", actual: "1 critical", target: "0" },
    { name: "Maintainability rating >= B", status: "pass", actual: "B", target: "B" },
    { name: "Duplication < 5%", status: "pass", actual: "4.2%", target: "< 5%" },
    { name: "Coverage on new code >= 80%", status: "fail", actual: "62%", target: ">= 80%" },
  ],
  summary: {
    executive_summary: "Vetra scanned 128 files (18,420 LOC) and found 6 issues that affect security, reliability, and maintainability. The main risk is an exposed secret in configuration. Fix the secret and the swallowed exception first, then remove AI-slop patterns and break the module cycle.",
    key_risks: ["An exposed key can allow unauthorized access.", "Silent failures can hide broken scans.", "A hallucinated import can break runtime execution."],
    fix_first: ["Remove the hardcoded key and rotate the secret.", "Replace the empty exception handler with explicit error handling.", "Remove the hallucinated import and add an import check."],
  },
  deal_readiness: {
    verdict: "high_risk",
    risk_level: "high",
    risk_score: 82,
    headline: "High risk. Health is 74/100 with critical or severe findings; resolve the red flags and re-scan before moving to close.",
    cost_estimate: {
      effort_hours_low: 18.5, effort_hours_high: 37, cost_low_usd: 1800, cost_high_usd: 5900,
      timeline_weeks_low: 1, timeline_weeks_high: 2, rate_low_usd_per_hour: 95, rate_high_usd_per_hour: 160,
      basis: "Planning range: 18.5–37.0 engineering hours at $95–$160/hour blended senior engineering cost. The high end covers testing, review, and integration overhead. Not a vendor quote.",
    },
    red_flags: [
      { title: "Hardcoded API key in source", severity: "critical", category: "security", treatment: "Pre-close condition", reference: "backend/app/core/config.py:18", why: "An attacker can read the key and call protected services. Move the key to a secret store. Rotate the exposed key." },
      { title: "Exception is swallowed", severity: "high", category: "reliability", treatment: "Price adjustment or pre-close fix", reference: "backend/app/services/scan_service.py:72", why: "The scan can fail silently. The operator loses error context." },
      { title: "Hallucinated import", severity: "high", category: "ai_slop", treatment: "Price adjustment", reference: "backend/app/agents/report_agent.py:3", why: "The application can fail at runtime." },
    ],
    plan_100_days: [
      { phase: "Days 0–30", focus: "Stabilize security and reliability", actions: ["Move the hardcoded key to a secret store and rotate it (backend/app/core/config.py:18).", "Log errors and return typed failure results instead of swallowing exceptions (backend/app/services/scan_service.py:72)."] },
      { phase: "Days 31–60", focus: "Reduce structural and maintainability risk", actions: ["Replace the hallucinated import and add an import check to CI (backend/app/agents/report_agent.py:3).", "Move shared types to a small common module to break the circular dependency.", "Split the complex analyzer function into smaller functions with one task each."] },
      { phase: "Days 61–100", focus: "Raise coverage and prevent regressions", actions: ["Raise test coverage on the scan service to the 80% gate.", "Add the quality gate to CI so new critical or high findings cannot merge unnoticed.", "Re-run Vetra after remediation and compare health, AI code risk, and gate results with this baseline."] },
    ],
    verified: [
      "Static AST and rule analysis of 128 source files (18,420 code lines).",
      "6 reportable findings (1 critical, 2 high, 2 medium, 0 low) with file and line evidence.",
      "Import usage compared with package manifests; test references counted across test files.",
      "Git churn from up to 100 commits.",
      "AI code risk signals from deterministic rules, with local LLM confirmation.",
    ],
    not_verified: [
      "Runtime behavior, build output, and target test execution: target code and tests are never executed and dependencies are never installed.",
      "Cloud infrastructure, CI/CD pipelines, secret managers, and production access.",
      "Team interviews, key-person retention, engineering process, and delivery metrics.",
      "License and IP provenance, SBOM, and third-party vulnerability scanning.",
      "Customer data, contracts, and claims made in the data room.",
    ],
    evidence: { static_rules: 4, llm_confirmed: 2, llm_inferred: 0, high_confidence: 5 },
    disclaimer: "Automated read-only code review, not legal, financial, or tax advice. Cost and timeline ranges are planning estimates based on observed code and the stated rate assumptions. Use this report with management interviews, a data-room review, and legal counsel.",
  },
  findings: [
    { id: "VETRA-SEC-001", category: "security", severity: "critical", confidence: 0.99, source: "deterministic", title: "Hardcoded API key in source", description: "A production API key is stored in a source file.", impact: "An attacker can read the key and call protected services.", remediation: "Move the key to a secret store. Rotate the exposed key.", evidence: [{ file_path: "backend/app/core/config.py", line_start: 18, line_end: 18, snippet: 'API_KEY = "sk-live-example"', rule_id: "SEC-SECRET-001" }], blast_radius: 12 },
    { id: "VETRA-REL-002", category: "reliability", severity: "high", confidence: 0.96, source: "deterministic", title: "Exception is swallowed", description: "The code catches an exception and does not handle it.", impact: "The scan can fail silently. The operator loses error context.", remediation: "Log the error. Return a typed failure result.", evidence: [{ file_path: "backend/app/services/scan_service.py", line_start: 72, line_end: 75, snippet: "except Exception:\n    pass", rule_id: "REL-EMPTY-EXCEPT" }], blast_radius: 7 },
    { id: "VETRA-SLOP-003", category: "ai_slop", severity: "high", confidence: 0.88, source: "llm_confirmed", title: "Hallucinated import", description: "The code imports a package that does not exist in project manifests.", impact: "The application can fail at runtime.", remediation: "Replace the import with a valid dependency or remove the dead code.", evidence: [{ file_path: "backend/app/agents/report_agent.py", line_start: 3, line_end: 3, snippet: "from acme_magic import summarize_repo", rule_id: "SLOP-HALLUCINATED-IMPORT" }], blast_radius: 5 },
    { id: "VETRA-ARCH-004", category: "architecture", severity: "medium", confidence: 0.91, source: "deterministic", title: "Circular dependency between modules", description: "Two modules import each other through service and analyzer layers.", impact: "The change risk increases. Tests become harder to isolate.", remediation: "Move shared types to a small common module.", evidence: [{ file_path: "backend/app/services/scan_service.py", line_start: 11, line_end: 11, snippet: "from app.analyzers.runner import run_all_checks", rule_id: "ARCH-CYCLE-001" }], blast_radius: 9 },
    { id: "VETRA-SLOP-005", category: "ai_slop", severity: "medium", confidence: 0.82, source: "llm_confirmed", title: "Fake test assertion", description: "The test asserts a mocked value and does not verify behavior.", impact: "The test suite can pass when the code is broken.", remediation: "Assert the function result and the side effect.", evidence: [{ file_path: "backend/tests/test_scan.py", line_start: 14, line_end: 18, snippet: "mock.return_value = True\nassert run() is True", rule_id: "SLOP-FAKE-TEST" }], blast_radius: 4 },
    { id: "VETRA-MAINT-006", category: "maintainability", severity: "medium", confidence: 0.94, source: "deterministic", title: "Complex function", description: "The function has cognitive complexity 24 and 8 branches.", impact: "The code is hard to change and easy to break.", remediation: "Split the function into smaller functions with one task each.", evidence: [{ file_path: "backend/app/analyzers/runner.py", line_start: 40, line_end: 120, snippet: "def run_all_checks(...):  # complexity 24", rule_id: "MAINT-COMPLEXITY" }], blast_radius: 8 },
  ],
  hotspots: [
    { file_path: "backend/app/services/scan_service.py", churn: 14, complexity: 18, health: 58, owner: "backend" },
    { file_path: "backend/app/analyzers/runner.py", churn: 11, complexity: 24, health: 52, owner: "analysis" },
    { file_path: "backend/app/agents/report_agent.py", churn: 8, complexity: 12, health: 71, owner: "agents" },
    { file_path: "backend/app/core/config.py", churn: 6, complexity: 4, health: 64, owner: "platform" },
    { file_path: "backend/app/api/routes_scans.py", churn: 10, complexity: 9, health: 73, owner: "backend" },
    { file_path: "frontend/src/App.tsx", churn: 16, complexity: 14, health: 67, owner: "frontend" },
  ],
  graph: {
    nodes: [
      { id: "api", label: "API", kind: "api", risk: "low", x: -2.2, y: 0.8 },
      { id: "scan", label: "scan_service", kind: "service", risk: "high", x: -0.6, y: 0.8 },
      { id: "ingest", label: "ingestion", kind: "module", risk: "medium", x: 1.0, y: 1.2 },
      { id: "analyzers", label: "analyzers", kind: "module", risk: "high", x: 1.2, y: 0.1 },
      { id: "agents", label: "agents", kind: "module", risk: "medium", x: -0.4, y: -0.5 },
      { id: "report", label: "report", kind: "module", risk: "low", x: -2.0, y: -0.6 },
      { id: "db", label: "scan_store", kind: "database", risk: "medium", x: 1.2, y: -1.0 },
      { id: "config", label: "config", kind: "file", risk: "critical", x: -2.4, y: 1.6 },
    ],
    edges: [
      { source: "api", target: "scan", kind: "calls" },
      { source: "scan", target: "ingest", kind: "calls" },
      { source: "scan", target: "analyzers", kind: "calls" },
      { source: "scan", target: "agents", kind: "calls" },
      { source: "scan", target: "db", kind: "writes" },
      { source: "analyzers", target: "db", kind: "reads" },
      { source: "agents", target: "report", kind: "calls" },
      { source: "scan", target: "config", kind: "reads" },
      { source: "analyzers", target: "scan", kind: "imports" },
    ],
  },
  methodology: { tools: ["ruff", "radon", "python-ast", "tree-sitter", "secrets-entropy", "token-clone"], agents: ["Security & AI Slop Specialist", "Reliability Specialist", "Architecture & Maintainability Specialist"], coverage: ["Python", "JS/TS", "Git metadata optional"], limitations: ["Sample report data."] },
};

const RISK_COLOR: Record<string, string> = { low: "#1f8a5b", medium: "#b7791f", high: "#d05a2c", critical: "#c0392b" };
const SEV_COLOR: Record<string, string> = { critical: "#c0392b", high: "#d05a2c", medium: "#b7791f", low: "#1f8a5b", info: "#3b5cf6" };
const HERO_SHOTS = [
  { target: "dashboard", title: "Workspace dashboard", icon: LayoutDashboard, img: "/screenshots/dashboard-workspace.png", alt: "Vetra workspace dashboard with KPIs, quality gate, and dependency graph", label: "Open workspace dashboard" },
  { target: "dashboard", title: "Findings & evidence", icon: FileSearch, img: "/screenshots/dashboard-findings.png", alt: "Vetra findings and evidence view", label: "Open findings and evidence in workspace" },
  { target: "dashboard", title: "Dependency graph", icon: Network, img: "/screenshots/dashboard-graph.png", alt: "Vetra dependency graph and blast radius view", label: "Open the dependency graph in workspace" },
  { target: "report", title: "Audit report", icon: ShieldCheck, img: "/screenshots/report-summary.png", alt: "Vetra audit report summary and quality gate", label: "Open audit report" },
  { target: "report", title: "Deal readiness", icon: FileText, img: "/screenshots/report-deal-readiness.png", alt: "Vetra deal readiness verdict, red flags, and 100-day plan", label: "Open the deal readiness report" },
  { target: "report", title: "Scores & charts", icon: BarChart3, img: "/screenshots/report-charts.png", alt: "Vetra report category scores, hotspot map, and hotspot files", label: "Open report scores and charts" },
] as const;
const DEAL_VERDICT_LABEL: Record<string, string> = {
  proceed: "Proceed",
  proceed_with_conditions: "Proceed with conditions",
  remediate_before_close: "Remediate before close",
  high_risk: "High risk",
};

const CATEGORY_LABEL: Record<string, string> = {
  security: "Security",
  reliability: "Reliability",
  maintainability: "Maintainability",
  architecture: "Architecture",
  ai_slop: "AI code",
  hygiene: "Hygiene",
};
function fmt(text: string): string { return CATEGORY_LABEL[text] || text.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()); }
function ratingIcon(area: string) {
  const a = area.toLowerCase();
  if (a.includes("security")) return ShieldAlert;
  if (a.includes("reliab")) return Activity;
  if (a.includes("maint")) return Wrench;
  if (a.includes("ai")) return Sparkles;
  return Gauge;
}
const SEVERITY_HOURS: Record<string, number> = { critical: 8, high: 4, medium: 2, low: 0.5, info: 0.25 };
const RISK_MATRIX_BANDS = ["0", "1–2", "3–5", "6+"] as const;
const RISK_MATRIX_ROWS = [
  { key: "critical", label: "Critical" },
  { key: "high", label: "High" },
  { key: "medium", label: "Medium" },
  { key: "low", label: "Low" },
  { key: "info", label: "Info" },
];
function blastBand(radius: number): (typeof RISK_MATRIX_BANDS)[number] {
  if (radius <= 0) return "0";
  if (radius <= 2) return "1–2";
  if (radius <= 5) return "3–5";
  return "6+";
}
function debtByCategory(findings: Finding[], categories: Report["scores"]["categories"], totalHours: number) {
  const raw: Record<string, number> = {};
  for (const f of findings) raw[f.category] = (raw[f.category] || 0) + (SEVERITY_HOURS[f.severity] || 0.25);
  const totalRaw = Object.values(raw).reduce((a, b) => a + b, 0);
  const scale = totalRaw > 0 ? totalHours / totalRaw : 0;
  return categories
    .map((c) => ({ name: fmt(c.category), hours: Math.round((raw[c.category] || 0) * scale * 10) / 10, findings: c.findings, score: c.score }))
    .filter((r) => r.hours > 0)
    .sort((a, b) => b.hours - a.hours);
}
function blastExposure(findings: Finding[]) {
  const counts: Record<string, number> = { "0": 0, "1–2": 0, "3–5": 0, "6+": 0 };
  for (const f of findings) counts[blastBand(f.blast_radius)] += 1;
  return RISK_MATRIX_BANDS.map((band) => ({ name: band, value: counts[band] }));
}
/** Risk matrix: severity rows against blast-radius columns. */
function RiskMatrix({ findings }: { findings: Finding[] }) {
  const counts: Record<string, number> = {};
  for (const f of findings) {
    const key = `${f.severity}|${blastBand(f.blast_radius)}`;
    counts[key] = (counts[key] || 0) + 1;
  }
  const max = Math.max(1, ...Object.values(counts));
  return (
    <div className="risk-matrix" role="img" aria-label="Risk matrix of findings by severity and blast radius">
      <div className="rm-row rm-head">
        <span className="rm-label">Severity</span>
        {RISK_MATRIX_BANDS.map((band) => <span key={band} className="rm-col">{band}</span>)}
      </div>
      {RISK_MATRIX_ROWS.map((row) => (
        <div className="rm-row" key={row.key}>
          <span className="rm-label"><i className="legend-dot" style={{ background: SEV_COLOR[row.key] }} />{row.label}</span>
          {RISK_MATRIX_BANDS.map((band) => {
            const count = counts[`${row.key}|${band}`] || 0;
            const level = count === 0 ? 0 : count / max > 0.66 ? 3 : count / max > 0.33 ? 2 : 1;
            return <span key={band} className={`rm-cell rm-${level}`} title={`${count} ${row.label.toLowerCase()} findings with blast radius ${band} modules`}>{count}</span>;
          })}
        </div>
      ))}
      <p className="chart-note">Columns show how many connected modules a finding can affect. Darker cells hold more findings.</p>
    </div>
  );
}
/** Three board-level charts: risk matrix, debt by area, and blast-radius exposure. */
function BoardRiskPanels({ findings, categories, totalHours }: { findings: Finding[]; categories: Report["scores"]["categories"]; totalHours: number }) {
  const debt = debtByCategory(findings, categories, totalHours);
  const exposure = blastExposure(findings);
  const highBlast = findings.filter((f) => f.blast_radius >= 6).length;
  return (
    <>
      <div className="panel panel-pad">
        <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><AlertTriangle size={13} strokeWidth={1.8} />Board risk view</p><h2 className="panel-title" style={{ marginTop: 8 }}>Risk matrix</h2><p className="panel-sub">Severity against blast radius. The bottom-right cells can stop a release or a deal.</p></div></div>
        <RiskMatrix findings={findings} />
      </div>
      <div className="panel panel-pad">
        <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><CircleDollarSign size={13} strokeWidth={1.8} />Remediation effort</p><h2 className="panel-title" style={{ marginTop: 8 }}>Debt by area</h2><p className="panel-sub">Estimated engineering hours by category.</p></div></div>
        <div style={{ height: 240, minWidth: 0 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={debt} layout="vertical" margin={{ left: 8, right: 20, top: 4, bottom: 0 }}>
              <CartesianGrid stroke="rgba(29,29,27,0.06)" horizontal={false} />
              <XAxis type="number" stroke="#8a8882" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="name" stroke="#5f5e5a" tickLine={false} axisLine={false} width={104} tick={{ fontSize: 11 }} />
              <Tooltip cursor={{ fill: "rgba(29,29,27,0.03)" }} contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b", fontSize: 12 }} formatter={(v: number) => [`${v} h`, "Estimated effort"]} />
              <Bar dataKey="hours" radius={[0, 6, 6, 0]} barSize={16}>
                {debt.map((d) => <Cell key={d.name} fill={d.score >= 80 ? "#5a9a74" : d.score >= 65 ? "#7a8fa8" : "#d97757"} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <p className="chart-note">Total technical debt: {totalHours} hours. Hours follow finding severity and scale to the reported total.</p>
      </div>
      <div className="panel panel-pad">
        <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><Radar size={13} strokeWidth={1.8} />Blast radius</p><h2 className="panel-title" style={{ marginTop: 8 }}>Exposure by radius</h2><p className="panel-sub">How many modules each finding can affect.</p></div></div>
        <div style={{ height: 240, minWidth: 0 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={exposure} margin={{ left: -14, right: 12, top: 8, bottom: 0 }}>
              <CartesianGrid stroke="rgba(29,29,27,0.06)" vertical={false} />
              <XAxis dataKey="name" stroke="#8a8882" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} />
              <YAxis stroke="#8a8882" tickLine={false} axisLine={false} allowDecimals={false} tick={{ fontSize: 11 }} />
              <Tooltip cursor={{ fill: "rgba(29,29,27,0.03)" }} contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b", fontSize: 12 }} formatter={(v: number) => [`${v} findings`, "Findings"]} />
              <Bar dataKey="value" radius={[6, 6, 0, 0]} barSize={34} fill="#3b5cf6" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <p className="chart-note"><strong>{highBlast}</strong> findings can affect 6 or more modules. Columns are blast-radius bands in modules.</p>
      </div>
    </>
  );
}
function nodeIdsForFinding(finding: Finding | null, nodes: GraphNode[]): string[] {
  if (!finding) return [];
  const rawPath = (finding.evidence[0]?.file_path || "").replace(/\\/g, "/");
  const path = rawPath.toLowerCase();
  if (!path) return [];

  const exact = nodes.filter((n) => {
    const id = (n.id || "").toLowerCase();
    if (!id) return false;
    return path === id || path.endsWith("/" + id) || id.endsWith("/" + path);
  }).map((n) => n.id);
  if (exact.length) return exact;

  const byLabel = nodes.filter((n) => {
    const label = (n.label || "").toLowerCase();
    if (!label || label.length < 3) return false;
    return path === label || path.endsWith("/" + label) || path.split("/").includes(label);
  }).map((n) => n.id);
  if (byLabel.length) return byLabel;

  // Fallback for coarse module-level graph ids (legacy reports): match a directory segment.
  const parts = path.split("/").filter(Boolean);
  for (let i = parts.length - 2; i >= 0; i -= 1) {
    const seg = parts[i];
    if (!seg || seg === "src" || seg === "app" || seg === "lib" || seg === "tests" || seg === "test") continue;
    const match = nodes.filter((n) => n.id.toLowerCase() === seg || n.label.toLowerCase() === seg).map((n) => n.id);
    if (match.length) return match;
  }
  return [];
}
function sourceLabel(src: string): string {
  if (src === "llm_confirmed") return "AI confirmed";
  if (src === "llm_only") return "AI found";
  return "Static";
}
function blastRadiusIds(startId: string | null, edges: GraphEdge[], nodes: GraphNode[]): Set<string> {
  const out = new Set<string>();
  if (!startId) return out;
  out.add(startId);
  const q = [startId];
  while (q.length) {
    const cur = q.shift()!;
    for (const e of edges) {
      if (e.source === cur && !out.has(e.target)) { out.add(e.target); q.push(e.target); }
      if (e.target === cur && !out.has(e.source)) { out.add(e.source); q.push(e.source); }
    }
  }
  for (const id of [...out]) if (!nodes.find((n) => n.id === id)) out.delete(id);
  return out;
}
function healthClass(health: number): string { return health >= 75 ? "health-good" : health >= 60 ? "health-warn" : "health-bad"; }

/** Score ring used in KPI cards. */
function ScoreRing({ value, max = 100, tone, size = 72 }: { value: number; max?: number; tone: string; size?: number }) {
  const r = (size - 16) / 2;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(1, value / max));
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="score-ring" aria-hidden="true">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(29,29,27,0.08)" strokeWidth="6" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={tone} strokeWidth="6" strokeLinecap="round"
        strokeDasharray={`${c * pct} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x={size / 2} y={size / 2 + 5} textAnchor="middle" fontSize="13" fontWeight="500" fill="#1d1d1b">{value}</text>
    </svg>
  );
}

/** Knowledge graph view. It shows module dependencies and blast radius. */
function KnowledgeGraph({ nodes, edges, selectedId, impacted, onSelect }: { nodes: GraphNode[]; edges: GraphEdge[]; selectedId: string | null; impacted: Set<string>; onSelect: (id: string) => void }) {
  const W = 980; const H = 500; const pad = 95;
  if (!nodes.length) {
    return <div className="empty-state">No local dependency edges were detected between module groups in this repository.</div>;
  }
  const xs = nodes.map((n) => n.x); const ys = nodes.map((n) => n.y);
  const inDefaultX = xs.every((x) => x >= -3.05 && x <= 3.05);
  const inDefaultY = ys.every((y) => y >= -2.5 && y <= 2.5);
  const minX = inDefaultX ? -3.1 : Math.min(...xs) - 0.5;
  const maxX = inDefaultX ? 3.1 : Math.max(...xs) + 0.5;
  const minY = inDefaultY ? -2.55 : Math.min(...ys) - 0.5;
  const maxY = inDefaultY ? 2.55 : Math.max(...ys) + 0.5;
  const sx = (x: number) => pad + ((x - minX) / (maxX - minX || 1)) * (W - pad * 2);
  const sy = (y: number) => pad + ((maxY - y) / (maxY - minY || 1)) * (H - pad * 2);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Dependency knowledge graph">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="20" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 9 5 L 0 9 z" fill="#b8b5ae" /></marker>
        <marker id="arrow-hot" viewBox="0 0 10 10" refX="20" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 9 5 L 0 9 z" fill="#d97757" /></marker>
      </defs>
      {[0,1,2,3,4].map((i) => <line key={`h${i}`} x1={50} y1={pad + i * ((H - pad * 2) / 4)} x2={W-50} y2={pad + i * ((H - pad * 2) / 4)} stroke="rgba(29,29,27,0.05)" />)}
      {[0,1,2,3,4,5,6].map((i) => <line key={`v${i}`} x1={pad + i * ((W - pad * 2) / 6)} y1={40} x2={pad + i * ((W - pad * 2) / 6)} y2={H-40} stroke="rgba(29,29,27,0.05)" />)}
      {edges.map((e, idx) => {
        const a = byId.get(e.source); const b = byId.get(e.target);
        if (!a || !b) return null;
        const hot = impacted.has(e.source) && impacted.has(e.target);
        const x1=sx(a.x), y1=sy(a.y), x2=sx(b.x), y2=sy(b.y);
        const mx=(x1+x2)/2, my=(y1+y2)/2 - 18;
        return (
          <g key={`${e.source}-${e.target}-${idx}`}>
            <path d={`M ${x1} ${y1} Q ${mx} ${my} ${x2} ${y2}`} fill="none" stroke={hot ? "#d97757" : "#c9c6bf"} strokeWidth={hot ? 2 : 1.1} markerEnd={hot ? "url(#arrow-hot)" : "url(#arrow)"} opacity={hot ? 0.95 : 0.7} />
            {(edges.length <= 30 || hot) && <text x={mx} y={my - 4} fill={hot ? "#c45d4c" : "#8a8882"} fontSize="10" textAnchor="middle">{e.kind}</text>}
          </g>
        );
      })}
      {nodes.map((n) => {
        const active = selectedId === n.id;
        const hit = impacted.has(n.id);
        const color = RISK_COLOR[n.risk] || "#7ea7ff";
        const r = active ? 30 : 26;
        return (
          <g key={n.id} data-node-id={n.id} role="button" tabIndex={0} aria-label={`${n.label} (${n.risk})`} onClick={() => onSelect(n.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(n.id); } }} style={{ cursor: "pointer" }} >
            {hit && <circle cx={sx(n.x)} cy={sy(n.y)} r={r + 12} fill={active ? "rgba(196,93,76,0.08)" : "rgba(217,119,87,0.06)"} stroke={active ? "#c45d4c" : "#d97757"} strokeWidth="1" strokeDasharray="4 4" />}
            <circle cx={sx(n.x)} cy={sy(n.y)} r={r} fill="#ffffff" stroke={active ? "#1d1d1b" : color} strokeWidth={active ? 2 : 1.5} />
            <circle cx={sx(n.x)} cy={sy(n.y)} r={4} fill={color} />
            <text x={sx(n.x)} y={sy(n.y) + r + 18} fill={active ? "#1d1d1b" : "#3e3d3a"} fontSize="12" textAnchor="middle" fontWeight={active ? 600 : 500}>{n.label}</text>
            <text x={sx(n.x)} y={sy(n.y) + r + 32} fill="#7a7974" fontSize="10" textAnchor="middle">{n.kind}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** Filterable, paginated findings list used in both workspace and report views. */
function FindingsExplorer({ findings, selectedId, onSelect, expandForPrint = false }: { findings: Finding[]; selectedId?: string; onSelect?: (id: string) => void; expandForPrint?: boolean }) {
  const [sev, setSev] = useState("all");
  const [cat, setCat] = useState("all");
  const [src, setSrc] = useState("all");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = expandForPrint ? Math.max(1, findings.length) : 10;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return findings.filter((f) => {
      if (sev !== "all" && f.severity !== sev) return false;
      if (cat !== "all" && f.category !== cat) return false;
      if (src !== "all" && f.source !== src) return false;
      if (q) {
        const hay = `${f.title} ${f.description} ${f.id} ${f.evidence.map((e) => `${e.file_path} ${e.rule_id || ""}`).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [findings, sev, cat, src, query]);

  const totalPages = expandForPrint ? 1 : Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = expandForPrint ? 1 : Math.min(page, totalPages);
  const pageItems = expandForPrint ? filtered : filtered.slice((safePage - 1) * pageSize, safePage * pageSize);

  function changeFilter(setter: (v: string) => void, value: string) {
    setter(value);
    setPage(1);
  }

  const categories = Array.from(new Set(findings.map((f) => f.category)));

  return (
    <div>
      {!expandForPrint && (
      <div className="filter-bar">
        <label className="search-box">
          <Search size={14} strokeWidth={1.8} />
          <input
            value={query}
            onChange={(e) => changeFilter(setQuery, e.target.value)}
            placeholder="Search title, file, rule ID..."
            aria-label="Search findings"
          />
        </label>
        <select value={sev} onChange={(e) => changeFilter(setSev, e.target.value)} aria-label="Filter by severity">
          <option value="all">All severities</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
          <option value="info">Info</option>
        </select>
        <select value={cat} onChange={(e) => changeFilter(setCat, e.target.value)} aria-label="Filter by category">
          <option value="all">All categories</option>
          {categories.map((c) => <option key={c} value={c}>{fmt(c)}</option>)}
        </select>
        <select value={src} onChange={(e) => changeFilter(setSrc, e.target.value)} aria-label="Filter by finding source">
          <option value="all">All sources</option>
          <option value="deterministic">Static</option>
          <option value="llm_confirmed">AI confirmed</option>
          <option value="llm_only">AI found</option>
        </select>
      </div>
      )}
      <div className="filter-summary">
        {expandForPrint
          ? `All ${findings.length} findings`
          : `Showing ${filtered.length === 0 ? 0 : (safePage - 1) * pageSize + 1}–${Math.min(safePage * pageSize, filtered.length)} of ${filtered.length} findings${filtered.length !== findings.length ? ` (filtered from ${findings.length})` : ""}`}
      </div>

      <div className="findings">
        {pageItems.map((f) => (
          <article
            className={`finding ${selectedId === f.id ? "finding-active" : ""}`}
            key={f.id}
            onClick={onSelect ? () => onSelect(f.id) : undefined}
            style={onSelect ? { cursor: "pointer" } : undefined}
          >
            <div className="finding-left">
              <span className={`sev sev-${f.severity}`}>{f.severity}</span>
              <div className="finding-id">{f.id}</div>
              <div className="blast"><Network size={12} strokeWidth={1.7} /><span><strong>{f.blast_radius}</strong> module blast radius</span></div>
              <div className="conf">{Math.round(f.confidence * 100)}% confidence</div>
              <span className={`src-badge src-${f.source}`}>{sourceLabel(f.source)}</span>
            </div>
            <div>
              <h3>{f.title}</h3>
              <p className="finding-desc">{f.description}</p>
              <div className="finding-cols">
                <div><div className="mini-label label-with-icon"><Zap size={11} strokeWidth={1.8} />Impact</div><p>{f.impact}</p></div>
                <div><div className="mini-label label-with-icon"><Wrench size={11} strokeWidth={1.8} />Recommended fix</div><p>{f.remediation}</p></div>
              </div>
              {f.evidence[0] && (
                <div className="evidence">
                  <div className="evidence-file">
                    <GitBranch size={13} strokeWidth={1.7} />
                    {f.evidence[0].file_path}:{f.evidence[0].line_start}-{f.evidence[0].line_end}
                    {f.evidence[0].rule_id ? ` · ${f.evidence[0].rule_id}` : ""}
                    <span className="evidence-cat">{fmt(f.category)}</span>
                  </div>
                  <pre>{f.evidence[0].snippet}</pre>
                </div>
              )}
            </div>
          </article>
        ))}
        {pageItems.length === 0 && (
          <div className="empty-state">{findings.length === 0 ? "No findings met reporting thresholds in this repository." : "No findings match the selected filters."}</div>
        )}
      </div>

      {totalPages > 1 && (
        <div className="pagination">
          <button type="button" className="page-btn" disabled={safePage <= 1} onClick={() => setPage(safePage - 1)}>
            <ChevronLeft size={14} strokeWidth={1.8} />Previous
          </button>
          <span className="page-info">Page {safePage} of {totalPages}</span>
          <button type="button" className="page-btn" disabled={safePage >= totalPages} onClick={() => setPage(safePage + 1)}>
            Next<ChevronRight size={14} strokeWidth={1.8} />
          </button>
        </div>
      )}
    </div>
  );
}

const STAGE_STEPS: { key: string; label: string; stages: string[] }[] = [
  { key: "ingest", label: "Ingest", stages: ["ingest", "ingesting"] },
  { key: "profile", label: "Profile", stages: ["profiling"] },
  { key: "static", label: "Static rules", stages: ["analyzing"] },
  { key: "agents", label: "AI specialists", stages: ["indexing", "agents", "synthesis", "summary"] },
  { key: "score", label: "Report", stages: ["scoring", "completed"] },
];

function ScanProgressPanel({ scan }: { scan: ScanRecord }) {
  const isDone = scan.status === "completed";
  const isFailed = scan.status === "failed";
  const currentStageIdx = STAGE_STEPS.findIndex((s) => s.stages.includes(scan.stage));

  return (
    <section className={`panel panel-pad progress-panel ${isFailed ? "progress-failed" : isDone ? "progress-done" : ""}`} aria-live="polite">
      <div className="progress-top">
        <div>
          <p className="label label-with-icon" style={{ margin: 0 }}>
            {isFailed ? <XCircle size={14} strokeWidth={1.8} /> : isDone ? <CheckCircle2 size={14} strokeWidth={1.8} /> : <Loader2 size={14} strokeWidth={1.8} className="spin-icon" />}
            {isFailed ? "Scan failed" : isDone ? "Scan complete" : "Scan in progress"}
          </p>
          <div className="progress-repo">{scan.repository_url || (scan.source_type === "zip" ? "Uploaded ZIP archive" : scan.id)}</div>
        </div>
        <span className={`meta-pill progress-pct ${isFailed ? "fail" : isDone ? "pass" : ""}`}>{scan.status === "failed" ? "Error" : `${scan.progress}%`}</span>
      </div>
      <div className="progress-track"><span style={{ width: `${Math.max(2, scan.progress)}%` }} /></div>
      <div className="stage-steps">
        {STAGE_STEPS.map((s, i) => {
          const done = isDone || (currentStageIdx >= 0 && i < currentStageIdx);
          const active = !isDone && !isFailed && i === currentStageIdx;
          return <span key={s.key} className={`stage-chip ${done ? "done" : active ? "active" : ""}`}>{done ? "✓ " : ""}{s.label}</span>;
        })}
      </div>
      <p className={`progress-msg ${isFailed ? "error-text" : ""}`}>{scan.message || "Queued..."}</p>
    </section>
  );
}

function timeAgo(iso: string): string {
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return new Date(iso).toLocaleDateString();
}

/** Sign-in page shown before the workspace and reports. */
function LoginView({ onAuthenticated, reason }: { onAuthenticated: (user: AuthUser) => void; reason?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demoHint, setDemoHint] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getAuthConfig().then((cfg) => { if (!cancelled) setDemoHint(cfg.demo_hint); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  async function handleLogin(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    const cleanEmail = email.trim();
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setError("Enter a valid work email address.");
      return;
    }
    if (!password) {
      setError("Enter your workspace password.");
      return;
    }
    try {
      setBusy(true);
      const user = await loginRequest(cleanEmail, password);
      onAuthenticated(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="login-page" aria-label="Sign in to the Vetra workspace">
      <div className="login-copy">
        <p className="eyebrow">Private workspace</p>
        <h1>Built for the <span className="nowrap">C-suite.</span> <em>Grounded in the code.</em></h1>
        <p className="login-lead">Sign in to run a read-only scan, open the workspace, and read the decision-ready report.</p>
        <ul className="login-points">
          <li>
            <span className="login-point-icon"><Gauge size={17} strokeWidth={1.7} /></span>
            <div><strong>A verdict, not a bug list</strong><p>Proceed, proceed with conditions, remediate before close, or high risk, with a 0–100 risk score that shows its basis.</p></div>
          </li>
          <li>
            <span className="login-point-icon"><CircleDollarSign size={17} strokeWidth={1.7} /></span>
            <div><strong>Costed in hours and dollars</strong><p>Every report turns findings into a remediation range, a timeline, and a first 100-day plan.</p></div>
          </li>
          <li>
            <span className="login-point-icon"><ShieldAlert size={17} strokeWidth={1.7} /></span>
            <div><strong>Red flags with deal treatment</strong><p>See what should be fixed before close, priced into the deal, held in escrow, or covered by representations.</p></div>
          </li>
          <li>
            <span className="login-point-icon"><FileCheck2 size={17} strokeWidth={1.7} /></span>
            <div><strong>Plain about what was not checked</strong><p>Evidence levels, confidence, and an explicit not-verified list keep the report honest in front of a board or an acquirer.</p></div>
          </li>
        </ul>
      </div>

      <div className="login-card panel">
        <div className="login-card-head">
          <span className="login-lock"><Lock size={19} strokeWidth={1.7} /></span>
          <div>
            <p className="label">Workspace access</p>
            <h2>Sign in</h2>
          </div>
        </div>
        {reason && <p className="login-reason">{reason}</p>}
        <form onSubmit={handleLogin} noValidate>
          <label className="field">
            <span className="field-label"><UserRound size={12} strokeWidth={1.7} />Work email</span>
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" autoComplete="username" autoFocus />
          </label>
          <label className="field">
            <span className="field-label"><KeyRound size={12} strokeWidth={1.7} />Password</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Workspace password" autoComplete="current-password" />
          </label>
          {error && <div className="error" role="alert">{error}</div>}
          <button className="primary-btn login-submit" type="submit" disabled={busy}>
            {busy ? <>Signing in... <Loader2 size={15} className="spin-icon" /></> : <>Sign in to workspace <ArrowRight size={16} strokeWidth={1.8} /></>}
          </button>
        </form>
        {demoHint && (
          <p className="login-demo"><Sparkles size={12} strokeWidth={1.8} /><span>Local preview: use any work email and password <code>vetra-demo</code>.</span></p>
        )}
        <p className="login-foot"><ShieldCheck size={13} strokeWidth={1.7} />Workspace and reports are private. Sessions expire after 7 days.</p>
      </div>
    </section>
  );
}

export default function App() {
  const [view, setView] = useState<View>(() => {
    if (typeof window === "undefined") return "overview";
    const params = new URLSearchParams(window.location.search);
    if (params.has("print")) return "report";
    if (params.has("scan")) return "dashboard";
    return "overview";
  });
  const [auth, setAuth] = useState<"checking" | "signed-out" | "signed-in">("checking");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [exportingPdf, setExportingPdf] = useState<boolean>(() => typeof window !== "undefined" && new URLSearchParams(window.location.search).has("print"));
  const [sourceType, setSourceType] = useState<SourceType>("github");
  const [repoUrl, setRepoUrl] = useState("https://github.com/pallets/click");
  const [branch, setBranch] = useState("");
  const [token, setToken] = useState("");
  const [llmEnabled, setLlmEnabled] = useState(true);
  const [llmModel, setLlmModel] = useState("");
  const [llmStatus, setLlmStatus] = useState<LlmStatus | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [scan, setScan] = useState<ScanRecord | null>(null);
  const [report, setReport] = useState<Report>(DEMO);
  const [isDemo, setIsDemo] = useState(true);
  const [latestRealReport, setLatestRealReport] = useState<Report | null>(null);
  const [recentScans, setRecentScans] = useState<ScanRecord[]>([]);
  const [loadingScanId, setLoadingScanId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string>("");
  const [selectedFindingId, setSelectedFindingId] = useState<string>(DEMO.findings[0].id);
  const [mergeSourceId, setMergeSourceId] = useState<string>("");
  const [mergeTargetId, setMergeTargetId] = useState<string>("");
  const [mergeability, setMergeability] = useState<MergeabilityReport | null>(null);
  const [mergeBusy, setMergeBusy] = useState<boolean>(false);
  const [mergeError, setMergeError] = useState<string | null>(null);
  const completedScans = useMemo(() => recentScans.filter((s) => s.status === "completed"), [recentScans]);

  const activeScan = scan && (scan.status === "queued" || scan.status === "running");

  function applyReport(nextReport: Report, demo: boolean) {
    setReport(nextReport);
    setIsDemo(demo);
    const firstFinding = nextReport.findings[0] || null;
    setSelectedFindingId(firstFinding?.id || "");
    const ids = nodeIdsForFinding(firstFinding, nextReport.graph.nodes);
    setSelectedNodeId(ids[0] || nextReport.graph.nodes[0]?.id || "");
  }

  // Load LLM status, recent scans, and the latest completed report after sign-in.
  async function hydrateWorkspace() {
    getLlmStatus().then(setLlmStatus).catch(() => {});
    try {
      const scans = await listScans();
      setRecentScans(scans);
      const running = scans.find((s) => s.status === "running" || s.status === "queued");
      if (running) setScan((prev) => prev ?? running);
      // Optional ?scan=<id> deep link selects one completed scan; otherwise use the latest one.
      const requestedScanId = new URLSearchParams(window.location.search).get("scan");
      const requestedDone = requestedScanId ? scans.find((s) => s.id === requestedScanId && s.status === "completed") : undefined;
      const latestDone = requestedDone || scans.find((s) => s.status === "completed");
      if (latestDone) {
        try {
          const rep = await getReport(latestDone.id);
          setLatestRealReport(rep);
          applyReport(rep, false);
          setScan((prev) => (prev && (prev.status === "queued" || prev.status === "running") ? prev : latestDone));
        } catch {
          // Keep the sample report when the saved report file is missing.
        }
      }
    } catch {
      // A missing session is handled by the auth check.
    }
  }

  // Check for an existing workspace session on first load.
  useEffect(() => {
    let cancelled = false;
    getMe().then((me) => {
      if (cancelled) return;
      if (me) {
        setUser(me);
        setAuth("signed-in");
        void hydrateWorkspace();
      } else {
        setAuth("signed-out");
      }
    }).catch(() => {
      if (!cancelled) setAuth("signed-out");
    });
    return () => { cancelled = true; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Refresh the recent scan list only while signed in.
  useEffect(() => {
    if (auth !== "signed-in") return;
    const refreshTimer = setInterval(() => {
      listScans().then(setRecentScans).catch(() => {});
    }, 10000);
    return () => clearInterval(refreshTimer);
  }, [auth]);

  // Poll active scan to completion.
  useEffect(() => {
    if (!scan || (scan.status !== "queued" && scan.status !== "running")) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    const tick = async () => {
      try {
        const next = await getScan(scan.id);
        if (cancelled) return;
        setScan(next);
        if (next.status === "completed") {
          const nextReport = await getReport(next.id);
          if (cancelled) return;
          setLatestRealReport(nextReport);
          applyReport(nextReport, false);
          setNotice(`Scan complete — showing real report for ${nextReport.scan.repository || "uploaded ZIP"}.`);
          setError(null);
          setView((v) => (v === "overview" ? "dashboard" : v));
          setRecentScans(await listScans().catch(() => []));
          return;
        }
        if (next.status === "failed" || next.status === "canceled") {
          if (!cancelled) {
            setError(next.message || "Scan failed.");
            setRecentScans(await listScans().catch(() => []));
          }
          return;
        }
        timer = setTimeout(tick, 1500);
      } catch {
        if (!cancelled) timer = setTimeout(tick, 2500);
      }
    };
    timer = setTimeout(tick, 900);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [scan?.id, scan?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  // Pick a default source/target pair from completed scans when two are available.
  // The active scan becomes the source; the other codebase becomes the target.
  const completedKey = completedScans.map((s) => s.id).join(",");
  useEffect(() => {
    if (completedScans.length < 2) return;
    const ids = completedScans.map((s) => s.id);
    const activeId = report.scan.scan_id;
    const sourceId = ids.includes(activeId) ? activeId : null;
    if (sourceId) {
      setMergeSourceId(sourceId);
      setMergeTargetId((prev) => (prev && ids.includes(prev) && prev !== sourceId ? prev : ids.find((id) => id !== sourceId) || ids[0]));
    } else {
      setMergeSourceId((prev) => (prev && ids.includes(prev) ? prev : ids[0]));
      setMergeTargetId((prev) => (prev && ids.includes(prev) ? prev : ids[1]));
    }
  }, [completedKey, report.scan.scan_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch the mergeability comparison whenever the source or target changes.
  useEffect(() => {
    if (auth !== "signed-in" || !mergeSourceId || !mergeTargetId || mergeSourceId === mergeTargetId) {
      setMergeability(null);
      return;
    }
    let cancelled = false;
    setMergeBusy(true);
    setMergeError(null);
    getMergeability(mergeSourceId, mergeTargetId)
      .then((result) => { if (!cancelled) setMergeability(result); })
      .catch((err) => {
        if (!cancelled) {
          setMergeability(null);
          setMergeError(err instanceof Error ? err.message : "Could not compare these scans.");
        }
      })
      .finally(() => { if (!cancelled) setMergeBusy(false); });
    return () => { cancelled = true; };
  }, [auth, mergeSourceId, mergeTargetId]);

  const selectedFinding = useMemo(() => report.findings.find((f) => f.id === selectedFindingId) || report.findings[0] || null, [report, selectedFindingId]);
  const nodes = report.graph.nodes as GraphNode[];
  const edges = report.graph.edges as GraphEdge[];
  useEffect(() => {
    const ids = nodeIdsForFinding(selectedFinding, nodes);
    if (ids[0]) setSelectedNodeId(ids[0]);
  }, [selectedFindingId, report.scan.scan_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const impacted = useMemo(() => blastRadiusIds(selectedNodeId, edges, nodes), [selectedNodeId, edges, nodes]);
  const selectedNode = nodes.find((n) => n.id === selectedNodeId) || null;
  const gateFail = report.quality_gate.filter((g) => g.status === "fail").length;
  const severityCounts = useMemo(() => {
    const base = { critical: 0, high: 0, medium: 0, low: 0, info: 0 } as Record<string, number>;
    for (const f of report.findings) base[f.severity] = (base[f.severity] || 0) + 1;
    return Object.entries(base).map(([name, value]) => ({ name: fmt(name), value, key: name }));
  }, [report]);
  const categoryData = useMemo(() => report.scores.categories.map((c) => ({ name: fmt(c.category), score: c.score, findings: c.findings })), [report]);
  const hotspotScatter = useMemo(() => report.hotspots.map((h) => ({ ...h, name: h.file_path.split("/").slice(-1)[0], z: Math.max(80, h.churn * 18) })), [report]);
  const donutData = useMemo(() => {
    const m: Record<string, number> = {};
    for (const f of report.findings) m[f.category] = (m[f.category] || 0) + 1;
    return Object.entries(m).map(([name, value]) => ({ name: fmt(name), value, key: name }));
  }, [report]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (sourceType === "zip") {
      if (!file) return setError("Select a ZIP file to scan.");
      if (file.size > 50 * 1024 * 1024) return setError("The ZIP file is larger than 50 MB.");
    } else if (!repoUrl.trim()) {
      return setError("Enter a repository HTTPS URL.");
    }
    const form = new FormData();
    form.append("source_type", sourceType);
    if (sourceType !== "zip") {
      form.append("repository_url", repoUrl.trim());
      if (branch.trim()) form.append("branch", branch.trim());
      if (token.trim()) form.append("token", token.trim());
    } else if (file) { form.append("file", file); }
    form.append("llm_enabled", String(llmEnabled));
    if (llmModel.trim()) form.append("llm_model", llmModel.trim());
    try {
      setBusy(true);
      const created = await createScan(form);
      setToken("");
      setScan(created);
      setView("dashboard");
    } catch (err) { setError(err instanceof Error ? err.message : "Scan creation failed."); }
    finally { setBusy(false); }
  }

  async function openRecentScan(rec: ScanRecord) {
    setError(null);
    setNotice(null);
    if (rec.status === "completed") {
      try {
        setLoadingScanId(rec.id);
        const rep = await getReport(rec.id);
        setLatestRealReport(rep);
        applyReport(rep, false);
        setScan(rec);
        setView("dashboard");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load report.");
      } finally {
        setLoadingScanId(null);
      }
    } else if (rec.status === "queued" || rec.status === "running") {
      setScan(rec);
      setView("dashboard");
    } else {
      setScan(rec);
      setError(rec.message || "This scan failed.");
      setView("dashboard");
    }
  }

  function openSampleReport() {
    applyReport(DEMO, true);
    setNotice(null);
    setView("report");
    window.scrollTo({ top: 0 });
  }

  // Navigate between views. Workspace and Report require a signed-in session.
  function goTo(next: View, options: { keepScroll?: boolean } = {}) {
    setView(next);
    if (!options.keepScroll) window.scrollTo({ top: 0 });
  }

  function handleAuthenticated(authenticatedUser: AuthUser) {
    setUser(authenticatedUser);
    setAuth("signed-in");
    setError(null);
    void hydrateWorkspace();
    window.scrollTo({ top: 0 });
  }

  async function handleLogout() {
    await logoutRequest().catch(() => {});
    setUser(null);
    setAuth("signed-out");
    setScan(null);
    setLatestRealReport(null);
    setRecentScans([]);
    setReport(DEMO);
    setIsDemo(true);
    setSelectedFindingId(DEMO.findings[0].id);
    setNotice(null);
    setError(null);
    setExportingPdf(false);
    setView("overview");
    if (window.location.search) window.history.replaceState(null, "", window.location.pathname);
    window.scrollTo({ top: 0 });
  }

  function exportReport() {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `vetra-report-${report.scan.scan_id}.json`; a.click();
    URL.revokeObjectURL(url);
  }

  // Expand all findings and open the browser print dialog (choose "Save as PDF" to export a PDF).
  function exportPdf() {
    setExportingPdf(true);
    window.setTimeout(() => window.print(), 200);
  }

  useEffect(() => {
    const onAfterPrint = () => setExportingPdf(false);
    window.addEventListener("afterprint", onAfterPrint);
    return () => window.removeEventListener("afterprint", onAfterPrint);
  }, []);

  const kpis = [
    { label: "Code health", value: report.scores.health, suffix: "/100", tone: report.scores.health >= 75 ? "#1f8a5b" : "#b7791f", note: "Higher is better", icon: Activity, ringMax: 100, pct: Math.min(100, report.scores.health) },
    { label: "AI code risk", value: report.scores.slop, suffix: "/100", tone: report.scores.slop < 35 ? "#1f8a5b" : "#d05a2c", note: "Lower is better", icon: ShieldAlert, ringMax: 100, pct: Math.min(100, report.scores.slop) },
    { label: "Tech debt", value: report.scores.technical_debt_hours, suffix: "h", tone: "#b7791f", note: "Estimated fix effort", icon: Clock3, ringMax: 60, pct: Math.min(100, (report.scores.technical_debt_hours / 60) * 100) },
    { label: "Duplication", value: report.scores.duplication_pct, suffix: "%", tone: report.scores.duplication_pct < 5 ? "#1f8a5b" : "#b7791f", note: "Target < 5%", icon: Copy, ringMax: 20, pct: Math.min(100, (report.scores.duplication_pct / 20) * 100) },
    { label: "Coverage", value: report.scores.coverage_pct, suffix: "%", tone: report.scores.coverage_pct >= 60 ? "#1f8a5b" : "#b7791f", note: "Static test-ref estimate", icon: CheckCircle2, ringMax: 100, pct: Math.min(100, report.scores.coverage_pct) },
    { label: "Findings", value: report.findings.length, suffix: "", tone: "#3b5cf6", note: `${report.findings.filter((f) => f.severity === "critical" || f.severity === "high").length} high impact`, icon: Bug, ringMax: 20, pct: Math.min(100, (report.findings.length / 20) * 100) },
  ];


  const Nav = () => (
    <header className="topbar">
      <div className="brand" onClick={() => goTo("overview")} style={{ cursor: "pointer" }}>
        <img src="/vetra-logo.png" alt="Vetra logo" className="brand-logo" />
        <div>
          <div className="brand-name">Vetra</div>
          <div className="brand-sub">Code due diligence for the C-suite</div>
        </div>
      </div>
      <nav className="nav">
        <button className={`nav-link ${view === "overview" ? "active" : ""}`} onClick={() => goTo("overview")}><LayoutGrid size={15} strokeWidth={1.7} />Overview</button>
        {auth === "signed-in" && (
          <>
            <button className={`nav-link ${view === "dashboard" ? "active" : ""}`} onClick={() => goTo("dashboard")}><LayoutDashboard size={15} strokeWidth={1.7} />Workspace</button>
            <button className={`nav-link ${view === "report" ? "active" : ""}`} onClick={() => goTo("report")}><FileText size={15} strokeWidth={1.7} />Report</button>
          </>
        )}
      </nav>
      <div className="topbar-right">
        {auth === "signed-in" ? (
          <>
            {llmStatus && (
              <span className="meta-pill llm-pill" title={llmStatus.available ? `Ollama at ${llmStatus.base_url}` : llmStatus.reason}>
                <Cpu size={12} strokeWidth={1.7} />
                <span className={`dot ${llmStatus.available ? "completed" : "failed"}`} />
                {llmStatus.available ? (llmStatus.model || "Local LLM") : "LLM offline"}
              </span>
            )}
            <span className="meta-pill status-pill">
              <span className={`dot ${activeScan ? "running" : isDemo ? "demo" : "completed"}`} />
              {activeScan ? `Scanning · ${scan!.progress}%` : isDemo ? "Sample report" : "Live report"}
            </span>
            <span className="meta-pill nav-user" title={`Signed in as ${user?.email || ""}`}><UserRound size={12} strokeWidth={1.7} />{user?.email}</span>
            <button className="btn-primary-sm" onClick={() => { setView("dashboard"); window.scrollTo({ top: 0 }); setTimeout(() => document.getElementById("scan-panel")?.scrollIntoView({ behavior: "smooth", block: "start" }), 120); }}><ScanLine size={15} strokeWidth={1.8} />Scan a repository</button>
            <button className="signout-btn" type="button" onClick={handleLogout} title="Sign out"><LogOut size={14} strokeWidth={1.7} /><span>Sign out</span></button>
          </>
        ) : auth === "signed-out" ? (
          <button className="btn-primary-sm" onClick={() => goTo("dashboard")}><LogIn size={15} strokeWidth={1.8} />Sign in</button>
        ) : null}
      </div>
    </header>
  );

  const ScanForm = ({ compact = false }: { compact?: boolean }) => (
    <div className={`panel panel-pad scan-panel ${compact ? "compact" : ""}`} id="scan-panel">
      <div className="panel-head" style={{ marginBottom: 14 }}>
        <div>
          <p className="label" style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: 8 }}><GitBranch size={14} strokeWidth={1.6} />Start a scan</p>
          <h2 className="panel-title" style={{ marginTop: 8 }}>Analyze a repository</h2>
          {!compact && <p className="panel-sub">Connect a repo or upload a ZIP. Vetra reads code only.</p>}
        </div>
      </div>
      <div className="tabs">
        <button type="button" className={`tab ${sourceType === "github" ? "active" : ""}`} onClick={() => setSourceType("github")}><Github size={15} strokeWidth={1.7} /> GitHub</button>
        <button type="button" className={`tab ${sourceType === "gitlab" ? "active" : ""}`} onClick={() => setSourceType("gitlab")}><Gitlab size={15} strokeWidth={1.7} /> GitLab</button>
        <button type="button" className={`tab ${sourceType === "zip" ? "active" : ""}`} onClick={() => setSourceType("zip")}><FolderArchive size={15} strokeWidth={1.7} /> ZIP upload</button>
      </div>
      <form onSubmit={handleSubmit}>
        {sourceType !== "zip" ? (
          <>
            <div className={compact ? "" : "form-row"}>
              <label className="field" style={{ marginBottom: compact ? 14 : 0 }}><span className="field-label"><Link2 size={12} strokeWidth={1.7} />Repository URL</span><input value={repoUrl} onChange={(e) => setRepoUrl(e.target.value)} placeholder="https://github.com/org/repo" /></label>
              <label className="field" style={{ marginBottom: compact ? 14 : 0 }}><span className="field-label"><GitBranch size={12} strokeWidth={1.7} />Branch <span className="muted-inline">(optional)</span></span><input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="main" /></label>
            </div>
            <label className="field">
              <span className="field-label"><KeyRound size={12} strokeWidth={1.7} />Access token <span className="muted-inline">(private repos only, never stored)</span></span>
              <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="ghp_... or glpat-..." autoComplete="off" />
            </label>
          </>
        ) : (
          <label className="field"><span className="field-label"><FolderArchive size={12} strokeWidth={1.7} />Repository ZIP (max 50 MB)</span><input type="file" accept=".zip" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
        )}

        <div className="llm-options">
          <label className="checkbox-row">
            <input type="checkbox" checked={llmEnabled} onChange={(e) => setLlmEnabled(e.target.checked)} />
            <span><Sparkles size={12} strokeWidth={1.8} style={{ verticalAlign: -2, marginRight: 5 }} />AI specialist review <span className="muted-inline">(LlamaIndex + local Ollama)</span></span>
          </label>
          {llmEnabled && (
            <div className="llm-model-row">
              <select value={llmModel} onChange={(e) => setLlmModel(e.target.value)} aria-label="LLM model">
                <option value="">{llmStatus?.available ? `Default (${llmStatus.model || "qwen2.5-coder:3b"})` : "Default (qwen2.5-coder:3b)"}</option>
                {(llmStatus?.models?.length ? llmStatus.models : ["qwen2.5-coder:3b", "qwen2.5-coder:7b"]).map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
              <span className="llm-hint">
                {llmStatus === null
                  ? "Checking local Ollama..."
                  : llmStatus.available
                    ? "Ollama connected. Falls back to static-only results if budget is exceeded."
                    : "Ollama not reachable — scan runs static-only. Start with: ollama serve"}
              </span>
            </div>
          )}
        </div>

        <div className="scan-actions">
          <button className="primary-btn" type="submit" disabled={busy || !!activeScan}>
            {busy ? "Starting scan..." : activeScan ? <>Scanning ({scan?.progress}%) <Loader2 size={15} className="spin-icon" /></> : <>Run scan <ArrowRight size={16} strokeWidth={1.8} /></>}
          </button>
          <span className="helper" style={{ margin: 0 }}><Lock size={13} strokeWidth={1.7} />Read-only scan. Code is never executed. ZIP limit 50 MB.</span>
        </div>
        {error && <div className="error" role="alert">{error}</div>}
        {notice && !activeScan && <div className="notice">{notice}</div>}
      </form>
    </div>
  );
  return (
    <div className="app">
      <div className={`shell ${auth !== "signed-in" && view !== "overview" ? "shell-login" : ""}`}>
        <Nav />

        {auth === "checking" && (
          <div className="auth-checking" role="status"><Loader2 size={17} className="spin-icon" /> Checking workspace session...</div>
        )}

        {auth !== "checking" && view === "overview" && (
          <>
            <section className="hero hero-centered">
              <div className="hero-copy hero-copy-centered">
                <p className="eyebrow">Code due diligence for the C-suite</p>
                <h1><span>Built for the <span className="nowrap">C-suite.</span></span> <span className="hero-dim">Grounded in the <span className="accent">code.</span></span></h1>
                <p className="hero-lead">Vetra turns Python, JavaScript, and TypeScript codebases into decisions leaders can act on: a <mark className="hl">clear verdict</mark>, a <mark className="hl">costed remediation range</mark>, red flags with deal treatment, and a <mark className="hl">first 100-day plan</mark>. Every claim ties to a file and line.</p>
                <div className="hero-actions hero-actions-centered">
                  <button className="primary-btn" onClick={() => goTo("dashboard")}>{auth === "signed-in" ? "Open workspace" : "Sign in to workspace"} <ArrowRight size={16} strokeWidth={1.8} /></button>
                  <button className="ghost-btn" onClick={() => document.getElementById("platform")?.scrollIntoView({ behavior: "smooth", block: "start" })}>Explore the platform <ArrowRight size={14} strokeWidth={1.6} /></button>
                </div>
                <p className="hero-note"><Lock size={13} strokeWidth={1.7} />Private workspace. Read-only analysis. Target code is never executed.</p>
              </div>

              <div className="hero-showcase" aria-label="Product preview">
                <div className="hero-slider">
                  <div className="hero-track">
                    {[false, true].map((clone) => (
                      <div className="hero-group" key={clone ? "clone" : "original"} aria-hidden={clone ? true : undefined}>
                        {HERO_SHOTS.map((shot) => {
                          const Icon = shot.icon;
                          return (
                            <button type="button" className="shot-card" key={shot.title} onClick={() => goTo(shot.target)} aria-label={shot.label} tabIndex={clone ? -1 : undefined}>
                              <div className="shot-bar">
                                <span className="shot-dots" aria-hidden="true"><i /><i /><i /></span>
                                <span className="shot-title"><Icon size={13} strokeWidth={1.8} />{shot.title}</span>
                              </div>
                              <div className="shot-img-wrap"><img src={shot.img} alt={clone ? "" : shot.alt} /></div>
                            </button>
                          );
                        })}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </section>

            <section className="proof-grid" aria-label="Vetra at a glance">
              {[
                { icon: ShieldCheck, title: "Read-only by design", text: <>Never runs or installs target code. <mark className="hl">0 files executed.</mark></> },
                { icon: FileCheck2, title: "Every claim has evidence", text: <><mark className="hl">File, line, and snippet</mark> for every finding.</> },
                { icon: Cpu, title: "Local LLM review", text: <>Confirms or rejects. <mark className="hl">Never invents findings.</mark></> },
                { icon: LayoutGrid, title: "Four engagement paths", text: <><mark className="hl">One runs on demand.</mark> Three are by request.</> },
              ].map((p) => {
                const Icon = p.icon;
                return (
                  <article className="proof-card" key={p.title}>
                    <div className="proof-card-top"><span className="proof-icon"><Icon size={18} strokeWidth={1.7} /></span></div>
                    <h3>{p.title}</h3>
                    <p>{p.text}</p>
                  </article>
                );
              })}
            </section>

            <section className="section-block" id="outcomes">
              <div className="section-head">
                <p className="eyebrow">What leaders get</p>
                <h2>Decision-ready answers, <span className="accent">not a longer backlog.</span></h2>
                <p>Most code tools stop at a list of issues. Vetra packages every scan the way a board, investment committee, or deal team reviews risk.</p>
              </div>
              <div className="outcome-grid">
                {[
                  { icon: Gauge, title: "Plain-language verdict", text: <>Proceed, proceed with conditions, remediate before close, or high risk. <mark className="hl">One headline</mark> a CEO can repeat, backed by a 0–100 risk score and the basis behind it.</>, featured: true },
                  { icon: CircleDollarSign, title: "Costed remediation", text: <>Engineering hours, a <mark className="hl">dollar range, and a timeline</mark>, with the rate basis stated. Shown as a planning range, not a vendor quote.</> },
                  { icon: ShieldAlert, title: "Red flags with deal treatment", text: <>Each material issue carries a treatment: <mark className="hl">pre-close condition, price adjustment, escrow or holdback</mark>, reps and warranties, or the 100-day plan.</> },
                  { icon: ListChecks, title: "First 100 days", text: <>A phased plan for <mark className="hl">days 0–30, 31–60, and 61–100</mark>, with specific file-level actions an engineering team can start on day one.</> },
                  { icon: FileCheck2, title: "Verified vs not verified", text: <>An explicit scope of <mark className="hl">what the scan covered and what it did not</mark>, plus the evidence mix of static findings and AI-confirmed findings.</> },
                  { icon: Network, title: "Evidence and blast radius", text: <>Every finding ties to a <mark className="hl">file, line, snippet, confidence level</mark>, and the dependent modules a change can affect.</> },
                ].map((o) => {
                  const Icon = o.icon;
                  return (
                    <article className={`outcome-card ${o.featured ? "featured" : ""}`} key={o.title}>
                      <div className="outcome-card-top"><span className="outcome-icon"><Icon size={18} strokeWidth={1.7} /></span></div>
                      <h3>{o.title}</h3>
                      <p>{o.text}</p>
                    </article>
                  );
                })}
              </div>
            </section>

            <section className="section-block platform-section" id="platform">
              <div className="platform-copy">
                <p className="eyebrow">What the engine examines</p>
                <h2>Six lenses on <span className="accent">one codebase.</span></h2>
                <p>Deterministic rules do the measuring. A local LLM reviews, confirms or rejects, and never adds an ungrounded finding to the score. The result is fast, private, and repeatable.</p>
                <div className="readonly-note">
                  <ShieldCheck size={20} strokeWidth={1.7} />
                  <div>
                    <strong>Read-only by design</strong>
                    <p>Target code is never executed and target dependencies are never installed. Private repository tokens stay in memory and are never stored.</p>
                  </div>
                </div>
              </div>
              <div className="lens-grid">
                {[
                  { icon: ShieldAlert, title: "Security & secrets", text: <><mark className="hl">Hardcoded credentials</mark>, disabled TLS checks, injection paths, unsafe deserialization, and weak authentication patterns.</> },
                  { icon: Activity, title: "Reliability", text: <><mark className="hl">Swallowed exceptions</mark>, unguarded I/O, fragile async work, empty error paths, and runtime traps.</> },
                  { icon: Network, title: "Architecture & dependencies", text: <><mark className="hl">Module cycles, coupling, blast radius</mark>, and a file-level dependency graph leadership can actually read.</> },
                  { icon: Sparkles, title: "AI-generated code risk", text: <><mark className="hl">Hallucinated imports, fake tests</mark>, duplicate blocks, placeholder logic, and patterns that pass review but fail in production.</> },
                  { icon: Wrench, title: "Maintainability & test signals", text: <>Oversized functions, complexity, dead code, duplication, and a <mark className="hl">static test-reference coverage estimate.</mark></> },
                  { icon: Flame, title: "Change hotspots", text: <><mark className="hl">Git churn joined with complexity</mark> to show where the next incident or rewrite cost is most likely to appear.</> },
                ].map((l) => {
                  const Icon = l.icon;
                  return (
                    <article className="lens-card" key={l.title}>
                      <div className="lens-top">
                        <span className="lens-icon"><Icon size={17} strokeWidth={1.7} /></span>
                        <h3>{l.title}</h3>
                      </div>
                      <p>{l.text}</p>
                    </article>
                  );
                })}
              </div>
            </section>

            <section className="section-block" id="how-it-works">
              <div className="section-head">
                <p className="eyebrow">How it works</p>
                <h2>From repository to <span className="accent">board-ready answer</span> in four steps.</h2>
              </div>
              <div className="steps-grid">
                {[
                  { icon: Link2, title: "Connect", text: <>Point Vetra at a GitHub or GitLab repository, or upload a ZIP up to <mark className="hl">50 MB</mark>. Private repositories use a token that is never written to disk.</> },
                  { icon: Cpu, title: "Analyze", text: <>Static analyzers measure the codebase, then a local Ollama model confirms or rejects findings. Unverified AI claims are discarded, and <mark className="hl">the scan stays read-only.</mark></> },
                  { icon: FileText, title: "Decide", text: <>Read the verdict, risk score, cost range, red flags with deal treatment, and verified scope in the workspace or as a <mark className="hl">PDF or JSON report.</mark></> },
                  { icon: Wrench, title: "Act", text: <>Work the 100-day plan, clear the quality gate, and <mark className="hl">re-scan against the same baseline</mark> to prove the risk actually went down.</> },
                ].map((s) => {
                  const Icon = s.icon;
                  return (
                    <article className="step" key={s.title}>
                      <div className="step-top"><span className="step-icon"><Icon size={18} strokeWidth={1.7} /></span></div>
                      <h3>{s.title}</h3>
                      <p>{s.text}</p>
                    </article>
                  );
                })}
              </div>
            </section>

            <section className="services" id="services" aria-label="Engagements">
              <div className="services-head">
                <div>
                  <p className="eyebrow">Engagements</p>
                  <h2>Four ways to put Vetra to <span className="accent">work.</span></h2>
                </div>
                <p className="services-lead">Every engagement shares the same evidence base. Only Code Scan runs on demand in this workspace today. The other three are scoped per engagement.</p>
              </div>
              <div className="service-grid">
                <article className="service-card service-live">
                  <div className="service-visual">
                    <div className="service-visual-top">
                      <span className="service-tag">Scan</span>
                      <span className="service-badge live">Available now</span>
                    </div>
                    <div className="service-term" aria-hidden="true">
                      <div><span className="term-prompt">$</span> vetra scan payments-api</div>
                      <div><span className="term-key">status</span> baseline ready</div>
                      <div><span className="term-key">checks</span> security · reliability · ai_slop</div>
                    </div>
                    <div className="service-visual-foot"><ScanLine size={15} strokeWidth={1.7} /><span>code_scan</span><em>run on demand</em></div>
                  </div>
                  <div className="service-body">
                    <h3><span className="accent">Code Scan</span></h3>
                    <p className="service-audience">Recurring code assurance · for product and engineering teams</p>
                    <p className="service-desc">A repeatable, evidence-backed baseline of code health, security, reliability, and AI-generated code risk.</p>
                    <ul className="service-list">
                      <li>Static AST and rule analysis for Python, JavaScript, and TypeScript.</li>
                      <li>Local LLM review that confirms or rejects findings and flags AI code patterns.</li>
                      <li>Dependency graph, blast radius, quality gate, and PDF or JSON export.</li>
                      <li>Read-only: target code is never executed and dependencies are never installed.</li>
                    </ul>
                    <button type="button" className="ghost-btn service-link" onClick={() => goTo("dashboard")}>{auth === "signed-in" ? "Open the scan workspace" : "Sign in to run a scan"} <ArrowRight size={14} strokeWidth={1.6} /></button>
                  </div>
                </article>

                <article className="service-card">
                  <div className="service-visual">
                    <div className="service-visual-top">
                      <span className="service-tag">Assess</span>
                      <span className="service-badge">Offer · by request</span>
                    </div>
                    <div className="service-term" aria-hidden="true">
                      <div><span className="term-key">verdict</span> remediate_before_close</div>
                      <div><span className="term-key">risk</span> 62 / 100</div>
                      <div><span className="term-key">report</span> board-ready · plain language</div>
                    </div>
                    <div className="service-visual-foot"><FileText size={15} strokeWidth={1.7} /><span>executive_assessment</span><em>by request</em></div>
                  </div>
                  <div className="service-body">
                    <h3>Executive Assessment</h3>
                    <p className="service-audience">Pre-deal diligence · for founders and investors without a technical team</p>
                    <p className="service-desc">A plain-language assessment that tells a non-technical reader whether the technology supports the deal.</p>
                    <ul className="service-list">
                      <li>One-page verdict, risk score, and ratings in business language.</li>
                      <li>Remediation hours, dollar range, and timeline with stated assumptions.</li>
                      <li>What the scan verified and what it could not verify.</li>
                      <li>A 100-day plan your technical team can execute after close.</li>
                    </ul>
                    <button type="button" className="ghost-btn service-link" onClick={() => goTo("report")}>See the assessment view <ArrowRight size={14} strokeWidth={1.6} /></button>
                  </div>
                </article>

                <article className="service-card">
                  <div className="service-visual">
                    <div className="service-visual-top">
                      <span className="service-tag">Merge</span>
                      <span className="service-badge">Offer · by request</span>
                    </div>
                    <div className="service-term" aria-hidden="true">
                      <div><span className="term-key">path</span> interoperate | consolidate | merge</div>
                      <div><span className="term-key">compare</span> stack · api · schema · identity</div>
                      <div><span className="term-key">output</span> integration friction score</div>
                    </div>
                    <div className="service-visual-foot"><Layers size={15} strokeWidth={1.7} /><span>m_and_a_merge</span><em>by request</em></div>
                  </div>
                  <div className="service-body">
                    <h3>M&amp;A Merge Assessment</h3>
                    <p className="service-audience">Codebase interoperability · for acquirers combining two companies</p>
                    <p className="service-desc">Measure how much friction the two codebases will create before you commit to an integration plan.</p>
                    <ul className="service-list">
                      <li>Stack, runtime, package, and framework compatibility matrix.</li>
                      <li>Shared identity, API, schema, and duplicate-platform analysis.</li>
                      <li>Integration friction score, effort range, and key-person exposure.</li>
                      <li>Recommended path: interoperate, partially consolidate, or merge.</li>
                    </ul>
                    <button type="button" className="ghost-btn service-link" onClick={() => goTo("report")}>See a deal-readiness report <ArrowRight size={14} strokeWidth={1.6} /></button>
                  </div>
                </article>

                <article className="service-card">
                  <div className="service-visual">
                    <div className="service-visual-top">
                      <span className="service-tag">Plan</span>
                      <span className="service-badge">Offer · by request</span>
                    </div>
                    <div className="service-term" aria-hidden="true">
                      <div><span className="term-key">days 0–30</span> stabilize security + reliability</div>
                      <div><span className="term-key">days 31–60</span> reduce structural risk</div>
                      <div><span className="term-key">days 61–100</span> raise coverage · prevent regressions</div>
                    </div>
                    <div className="service-visual-foot"><Wrench size={15} strokeWidth={1.7} /><span>plan_of_action</span><em>by request</em></div>
                  </div>
                  <div className="service-body">
                    <h3>Plan of Action</h3>
                    <p className="service-audience">Prioritized roadmap · for teams that need a sequence, not a score</p>
                    <p className="service-desc">Turn findings into a costed work plan with owners, order, and proof of progress.</p>
                    <ul className="service-list">
                      <li>Workstreams for days 0–30, 31–60, and 61–100.</li>
                      <li>Owners, effort estimates, cost ranges, and definition of done.</li>
                      <li>Quality-gate targets and re-scan checkpoints to prove progress.</li>
                      <li>Deal treatments for each red flag: price adjustment, escrow, or pre-close condition.</li>
                    </ul>
                    <button type="button" className="ghost-btn service-link" onClick={() => goTo("report")}>See a live 100-day plan <ArrowRight size={14} strokeWidth={1.6} /></button>
                  </div>
                </article>
              </div>
              <p className="services-note">Code Scan runs now in this workspace. Executive Assessment, M&amp;A Merge Assessment, and Plan of Action are scoped per engagement and begin with a baseline scan. Every report includes a first deal-readiness view: verdict, risk score, remediation cost range, red flags with deal treatment, a 100-day plan, and what was not verified.</p>
            </section>

            <section className="cta-band" aria-label="Workspace access">
              <div>
                <p className="eyebrow">Private workspace</p>
                <h2>Bring the code. Leave with a <span className="accent-light">decision.</span></h2>
                <p>Sign in to run a read-only scan, open the latest report, or export a board-ready PDF. Workspace and reports are available only to signed-in users.</p>
              </div>
              <div className="cta-band-actions">
                <button className="primary-btn cta-primary" onClick={() => goTo("dashboard")}>{auth === "signed-in" ? "Open workspace" : "Sign in to workspace"} <ArrowRight size={16} strokeWidth={1.8} /></button>
                <button className="cta-link" onClick={() => goTo("report")}>Open the latest report</button>
              </div>
            </section>
          </>
        )}

        {auth === "signed-out" && view !== "overview" && (
          <LoginView onAuthenticated={handleAuthenticated} reason={view === "report" ? "Sign in to open the report and deal-readiness view." : "Sign in to open the workspace, run scans, and see results."} />
        )}

        {auth === "signed-in" && view === "dashboard" && (
          <>
            <div className="page-head">
              <div>
                <p className="eyebrow">Workspace</p>
                <h1 className="page-title">Dashboard</h1>
                <p className="page-lead">Run scans and review code health, risk, and findings.</p>
              </div>
              <div className="page-head-right">
                <span className="meta-pill muted"><FolderGit2 size={13} strokeWidth={1.7} />{report.scan.repository || "No repository"}</span>
                <span className="meta-pill muted"><FileCode2 size={13} strokeWidth={1.7} />{report.scan.files_scanned} files · {report.scan.lines_scanned.toLocaleString()} LOC</span>
                {report.scan.commit_sha && <span className="meta-pill muted"><GitBranch size={13} strokeWidth={1.7} />{report.scan.commit_sha.slice(0, 10)}</span>}
              </div>
            </div>

            {scan && (activeScan || scan.status === "failed") && <div style={{ marginBottom: 18 }}><ScanProgressPanel scan={scan} /></div>}
            {isDemo && (
              <div className="sample-banner">
                <span><Sparkles size={14} strokeWidth={1.8} />You are viewing a <strong>sample report</strong>. Run a scan or open a recent scan to see real results.</span>
                <div className="sample-banner-actions">
                  {latestRealReport && <button type="button" className="ghost-btn-sm" onClick={() => applyReport(latestRealReport, false)}>Latest real report</button>}
                  <button type="button" className="btn-primary-sm" onClick={() => { setView("overview"); setTimeout(() => document.getElementById("scan-panel")?.scrollIntoView({ behavior: "smooth" }), 80); }}>Run a scan</button>
                </div>
              </div>
            )}
            {error && !activeScan && scan?.status !== "failed" && <div className="error-banner" role="alert">{error}</div>}

            <section className="kpi-row" aria-label="Key metrics">
              {kpis.map((k) => {
                const Icon = k.icon;
                return (
                  <article className="panel kpi kpi-card" key={k.label}>
                    <div className="kpi-head-row">
                      <span className="kpi-icon" style={{ color: k.tone, background: `${k.tone}14` }}><Icon size={17} strokeWidth={1.8} /></span>
                      <span className="kpi-label">{k.label}</span>
                    </div>
                    <div className="kpi-value">{k.value}<span>{k.suffix}</span></div>
                    <div className="kpi-bar"><span style={{ width: `${k.pct}%`, background: k.tone }} /></div>
                    <div className="kpi-delta">{k.note}</div>
                  </article>
                );
              })}
            </section>

            <div className="layout">
              <aside className="sidebar">
                <ScanForm compact />
                {recentScans.length > 0 && (
                  <div className="panel panel-pad">
                    <div className="panel-head">
                      <div><p className="label label-with-icon" style={{ margin: 0 }}><History size={13} strokeWidth={1.8} />Recent scans</p><h2 className="panel-title" style={{ marginTop: 8 }}>Switch report</h2></div>
                    </div>
                    <div className="recent-list">
                      {recentScans.slice(0, 8).map((rec) => (
                        <button key={rec.id} type="button" className={`recent-item ${report.scan.scan_id === rec.id ? "active" : ""}`} onClick={() => openRecentScan(rec)}>
                          <div className="recent-item-head">
                            <span className={`dot ${rec.status}`} />
                            <span className="recent-item-title">{rec.repository_url ? rec.repository_url.replace(/^https?:\/\//, "") : `ZIP · ${rec.id.slice(0, 8)}`}</span>
                          </div>
                          <div className="recent-item-sub">
                            {loadingScanId === rec.id ? "Loading..." : rec.status === "completed" ? `${rec.files_scanned} files · ${timeAgo(rec.created_at)}` : rec.status === "failed" ? "Failed" : `${rec.progress}% · ${rec.stage}`}
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                <div className="panel panel-pad">
                  <div className="panel-head">
                    <div><p className="label label-with-icon" style={{ margin: 0 }}><ShieldCheck size={13} strokeWidth={1.8} />Quality gate</p><h2 className="panel-title" style={{ marginTop: 8 }}>Release checks</h2></div>
                    <span className={`gate-summary ${gateFail === 0 ? "pass" : "fail"}`}>{gateFail === 0 ? "Passed" : `${gateFail} failed`}</span>
                  </div>
                  <div className="gate-list">
                    {report.quality_gate.map((g) => (
                      <div className="gate-item" key={g.name}>
                        <div className={`gate-icon ${g.status}`}>{g.status === "pass" ? <CheckCircle2 size={16} strokeWidth={1.8} /> : <AlertTriangle size={16} strokeWidth={1.8} />}</div>
                        <div><div className="gate-name">{g.name}</div><div className="gate-meta">Target: {g.target}</div></div>
                        <div className="gate-val">{g.actual}</div>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="panel panel-pad">
                  <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><Gauge size={13} strokeWidth={1.8} />Ratings</p><h2 className="panel-title" style={{ marginTop: 8 }}>Risk areas</h2></div></div>
                  <div className="ratings">
                    {report.ratings.map((r) => {
                      const RIcon = ratingIcon(r.area);
                      return (
                      <div className="rating-card" key={r.area}>
                        <div className="rating-top"><span className="rating-area rating-area-icon"><RIcon size={12} strokeWidth={1.8} />{r.area}</span><span className={`rating-grade grade-${r.grade}`}>{r.grade}</span></div>
                        <div className="rating-val">{r.value}</div>
                      </div>
                      );
                    })}
                  </div>
                </div>
              </aside>

              <main className="main">
                <section className="grid-main">
                  <div className="panel panel-pad">
                    <div className="panel-head">
                      <div><p className="label label-with-icon" style={{ margin: 0 }}><Network size={13} strokeWidth={1.8} />Knowledge graph</p><h2 className="panel-title" style={{ marginTop: 8 }}>Dependency map and blast radius</h2><p className="panel-sub">Select a node to see connected impact. Select a finding to focus its module.</p></div>
                      <span className="meta-pill muted"><Radar size={13} strokeWidth={1.7} />{impacted.size} modules in radius</span>
                    </div>
                    <div className="graph-wrap"><KnowledgeGraph nodes={nodes} edges={edges} selectedId={selectedNodeId} impacted={impacted} onSelect={setSelectedNodeId} /></div>
                    <div className="graph-legend">
                      <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.low }} />Low</span>
                      <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.medium }} />Medium</span>
                      <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.high }} />High</span>
                      <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.critical }} />Critical</span>
                      <span className="legend"><span className="legend-dot" style={{ background: "#d97757" }} />Blast radius</span>
                    </div>
                    {selectedNode && <div className="node-detail"><h4>{selectedNode.label} <span style={{ color: RISK_COLOR[selectedNode.risk], fontSize: 12, marginLeft: 8 }}>{selectedNode.risk} risk</span></h4><p>Blast radius: {impacted.size} connected modules. A change in this module can affect {Math.max(0, impacted.size - 1)} other modules in the current graph.</p></div>}
                  </div>

                  <div className="panel panel-pad">
                    <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><BarChart3 size={13} strokeWidth={1.8} />Category health</p><h2 className="panel-title" style={{ marginTop: 8 }}>Score by area</h2><p className="panel-sub">Based on severity, density, and confidence.</p></div></div>
                    <div style={{ height: 280, minWidth: 0 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={categoryData} layout="vertical" margin={{ left: 8, right: 16, top: 8, bottom: 0 }}>
                          <CartesianGrid stroke="rgba(29,29,27,0.06)" horizontal={false} />
                          <XAxis type="number" domain={[0, 100]} stroke="#8a8882" tickLine={false} axisLine={false} />
                          <YAxis type="category" dataKey="name" stroke="#5f5e5a" tickLine={false} axisLine={false} width={132} />
                          <Tooltip cursor={{ fill: "rgba(255,255,255,0.03)" }} contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b" }} formatter={(v: number) => [`${v}/100`, "Score"]} />
                          <Bar dataKey="score" radius={[0, 7, 7, 0]} barSize={18}>
                            {categoryData.map((c) => <Cell key={c.name} fill={c.score >= 80 ? "#5a9a74" : c.score >= 65 ? "#7a8fa8" : "#d97757"} />)}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                    <div style={{ marginTop: 20 }}>
                      <div className="label label-with-icon" style={{ marginBottom: 10 }}><Layers size={12} strokeWidth={1.8} />Severity distribution</div>
                      <div style={{ height: 160 }}>
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={severityCounts} margin={{ left: -10, right: 10, top: 5, bottom: 0 }}>
                            <CartesianGrid stroke="rgba(29,29,27,0.06)" vertical={false} />
                            <XAxis dataKey="name" stroke="#8a8882" tickLine={false} axisLine={false} />
                            <YAxis stroke="#8a8882" tickLine={false} axisLine={false} allowDecimals={false} />
                            <Tooltip cursor={{ fill: "rgba(29,29,27,0.03)" }} contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b", fontSize: 12 }} />
                            <Bar dataKey="value" radius={[7, 7, 0, 0]} barSize={40}>
                              {severityCounts.map((s) => <Cell key={s.key} fill={SEV_COLOR[s.key] || "#7ea7ff"} />)}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                    </div>
                  </div>
                </section>

                <section className="grid-equal">
                  <div className="panel panel-pad">
                    <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><Flame size={13} strokeWidth={1.8} />Hotspot map</p><h2 className="panel-title" style={{ marginTop: 8 }}>Churn vs complexity</h2><p className="panel-sub">Files in the top-right area need attention first.</p></div></div>
                    <div style={{ height: 300 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
                          <CartesianGrid stroke="rgba(29,29,27,0.06)" />
                          <XAxis type="number" dataKey="churn" name="Churn" domain={[0, (max: number) => Math.max(5, Math.ceil((max || 5) * 1.2))]} stroke="#8a8882" tickLine={false} axisLine={false} label={{ value: "Churn (commits in last 100)", position: "insideBottom", offset: -2, fill: "#7f8690", fontSize: 11 }} />
                          <YAxis type="number" dataKey="complexity" name="Complexity" stroke="#8a8882" tickLine={false} axisLine={false} label={{ value: "Complexity", angle: -90, position: "insideLeft", fill: "#7f8690", fontSize: 11 }} />
                          <ZAxis type="number" dataKey="z" range={[80, 260]} />
                          <Tooltip cursor={{ strokeDasharray: "3 3" }} content={({ payload }) => {
                            const p = payload?.[0]?.payload as (typeof hotspotScatter)[number] | undefined;
                            if (!p) return null;
                            return <div className="chart-tip"><div className="chart-tip-title">{p.file_path}</div><div>Churn: {p.churn} · Complexity: {p.complexity} · Health: {p.health}</div></div>;
                          }} />
                          <Scatter data={hotspotScatter}>
                            {hotspotScatter.map((h) => <Cell key={h.file_path} fill={h.health < 60 ? "#c45d4c" : h.health < 75 ? "#d2a24a" : "#6b86b8"} />)}
                          </Scatter>
                        </ScatterChart>
                      </ResponsiveContainer>
                    </div>
                  </div>

                  <div className="panel panel-pad">
                    <div className="panel-head"><div><p className="label label-with-icon" style={{ margin: 0 }}><PieChart size={13} strokeWidth={1.8} />Issue mix</p><h2 className="panel-title" style={{ marginTop: 8 }}>Findings by category</h2><p className="panel-sub">Where the current risk is concentrated.</p></div></div>
                    <div className="donut-row">
                      <div style={{ width: "100%", maxWidth: 220, height: 210, justifySelf: "center" }}>
                        <ResponsiveContainer width="100%" height="100%">
                          <RechartsPieChart>
                            <Pie data={donutData} dataKey="value" nameKey="name" innerRadius={62} outerRadius={92} paddingAngle={3} stroke="none">
                              {donutData.map((d, i) => <Cell key={d.name} fill={["#c45d4c", "#d97757", "#d2a24a", "#6b86b8", "#5a9a74", "#8a7a6a"][i % 6]} />)}
                            </Pie>
                            <Tooltip contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b" }} />
                          </RechartsPieChart>
                        </ResponsiveContainer>
                      </div>
                      <div className="donut-legend">
                        {donutData.map((d, i) => (
                          <div className="donut-legend-row" key={d.name}><span className="legend-dot" style={{ background: ["#c45d4c", "#d97757", "#d2a24a", "#6b86b8", "#5a9a74", "#8a7a6a"][i % 6] }} /><span className="donut-name">{d.name}</span><span className="donut-val">{d.value}</span></div>
                        ))}
                      </div>
                    </div>
                  </div>
                </section>

                <section className="board-grid" aria-label="Board risk view">
                  <BoardRiskPanels findings={report.findings} categories={report.scores.categories} totalHours={report.scores.technical_debt_hours} />
                </section>

                <section className="panel panel-pad merge-panel" id="mergeability">
                  <div className="panel-head">
                    <div><p className="label label-with-icon" style={{ margin: 0 }}><GitBranch size={13} strokeWidth={1.8} />M&A Merge Assessment</p><h2 className="panel-title" style={{ marginTop: 8 }}>Codebase mergeability</h2><p className="panel-sub">Compare a source codebase with a target codebase. The analysis is read-only and never merges code.</p></div>
                    {mergeability && <span className={`merge-grade grade-${mergeability.grade}`}>Grade {mergeability.grade}</span>}
                  </div>
                  {completedScans.length < 2 ? (
                    <p className="chart-note">Complete two scans of different repositories to compare their mergeability.</p>
                  ) : (
                    <>
                      <div className="merge-selects">
                        <label className="field"><span>Source codebase</span>
                          <select value={mergeSourceId} onChange={(e) => { const next = e.target.value; setMergeSourceId(next); if (next === mergeTargetId) { const other = completedScans.find((s) => s.id !== next); if (other) setMergeTargetId(other.id); } }}>
                            {completedScans.map((s) => <option key={s.id} value={s.id}>{s.repository_url ? s.repository_url.replace(/^https?:\/\//, "") : `ZIP · ${s.id.slice(0, 8)}`}</option>)}
                          </select>
                        </label>
                        <label className="field"><span>Target codebase</span>
                          <select value={mergeTargetId} onChange={(e) => { const next = e.target.value; setMergeTargetId(next); if (next === mergeSourceId) { const other = completedScans.find((s) => s.id !== next); if (other) setMergeSourceId(other.id); } }}>
                            {completedScans.map((s) => <option key={s.id} value={s.id}>{s.repository_url ? s.repository_url.replace(/^https?:\/\//, "") : `ZIP · ${s.id.slice(0, 8)}`}</option>)}
                          </select>
                        </label>
                      </div>
                      {mergeBusy && <p className="chart-note"><Loader2 size={12} strokeWidth={1.8} className="spin" /> Comparing codebases...</p>}
                      {mergeError && <p className="error">{mergeError}</p>}
                      {mergeability && !mergeBusy && (
                        <div className="merge-result">
                          <div className="merge-top">
                            <div className="merge-score-card">
                              <span className="label">Mergeability KPI</span>
                              <div className="merge-score">{mergeability.mergeability_score}<span>/100</span></div>
                              <span className="merge-score-sub">{mergeability.verdict_label}</span>
                            </div>
                            <div className="merge-summary">
                              <h3>{mergeability.source.repository?.replace(/^https?:\/\//, "")} <span aria-hidden="true">→</span> {mergeability.target.repository?.replace(/^https?:\/\//, "")}</h3>
                              <p>{mergeability.headline}</p>
                              <div className="merge-meta">
                                <span><strong>{mergeability.effort.engineer_weeks_low}–{mergeability.effort.engineer_weeks_high}</strong> engineer-weeks</span>
                                <span><strong>{mergeability.conflicts.collision_count}</strong> path collisions</span>
                                <span><strong>{mergeability.shared.dependencies.length}</strong> shared dependencies</span>
                                <span><strong>{mergeability.source.files_scanned} + {mergeability.target.files_scanned}</strong> source files compared</span>
                              </div>
                            </div>
                          </div>
                          <div className="merge-cols">
                            <div className="merge-dims">
                              {mergeability.dimensions.map((d) => (
                                <div className="merge-dim" key={d.key}>
                                  <div className="merge-dim-head">
                                    <span className="merge-dim-label">{d.label}</span>
                                    <span className="merge-dim-score">{d.score}/100 · weight {Math.round(d.weight * 100)}%</span>
                                  </div>
                                  <div className="merge-dim-bar"><span style={{ width: `${d.score}%`, background: d.score >= 80 ? "#1f8a5b" : d.score >= 55 ? "#3b5cf6" : d.score >= 35 ? "#b7791f" : "#c0392b" }} /></div>
                                  <div className="merge-dim-detail">{d.detail}</div>
                                </div>
                              ))}
                            </div>
                            <div className="merge-lists">
                              {mergeability.strengths.length > 0 && <div><span className="label">Strengths</span><ul>{mergeability.strengths.map((s) => <li key={s}>{s}</li>)}</ul></div>}
                              {mergeability.risks.length > 0 && <div><span className="label">Risks</span><ul>{mergeability.risks.map((s) => <li key={s}>{s}</li>)}</ul></div>}
                              <div><span className="label">Recommendations</span><ul>{mergeability.recommendations.map((s) => <li key={s}>{s}</li>)}</ul></div>
                            </div>
                          </div>
                          <div className="merge-shared">
                            <span className="label">Shared dependencies</span>
                            <div className="chip-row">
                              {mergeability.shared.dependencies.length === 0
                                ? <span className="chart-note">No shared dependency names.</span>
                                : mergeability.shared.dependencies.slice(0, 24).map((dep) => <span className="chip" key={dep}>{dep}</span>)}
                            </div>
                          </div>
                          {mergeability.conflicts.path_collisions.length > 0 && (
                            <div className="merge-shared">
                              <span className="label">Path collisions</span>
                              <div className="chip-row">
                                {mergeability.conflicts.path_collisions.slice(0, 16).map((p) => <span className="chip chip-warn" key={p}>{p}</span>)}
                                {mergeability.conflicts.path_collisions.length > 16 && <span className="chart-note">+{mergeability.conflicts.path_collisions.length - 16} more</span>}
                              </div>
                            </div>
                          )}
                          <p className="chart-note">{mergeability.effort.basis} {mergeability.limitations[mergeability.limitations.length - 1]}</p>
                        </div>
                      )}
                    </>
                  )}
                </section>

                <section className="panel panel-pad" id="workspace-findings" style={{ scrollMarginTop: 90 }}>
                  <div className="panel-head">
                    <div><p className="label label-with-icon" style={{ margin: 0 }}><FileSearch size={13} strokeWidth={1.8} />Findings</p><h2 className="panel-title" style={{ marginTop: 8 }}>Evidence and remediation</h2><p className="panel-sub">Select a finding to focus its module in the dependency graph above.</p></div>
                    <button className="export-btn" onClick={() => setView("report")}>View full report <ArrowRight size={13} strokeWidth={1.8} /></button>
                  </div>
                  <FindingsExplorer key={report.scan.scan_id} findings={report.findings} selectedId={selectedFinding?.id} onSelect={setSelectedFindingId} />
                </section>
              </main>
            </div>
          </>
        )}

        {auth === "signed-in" && view === "report" && (
          <div className="report-page">
            {isDemo && (
              <div className="sample-banner" style={{ marginBottom: 16 }}>
                <span><Sparkles size={14} strokeWidth={1.8} />You are viewing a <strong>sample report</strong> with example data.</span>
                <div className="sample-banner-actions">
                  {latestRealReport && <button type="button" className="ghost-btn-sm" onClick={() => applyReport(latestRealReport, false)}>Back to latest real report</button>}
                  <button type="button" className="btn-primary-sm" onClick={() => { setView("overview"); setTimeout(() => document.getElementById("scan-panel")?.scrollIntoView({ behavior: "smooth" }), 80); }}>Run a real scan</button>
                </div>
              </div>
            )}
            {scan && activeScan && <div style={{ marginBottom: 16 }}><ScanProgressPanel scan={scan} /></div>}
            <div className="report-doc panel">
              <div className="report-cover">
                <div className="report-cover-left">
                  <p className="eyebrow">Audit report</p>
                  <h1 className="report-title">Code health and AI code report</h1>
                  <p className="report-repo">{report.scan.repository || "Repository"}</p>
                  <div className="report-meta">
                    <span><span className="meta-key">Scan ID</span> {report.scan.scan_id}</span>
                    <span><span className="meta-key">Commit</span> {report.scan.commit_sha || "n/a"}</span>
                    <span><span className="meta-key">Scanned</span> {new Date(report.scan.scanned_at).toLocaleString()}</span>
                    <span><span className="meta-key">Duration</span> {report.scan.duration_seconds}s</span>
                  </div>
                </div>
                <div className="report-cover-right">
                  <div className={`gate-summary big ${gateFail === 0 ? "pass" : "fail"}`}>{gateFail === 0 ? <CheckCircle2 size={15} strokeWidth={1.8} /> : <AlertTriangle size={15} strokeWidth={1.8} />}{gateFail === 0 ? "Quality gate passed" : "Quality gate failed"}</div>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap", justifyContent: "flex-end" }} className="report-export-actions">
                    <button className="export-btn" onClick={exportReport}><Download size={14} strokeWidth={1.7} />Export JSON</button>
                    <button className="export-btn" onClick={exportPdf}><Printer size={14} strokeWidth={1.7} />Export PDF</button>
                  </div>
                </div>
              </div>

              <div className="report-section">
                <div className="section-kicker">Executive summary</div>
                <p className="summary-text" style={{ fontSize: 16, maxWidth: 980 }}>{report.summary.executive_summary}</p>
                <div className="report-kpis">
                  {kpis.map((k) => (
                    <div className="report-kpi" key={k.label}>
                      <ScoreRing value={typeof k.value === "number" ? Math.round(k.value) : 0} max={k.ringMax || 100} tone={k.tone} size={72} />
                      <div className="report-kpi-copy">
                        <div className="report-kpi-label label-with-icon"><k.icon size={12} strokeWidth={1.8} />{k.label}</div>
                        <div className="report-kpi-val">{k.value}<span>{k.suffix}</span></div>
                        <div className="kpi-delta">{k.note}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="report-section two-col">
                <div>
                  <div className="section-kicker">Key risks</div>
                  <ul className="list">{report.summary.key_risks.map((r) => <li key={r}>{r}</li>)}</ul>
                </div>
                <div>
                  <div className="section-kicker">Fix first</div>
                  <ul className="list">{report.summary.fix_first.map((r) => <li key={r}>{r}</li>)}</ul>
                </div>
              </div>

              {report.deal_readiness && (() => {
                const dr = report.deal_readiness!;
                const cost = dr.cost_estimate;
                return (
                  <div className="report-section deal-section">
                    <div className="section-kicker">Deal readiness</div>
                    <div className={`deal-verdict deal-${dr.risk_level}`}>
                      <div className="deal-verdict-copy">
                        <span className="deal-verdict-tag">{DEAL_VERDICT_LABEL[dr.verdict] || fmt(dr.verdict)}</span>
                        <p className="deal-headline">{dr.headline}</p>
                      </div>
                      <div className="deal-risk">
                        <span>Risk score</span>
                        <strong>{dr.risk_score}<small>/100</small></strong>
                        <em>{dr.risk_level} risk</em>
                      </div>
                    </div>
                    <div className="deal-metrics">
                      <div className="deal-metric">
                        <span>Remediation estimate</span>
                        <strong>${cost.cost_low_usd.toLocaleString()}–${cost.cost_high_usd.toLocaleString()}</strong>
                        <small>{cost.effort_hours_low}–{cost.effort_hours_high} engineering hours at ${cost.rate_low_usd_per_hour}–${cost.rate_high_usd_per_hour}/hour</small>
                      </div>
                      <div className="deal-metric">
                        <span>Time to remediate</span>
                        <strong>{cost.timeline_weeks_low}–{cost.timeline_weeks_high} weeks</strong>
                        <small>One dedicated engineer at 30 productive hours per week</small>
                      </div>
                      <div className="deal-metric">
                        <span>Evidence mix</span>
                        <strong>{dr.evidence.static_rules || 0} static · {dr.evidence.llm_confirmed || 0} AI-confirmed</strong>
                        <small>{dr.evidence.llm_inferred || 0} AI-inferred · {dr.evidence.high_confidence || 0} findings at 85% confidence or higher</small>
                      </div>
                    </div>
                    <p className="deal-basis">{cost.basis}</p>

                    <div className="deal-grid">
                      <div>
                        <h4 className="deal-subhead">Red flags and deal treatment</h4>
                        <div className="deal-flags">
                          {dr.red_flags.length === 0 && <p className="deal-empty">No medium, high, or critical issues. No red flags for the deal team.</p>}
                          {dr.red_flags.map((f) => (
                            <div className="deal-flag" key={`${f.title}-${f.reference}`}>
                              <div className="deal-flag-top">
                                <span className={`sev sev-${f.severity}`}>{f.severity}</span>
                                <strong>{f.title}</strong>
                              </div>
                              <div className="deal-flag-meta">{f.reference} · {fmt(f.category)} · <span className="deal-treatment">{f.treatment}</span></div>
                              <p>{f.why}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                      <div>
                        <h4 className="deal-subhead">First 100 days</h4>
                        <div className="deal-plan">
                          {dr.plan_100_days.map((p) => (
                            <div className="deal-phase" key={p.phase}>
                              <div className="deal-phase-head"><span>{p.phase}</span><em>{p.focus}</em></div>
                              <ul>{p.actions.map((a) => <li key={a}>{a}</li>)}</ul>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="deal-scope">
                      <div>
                        <h4 className="deal-subhead">Verified in this scan</h4>
                        <ul className="list compact">{dr.verified.map((v) => <li key={v}>{v}</li>)}</ul>
                      </div>
                      <div>
                        <h4 className="deal-subhead">Not verified</h4>
                        <ul className="list compact muted-list">{dr.not_verified.map((v) => <li key={v}>{v}</li>)}</ul>
                      </div>
                    </div>
                    <p className="deal-disclaimer">{dr.disclaimer}</p>
                  </div>
                );
              })()}

              <div className="report-section">
                <div className="section-kicker">Ratings and quality gate</div>
                <div className="report-ratings">
                  <div className="ratings">
                    {report.ratings.map((r) => (
                      <div className="rating-card" key={r.area}>
                        <div className="rating-top"><span className="rating-area rating-area-icon">{(() => { const RIcon = ratingIcon(r.area); return <RIcon size={12} strokeWidth={1.8} />; })()}{r.area}</span><span className={`rating-grade grade-${r.grade}`}>{r.grade}</span></div>
                        <div className="rating-val">{r.value}</div>
                      </div>
                    ))}
                  </div>
                  <div className="gate-list">
                    {report.quality_gate.map((g) => (
                      <div className="gate-item" key={g.name}>
                        <div className={`gate-icon ${g.status}`}>{g.status === "pass" ? <CheckCircle2 size={16} strokeWidth={1.8} /> : <AlertTriangle size={16} strokeWidth={1.8} />}</div>
                        <div><div className="gate-name">{g.name}</div><div className="gate-meta">Target: {g.target}</div></div>
                        <div className="gate-val">{g.actual}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="report-section">
                <div className="section-kicker">Dependency graph and blast radius</div>
                <div className="graph-wrap report-graph"><KnowledgeGraph nodes={nodes} edges={edges} selectedId={selectedNodeId} impacted={impacted} onSelect={setSelectedNodeId} /></div>
                <div className="graph-legend" style={{ marginTop: 14 }}>
                  <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.low }} />Low</span>
                  <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.medium }} />Medium</span>
                  <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.high }} />High</span>
                  <span className="legend"><span className="legend-dot" style={{ background: RISK_COLOR.critical }} />Critical</span>
                  <span className="legend"><span className="legend-dot" style={{ background: "#d97757" }} />Blast radius</span>
                </div>
              </div>

              <div className="report-section">
                <div className="section-kicker">Board risk view</div>
                <div className="board-grid report-board">
                  <BoardRiskPanels findings={report.findings} categories={report.scores.categories} totalHours={report.scores.technical_debt_hours} />
                </div>
              </div>

              <div className="report-section two-col">
                <div>
                  <div className="section-kicker">Category scores</div>
                  <div style={{ height: 280, minWidth: 0 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={categoryData} layout="vertical" margin={{ left: 8, right: 16, top: 8, bottom: 0 }}>
                        <CartesianGrid stroke="rgba(29,29,27,0.06)" horizontal={false} />
                        <XAxis type="number" domain={[0, 100]} stroke="#8a8882" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} />
                        <YAxis type="category" dataKey="name" stroke="#5f5e5a" tickLine={false} axisLine={false} width={132} tick={{ fontSize: 12 }} />
                        <Tooltip cursor={{ fill: "rgba(29,29,27,0.03)" }} contentStyle={{ background: "#ffffff", border: "1px solid #e6e3dd", borderRadius: 10, color: "#1d1d1b" }} />
                        <Bar dataKey="score" radius={[0, 6, 6, 0]} barSize={16}>
                          {categoryData.map((c) => <Cell key={c.name} fill={c.score >= 80 ? "#5a9a74" : c.score >= 65 ? "#7a8fa8" : "#d97757"} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
                <div>
                  <div className="section-kicker">Hotspot map</div>
                  <div style={{ height: 280, minWidth: 0 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
                        <CartesianGrid stroke="rgba(29,29,27,0.06)" />
                        <XAxis type="number" dataKey="churn" name="Churn" stroke="#8a8882" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} />
                        <YAxis type="number" dataKey="complexity" name="Complexity" stroke="#8a8882" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} width={36} />
                        <ZAxis type="number" dataKey="z" range={[60, 220]} />
                        <Tooltip cursor={{ strokeDasharray: "3 3" }} content={({ payload }) => {
                          const p = payload?.[0]?.payload as (typeof hotspotScatter)[number] | undefined;
                          if (!p) return null;
                          return <div className="chart-tip"><div className="chart-tip-title">{p.file_path}</div><div>Churn: {p.churn} · Complexity: {p.complexity} · Health: {p.health}</div></div>;
                        }} />
                        <Scatter data={hotspotScatter}>{hotspotScatter.map((h) => <Cell key={h.file_path} fill={h.health < 60 ? "#c45d4c" : h.health < 75 ? "#d2a24a" : "#6b86b8"} />)}</Scatter>
                      </ScatterChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>

              <div className="report-section">
                <div className="section-kicker">Hotspot files</div>
                <div className="table-wrap">
                  <table className="hotspot-table">
                    <thead><tr><th>File</th><th>Churn</th><th>Complexity</th><th>Health</th><th>Owner</th></tr></thead>
                    <tbody>
                      {report.hotspots.map((h) => (
                        <tr key={h.file_path}><td className="file-cell">{h.file_path}</td><td className="num">{h.churn}</td><td className="num">{h.complexity}</td><td><span className={`health-pill ${healthClass(h.health)}`}>{h.health}</span></td><td className="num">{h.owner}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="report-section">
                <div className="section-kicker">Findings ({report.findings.length})</div>
                <FindingsExplorer key={`report-${report.scan.scan_id}`} findings={report.findings} expandForPrint={exportingPdf} />
              </div>

              <div className="report-footer">
                <div>
                  <span className="label">Methodology</span>
                  <p className="muted">Tools: {(report.methodology.tools || []).join(", ")}. Agents: {(report.methodology.agents || []).join(", ")}.</p>
                  {(report.methodology.coverage || []).length > 0 && <p className="muted">Coverage notes: {(report.methodology.coverage || []).join(" ")}</p>}
                </div>
                <div><span className="label">Limitations</span><p className="muted">{(report.methodology.limitations || []).join(" ")}</p></div>
              </div>
            </div>
          </div>
        )}

        <footer className="site-footer">
          <div className="footer-brand"><img src="/vetra-logo.png" alt="" aria-hidden="true" /><span>Vetra</span></div>
          <p className="footer-note">Code due diligence for the C-suite: security, reliability, architecture, AI-generated code risk, and deal readiness. {auth === "signed-in" ? (isDemo ? "Currently displaying sample data." : `Showing real audit ${report.scan.scan_id}.`) : "Workspace and reports require sign-in."}</p>
        </footer>
      </div>
    </div>
  );
}
