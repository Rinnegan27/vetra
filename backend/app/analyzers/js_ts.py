"""JavaScript and TypeScript analyzer.

This module uses tree-sitter to parse JS/TS/JSX/TSX without executing project code.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path, PurePosixPath

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from app.analyzers.base import RawFinding, snippet_from_lines
from app.analyzers.paths import package_root_of, resolve_js_relative
from app.ingestion.profile import RepoProfile, is_test_path


JS_LANG = Language(tree_sitter_javascript.language())
TS_LANG = Language(tree_sitter_typescript.language_typescript())
TSX_LANG = Language(tree_sitter_typescript.language_tsx())

NODE_BUILTINS = {
    "assert", "assert/strict", "async_hooks", "buffer", "child_process", "cluster", "console",
    "constants", "crypto", "dgram", "diagnostics_channel", "dns", "dns/promises", "domain",
    "events", "fs", "fs/promises", "http", "http2", "https", "inspector", "module", "net", "os",
    "path", "path/posix", "path/win32", "perf_hooks", "process", "punycode", "querystring",
    "readline", "readline/promises", "repl", "stream", "stream/consumers", "stream/promises",
    "stream/web", "string_decoder", "sys", "timers", "timers/promises", "tls", "trace_events",
    "tty", "url", "util", "util/types", "v8", "vm", "wasi", "worker_threads", "zlib", "test",
}

FUNC_NODE_TYPES = {
    "function_declaration", "function_expression", "arrow_function",
    "generator_function_declaration", "generator_function", "method_definition",
}

BRANCH_NODE_TYPES = {
    "if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
    "switch_case", "switch_default", "catch_clause", "ternary_expression",
}

REDUNDANT_PREFIXES = (
    "// initialize", "// set the", "// loop through", "// iterate", "// return",
    "// call the", "// call function", "// create a", "// define a", "// check if",
    "// import ", "// this function", "# initialize",
)


def _lang_for(rel: str) -> Language:
    """Select the grammar for a file path."""
    suffix = PurePosixPath(rel).suffix.lower()
    if suffix == ".tsx":
        return TSX_LANG
    if suffix in (".ts", ".mts", ".cts"):
        return TS_LANG
    return JS_LANG


def _node_text(node: Node, source: bytes) -> str:
    """Decode node text as UTF-8."""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _walk(node: Node):
    """Yield node and all descendants."""
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(reversed(cur.named_children))


def _function_name(node: Node, source: bytes) -> str:
    """Return a readable function name for a function AST node."""
    if node.type == "method_definition":
        prop = node.child_by_field_name("name")
        if prop:
            return _node_text(prop, source)
    name = node.child_by_field_name("name")
    if name:
        return _node_text(name, source)
    parent = node.parent
    if parent and parent.type == "variable_declarator":
        nm = parent.child_by_field_name("name")
        if nm:
            return _node_text(nm, source)
    if parent and parent.type == "pair":
        key = parent.child_by_field_name("key")
        if key:
            return _node_text(key, source)
    return "<anonymous>"


def _complexity_of_func(node: Node) -> int:
    """Compute cyclomatic complexity for one function without nested functions."""
    score = 1
    stack = list(node.named_children)
    while stack:
        cur = stack.pop()
        if cur.type in FUNC_NODE_TYPES:
            continue  # Do not count complexity of inner functions.
        if cur.type in BRANCH_NODE_TYPES:
            score += 1
        elif cur.type == "binary_expression":
            op = cur.child_by_field_name("operator")
            if op and op.type in ("&&", "||", "??"):
                score += 1
        stack.extend(cur.named_children)
    return score


def _is_stub_body(body_text: str) -> str | None:
    """Detect placeholder bodies in JS/TS functions."""
    cleaned = " ".join(
        ln.strip() for ln in body_text.splitlines() if not ln.strip().startswith(("//", "*", "/*"))
    ).strip()
    inner = cleaned
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1].strip()
    compact = " ".join(inner.split())
    low = compact.lower()
    if compact in ("", ";"):
        return "empty body"
    if compact in ("return null;", "return null", "return undefined;", "return undefined"):
        return "returns only null/undefined"
    if compact in ("return {};", "return {}", "return [];", "return []") and ("todo" in low or "implement" in low or "stub" in low):
        return "returns an empty literal placeholder"
    if "not implemented" in low and compact.startswith("throw "):
        return "throws 'Not implemented'"
    if ("todo" in low or "implement this" in low or "placeholder" in low or "your code here" in low) and len(compact) < 90 and compact.startswith(("return", "//")):
        if "todo" in low and (compact.startswith("return null") or compact.startswith("return {") or compact.startswith("return [") or compact.startswith("return;")):
            return "TODO placeholder implementation"
    return None


def _strip_jsonc(raw: str) -> str:
    """Strip JSONC comments and trailing commas outside string literals."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_str = False
    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "*":
            end = raw.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        out.append(ch)
        i += 1

    cleaned = "".join(out)
    out2: list[str] = []
    i = 0
    n = len(cleaned)
    in_str = False
    while i < n:
        ch = cleaned[i]
        if in_str:
            out2.append(ch)
            if ch == "\\" and i + 1 < n:
                out2.append(cleaned[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out2.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] in "}]":
                i += 1
                continue
        out2.append(ch)
        i += 1
    return "".join(out2)


def _read_tsconfig_with_extends(path: Path, seen: set[Path] | None = None) -> dict:
    """Read a JSONC tsconfig and merge local relative 'extends' base configs."""
    seen = set() if seen is None else seen
    resolved = path.resolve()
    if resolved in seen or not path.is_file():
        return {}
    seen.add(resolved)
    try:
        data = json.loads(_strip_jsonc(path.read_text(encoding="utf-8", errors="replace")))
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}

    merged: dict = {}
    ext = data.get("extends")
    ext_candidates = [ext] if isinstance(ext, str) else (ext if isinstance(ext, list) else [])
    for item in ext_candidates:
        if not isinstance(item, str) or not item.startswith("."):
            continue
        base_path = (path.parent / item).resolve()
        if base_path.is_dir():
            base_path = base_path / "tsconfig.json"
        elif base_path.suffix == "":
            base_path = base_path.with_suffix(".json")
        base_data = _read_tsconfig_with_extends(base_path, seen)
        base_co = base_data.get("compilerOptions") or {}
        merged_co = dict(merged.get("compilerOptions") or {})
        for k, v in base_co.items():
            if k == "paths" and isinstance(v, dict):
                merged_paths = dict(merged_co.get("paths") or {})
                merged_paths.update(v)
                merged_co["paths"] = merged_paths
            else:
                merged_co.setdefault(k, v)
        merged["compilerOptions"] = merged_co

    co = data.get("compilerOptions")
    if isinstance(co, dict):
        merged_co = dict(merged.get("compilerOptions") or {})
        for k, v in co.items():
            if k == "paths" and isinstance(v, dict):
                merged_paths = dict(merged_co.get("paths") or {})
                merged_paths.update(v)
                merged_co["paths"] = merged_paths
            else:
                merged_co[k] = v
        merged["compilerOptions"] = merged_co
    return merged


