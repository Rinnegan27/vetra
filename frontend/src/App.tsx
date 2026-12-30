import { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Canvas } from "@react-three/fiber";
import { Float, OrbitControls } from "@react-three/drei";
import {
  AlertTriangle,
  ArrowUpRight,
  Box,
  CheckCircle2,
  FileArchive,
  Github,
  Gitlab,
  Shield,
  Sparkles,
} from "lucide-react";
import { createScan, getReport, getScan, type Report, type ScanRecord, type SourceType } from "./api";

/** Demo report used before the first scan completes. */
const DEMO_REPORT: Report = {
  report_schema_version: "1.0",
  scan: {
    scan_id: "demo",
    source_type: "github",
    repository: "github.com/your-org/your-repo",
    commit_sha: "demo",
    scanned_at: new Date().toISOString(),
    duration_seconds: 42,
  },
  scores: {
    health: 74,
    slop: 31,
    categories: [
      { category: "security", score: 68, findings: 2 },
      { category: "reliability", score: 72, findings: 3 },
      { category: "maintainability", score: 70, findings: 4 },
      { category: "architecture", score: 82, findings: 1 },
      { category: "ai_slop", score: 69, findings: 3 },
      { category: "hygiene", score: 85, findings: 2 },
    ],
  },
  summary: {
    executive_summary:
      "Vetra found a small set of high-impact issues. Fix the exposed secret first, then improve error handling and reduce complexity.",
    key_risks: [
      "One exposed secret can cause unauthorized access.",
      "Silent error handling can hide production failures.",
      "Complex code increases change risk.",
    ],
    fix_first: [
      "Remove the hardcoded secret and rotate the key.",
      "Replace swallowed exceptions with explicit error handling.",
      "Split the complex analyzer function into smaller units.",
    ],
  },
  findings: [
    {
      id: "VETRA-SEC-001",
      category: "security",
      severity: "high",
      confidence: 0.98,
      source: "deterministic",
      title: "Hardcoded secret in source code",
      description: "The code stores a secret value in a source file.",
      impact: "An attacker can read the secret and access protected systems.",
      remediation: "Move the secret to an environment variable and rotate the exposed key.",
      evidence: [{ file_path: "backend/app/core/config.py", line_start: 18, line_end: 18, snippet: 'API_KEY = "sk-live-example"' }],
    },
    {
      id: "VETRA-SLOP-002",
      category: "ai_slop",
      severity: "medium",
      confidence: 0.84,
      source: "llm_confirmed",
      title: "Swallowed exception hides failure",
      description: "The code catches an error and does not record the failure.",
      impact: "The system can fail silently and make debugging difficult.",
      remediation: "Handle the error and record the context.",
      evidence: [{ file_path: "backend/app/services/scan_service.py", line_start: 72, line_end: 75, snippet: "except Exception:\n    pass" }],
    },
    {
      id: "VETRA-MAINT-003",
      category: "maintainability",
      severity: "medium",
      confidence: 0.91,
      source: "deterministic",
      title: "Complex function needs refactor",
      description: "The function has high complexity and many branches.",
      impact: "The code is hard to test and easy to break during change.",
      remediation: "Split the function into smaller functions with one task each.",
      evidence: [{ file_path: "backend/app/analyzers/runner.py", line_start: 40, line_end: 120, snippet: "def run_all_checks(...): # complexity 18" }],
    },
  ],
  hotspots: [
    { file_path: "backend/app/analyzers/runner.py", churn: 14, complexity: 18, score: 252 },
    { file_path: "backend/app/services/scan_service.py", churn: 9, complexity: 11, score: 99 },
    { file_path: "frontend/src/App.tsx", churn: 7, complexity: 8, score: 56 },
  ],
  methodology: { tools: ["ruff", "bandit", "semgrep"], agents: ["orchestrator", "security", "report"], coverage: ["Python", "JS/TS"], limitations: ["Demo data"] },
};

const TREND = [
  { name: "Mon", health: 62, slop: 44 },
  { name: "Tue", health: 65, slop: 41 },
  { name: "Wed", health: 68, slop: 38 },
  { name: "Thu", health: 70, slop: 35 },
  { name: "Fri", health: 72, slop: 33 },
  { name: "Sat", health: 74, slop: 31 },
];

const SEVERITY_COLORS: Record<string, string> = {
  critical: "#ff5f6d",
  high: "#ff8a5c",
  medium: "#f6c76e",
  low: "#7dd3a8",
  info: "#8ab4ff",
};

