"""Repository profiling.

This module collects language, size, manifest, test, and git metadata.
It reads files only. It never runs target project scripts.
"""

from __future__ import annotations

import ast
import configparser
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from app.ingestion.source import collect_source_files


LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
}

PY_PKG_IMPORT_ALIASES = {
    "pyyaml": "yaml", "pillow": "PIL", "beautifulsoup4": "bs4", "scikit-learn": "sklearn",
    "opencv-python": "cv2", "python-dateutil": "dateutil", "python-dotenv": "dotenv",
    "pydantic-settings": "pydantic_settings", "python-multipart": "multipart",
    "psycopg2-binary": "psycopg2", "psycopg": "psycopg", "mysqlclient": "MySQLdb",
    "scikit-image": "skimage", "google-cloud-storage": "google.cloud.storage",
}


def _pkg_name_from_spec(spec: str) -> str:
    """Extract the package name from a dependency specifier."""
    cleaned = spec.split(";", 1)[0].split("[", 1)[0].strip()
    m = re.match(r"^[A-Za-z0-9_.-]+", cleaned)
    return m.group(0) if m else ""


def normalize_pkg_name(name: str) -> str:
    """Normalize package names per PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass
class RepoProfile:
    """Repository profile data."""

    root: Path
    source_files: list[tuple[Path, str]] = field(default_factory=list)
    files_scanned: int = 0
    lines_scanned: int = 0
    code_lines: int = 0
    comment_lines: int = 0
    languages: dict[str, int] = field(default_factory=dict)
    frameworks: list[str] = field(default_factory=list)
    python_deps: set[str] = field(default_factory=set)
    python_import_names: set[str] = field(default_factory=set)
    py_local_modules: set[str] = field(default_factory=set)
    js_deps: set[str] = field(default_factory=set)
    js_dep_roots: dict[str, set[str]] = field(default_factory=dict)
    entry_points: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    tested_files: set[str] = field(default_factory=set)
    coverage_pct: float = 0.0
    ci_present: bool = False
    git_history_available: bool = False
    commit_sha: str | None = None
    file_churn: dict[str, int] = field(default_factory=dict)
    file_owner: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def is_test_path(rel_path: str) -> bool:
    """Return True when a path looks like a test file."""
    p = rel_path.lower()
    name = p.rsplit("/", 1)[-1]
    return (
        p.startswith("tests/") or "/tests/" in p or p.startswith("test/") or "/test/" in p
        or p.startswith("test-d/") or "/test-d/" in p
        or name.startswith("test_") or name.endswith("_test.py") or name.endswith("_test.js")
        or ".test." in name or ".spec." in name or name.endswith("_test.ts")
    )


def is_example_or_doc_path(rel_path: str) -> bool:
    """Return True for documentation, example, and sample directories."""
    p = rel_path.lower()
    return (
        p.startswith(("docs/", "doc/", "examples/", "example/", "samples/", "sample/"))
        or "/docs/" in p or "/examples/" in p or "/example/" in p
    )


def _count_py_comments(lines: list[str]) -> int:
    """Estimate Python comment lines."""
    return sum(1 for line in lines if line.lstrip().startswith("#"))


def _count_c_style_comments(lines: list[str]) -> tuple[int, int]:
    """Count comment lines and code lines for JS/TS-like text."""
    comment_lines = 0
    in_block = False
    code_lines = 0
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        if in_block:
            comment_lines += 1
            if "*/" in s:
                in_block = False
                rest = s.split("*/", 1)[1].strip()
                if rest:
                    code_lines += 1
            continue
        if s.startswith("//"):
            comment_lines += 1
            continue
        if s.startswith("/*"):
            comment_lines += 1
            if "*/" not in s[2:]:
                in_block = True
            continue
        code_lines += 1
        if "//" in s or "/*" in s:
            # Inline trailing comment: count once as mixed comment context.
            pass
    return comment_lines, code_lines


def profile_repository(root: Path, commit_sha: str | None = None) -> RepoProfile:
    """Build a repository profile from disk."""
    profile = RepoProfile(root=root)
    source_files = collect_source_files(root)
    profile.source_files = source_files

    non_test_sources: list[str] = []
    py_local_modules: set[str] = set()

    for full_path, rel in source_files:
        ext = full_path.suffix.lower()
        lang = LANG_BY_EXT.get(ext, "other")
        try:
            text = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        total = len(lines)
        profile.lines_scanned += total
        profile.languages[lang] = profile.languages.get(lang, 0) + 1
        if lang == "python":
            c_lines = _count_py_comments(lines)
            code_l = sum(1 for line in lines if line.strip() and not line.lstrip().startswith("#"))
        else:
            c_lines, code_l = _count_c_style_comments(lines)
        profile.comment_lines += c_lines
        profile.code_lines += code_l

        stem = full_path.stem
        if lang == "python":
            parts = Path(rel).with_suffix("").parts
            if parts[-1] == "__init__":
                mod = ".".join(parts[:-1])
            else:
                mod = ".".join(parts)
            if mod:
                py_local_modules.add(parts[0])
                py_local_modules.add(mod)

        if is_test_path(rel):
            profile.test_files.append(rel)
        else:
            non_test_sources.append(rel)

    profile.files_scanned = len(source_files)

    # Static test coverage estimate: a source module is considered referenced by tests
    # when a test file imports its module name (or clean stem) or references public
    # top-level classes/functions defined in that module. Target code is never executed.
    test_texts: list[str] = []
    test_relpaths = set(profile.test_files)
    for fp, r in source_files:
        if r in test_relpaths:
            try:
                test_texts.append(fp.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    joined_tests = "\n".join(test_texts)
    test_paths_blob = "\n".join(profile.test_files)

    def has_token(text: str, token: str) -> bool:
        if not token:
            return False
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", text) is not None

    generic_stems = {"index", "__init__", "main", "app", "mod", "types", "utils", "helpers", "constants", "__main__"}
    tested: set[str] = set()
    for rel in non_test_sources:
        p = Path(rel)
        stem = p.stem
        stem_clean = stem.lstrip("_") or stem
        covered = False
        if stem_clean.lower() not in generic_stems and len(stem_clean) >= 3:
            if has_token(joined_tests, stem_clean):
                covered = True
            # Test path layout match (e.g. tests/client/test_client.py covers httpx/_client.py).
            if not covered and re.search(rf"(?:^|/)(?:test_)?{re.escape(stem_clean)}(?:\.[^/]*)?(?:/|$)", test_paths_blob, re.I):
                covered = True
        elif stem in ("__init__", "index"):
            pkg_name = p.parent.name
            if pkg_name and pkg_name not in ("src", "lib", ".") and has_token(joined_tests, pkg_name):
                covered = True

        # Public top-level symbol references in tests (e.g. `from httpx import Request`).
        if not covered and test_texts:
            symbols: set[str] = set()
            try:
                text = ""
                for fp, r in source_files:
                    if r == rel:
                        text = fp.read_text(encoding="utf-8", errors="replace")
                        break
                if rel.endswith(".py") and text:
                    tree = ast.parse(text)
                    for node in tree.body:
                        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                            if not node.name.startswith("_") and len(node.name) >= 4:
                                symbols.add(node.name)
                elif not rel.endswith(".py") and text:
                    for m in re.finditer(r"\bexport\s+(?:default\s+)?(?:async\s+)?(?:function|class|const)\s+([A-Za-z_$][\w$]*)", text):
                        nm = m.group(1)
                        if len(nm) >= 4:
                            symbols.add(nm)
            except (SyntaxError, ValueError):
                symbols = set()
            for sym in symbols:
                if has_token(joined_tests, sym):
                    covered = True
                    break
        if covered:
            tested.add(rel)
    profile.tested_files = tested
    profile.coverage_pct = round(100.0 * len(tested) / len(non_test_sources), 1) if non_test_sources else 0.0
    if not profile.test_files:
        profile.notes.append("No test files were found. Test coverage estimate is 0%.")
    else:
        profile.notes.append(
            f"Coverage {profile.coverage_pct}% is a static module-reference estimate. "
            "Target code and tests are never executed."
        )

    # Manifests: package.json (all up to depth 3 for monorepos), Python deps.
    js_dep_names: set[str] = set()
    dep_roots: dict[str, set[str]] = {}
    for pkg_json in sorted(root.rglob("package.json")):
        rel_pj = pkg_json.relative_to(root).as_posix()
        if "node_modules" in rel_pj or rel_pj.count("/") > 3:
            continue
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
        except (ValueError, OSError):
            continue
        if not isinstance(data, dict):
            continue
        deps: set[str] = set()
        for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            val = data.get(key)
            if isinstance(val, dict):
                deps.update(val.keys())
        for dep in deps:
            js_dep_names.add(dep)
            dep_roots.setdefault(dep, set()).add(pkg_json.parent.relative_to(root).as_posix())
        # A package may import its own published name (self-referencing package imports).
        self_name = data.get("name")
        if isinstance(self_name, str) and self_name.strip():
            js_dep_names.add(self_name.strip())
    profile.js_deps = js_dep_names

    framework_map = {
        "react": "React", "next": "Next.js", "vue": "Vue", "svelte": "Svelte", "@angular/core": "Angular",
        "express": "Express", "fastify": "Fastify", "koa": "Koa", "@nestjs/core": "NestJS",
        "hono": "Hono", "prisma": "Prisma", "@prisma/client": "Prisma", "vite": "Vite",
        "tailwindcss": "Tailwind CSS", "zod": "Zod", "jest": "Jest", "vitest": "Vitest", "playwright": "Playwright",
    }
    for dep_name, label in framework_map.items():
        if dep_name in js_dep_names:
            profile.frameworks.append(label)

    py_dep_specs: list[str] = []

    def add_req_line(raw_line: str) -> None:
        line = raw_line.strip()
        if line and not line.startswith(("#", "-", "http://", "https://", "git+")):
            # Ignore inline comments after requirements.
            line = line.split(" #", 1)[0].strip()
            name = _pkg_name_from_spec(line)
            if name and name.lower() not in ("python",):
                py_dep_specs.append(name)

    # requirements*.txt, requirements/*.txt, docs/requirements*.txt, and *.in files.
    req_candidates: set[Path] = set(root.glob("*requirements*.txt")) | set(root.glob("*requirements*.in"))
    req_candidates |= set(root.glob("requirements/**/*.txt")) | set(root.glob("requirements/**/*.in"))
    req_candidates |= set(root.glob("docs/requirements*.txt")) | set(root.glob("docs/*requirements*.txt"))
    for rf in sorted(req_candidates):
        if not rf.is_file():
            continue
        try:
            if len(rf.relative_to(root).parts) > 3:
                continue
            for line in rf.read_text(encoding="utf-8", errors="replace").splitlines():
                add_req_line(line)
        except OSError:
            continue

    for pyproject in root.rglob("pyproject.toml"):
        rel_parts = pyproject.relative_to(root).parts
        if "node_modules" in rel_parts or len(rel_parts) > 4:
            continue
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8", errors="replace"))
        except (tomllib.TOMLDecodeError, OSError):
            continue
        if not isinstance(data, dict):
            continue
        proj = data.get("project", {}) if isinstance(data.get("project"), dict) else {}
        for spec in proj.get("dependencies", []) or []:
            name = _pkg_name_from_spec(str(spec))
            if name:
                py_dep_specs.append(name)
        for group in (proj.get("optional-dependencies", {}) or {}).values():
            if isinstance(group, list):
                for spec in group:
                    name = _pkg_name_from_spec(str(spec))
                    if name:
                        py_dep_specs.append(name)

        # PEP 735 dependency groups (uv / pip --group standard, e.g. dev, tests, docs).
        dep_groups = data.get("dependency-groups", {}) or {}
        if isinstance(dep_groups, dict):
            seen_groups: set[str] = set()

            def collect_group(group_name: str) -> None:
                if group_name in seen_groups:
                    return
                seen_groups.add(group_name)
                items = dep_groups.get(group_name)
                if not isinstance(items, list):
                    return
                for item in items:
                    if isinstance(item, str):
                        pkg = _pkg_name_from_spec(item)
                        if pkg:
                            py_dep_specs.append(pkg)
                    elif isinstance(item, dict) and isinstance(item.get("include-group"), str):
                        collect_group(item["include-group"])

            for gname in dep_groups:
                collect_group(str(gname))

        tool = data.get("tool", {}) if isinstance(data.get("tool"), dict) else {}
        poetry = tool.get("poetry", {}) if isinstance(tool.get("poetry"), dict) else {}
        for section in ("dependencies", "dev-dependencies", "group"):
            sec_val = poetry.get(section, {})
            if section == "group" and isinstance(sec_val, dict):
                for grp in sec_val.values():
                    for k in (grp.get("dependencies", {}) or {}).keys() if isinstance(grp, dict) else []:
                        if k != "python":
                            py_dep_specs.append(k)
            elif isinstance(sec_val, dict):
                for k in sec_val.keys():
                    if k != "python":
                        py_dep_specs.append(k)

        # uv and PDM legacy dev-dependency lists.
        uv_sec = tool.get("uv", {}) if isinstance(tool.get("uv"), dict) else {}
        for spec in uv_sec.get("dev-dependencies", []) or []:
            if isinstance(spec, str):
                name = _pkg_name_from_spec(spec)
                if name:
                    py_dep_specs.append(name)
        pdm_sec = tool.get("pdm", {}) if isinstance(tool.get("pdm"), dict) else {}
        for dev_group in (pdm_sec.get("dev-dependencies", {}) or {}).values():
            for spec in dev_group if isinstance(dev_group, list) else []:
                if isinstance(spec, str):
                    name = _pkg_name_from_spec(spec)
                    if name:
                        py_dep_specs.append(name)

    # tox.ini environments declare test dependencies (deps = ...).
    for ini_name in ("tox.ini", "setup.cfg"):
        ini_path = root / ini_name
        if ini_path.is_file():
            parser = configparser.ConfigParser(interpolation=None)
            try:
                parser.read(ini_path, encoding="utf-8")
            except (configparser.Error, OSError):
                parser = None
            if parser is not None:
                for section in parser.sections():
                    if section.startswith(("testenv", "env", "options")) or section == "options":
                        deps_raw = parser.get(section, "deps", fallback="")
                        for line in deps_raw.splitlines():
                            add_req_line(line)
                        inst_raw = parser.get(section, "install_requires", fallback="")
                        for line in inst_raw.splitlines():
                            add_req_line(line)
                    if section == "options.extras_require" or section.startswith("options.extras_require"):
                        for _, val in parser.items(section):
                            for line in val.splitlines():
                                add_req_line(line)

    # setup.py: statically parse setup(...) keyword lists via AST (never executed).
    setup_py = root / "setup.py"
    if setup_py.is_file():
        try:
            tree = ast.parse(setup_py.read_text(encoding="utf-8", errors="replace"))
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call):
                    continue
                fn_name = call.func.id if isinstance(call.func, ast.Name) else (call.func.attr if isinstance(call.func, ast.Attribute) else "")
                if fn_name != "setup":
                    continue
                for kw in call.keywords:
                    if kw.arg in ("install_requires", "tests_require", "extras_require"):
                        for sub in ast.walk(kw.value):
                            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and len(sub.value) < 200:
                                add_req_line(sub.value)
        except (SyntaxError, OSError):
            pass

    for name in py_dep_specs:
        norm = normalize_pkg_name(name)
        profile.python_deps.add(norm)
        imp_name = PY_PKG_IMPORT_ALIASES.get(norm, name.replace("-", "_"))
        profile.python_import_names.add(imp_name.split(".")[0].lower())
        profile.python_import_names.add(name.replace("-", "_").lower())

    py_framework_map = {
        "fastapi": "FastAPI", "django": "Django", "flask": "Flask", "starlette": "Starlette",
        "sqlalchemy": "SQLAlchemy", "pydantic": "Pydantic", "celery": "Celery", "httpx": "HTTPX",
        "requests": "Requests", "click": "Click", "typer": "Typer",
    }
    for dep_name, label in py_framework_map.items():
        if dep_name in profile.python_deps and label not in profile.frameworks:
            profile.frameworks.append(label)

    entry_names = {
        "main.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "server.py", "cli.py",
        "index.ts", "index.js", "main.ts", "main.js", "server.ts", "app.ts", "__main__.py",
    }
    profile.entry_points = sorted(
        rel for _, rel in source_files
        if Path(rel).name in entry_names and rel.count("/") <= 3
    )[:20]

    profile.ci_present = (
        (root / ".gitlab-ci.yml").exists()
        or any(root.glob(".github/workflows/*.yml"))
        or any(root.glob(".github/workflows/*.yaml"))
    )

    # Git history: commit SHA, churn per file, and primary author per file.
    git_dir = root / ".git"
    if git_dir.exists():
        profile.git_history_available = True
        try:
            if not commit_sha:
                sha_proc = subprocess.run(
                    ["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True, text=True, timeout=10
                )
                commit_sha = sha_proc.stdout.strip() if sha_proc.returncode == 0 else None
            log_proc = subprocess.run(
                ["git", "log", "-n", "100", "--numstat", "--format=@@%an"],
                cwd=str(root), capture_output=True, text=True, timeout=30,
            )
            churn: dict[str, int] = {}
            authors: dict[str, dict[str, int]] = {}
            current_author = "unknown"
            for line in log_proc.stdout.splitlines():
                if line.startswith("@@"):
                    current_author = line[2:].strip() or "unknown"
                    continue
                parts = line.split("\t")
                if len(parts) == 3 and parts[0].isdigit():
                    rel_f = parts[2].strip()
                    churn[rel_f] = churn.get(rel_f, 0) + 1
                    a_map = authors.setdefault(rel_f, {})
                    a_map[current_author] = a_map.get(current_author, 0) + 1
            profile.file_churn = churn
            profile.file_owner = {
                f: max(a_map.items(), key=lambda kv: kv[1])[0] for f, a_map in authors.items() if a_map
            }
        except (OSError, subprocess.SubprocessError):
            profile.notes.append("Git log could not be read. Churn metrics use 0.")
    else:
        profile.notes.append("Git history is unavailable (ZIP upload). File churn values are 0.")

    profile.commit_sha = commit_sha
    profile.py_local_modules = py_local_modules
    return profile