_SKIP_TS_DIRS = {"node_modules", ".git", ".next", "dist", "build", "coverage", ".turbo", ".cache"}


def _load_ts_aliases(root: Path) -> list[str]:
    """Load path alias prefixes from root and nested tsconfig.json / jsconfig.json files."""
    prefixes: set[str] = set()
    candidates: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_TS_DIRS and not d.startswith("."))
        depth = Path(dirpath).relative_to(root).parts
        if len(depth) >= 4:
            dirnames[:] = []
        for name in ("tsconfig.json", "jsconfig.json"):
            if name in filenames:
                candidates.append(Path(dirpath) / name)
        if len(candidates) >= 40:
            break

    for p in sorted(set(candidates)):
        data = _read_tsconfig_with_extends(p)
        co = data.get("compilerOptions") or {}
        if not isinstance(co, dict):
            continue
        paths = co.get("paths") or {}
        if isinstance(paths, dict):
            for key in paths.keys():
                if isinstance(key, str) and key:
                    prefixes.add(key)
        base_url = co.get("baseUrl")
        if base_url in (".", "./", "src", "./src"):
            prefixes.add("__baseUrl__")
    return sorted(prefixes)


def _matches_ts_alias(spec: str, alias_key: str) -> bool:
    """Return True when a module specifier matches a tsconfig paths key."""
    if "*" in alias_key:
        return spec.startswith(alias_key.split("*", 1)[0])
    return spec == alias_key or spec.startswith(alias_key + "/")


def _load_workspace_packages(root: Path) -> set[str]:
    """Collect local package names in monorepo workspaces."""
    names: set[str] = set()
    for p in root.rglob("package.json"):
        rel_parts = p.relative_to(root).parts
        if "node_modules" in rel_parts or len(rel_parts) > 4:
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        except (ValueError, OSError):
            continue
        if isinstance(data, dict) and isinstance(data.get("name"), str) and rel_parts != ("package.json",):
            names.add(data["name"])
    return names


