"""Unit and integration tests for the Vetra audit pipeline."""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agents.embeddings import CodeHashEmbedding
from app.agents.workflow import AuditAgentWorkflow, extract_json_object
from app.analyzers.runner import run_deterministic_analysis
from app.ingestion.profile import profile_repository
from app.ingestion.source import IngestionError, extract_zip_safe, validate_repo_url
from app.schemas.report import Report
from app.schemas.scan import ScanCreateRequest


def make_zip(files: dict[str, str]) -> bytes:
    """Build an in-memory ZIP archive from a path-to-content mapping."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


class TestIngestionSecurity:
    def test_validate_repo_url_accepts_public_github(self) -> None:
        assert validate_repo_url("https://github.com/pallets/click", "github") == "https://github.com/pallets/click"

    @pytest.mark.parametrize(
        "url,source",
        [
            ("http://github.com/pallets/click", "github"),
            ("git@github.com:pallets/click.git", "github"),
            ("ssh://git@github.com/pallets/click.git", "github"),
            ("https://user:pass@github.com/pallets/click", "github"),
            ("https://github.com/onlyowner", "github"),
            ("https://gitlab.com/group/proj", "github"),
            ("https://localhost/owner/repo", "github"),
            ("https://127.0.0.1/owner/repo", "github"),
            ("https://192.168.1.10/owner/repo", "gitlab"),
        ],
    )
    def test_validate_repo_url_rejects_unsafe(self, url: str, source: str) -> None:
        with pytest.raises(IngestionError):
            validate_repo_url(url, source)

    def test_zip_slip_is_rejected(self, tmp_path: Path) -> None:
        zip_path = tmp_path / "evil.zip"
        zip_path.write_bytes(make_zip({"../outside.py": "x = 1\n"}))
        with pytest.raises(IngestionError):
            extract_zip_safe(zip_path, tmp_path / "out")

    def test_zip_nested_root_is_found(self, tmp_path: Path) -> None:
        zip_path = tmp_path / "ok.zip"
        zip_path.write_bytes(
            make_zip({"myrepo-main/README.md": "hi", "myrepo-main/src/app.py": "x = 1\n"})
        )
        root = extract_zip_safe(zip_path, tmp_path / "out")
        assert (root / "src" / "app.py").exists()

    def test_branch_rejects_git_flag_injection(self) -> None:
        with pytest.raises(ValueError):
            ScanCreateRequest(source_type="github", repository_url="https://github.com/a/b", branch="--upload-pack=touch /tmp/pwn")


class TestDeterministicAnalyzers:
    def test_python_rules_and_imports(self, tmp_path: Path) -> None:
        (tmp_path / "requirements.txt").write_text("requests\n", encoding="utf-8")
        (tmp_path / "svc.py").write_text(
            "import os\n"
            "import json\n"
            "from local_helper import fn\n"
            "from not_installed_pkg import thing\n"
            "API_TOKEN = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789ABCD'\n"
            "def mutate(items=[]):\n"
            "    return items\n"
            "def risky(cmd):\n"
            "    return eval(cmd)\n"
            "def swallow():\n"
            "    try:\n"
            "        risky('1+1')\n"
            "    except Exception:\n"
            "        pass\n"
            "def stub():\n"
            "    pass\n",
            encoding="utf-8",
        )
        (tmp_path / "local_helper.py").write_text("def fn():\n    return 1\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        rules = {f.rule_id for f in bundle.findings}
        titles = " | ".join(f.title for f in bundle.findings)

        assert any(r.startswith("SEC-") for r in rules)
        assert "not_installed_pkg" in titles
        assert "local_helper" not in titles
        # stdlib os, json and declared requests must not be flagged as undeclared.
        undeclared_titles = " | ".join(f.title for f in bundle.findings if f.rule_id == "SLOP-UNDECLARED-IMPORT")
        assert "'os'" not in undeclared_titles
        assert "'json'" not in undeclared_titles
        assert "'requests'" not in undeclared_titles
        assert any("mutable" in f.title.lower() or f.rule_id in ("REL-MUTABLE-DEFAULT", "B006", "RUFF-B006") for f in bundle.findings)
        assert bundle.tools_run  # includes ruff and radon

    def test_js_ts_rules_and_tsconfig_alias(self, tmp_path: Path) -> None:
        (tmp_path / "package.json").write_text(
            json.dumps({"name": "demo", "dependencies": {"zod": "^3.0.0"}, "devDependencies": {"typescript": "^5.0.0"}}),
            encoding="utf-8",
        )
        (tmp_path / "tsconfig.json").write_text(
            json.dumps({"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}),
            encoding="utf-8",
        )
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "auth.ts").write_text(
            "import { z } from 'zod';\n"
            "import { helper } from '@/src/helper';\n"
            "import { missing } from 'not-a-real-package-xyz';\n"
            "export function parseUser(input: unknown) {\n"
            "  const data = input as any;\n"
            "  try {\n"
            "    helper(data);\n"
            "  } catch (err) {}\n"
            "  return z.string().parse(input);\n"
            "}\n",
            encoding="utf-8",
        )
        (tmp_path / "src" / "helper.ts").write_text("export const helper = (x: unknown) => x;\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        blob = "\n".join(f"{f.rule_id} {f.title}" for f in bundle.findings)

        assert "not-a-real-package-xyz" in blob
        assert "'zod'" not in blob and '"zod"' not in blob
        assert "@/src/helper" not in blob

    def test_tsconfig_jsonc_globs_comments_and_alias_boundaries(self, tmp_path: Path) -> None:
        tsconfig = """
{
  // See https://www.typescriptlang.org/tsconfig for docs /* not a comment end
  "compilerOptions": {
    /* Map root alias "@/*" without deleting this block */
    "baseUrl": ".",
    "paths": {
      "@/*": ["./*"],
      "env": ["./src/env.ts"],
    },
  },
  "include": ["next-env.d.ts", "**/*.ts", "**/*.tsx"],
  "exclude": ["node_modules"],
}
"""
        (tmp_path / "tsconfig.json").write_text(tsconfig, encoding="utf-8")
        (tmp_path / "package.json").write_text(
            json.dumps({"name": "next-app", "dependencies": {"next": "^15.0.0", "react": "^19.0.0"}}),
            encoding="utf-8",
        )
        (tmp_path / "lib").mkdir()
        (tmp_path / "lib" / "utils.ts").write_text("export const u = 1;\n", encoding="utf-8")
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "env.ts").write_text("export const env = {};\n", encoding="utf-8")
        (tmp_path / "__tests__").mkdir()
        (tmp_path / "__tests__" / "a.test.ts").write_text(
            "import { describe } from '@jest/globals';\nimport { u } from '@/lib/utils';\nexport const t = [describe, u];\n",
            encoding="utf-8",
        )
        (tmp_path / "prisma.config.ts").write_text(
            "import { config } from 'dotenv';\n"
            "import { u } from '@/lib/utils';\n"
            "import { env } from 'env';\n"
            "import { sub } from 'env/sub';\n"
            "import { other } from 'env-other';\n"
            "import fs from 'node:fs';\n"
            "export default [config, u, env, sub, other, fs];\n",
            encoding="utf-8",
        )
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        undeclared = [f for f in bundle.findings if f.rule_id == "SLOP-UNDECLARED-IMPORT"]
        titles = [f.title for f in undeclared]
        assert not any("'@/" in t or "'@/*'" in t for t in titles), titles
        assert not any("'env'" in t or "'env/sub'" in t for t in titles), titles
        assert not any("node:fs" in t or "'fs'" in t for t in titles), titles
        assert any("'env-other'" in t for t in titles), titles

        jest = [f for f in undeclared if "@jest/globals" in f.title]
        assert len(jest) == 1 and jest[0].severity == "low" and jest[0].slop_signal is False
        dotenv = [f for f in undeclared if "'dotenv'" in f.title]
        assert len(dotenv) == 1 and dotenv[0].severity == "medium" and dotenv[0].slop_signal is True

    def test_tsconfig_extends_inherits_paths(self, tmp_path: Path) -> None:
        (tmp_path / "tsconfig.base.json").write_text(
            '{/* base */ "compilerOptions": {"paths": {"~/*": ["./src/*"]}}}',
            encoding="utf-8",
        )
        (tmp_path / "tsconfig.json").write_text(
            '{"extends": "./tsconfig.base.json", "compilerOptions": {"strict": true,},}',
            encoding="utf-8",
        )
        (tmp_path / "package.json").write_text('{"name": "mono-web"}', encoding="utf-8")
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
        (tmp_path / "main.ts").write_text("import { a } from '~/a';\nexport const b = a;\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        assert not [f for f in bundle.findings if f.rule_id == "SLOP-UNDECLARED-IMPORT"]

    def test_strip_jsonc_preserves_strings(self) -> None:
        from app.analyzers.js_ts import _strip_jsonc

        raw = '{"url": "https://example.com/*keep*/", "s": "a\\\"//b", /* drop */ "arr": [1, 2,], // drop\n}'
        assert json.loads(_strip_jsonc(raw)) == {"url": "https://example.com/*keep*/", "s": 'a"//b', "arr": [1, 2]}

    def test_duplication_and_cycles(self, tmp_path: Path) -> None:
        block = "\n".join(f"    value_{i} = compute_item({i}, factor) + offset" for i in range(12)) + "\n"
        (tmp_path / "a.py").write_text(f"import b\n\ndef run_a(factor, offset):\n{block}    return value_0\n", encoding="utf-8")
        (tmp_path / "b.py").write_text(f"import a\n\ndef run_b(factor, offset):\n{block}    return value_0\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)

        assert bundle.duplication_pct > 10.0
        assert any(f.rule_id == "MAINT-DUPLICATION" for f in bundle.findings)
        assert bundle.cycles, "Expected a -> b -> a cycle to be detected"
        assert any(f.rule_id == "ARCH-CYCLE" for f in bundle.findings)

    def test_schema_graph_matches_ui_path_lookup(self, tmp_path: Path) -> None:
        from app.analyzers.runner import report_graph_for
        from app.scoring.builder import build_full_report
        from datetime import datetime, timezone

        (tmp_path / "app" / "services").mkdir(parents=True)
        (tmp_path / "app" / "services" / "billing.py").write_text("def charge(x):\n    return eval(x)\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        graph = report_graph_for(profile=prof, bundle=bundle)
        assert graph["nodes"], "Graph should have at least one node"
        for n in graph["nodes"]:
            assert -3.5 <= n["x"] <= 3.5 and -3.5 <= n["y"] <= 3.5

        rep = build_full_report(
            scan_id="test123",
            source_type="zip",
            repository=None,
            commit_sha=None,
            scanned_at=datetime.now(timezone.utc),
            duration_seconds=1,
            profile=prof,
            bundle=bundle,
            summary_override=None,
            agents_run=[],
            tools_extra=[],
            extra_limitations=[],
            llm_stats=None,
        )
        assert rep.report_schema_version == "1.2"
        assert 0 <= rep.scores.health <= 100 and 0 <= rep.scores.slop <= 100
        assert len(rep.ratings) == 4
        assert len(rep.quality_gate) == 5
        dr = rep.deal_readiness
        assert dr is not None
        assert dr.verdict in ("proceed", "proceed_with_conditions", "remediate_before_close", "high_risk")
        assert dr.risk_level in ("low", "moderate", "elevated", "high")
        assert 0 <= dr.risk_score <= 100
        assert dr.cost_estimate.cost_low_usd <= dr.cost_estimate.cost_high_usd
        assert dr.cost_estimate.effort_hours_low <= dr.cost_estimate.effort_hours_high
        assert dr.cost_estimate.timeline_weeks_low <= dr.cost_estimate.timeline_weeks_high
        assert dr.verified and dr.not_verified and dr.disclaimer
        assert [p.phase for p in dr.plan_100_days] == ["Days 0–30", "Days 31–60", "Days 61–100"]
        assert all(p.actions for p in dr.plan_100_days)
        assert dr.evidence and sum(dr.evidence.values()) >= 0
        # eval(x) is reported as a high/critical security finding, so the deal view must not call this low risk.
        if any(f.rule_id == "SEC-EVAL-EXEC" and f.severity in ("critical", "high") for f in bundle.findings):
            assert dr.risk_level in ("moderate", "elevated", "high")
            assert dr.verdict != "proceed"
            assert dr.red_flags, "High-severity findings must surface as red flags"


class TestAgentGrounding:
    def test_extract_json_object_variants(self) -> None:
        assert extract_json_object('```json\n{"ok": true}\n```') == {"ok": True}
        assert extract_json_object('Here is the result:\n{"a": {"b": [1, 2]}}\nDone!') == {"a": {"b": [1, 2]}}
        assert extract_json_object("no json here") is None

    def test_code_hash_embedding_deterministic(self) -> None:
        emb = CodeHashEmbedding()
        v1 = emb._get_text_embedding("def verify_jwt_token(token): return decode(token)")
        v2 = emb._get_text_embedding("verify jwt token decode")
        v3 = emb._get_text_embedding("render html template stylesheet margin padding")
        assert len(v1) == 384
        assert abs(sum(a * b for a, b in zip(v1, v2)) - 1.0) < 1.0
        dot_sim = sum(a * b for a, b in zip(v1, v2))
        dot_other = sum(a * b for a, b in zip(v1, v3))
        assert dot_sim > dot_other

    def test_ground_new_finding_rejects_hallucinations(self, tmp_path: Path) -> None:
        (tmp_path / "real.py").write_text("x = 1\ny = 2\nz = x + y\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)

        class FakeIndex:
            file_set = {rel for _, rel in prof.source_files}
            profile = prof

            def resolve_file_path(self, c: str):
                return c if c in self.file_set else None

        good = AuditAgentWorkflow._ground_new_finding(
            {"file_path": "real.py", "line_start": 2, "title": "Unnecessary arithmetic indirection", "category": "maintainability", "severity": "low"},
            FakeIndex(), {}, "test-model",
        )
        assert good is not None
        assert "x" not in good["snippet"] or "y = 2" in good["snippet"]

        # Out-of-range line number must be rejected.
        bad_line = AuditAgentWorkflow._ground_new_finding(
            {"file_path": "real.py", "line_start": 9999, "title": "Imaginary line finding", "category": "security", "severity": "high"},
            FakeIndex(), {}, "test-model",
        )
        assert bad_line is None

        # Non-existent path must be rejected.
        bad_path = AuditAgentWorkflow._ground_new_finding(
            {"file_path": "ghost.py", "line_start": 1, "title": "Imaginary file finding", "category": "security", "severity": "high"},
            FakeIndex(), {}, "test-model",
        )
        assert bad_path is None


def _login(client: TestClient, email: str = "analyst@example.com") -> None:
    """Sign a test client in with the test password."""
    from app.core.config import settings

    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": settings.access_password},
    )
    assert resp.status_code == 200, resp.text


class TestAuth:
    def test_scans_require_login(self) -> None:
        from app.main import app

        client = TestClient(app)
        for path in ("/api/scans", "/api/scans/llm/status", "/api/scans/does-not-exist"):
            assert client.get(path).status_code == 401, path
        resp = client.post(
            "/api/scans",
            data={"source_type": "zip", "llm_enabled": "false"},
            files={"file": ("x.zip", make_zip({"a.py": "x = 1\n"}), "application/zip")},
        )
        assert resp.status_code == 401
        assert client.get("/api/auth/me").status_code == 401

    def test_login_me_logout(self) -> None:
        from app.main import app

        client = TestClient(app)
        bad_pw = client.post(
            "/api/auth/login",
            json={"email": "analyst@example.com", "password": "wrong-password"},
        )
        assert bad_pw.status_code == 401
        bad_email = client.post(
            "/api/auth/login",
            json={"email": "not-an-email", "password": "vetra-test-pass"},
        )
        assert bad_email.status_code == 401

        config = client.get("/api/auth/config")
        assert config.status_code == 200 and config.json()["demo_hint"] is False

        _login(client, "  Analyst@Example.com ")
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == "analyst@example.com"
        assert client.get("/api/scans").status_code == 200
        assert client.get("/api/scans/llm/status").status_code == 200

        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/scans").status_code == 401

    def test_tampered_session_cookie_is_rejected(self) -> None:
        from app.main import app

        client = TestClient(app)
        _login(client)
        cookie = client.cookies.get("vetra_session")
        assert cookie
        client.cookies.set("vetra_session", cookie[:-2] + ("00" if not cookie.endswith("00") else "11"))
        assert client.get("/api/auth/me").status_code == 401
        client.cookies.set("vetra_session", "forged.signature")
        assert client.get("/api/scans").status_code == 401

    def test_configured_email_is_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.core.config import settings
        from app.main import app

        monkeypatch.setattr(settings, "access_email", "cto@example.com")
        client = TestClient(app)
        wrong = client.post(
            "/api/auth/login",
            json={"email": "analyst@example.com", "password": "vetra-test-pass"},
        )
        assert wrong.status_code == 401
        _login(client, "cto@example.com")
        assert client.get("/api/auth/me").json()["email"] == "cto@example.com"


class TestApiEndToEnd:
    def test_zip_scan_via_api_deterministic(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.services.scan_service import scan_service
        from app.main import app

        monkeypatch.setattr(scan_service, "data_dir", tmp_path / "data")
        monkeypatch.setattr(scan_service, "upload_dir", tmp_path / "data" / "uploads")
        monkeypatch.setattr(scan_service, "report_dir", tmp_path / "data" / "reports")
        monkeypatch.setattr(scan_service, "workspace_dir", tmp_path / "data" / "workspaces")
        for d in (scan_service.upload_dir, scan_service.report_dir, scan_service.workspace_dir):
            d.mkdir(parents=True, exist_ok=True)

        client = TestClient(app)
        _login(client)
        zip_bytes = make_zip(
            {
                "proj/requirements.txt": "fastapi\n",
                "proj/main.py": "import os\nSECRET_KEY = 'sk-abcdefghijklmnopqrstuvwxyz1234567890ABCDEF'\n\ndef f(x):\n    try:\n        return 1/x\n    except Exception:\n        pass\n",
            }
        )
        resp = client.post(
            "/api/scans",
            data={"source_type": "zip", "llm_enabled": "false"},
            files={"file": ("proj.zip", zip_bytes, "application/zip")},
        )
        assert resp.status_code == 200, resp.text
        scan_id = resp.json()["id"]

        # BackgroundTasks run synchronously inside TestClient context on response exit,
        # or shortly after. Poll briefly until completed.
        deadline = time.time() + 30
        record = None
        while time.time() < deadline:
            r = client.get(f"/api/scans/{scan_id}")
            assert r.status_code == 200
            record = r.json()
            if record["status"] in ("completed", "failed"):
                break
            time.sleep(0.2)

        assert record is not None and record["status"] == "completed", record
        assert record["files_scanned"] >= 1

        rep_resp = client.get(f"/api/scans/{scan_id}/report")
        assert rep_resp.status_code == 200
        parsed = Report.model_validate(rep_resp.json())
        assert parsed.scan.files_scanned >= 1
        assert any(f.category == "security" for f in parsed.findings)

        # Recent scans list includes this scan, LLM status endpoint responds.
        scans = client.get("/api/scans").json()
        assert any(s["id"] == scan_id for s in scans)
        llm_status = client.get("/api/scans/llm/status").json()
        assert "available" in llm_status and "models" in llm_status

        # Temp upload and extracted source are cleaned up after scan.
        assert not (scan_service.upload_dir / f"{scan_id}.zip").exists()
        assert not (scan_service.workspace_dir / scan_id).exists()

    def test_oversized_zip_rejected(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.core.config import settings
        from app.main import app

        monkeypatch.setattr(settings, "max_upload_mb", 1)
        client = TestClient(app)
        _login(client)
        # Compressible content compresses under 1MB, so use random bytes to exceed 1MB.
        import os
        big_payload = os.urandom(2 * 1024 * 1024)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("big.py", big_payload)
        resp = client.post(
            "/api/scans",
            data={"source_type": "zip", "llm_enabled": "false"},
            files={"file": ("big.zip", buf.getvalue(), "application/zip")},
        )
        assert resp.status_code == 400
        assert "larger than" in resp.json()["detail"].lower()

    def test_llm_scan_with_local_ollama(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.agents.llm_client import get_ollama_status
        from app.main import app
        from app.services.scan_service import scan_service

        status = get_ollama_status(preferred_model="qwen2.5-coder:3b")
        if not status.get("available") or "qwen2.5-coder:3b" not in status.get("models", []):
            pytest.skip("Local Ollama with qwen2.5-coder:3b is not available")

        monkeypatch.setattr(scan_service, "data_dir", tmp_path / "data")
        monkeypatch.setattr(scan_service, "upload_dir", tmp_path / "data" / "uploads")
        monkeypatch.setattr(scan_service, "report_dir", tmp_path / "data" / "reports")
        monkeypatch.setattr(scan_service, "workspace_dir", tmp_path / "data" / "workspaces")
        for d in (scan_service.upload_dir, scan_service.report_dir, scan_service.workspace_dir):
            d.mkdir(parents=True, exist_ok=True)

        client = TestClient(app)
        _login(client)
        code = (
            "import sqlite3\n"
            "def get_user(conn, user_id):\n"
            "    cur = conn.cursor()\n"
            "    cur.execute('SELECT * FROM users WHERE id = ' + user_id)\n"
            "    return cur.fetchone()\n"
        )
        zip_bytes = make_zip({"svc/db.py": code, "svc/__init__.py": ""})
        resp = client.post(
            "/api/scans",
            data={"source_type": "zip", "llm_enabled": "true", "llm_model": "qwen2.5-coder:3b"},
            files={"file": ("svc.zip", zip_bytes, "application/zip")},
        )
        assert resp.status_code == 200
        scan_id = resp.json()["id"]

        deadline = time.time() + 180
        record = None
        while time.time() < deadline:
            record = client.get(f"/api/scans/{scan_id}").json()
            if record["status"] in ("completed", "failed"):
                break
            time.sleep(1.0)
        assert record and record["status"] == "completed", record
        rep = client.get(f"/api/scans/{scan_id}/report").json()
        parsed = Report.model_validate(rep)
        sources = {f.source for f in parsed.findings}
        print("\nLLM e2e sources:", sources, "summary by_llm:", "LlamaIndex" in str(parsed.methodology))
        # At least deterministic findings exist and methodology lists tools.
        assert len(parsed.findings) >= 1
        assert any("LlamaIndex" in t for t in parsed.methodology["tools"])

    def test_profile_pep735_dependency_groups(self, tmp_path: Path) -> None:
        (tmp_path / "pyproject.toml").write_text(
            "[project]\nname='demo'\ndependencies=['requests']\n\n[dependency-groups]\ndev=['pytest','ruff']\n",
            encoding="utf-8",
        )
        prof = profile_repository(tmp_path)
        assert "pytest" in prof.python_deps
        assert "ruff" in prof.python_deps
        assert "requests" in prof.python_deps

    def test_python_relative_import_resolves_submodule_file(self, tmp_path: Path) -> None:
        pkg = tmp_path / "pkg"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "core.py").write_text("def run():\n    return 1\n", encoding="utf-8")
        (pkg / "cli.py").write_text("from . import core\n\ndef main():\n    return core.run()\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        assert ("pkg/cli.py", "pkg/core.py") in bundle.import_edges
        # Must link to pkg/core.py (not collapse onto only pkg/__init__.py).

    def test_js_type_only_import_does_not_create_cycle(self, tmp_path: Path) -> None:
        (tmp_path / "package.json").write_text('{"name":"demo","devDependencies":{"typescript":"^5.0.0"}}', encoding="utf-8")
        (tmp_path / "tsconfig.json").write_text('{"compilerOptions":{}}', encoding="utf-8")
        (tmp_path / "a.ts").write_text("import type { B } from './b'\nexport const a = 1\n", encoding="utf-8")
        (tmp_path / "b.ts").write_text("import { a } from './a'\nexport type B = { v: typeof a }\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        assert not bundle.cycles

    def test_file_graph_nodes_use_file_paths(self, tmp_path: Path) -> None:
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
        (tmp_path / "pkg" / "a.py").write_text("from . import b\n\ndef f():\n    return b.g()\n", encoding="utf-8")
        (tmp_path / "pkg" / "b.py").write_text("def g():\n    return 1\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        from app.analyzers.runner import report_graph_for
        graph = report_graph_for(profile=prof, bundle=bundle)
        node_ids = {n["id"] for n in graph["nodes"]}
        assert "pkg/a.py" in node_ids or "pkg/b.py" in node_ids
        assert all(n["id"].endswith(".py") or "/" in n["id"] for n in graph["nodes"])

    def test_scoring_clean_repo_not_punished_by_low_hygiene(self, tmp_path: Path) -> None:
        (tmp_path / "a.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (tmp_path / "b.py").write_text("from a import add\n\ndef run():\n    return add(1, 2)\n", encoding="utf-8")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_a.py").write_text("from a import add\n\ndef test_add():\n    assert add(1,2) == 3\n", encoding="utf-8")
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)
        from app.scoring.builder import compute_scores
        scores = compute_scores(prof, bundle)
        assert scores.health >= 80
        assert scores.slop <= 20

    def test_agent_workflow_merges_grounded_llm_only_and_confirmations(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import asyncio
        import json as _json
        import app.agents.workflow as wf
        from app.agents.llm_client import get_ollama_status

        (tmp_path / "svc.py").write_text(
            "def helper(x):\n"
            "    return x + 1\n\n"
            "def process(items, n):\n"
            "    result = items[: n + 1]\n"
            "    try:\n"
            "        return result[0]\n"
            "    except Exception:\n"
            "        pass\n\n"
            "def unused_stub():\n"
            "    pass\n",
            encoding="utf-8",
        )
        prof = profile_repository(tmp_path)
        bundle = run_deterministic_analysis(prof)

        class FakeLLM:
            async def acomplete(self, prompt: str):
                class R:
                    text = "{}"
                if "Task 1:" in prompt:
                    # Reject placeholder heuristics, confirm reliability findings.
                    import re as _re
                    refs = _re.findall(r"^(C\d+) \| (\w+) \| ([^|]+)", prompt, _re.M)
                    reviews = []
                    for ref, _sev, rule in refs:
                        rid = rule.strip()
                        if rid.startswith("SLOP-PLACEHOLDER"):
                            reviews.append({"id": ref, "verdict": "reject", "reason": "Intentional protocol hook stub with documented contract."})
                        else:
                            reviews.append({"id": ref, "verdict": "confirm", "reason": "Real issue visible in code."})
                    R.text = _json.dumps({"reviews": reviews})
                elif "Review the following code for" in prompt and "svc.py" in prompt and "slice" not in getattr(self, "_done", ""):
                    self._done = "slice"
                    R.text = _json.dumps({
                        "findings": [{
                            "file_path": "svc.py",
                            "line_start": 5,
                            "category": "reliability",
                            "severity": "medium",
                            "title": "Slice returns n+1 items instead of n",
                            "description": "Slicing items[:n + 1] returns one extra element for n >= 0.",
                            "impact": "Callers receive more records than requested.",
                            "remediation": "Slice items[:n] to return exactly n items.",
                            "confidence": 0.8,
                        }]
                    })
                return R()

        # Ensure reliability and placeholder candidates are in the pool for rejection/confirmation checks.
        from app.agents import workflow as wmod
        orig_prefixes = wmod.REJECTABLE_RULE_PREFIXES
        monkeypatch.setattr(wmod, "REJECTABLE_RULE_PREFIXES", orig_prefixes + ("SLOP-PLACEHOLDER-FUNCTION",))

        # Make sure a SLOP-PLACEHOLDER-FUNCTION candidate exists in findings for rejection testing.
        from app.analyzers.base import RawFinding
        if not any(f.rule_id == "SLOP-PLACEHOLDER-FUNCTION" for f in bundle.findings):
            bundle.findings.append(RawFinding(
                rule_id="SLOP-PLACEHOLDER-FUNCTION",
                category="ai_slop",
                severity="low",
                confidence=0.7,
                title="Placeholder function body",
                description="Function only contains pass.",
                impact="Missing behavior.",
                remediation="Implement body.",
                file_path="svc.py",
                line_start=12,
                line_end=13,
                snippet="def unused_stub():\n    pass",
            ))

        monkeypatch.setattr(wf.settings, "llm_discovery_enabled", True)
        res = asyncio.run(wmod.run_agentic_review(
            prof, bundle, FakeLLM(), {"model": "fake", "provider": "test"}, {"health": 80, "slop": 10}
        ))
        assert res["llm_stats"]["new_llm_count"] >= 1
        llm_only = [f for f in res["findings"] if f.source == "llm_only"]
        assert any(f.file_path == "svc.py" and f.line_start == 5 for f in llm_only)
        assert res["llm_stats"]["rejected_count"] >= 1
        # Every finding has a real repo file and valid line range.
        for f in res["findings"]:
            assert f.file_path in {r for _, r in prof.source_files}
            assert f.line_start >= 1