function formatCategory(name: string): string {
  return name.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** 3D bars show risk by category. */
function RiskBars({ data }: { data: { category: string; score: number }[] }) {
  return (
    <group>
      {data.map((item, index) => {
        const height = Math.max(0.4, (100 - item.score) / 22);
        const x = index * 0.9 - ((data.length - 1) * 0.9) / 2;
        const color = item.score > 80 ? "#7dd3a8" : item.score > 65 ? "#8ab4ff" : "#ff8a5c";
        return (
          <Float key={item.category} speed={1.4} rotationIntensity={0.15} floatIntensity={0.25}>
            <mesh position={[x, height / 2 - 1.1, 0]}>
              <boxGeometry args={[0.55, height, 0.55]} />
              <meshStandardMaterial color={color} roughness={0.25} metalness={0.35} />
            </mesh>
          </Float>
        );
      })}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -1.15, 0]}>
        <planeGeometry args={[8, 4]} />
        <meshStandardMaterial color="#111318" roughness={0.9} metalness={0.1} />
      </mesh>
    </group>
  );
}

export default function App() {
  const [sourceType, setSourceType] = useState<SourceType>("github");
  const [repoUrl, setRepoUrl] = useState("https://github.com/your-org/your-repo");
  const [branch, setBranch] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [scan, setScan] = useState<ScanRecord | null>(null);
  const [report, setReport] = useState<Report>(DEMO_REPORT);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const maxUploadMb = 50;

  /* Poll scan status while a scan runs. */
  useEffect(() => {
    if (!scan || (scan.status !== "queued" && scan.status !== "running")) return;
    const timer = setInterval(async () => {
      try {
        const next = await getScan(scan.id);
        setScan(next);
        if (next.status === "completed") {
          const nextReport = await getReport(next.id);
          setReport(nextReport);
        }
      } catch {
        /* Keep polling until the scan finishes or fails. */
      }
    }, 1200);
    return () => clearInterval(timer);
  }, [scan]);

  const categoryData = useMemo(
    () => report.scores.categories.map((item) => ({ ...item, label: formatCategory(item.category), risk: 100 - item.score })),
    [report],
  );

  const severityData = useMemo(() => {
    const counts: Record<string, number> = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
    for (const finding of report.findings) counts[finding.severity] = (counts[finding.severity] || 0) + 1;
    return Object.entries(counts).map(([name, value]) => ({ name, value }));
  }, [report]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);

    if (sourceType === "zip") {
      if (!file) {
        setError("Select a ZIP file to scan.");
        return;
      }
      if (file.size > maxUploadMb * 1024 * 1024) {
        setError(`The ZIP file is larger than ${maxUploadMb} MB.`);
        return;
      }
    }

    const form = new FormData();
    form.append("source_type", sourceType);
    if (sourceType !== "zip") {
      form.append("repository_url", repoUrl);
      if (branch) form.append("branch", branch);
    } else if (file) {
      form.append("file", file);
    }

    try {
      setBusy(true);
      const created = await createScan(form);
      setScan(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan creation failed.");
    } finally {
      setBusy(false);
    }
  }

  function exportReport() {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `vetra-report-${report.scan.scan_id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const health = report.scores.health;
  const slop = report.scores.slop;

  return (
    <div className="app">
      <div className="ambient ambient-a" />
      <div className="ambient ambient-b" />

      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">V</div>
          <div>
            <div className="brand-name">Vetra</div>
            <div className="brand-sub">Code audit intelligence</div>
          </div>
        </div>
        <div className="topbar-right">
          <span className="pill">v1 prototype</span>
          <span className="pill pill-muted">50 MB ZIP limit</span>
        </div>
      </header>

      <main className="shell">
        <section className="hero">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
            <p className="eyebrow">AI slop. Real risk. Clear fixes.</p>
            <h1>See the truth inside your codebase.</h1>
            <p className="hero-copy">
              Vetra scans a repository, finds security and quality problems, and turns the evidence into a premium report.
            </p>
          </motion.div>

          <motion.form className="scan-card glass" onSubmit={handleSubmit} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.1 }}>
            <div className="source-tabs">
              {([
                { id: "github", label: "GitHub", icon: <Github size={16} /> },
                { id: "gitlab", label: "GitLab", icon: <Gitlab size={16} /> },
                { id: "zip", label: "ZIP upload", icon: <FileArchive size={16} /> },
              ] as const).map((item) => (
                <button key={item.id} type="button" className={`tab ${sourceType === item.id ? "active" : ""}`} onClick={() => setSourceType(item.id)}>
                  {item.icon}
                  {item.label}
                </button>
              ))}
            </div>

            {sourceType !== "zip" ? (
              <div className="field-grid">
                <label className="field">
                  <span>Repository URL</span>
                  <input value={repoUrl} onChange={(e) => setRepoUrl(e.target.value)} placeholder="https://github.com/org/repo" />
                </label>
                <label className="field">
                  <span>Branch (optional)</span>
                  <input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="main" />
                </label>
              </div>
            ) : (
              <label className="field">
                <span>Repository ZIP (max {maxUploadMb} MB)</span>
                <input type="file" accept=".zip" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              </label>
            )}

            <div className="scan-actions">
              <button className="primary-btn" type="submit" disabled={busy}>
                <Sparkles size={16} />
                {busy ? "Starting scan..." : "Run deep scan"}
              </button>
              <div className="scan-status">
                {scan ? (
                  <>
                    <span className={`status-dot status-${scan.status}`} />
                    <span>{scan.message} ({scan.progress}%)</span>
                  </>
                ) : (
                  <span className="muted">No scan running. Demo report shown.</span>
                )}
              </div>
            </div>
            {error && <div className="error">{error}</div>}
          </motion.form>
        </section>

        <section className="kpi-grid">
          <div className="kpi-card glass">
            <div className="kpi-label"><Shield size={16} /> Health score</div>
            <div className="kpi-value">{health}<span>/100</span></div>
            <div className="kpi-bar"><div className="kpi-fill good" style={{ width: `${health}%` }} /></div>
            <div className="kpi-note">Higher is better.</div>
          </div>
          <div className="kpi-card glass">
            <div className="kpi-label"><AlertTriangle size={16} /> AI slop score</div>
            <div className="kpi-value">{slop}<span>/100</span></div>
            <div className="kpi-bar"><div className="kpi-fill warn" style={{ width: `${slop}%` }} /></div>
            <div className="kpi-note">Lower is better.</div>
          </div>
          <div className="kpi-card glass">
            <div className="kpi-label"><CheckCircle2 size={16} /> Findings</div>
            <div className="kpi-value">{report.findings.length}<span> items</span></div>
            <div className="kpi-bar"><div className="kpi-fill info" style={{ width: `${Math.min(100, report.findings.length * 12)}%` }} /></div>
            <div className="kpi-note">Evidence-backed issues.</div>
          </div>
          <div className="kpi-card glass">
            <div className="kpi-label"><Box size={16} /> Scan time</div>
            <div className="kpi-value">{report.scan.duration_seconds}<span>s</span></div>
            <div className="kpi-bar"><div className="kpi-fill neutral" style={{ width: "42%" }} /></div>
            <div className="kpi-note">Target: under 10 minutes for 50k LOC.</div>
          </div>
        </section>

        <section className="grid-2">
          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">Trend</p>
                <h2>Health and slop over time</h2>
              </div>
              <span className="muted">Demo trend</span>
            </div>
            <div className="chart-wrap">
              <ResponsiveContainer width="100%" height={280}>
                <AreaChart data={TREND} margin={{ left: -10, right: 10, top: 10, bottom: 0 }}>
                  <defs>
                    <linearGradient id="healthG" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#8ab4ff" stopOpacity={0.5} />
                      <stop offset="95%" stopColor="#8ab4ff" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="slopG" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#ff8a5c" stopOpacity={0.45} />
                      <stop offset="95%" stopColor="#ff8a5c" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                  <XAxis dataKey="name" stroke="#8a8f98" tickLine={false} axisLine={false} />
                  <YAxis stroke="#8a8f98" tickLine={false} axisLine={false} />
                  <Tooltip contentStyle={{ background: "#14161b", border: "1px solid rgba(255,255,255,0.08)", borderRadius: 12 }} />
                  <Area type="monotone" dataKey="health" stroke="#8ab4ff" fill="url(#healthG)" strokeWidth={2.2} />
                  <Area type="monotone" dataKey="slop" stroke="#ff8a5c" fill="url(#slopG)" strokeWidth={2.2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">Category balance</p>
                <h2>Where the code needs care</h2>
              </div>
            </div>
            <div className="chart-wrap">
              <ResponsiveContainer width="100%" height={280}>
                <RadarChart data={categoryData}>
                  <PolarGrid stroke="rgba(255,255,255,0.08)" />
                  <PolarAngleAxis dataKey="label" tick={{ fill: "#9aa0aa", fontSize: 12 }} />
                  <Radar dataKey="score" stroke="#7dd3a8" fill="#7dd3a8" fillOpacity={0.25} strokeWidth={2} />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        <section className="grid-2">
          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">3D risk map</p>
                <h2>Category risk volume</h2>
              </div>
              <span className="muted">Drag to rotate</span>
            </div>
            <div className="three-wrap">
              <Canvas camera={{ position: [4.2, 3.2, 4.2], fov: 45 }}>
                <ambientLight intensity={0.7} />
                <directionalLight position={[5, 5, 5]} intensity={1.2} />
                <pointLight position={[-4, 2, -2]} intensity={20} color="#8ab4ff" />
                <RiskBars data={report.scores.categories} />
                <OrbitControls enablePan={false} minDistance={5} maxDistance={9} />
              </Canvas>
            </div>
            <div className="legend-row">
              {report.scores.categories.map((item) => (
                <span key={item.category} className="legend-item">{formatCategory(item.category)}</span>
              ))}
            </div>
          </div>

          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">Severity mix</p>
                <h2>Findings by severity</h2>
              </div>
            </div>
            <div className="chart-wrap">
              <ResponsiveContainer width="100%" height={280}>
                <BarChart data={severityData} margin={{ left: -10, right: 10, top: 10, bottom: 0 }}>
                  <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                  <XAxis dataKey="name" stroke="#8a8f98" tickLine={false} axisLine={false} />
                  <YAxis stroke="#8a8f98" tickLine={false} axisLine={false} allowDecimals={false} />
                  <Tooltip contentStyle={{ background: "#14161b", border: "1px solid rgba(255,255,255,0.08)", borderRadius: 12 }} />
                  <Bar dataKey="value" radius={[8, 8, 0, 0]}>
                    {severityData.map((entry) => <Cell key={entry.name} fill={SEVERITY_COLORS[entry.name] || "#8ab4ff"} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        <section className="grid-report">
          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">Premium report</p>
                <h2>Executive summary</h2>
              </div>
              <button className="ghost-btn" onClick={exportReport}>
                Export JSON <ArrowUpRight size={14} />
              </button>
            </div>
            <p className="summary-text">{report.summary.executive_summary}</p>
            <div className="report-cols">
              <div>
                <h3>Key risks</h3>
                <ul className="clean-list">
                  {report.summary.key_risks.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </div>
              <div>
                <h3>Fix first</h3>
                <ul className="clean-list">
                  {report.summary.fix_first.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </div>
            </div>
          </div>

          <div className="panel glass">
            <div className="panel-head">
              <div>
                <p className="panel-eyebrow">Hotspots</p>
                <h2>Files that need attention</h2>
              </div>
            </div>
            <div className="hotspot-list">
              {report.hotspots.map((spot) => {
                const width = Math.min(100, (spot.score / 260) * 100);
                return (
                  <div key={spot.file_path} className="hotspot">
                    <div className="hotspot-top">
                      <span className="hotspot-file">{spot.file_path}</span>
                      <span className="hotspot-score">{spot.score.toFixed(0)}</span>
                    </div>
                    <div className="kpi-bar"><div className="kpi-fill warn" style={{ width: `${width}%` }} /></div>
                    <div className="hotspot-meta">churn {spot.churn} · complexity {spot.complexity}</div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section className="panel glass">
          <div className="panel-head">
            <div>
              <p className="panel-eyebrow">Findings</p>
              <h2>Evidence-backed issues</h2>
            </div>
            <span className="muted">{report.findings.length} findings</span>
          </div>
          <div className="findings">
            {report.findings.map((finding) => (
              <article key={finding.id} className="finding">
                <div className="finding-top">
                  <div className="finding-title-row">
                    <span className="severity" style={{ color: SEVERITY_COLORS[finding.severity], borderColor: `${SEVERITY_COLORS[finding.severity]}55` }}>
                      {finding.severity}
                    </span>
                    <h3>{finding.title}</h3>
                  </div>
                  <span className="finding-meta">{formatCategory(finding.category)} · {Math.round(finding.confidence * 100)}% confidence</span>
                </div>
                <p className="finding-desc">{finding.description}</p>
                <div className="finding-grid">
                  <div>
                    <div className="finding-label">Impact</div>
                    <p>{finding.impact}</p>
                  </div>
                  <div>
                    <div className="finding-label">Fix</div>
                    <p>{finding.remediation}</p>
                  </div>
                </div>
                {finding.evidence[0] && (
                  <div className="evidence">
                    <div className="evidence-file">
                      {finding.evidence[0].file_path}:{finding.evidence[0].line_start}
                    </div>
                    <pre>{finding.evidence[0].snippet}</pre>
                  </div>
                )}
              </article>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