def scan_js_ts(profile: RepoProfile) -> tuple[list[RawFinding], list[tuple[str, str]], dict[str, float], dict[str, int]]:
    """Run JS/TS static checks.

    Returns (findings, import_edges, avg_complexity_by_file, max_cc_by_file).
    """
    findings: list[RawFinding] = []
    edges: list[tuple[str, str]] = []
    avg_cc: dict[str, float] = {}
    max_cc: dict[str, int] = {}

    file_set = {rel for _, rel in profile.source_files}
    raw_ts_aliases = _load_ts_aliases(profile.root)
    base_url_active = "__baseUrl__" in raw_ts_aliases
    ts_aliases = [a for a in raw_ts_aliases if a != "__baseUrl__"]
    workspace_pkgs = _load_workspace_packages(profile.root)
    decl_pkgs = profile.js_deps

    for full_path, rel in profile.source_files:
        if full_path.suffix.lower() not in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"):
            continue
        try:
            source = full_path.read_bytes()
        except OSError:
            continue
        src_bytes = source
        lines = source.decode("utf-8", errors="replace").splitlines()
        is_test = is_test_path(rel)
        is_decl = rel.endswith(".d.ts")
        parser = Parser(_lang_for(rel))
        tree = parser.parse(src_bytes)
        root_node = tree.root_node

        imported_locals: dict[str, tuple[int, str]] = {}

        for node in _walk(root_node):
            # Imports and exports from modules.
            if node.type in ("import_statement", "export_statement"):
                src_node = None
                for ch in node.named_children:
                    if ch.type == "string":
                        src_node = ch
                        break
                    if ch.type == "export_clause" and src_node is None:
                        continue
                if node.type == "export_statement" and src_node is None:
                    # Re-export with `from`: tree-sitter puts string at end.
                    strings = [ch for ch in node.named_children if ch.type == "string"]
                    src_node = strings[0] if strings else None
                if src_node is not None:
                    spec = _node_text(src_node, source).strip("'\"`")
                    stmt_head = source[node.start_byte : min(node.end_byte, node.start_byte + 200)].decode("utf-8", errors="replace")
                    is_type_only_stmt = bool(re.match(r"\s*(?:import|export)\s+type\b", stmt_head))
                    if not is_type_only_stmt and re.match(r"\s*import\s*\{", stmt_head) and "}" in stmt_head:
                        inner = stmt_head.split("{", 1)[1].split("}", 1)[0]
                        specs = [s.strip() for s in inner.split(",") if s.strip()]
                        if specs and all(s == "type" or s.startswith("type ") for s in specs):
                            is_type_only_stmt = True
                    if node.type == "import_statement":
                        for sub in _walk(node):
                            if sub.type in ("identifier", "shorthand_property_identifier_pattern") and sub.parent and sub.parent.type != "string":
                                if sub.parent.type in ("import_specifier", "namespace_import", "import_clause"):
                                    # Identifier inside import_clause identifier is default import.
                                    imported_locals[_node_text(sub, source)] = (node.start_point[0] + 1, _node_text(node, source)[:160])
                            if sub.type == "import_clause" and sub.named_children and sub.named_children[0].type == "identifier":
                                nm = _node_text(sub.named_children[0], source)
                                imported_locals[nm] = (node.start_point[0] + 1, _node_text(node, source)[:160])

                    if spec.startswith("."):
                        if not is_type_only_stmt:
                            # Type-only imports are erased at compile time: exclude them from runtime
                            # dependency edges so type references do not create false import cycles.
                            target = resolve_js_relative(rel, spec, file_set)
                            if target and target != rel:
                                edges.append((rel, target))
                    else:
                        pkg_root = package_root_of(spec)
                        clean_root = pkg_root[5:] if pkg_root.startswith("node:") else pkg_root
                        is_builtin = pkg_root.startswith("node:") or clean_root in NODE_BUILTINS
                        is_alias = any(_matches_ts_alias(spec, a) for a in ts_aliases)
                        is_workspace = pkg_root in workspace_pkgs or spec in workspace_pkgs
                        # Next.js / CSS / asset imports or known tsconfig baseUrl dirs.
                        is_asset = spec.endswith((".css", ".scss", ".svg", ".png", ".jpg", ".json")) or spec.startswith(("styles/", "public/"))
                        is_base_url_local = base_url_active and (spec.split("/")[0] in {p.split("/")[0] for p in file_set if "/" in p} or f"src/{spec}" in file_set or any(f.startswith(f"src/{spec}/") or f.startswith(f"src/{spec}.") for f in file_set))
                        is_declared = pkg_root in decl_pkgs or clean_root in decl_pkgs
                        is_type_only = is_type_only_stmt
                        # Type-only imports can be satisfied by @types/<pkg> declarations.
                        if is_type_only and not is_declared:
                            unscoped = pkg_root.lstrip("@")
                            types_pkg = f"@types/{pkg_root.replace('/', '__') if pkg_root.startswith('@') else pkg_root}" if pkg_root.startswith("@") else f"@types/{unscoped}"
                            if types_pkg in decl_pkgs or f"@types/{unscoped.replace('/', '__')}" in decl_pkgs:
                                is_declared = True

                        if not (is_builtin or is_alias or is_workspace or is_asset or is_base_url_local or is_declared) and not is_decl:
                            # Ignore path-like imports that resolve to a local directory prefix in the repo.
                            looks_local_dir = any(f.startswith(f"{spec}/") or f"/{spec}/" in f for f in file_set)
                            if not looks_local_dir:
                                findings.append(
                                    RawFinding(
                                        rule_id="SLOP-UNDECLARED-IMPORT",
                                        category="ai_slop",
                                        severity="low" if (is_test or is_type_only) else "medium",
                                        confidence=0.55 if (is_test or is_type_only) else 0.78,
                                        title=f"Package '{pkg_root}' is imported but not in package.json",
                                        description=f"Module '{spec}' is imported, but package '{pkg_root}' is not listed in dependencies or devDependencies.",
                                        impact="Missing dependencies break builds and clean installs, a common symptom of AI-invented packages.",
                                        remediation=f"Add '{pkg_root}' to package.json if it is a real package, or fix/remove the import if the package name was invented.",
                                        file_path=rel,
                                        line_start=node.start_point[0] + 1,
                                        line_end=min(node.end_point[0] + 1, node.start_point[0] + 4),
                                        snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 3), 3),
                                        slop_signal=not (is_test or is_type_only),
                                    )
                                )

            # Unsafe TypeScript casts.
            if node.type == "as_expression" and not is_decl:
                txt = _node_text(node, source)
                if txt.replace(" ", "").endswith("asany") or txt.rstrip().endswith("as any"):
                    findings.append(
                        RawFinding(
                            rule_id="SLOP-AS-ANY",
                            category="ai_slop",
                            severity="low",
                            confidence=0.65,
                            title="Unsafe 'as any' type assertion",
                            description="An 'as any' cast disables type checking for the expression and everything it flows into.",
                            impact="Type errors that the compiler would catch reach runtime. LLMs frequently add 'as any' to silence type errors.",
                            remediation="Give the value a precise type or type guard instead of casting to any.",
                            file_path=rel,
                            line_start=node.start_point[0] + 1,
                            line_end=min(node.end_point[0] + 1, node.start_point[0] + 2),
                            snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 2), 2),
                            slop_signal=False,
                        )
                    )
            if node.type == "as_expression" and not is_decl:
                txt_norm = " ".join(_node_text(node, source).split())
                if "as unknown as" in txt_norm:
                    findings.append(
                        RawFinding(
                            rule_id="SLOP-DOUBLE-ASSERTION",
                            category="ai_slop",
                            severity="low",
                            confidence=0.72,
                            title="Double type assertion ('as unknown as ...')",
                            description=f"The code forces a type conversion through unknown: {txt_norm[:90]}.",
                            impact="Double assertions bypass TypeScript structural safety completely and mask mismatched interfaces.",
                            remediation="Fix the underlying type mismatch or convert with explicit validation (for example a Zod schema).",
                            file_path=rel,
                            line_start=node.start_point[0] + 1,
                            line_end=min(node.end_point[0] + 1, node.start_point[0] + 2),
                            snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 2), 2),
                            slop_signal=False,
                        )
                    )

            # Function complexity, length, stubs.
            if node.type in FUNC_NODE_TYPES:
                body = node.child_by_field_name("body")
                if body is None:
                    continue
                fname = _function_name(node, source)
                # Skip tiny callback bodies for complexity, but check stubs for named functions.
                cc = _complexity_of_func(node)
                length = node.end_point[0] - node.start_point[0] + 1
                max_cc[rel] = max(max_cc.get(rel, 0), cc)
                if body.type == "statement_block":
                    cur_avg = avg_cc.get(rel, 0.0)
                    # Store running sum via separate dict key.
                    prev_sum, prev_n = _FUNC_SUMS.get(rel, (0, 0))
                    _FUNC_SUMS[rel] = (prev_sum + cc, prev_n + 1)

                    if length > 150 and not is_test:
                        findings.append(
                            RawFinding(
                                rule_id="MAINT-LONG-FUNCTION",
                                category="maintainability",
                                severity="medium" if length > 250 else "low",
                                confidence=0.94,
                                title=f"Long function '{fname}' ({length} lines)",
                                description=f"Function '{fname}' spans {length} lines with cyclomatic complexity {cc}.",
                                impact="Long functions mix many concerns and are difficult to test and modify safely.",
                                remediation="Extract cohesive steps into named helper functions.",
                                file_path=rel,
                                line_start=node.start_point[0] + 1,
                                line_end=node.end_point[0] + 1,
                                snippet=snippet_from_lines(lines, node.start_point[0] + 1, node.start_point[0] + 10, 10),
                            )
                        )
                    # Stub check only on named functions, methods, or top-level const functions.
                    if fname != "<anonymous>" and not is_test and not is_decl and not node.parent.type == "pair":
                        # Skip no-op lifecycle/event handlers? Only flag when body is trivially empty or explicit stub.
                        stub_reason = _is_stub_body(_node_text(body, source))
                        if stub_reason and (stub_reason != "empty body" or length <= 3 and ("handle" in fname.lower() or "todo" in _node_text(node, source).lower() or fname[0].islower())):
                            # Empty handler without TODO is common in UI; require explicit stub signal for empty body unless name is load/fetch/process.
                            meaningful_name = any(w in fname.lower() for w in ("handle", "fetch", "load", "save", "process", "compute", "validate", "submit", "send", "update", "create", "delete", "get", "set"))
                            if stub_reason != "empty body" or (meaningful_name and length <= 3):
                                findings.append(
                                    RawFinding(
                                        rule_id="SLOP-PLACEHOLDER-FUNCTION",
                                        category="ai_slop",
                                        severity="low",
                                        confidence=0.72 if stub_reason != "empty body" else 0.62,
                                        title=f"Placeholder implementation in '{fname}'",
                                        description=f"Function '{fname}' appears unfinished: {stub_reason}.",
                                        impact="Callers get empty or null results instead of the behavior the function name implies.",
                                        remediation="Implement the function logic or remove dead handlers and placeholders.",
                                        file_path=rel,
                                        line_start=node.start_point[0] + 1,
                                        line_end=node.end_point[0] + 1,
                                        snippet=snippet_from_lines(lines, node.start_point[0] + 1, node.end_point[0] + 1, 8),
                                        slop_signal=True,
                                    )
                                )

            # Swallowed exceptions in catch blocks.
            if node.type == "catch_clause":
                block = node.child_by_field_name("body")
                if block is not None and block.type == "statement_block":
                    stmts = [c for c in block.named_children if c.type not in ("comment",)]
                    param_name = ""
                    for ch in node.named_children:
                        if ch.type == "identifier":
                            param_name = _node_text(ch, source)
                    if not stmts:
                        findings.append(
                            RawFinding(
                                rule_id="REL-EMPTY-CATCH",
                                category="reliability",
                                severity="medium" if not is_test else "low",
                                confidence=0.85,
                                title="Empty catch block swallows errors",
                                description="The catch block has no statements. Errors are discarded without logging or recovery.",
                                impact="Runtime failures become silent. Broken requests, writes, or state updates look like success.",
                                remediation="Log the caught error and handle or rethrow it. Remove the try/catch if errors should propagate.",
                                file_path=rel,
                                line_start=node.start_point[0] + 1,
                                line_end=node.end_point[0] + 1,
                                snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 4), 4),
                                slop_signal=False,
                            )
                        )
                    elif len(stmts) == 1 and param_name and _node_text(stmts[0], source).strip() in (f"return {param_name};", f"return null;", f"return [];"):
                        # Low-value catch returning null on unknown error is common slop.
                        txt = _node_text(stmts[0], source).strip()
                        if txt in ("return null;", "return [];"):
                            findings.append(
                                RawFinding(
                                    rule_id="REL-CATCH-NULL",
                                    category="reliability",
                                    severity="low",
                                    confidence=0.78,
                                    title="Catch block swallows error and returns empty value",
                                    description=f"The catch block only executes '{txt}' without logging the error.",
                                    impact="Callers cannot distinguish an empty result from a failed operation.",
                                    remediation="Log the error and return a typed error result or throw a domain-specific error.",
                                    file_path=rel,
                                    line_start=node.start_point[0] + 1,
                                    line_end=node.end_point[0] + 1,
                                    snippet=snippet_from_lines(lines, node.start_point[0] + 1, node.end_point[0] + 1, 4),
                                    slop_signal=True,
                                )
                            )

            # Dangerous calls.
            if node.type == "call_expression":
                fn = node.child_by_field_name("function")
                fn_name = _node_text(fn, source) if fn else ""
                is_dangerous = (
                    fn_name in ("eval", "execSync", "child_process.exec", "child_process.execSync")
                    or fn_name.endswith(".execSync")
                )
                if is_dangerous:
                    findings.append(
                        RawFinding(
                            rule_id="SEC-DANGEROUS-EXEC",
                            category="security",
                            severity="high" if not is_test else "low",
                            confidence=0.88,
                            title=f"Dangerous execution call '{fn_name}'",
                            description=f"The code calls '{fn_name}()', which runs code or shell commands from strings.",
                            impact="Untrusted input passed to this call enables command injection or arbitrary code execution.",
                            remediation="Use execFile/spawn with an argument array and no shell, and validate all inputs.",
                            file_path=rel,
                            line_start=node.start_point[0] + 1,
                            line_end=min(node.end_point[0] + 1, node.start_point[0] + 3),
                            snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 3), 3),
                        )
                    )

            # Fake tests in JS/TS.
            if node.type == "call_expression" and is_test:
                fn = node.child_by_field_name("function")
                fn_name = _node_text(fn, source) if fn else ""
                if fn_name in ("it", "test", "it.only", "test.only", "test.serial", "test.skip"):
                    args = node.child_by_field_name("arguments")
                    if args:
                        callbacks = [c for c in args.named_children if c.type in FUNC_NODE_TYPES]
                        if callbacks:
                            cb = callbacks[0]
                            body = cb.child_by_field_name("body")
                            btext = _node_text(body, source) if body else ""
                            # Assertion parameter name for AVA / tape style callbacks (e.g. `async t =>`).
                            param_names: set[str] = set()
                            pfield = cb.child_by_field_name("parameter")
                            if pfield is not None:
                                pname = _node_text(pfield, source)
                                if re.match(r"^[A-Za-z_$][\w$]*$", pname):
                                    param_names.add(pname)
                            pfield2 = cb.child_by_field_name("parameters")
                            if pfield2 is not None:
                                for id_node in pfield2.named_children:
                                    if id_node.type == "identifier":
                                        param_names.add(_node_text(id_node, source))

                            has_expect = any(
                                k in btext
                                for k in (
                                    "expect(", "assert", "should(", ".toBe", ".toEqual", ".toStrictEqual",
                                    ".toThrow", ".toMatch", ".toContain", ".rejects", ".resolves", ".should",
                                )
                            )
                            ava_assert_methods = (
                                "is", "deepEqual", "not", "notDeepEqual", "true", "false", "truthy", "falsy",
                                "throws", "throwsAsync", "notThrows", "notThrowsAsync", "pass", "fail",
                                "regex", "notRegex", "like", "snapshot", "ifError",
                            )
                            for pname in param_names:
                                pat = rf"\b{re.escape(pname)}\.({'|'.join(ava_assert_methods)})\s*\("
                                if re.search(pat, btext):
                                    has_expect = True
                                    break
                            if not has_expect and re.search(r"\b(?:assert|expect|verify)[A-Za-z0-9_]*\s*\(", btext):
                                has_expect = True
                            # Snapshot calls such as `snapshot(...)`, `matchSnapshot(...)`, `toMatchSnapshot()` or sinon `.calledOnce`.
                            if not has_expect and re.search(r"\b(?:snapshot|toMatchSnapshot|toMatchInlineSnapshot)\b|\.called\w*\b", btext):
                                has_expect = True

                            compact = " ".join(btext.split())
                            nospace = compact.replace(" ", "")
                            if "expect(true).toBe(true)" in nospace or "expect(1).toBe(1)" in nospace or compact in ("{}",):
                                findings.append(
                                    RawFinding(
                                        rule_id="SLOP-TRIVIAL-TEST",
                                        category="ai_slop",
                                        severity="medium",
                                        confidence=0.96,
                                        title="Tautological or empty test case",
                                        description="The test body is empty or only asserts a constant tautology.",
                                        impact="The suite reports passing tests without verifying any behavior.",
                                        remediation="Assert real outputs and side effects of the unit under test.",
                                        file_path=rel,
                                        line_start=node.start_point[0] + 1,
                                        line_end=node.end_point[0] + 1,
                                        snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 5), 5),
                                        slop_signal=True,
                                    )
                                )
                            elif not has_expect and not is_decl and len(compact) > 70:
                                findings.append(
                                    RawFinding(
                                        rule_id="SLOP-NO-ASSERT-TEST",
                                        category="ai_slop",
                                        severity="low",
                                        confidence=0.5,
                                        title="Test case has no recognized assertion call",
                                        description="The test body does not call expect(), assert, AVA t.* assertions, or a known assertion helper.",
                                        impact="If the test does not delegate to a custom assertion helper, behavioral regressions that do not throw will pass.",
                                        remediation="Verify the test asserts expected outputs (directly or through an assertion helper).",
                                        file_path=rel,
                                        line_start=node.start_point[0] + 1,
                                        line_end=min(node.end_point[0] + 1, node.start_point[0] + 6),
                                        snippet=snippet_from_lines(lines, node.start_point[0] + 1, min(node.end_point[0] + 1, node.start_point[0] + 6), 6),
                                        slop_signal=False,
                                    )
                                )

        # File-level checks: suppressions, console.log, narrating comments, unused imports.
        comment_nodes = [n for n in _walk(root_node) if n.type == "comment"]
        suppressions = [n for n in comment_nodes if "@ts-ignore" in _node_text(n, source) or "@ts-nocheck" in _node_text(n, source)]
        if suppressions and not is_test:
            first = suppressions[0]
            findings.append(
                RawFinding(
                    rule_id="SLOP-TS-SUPPRESSION",
                    category="ai_slop",
                    severity="low",
                    confidence=0.9,
                    title=f"Type-check suppression ({len(suppressions)} occurrences)",
                    description=f"The file uses {len(suppressions)} @ts-ignore or @ts-nocheck directives.",
                    impact="Suppressing the compiler hides type defects instead of resolving them.",
                    remediation="Fix the underlying types. Use @ts-expect-error with a comment explaining why only when unavoidable.",
                    file_path=rel,
                    line_start=first.start_point[0] + 1,
                    line_end=first.start_point[0] + 1,
                    snippet="\n".join(_node_text(n, source).strip() for n in suppressions[:4]),
                    slop_signal=True,
                )
            )

        if len(lines) > 900 and not is_test:
            findings.append(
                RawFinding(
                    rule_id="MAINT-LARGE-FILE",
                    category="maintainability",
                    severity="low",
                    confidence=0.95,
                    title=f"Large module ({len(lines)} lines)",
                    description=f"This module contains {len(lines)} lines of code.",
                    impact="Oversized modules accumulate mixed responsibilities and merge conflicts.",
                    remediation="Split the module by responsibility into smaller focused files.",
                    file_path=rel,
                    line_start=1,
                    line_end=20,
                    snippet=snippet_from_lines(lines, 1, 12, 12),
                )
            )

        # Redundant comment density.
        redundant = [
            (n.start_point[0] + 1, _node_text(n, source).strip())
            for n in comment_nodes
            if any(_node_text(n, source).lower().strip().startswith(p) for p in REDUNDANT_PREFIXES)
            and len(_node_text(n, source).split()) <= 12
        ]
        non_blank = [ln for ln in lines if ln.strip()]
        if len(non_blank) >= 40 and len(redundant) >= 8 and len(redundant) / max(1, len(non_blank)) >= 0.2 and not is_test:
            findings.append(
                RawFinding(
                    rule_id="SLOP-NARRATING-COMMENTS",
                    category="ai_slop",
                    severity="low",
                    confidence=0.8,
                    title=f"High density of narrating comments ({len(redundant)} lines)",
                    description="Many comments restate obvious code steps rather than explaining intent or constraints.",
                    impact="Narrating comments bloat files and become stale when code changes.",
                    remediation="Remove comments that repeat the code. Keep comments for non-obvious decisions.",
                    file_path=rel,
                    line_start=redundant[0][0],
                    line_end=redundant[-1][0],
                    snippet="\n".join(f"{ln}: {txt}" for ln, txt in redundant[:5]),
                    slop_signal=True,
                )
            )

        # Unused imports (skip declaration files and barrel re-export files with few lines).
        if not is_decl and rel.split("/")[-1] != "index.ts":
            unused: list[tuple[int, str, str]] = []
            # Strip import statements to count references in the remaining body.
            body_without_imports = list(source)
            for node in _walk(root_node):
                if node.type == "import_statement":
                    for pos in range(node.start_byte, min(node.end_byte, len(body_without_imports))):
                        body_without_imports[pos] = 32  # space
            rest = bytes(body_without_imports).decode("utf-8", errors="replace")
            for name, (line_no, stmt) in imported_locals.items():
                if len(name) < 2:
                    continue
                if not re.search(rf"\b{re.escape(name)}\b", rest):
                    unused.append((line_no, name, stmt))
            if unused:
                seen_ln: set[int] = set()
                top_unused = []
                for ln, nm, st in unused:
                    if ln not in seen_ln:
                        seen_ln.add(ln)
                        top_unused.append((ln, nm, st))
                if top_unused:
                    findings.append(
                        RawFinding(
                            rule_id="MAINT-UNUSED-IMPORT",
                            category="hygiene",
                            severity="low",
                            confidence=0.86,
                            title=f"{len(unused)} unused import binding(s)",
                            description="Imported names are not referenced in the module body: " + ", ".join(nm for _, nm, _ in unused[:6]) + ".",
                            impact="Unused imports indicate dead code and slow module loading and type checking.",
                            remediation="Remove unused imports.",
                            file_path=rel,
                            line_start=top_unused[0][0],
                            line_end=top_unused[-1][0],
                            snippet="\n".join(st for _, _, st in top_unused[:4]),
                        )
                    )

        # TODO backlog.
        todo_lines = [
            (n.start_point[0] + 1, _node_text(n, source).strip()[:140])
            for n in comment_nodes
            if any(m in _node_text(n, source).upper() for m in ("TODO", "FIXME"))
        ]
        if len(todo_lines) >= 6:
            findings.append(
                RawFinding(
                    rule_id="HYG-TODO-BACKLOG",
                    category="hygiene",
                    severity="low",
                    confidence=0.95,
                    title=f"{len(todo_lines)} unfinished TODO/FIXME comments in file",
                    description=f"The file contains {len(todo_lines)} TODO or FIXME comments.",
                    impact="Open TODOs often mark unfinished validation or error paths.",
                    remediation="Move markers into tracked work items and remove fixed markers.",
                    file_path=rel,
                    line_start=todo_lines[0][0],
                    line_end=todo_lines[-1][0],
                    snippet="\n".join(txt for _, txt in todo_lines[:4]),
                )
            )

        # Fix running averages.
        total_sum, total_n = _FUNC_SUMS.pop(rel, (0, 0))
        avg_cc[rel] = round(total_sum / total_n, 2) if total_n else 0.0

    # Collapse 'as any' findings per file when excessive (report 1 summary + cap).
    findings = _cap_noisy_rule(findings, "SLOP-AS-ANY", per_file=3)
    findings = _cap_noisy_rule(findings, "SLOP-DOUBLE-ASSERTION", per_file=3)
    findings = _cap_noisy_rule(findings, "SLOP-PLACEHOLDER-FUNCTION", per_file=5)

    # Deduplicate undeclared-import findings per (file, package root).
    deduped: list[RawFinding] = []
    seen_pkg: set[tuple[str, str]] = set()
    for f in findings:
        if f.rule_id == "SLOP-UNDECLARED-IMPORT":
            pkg = f.title.split("'")[1] if "'" in f.title else f.title
            key = (f.file_path, pkg)
            if key in seen_pkg:
                continue
            seen_pkg.add(key)
        deduped.append(f)
    return deduped, edges, avg_cc, max_cc


_FUNC_SUMS: dict[str, tuple[int, int]] = {}


def _cap_noisy_rule(findings: list[RawFinding], rule_id: str, per_file: int) -> list[RawFinding]:
    """Keep at most `per_file` findings per file for a high-volume rule."""
    counts: dict[str, int] = {}
    out: list[RawFinding] = []
    for f in findings:
        if f.rule_id != rule_id:
            out.append(f)
            continue
        c = counts.get(f.file_path, 0)
        if c < per_file:
            counts[f.file_path] = c + 1
            out.append(f)
    return out
