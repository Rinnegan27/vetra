"""Dependency graph, blast radius, and circular dependency analysis."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict, deque
from pathlib import PurePosixPath

from app.analyzers.base import RawFinding
from app.ingestion.profile import RepoProfile


def build_reverse_dependents(files: list[str], edges: list[tuple[str, str]]) -> dict[str, set[str]]:
    """Compute transitive dependents (files that depend on a file) for blast radius."""
    reverse: dict[str, set[str]] = defaultdict(set)
    for src, dst in edges:
        if src != dst:
            reverse[dst].add(src)

    blast: dict[str, set[str]] = {}
    file_set = set(files)
    for f in files:
        seen: set[str] = set()
        q = deque(reverse.get(f, ()))
        while q:
            cur = q.popleft()
            if cur in seen or cur == f:
                continue
            seen.add(cur)
            q.extend(reverse.get(cur, ()))
        blast[f] = {s for s in seen if s in file_set}
    return blast


def find_cycles(files: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    """Find strongly connected components of size >= 2 using iterative Tarjan."""
    adj: dict[str, list[str]] = defaultdict(list)
    file_set = set(files)
    for s, t in edges:
        if s != t and t in file_set and t not in adj[s]:
            adj[s].append(t)

    index_counter = [0]
    index: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    sccs: list[list[str]] = []

    for root in sorted(files):
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index[node] = index_counter[0]
                lowlink[node] = index_counter[0]
                index_counter[0] += 1
                stack.append(node)
                on_stack.add(node)
            recurse = False
            neighbors = adj.get(node, [])
            for i in range(pi, len(neighbors)):
                nxt = neighbors[i]
                if nxt not in index:
                    work[-1] = (node, i + 1)
                    work.append((nxt, 0))
                    recurse = True
                    break
                if nxt in on_stack:
                    lowlink[node] = min(lowlink[node], index[nxt])
            if recurse:
                continue
            if lowlink[node] == index[node]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.remove(w)
                    comp.append(w)
                    if w == node:
                        break
                if len(comp) >= 2:
                    sccs.append(sorted(comp))
            work.pop()
            if work:
                parent = work[-1][0]
                lowlink[parent] = min(lowlink[parent], lowlink[node])

    return sorted(sccs, key=lambda c: (-len(c), c[0]))


def _is_type_checking_test(test: ast.expr) -> bool:
    """Return True when an if-condition is `TYPE_CHECKING` or `typing.TYPE_CHECKING`."""
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def runtime_cycle_edges(profile: RepoProfile, import_edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return top-level runtime import edges for cycle detection.

    Excludes Python imports inside functions/methods (lazy imports intentionally
    break cycles at runtime) and imports guarded by `if TYPE_CHECKING:` (erased
    at runtime). JS/TS edges already exclude type-only imports and are top-level.
    """
    from collections import Counter

    from app.analyzers.python_ast import _module_file_candidates, _resolve_import_targets

    import_edge_set = {(s, t) for s, t in import_edges if s != t}
    local_py = {rel for _, rel in profile.source_files if rel.endswith(".py")}
    dotted_to_file: dict[str, str] = {}
    for rel in sorted(local_py, key=lambda r: (r.startswith("test") or "/test" in r, r.count("/"), len(r), r)):
        for dotted in _module_file_candidates(rel):
            dotted_to_file.setdefault(dotted, rel)
    single_counts = Counter(dotted for rel in local_py for dotted in {_module_file_candidates(rel)[-1]})

    def module_scope_nodes(stmts: list[ast.stmt]) -> list[ast.AST]:
        found: list[ast.AST] = []
        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                found.append(stmt)
            elif isinstance(stmt, ast.If):
                if not _is_type_checking_test(stmt.test):
                    found.extend(module_scope_nodes(stmt.body))
                found.extend(module_scope_nodes(stmt.orelse))
            elif isinstance(stmt, ast.Try):
                found.extend(module_scope_nodes(stmt.body))
                for handler in stmt.handlers:
                    found.extend(module_scope_nodes(handler.body))
                found.extend(module_scope_nodes(stmt.orelse))
                found.extend(module_scope_nodes(stmt.finalbody))
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                found.extend(module_scope_nodes(stmt.body))
        return found

    py_top: set[tuple[str, str]] = set()
    for full_path, rel in profile.source_files:
        if rel not in local_py:
            continue
        try:
            tree = ast.parse(full_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in module_scope_nodes(tree.body):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for t in _resolve_import_targets(rel, node, local_py, dotted_to_file, single_counts):
                    py_top.add((rel, t))

    js_edges = {(s, t) for s, t in import_edge_set if not s.endswith(".py")}
    result = sorted({e for e in (py_top & import_edge_set) | js_edges if e[0] != e[1]})
    return result


def _module_key(rel: str, all_files: list[str]) -> str:
    """Map a file path to a meaningful module group name for the graph."""
    parts = PurePosixPath(rel).parts
    name = PurePosixPath(rel).name
    lower = name.lower()

    # Special semantic kinds by filename hint.
    # Pick the most informative directory segment: skip generic containers like src/app/lib.
    skip = {"src", "lib", "packages", "apps", "app", "backend", "frontend", "server", "client", "python", "."}
    if rel.startswith("backend/app/"):
        parts_list = list(parts)
        # e.g. backend/app/services/scan_service.py -> services
        if len(parts_list) >= 4 and parts_list[2] not in ("__init__.py",):
            return parts_list[2]
        return "backend"
    if rel.startswith("frontend/src/") and len(parts) >= 3:
        return "frontend" if len(parts) == 3 else parts[2]
    for p in parts[:-1]:
        if p not in skip and not p.startswith("."):
            # Avoid generic 'tests' grouping swallowing everything? Keep tests grouped.
            return p
    return PurePosixPath(rel).parent.name if PurePosixPath(rel).parent.name not in (".", "") else "root"


def build_report_graph(
    profile: RepoProfile,
    edges: list[tuple[str, str]],
    file_health: dict[str, int],
    file_findings: dict[str, list[RawFinding]],
) -> dict:
    """Build a file-level dependency graph in schema 1.1 format.

    Nodes are individual source files (non-test modules preferred, up to 24) with
    `id` equal to the repo-relative file path so UI finding-to-node lookup is exact.
    """
    from app.ingestion.profile import is_test_path

    files = sorted({rel for _, rel in profile.source_files if not rel.endswith(".d.ts")})
    non_test = [f for f in files if not is_test_path(f)]
    pool = non_test if len(non_test) >= 3 else files
    pool_set = set(pool)

    in_deg: dict[str, set[str]] = defaultdict(set)
    out_deg: dict[str, set[str]] = defaultdict(set)
    all_in: dict[str, set[str]] = defaultdict(set)
    for s, t in edges:
        if s == t:
            continue
        all_in[t].add(s)
        if s in pool_set and t in pool_set:
            out_deg[s].add(t)
            in_deg[t].add(s)

    sev_pts = {"critical": 12.0, "high": 5.0, "medium": 1.5, "low": 0.15}
    f_weight: dict[str, float] = {}
    med_count: dict[str, int] = defaultdict(int)
    sec_rel_med: dict[str, int] = defaultdict(int)
    has_high: dict[str, bool] = defaultdict(bool)
    has_crit: dict[str, bool] = defaultdict(bool)

    for f in files:
        w = 0.0
        for fd in file_findings.get(f, []):
            w += sev_pts.get(fd.severity, 0.1)
            if fd.severity == "medium":
                med_count[f] += 1
                if fd.category in ("security", "reliability"):
                    sec_rel_med[f] += 1
            elif fd.severity == "high":
                has_high[f] = True
            elif fd.severity == "critical":
                has_crit[f] = True
        f_weight[f] = w

    def connect_score(f: str) -> float:
        return len(in_deg[f]) * 2.0 + len(out_deg[f]) * 1.5 + min(8.0, len(all_in[f]) * 0.5)

    # Pick well-connected hubs first, then files with substantive findings, then fill up to 24.
    by_conn = sorted(pool, key=lambda f: (-connect_score(f), -f_weight[f], f))
    selected: list[str] = []
    for f in by_conn[:16]:
        if f not in selected:
            selected.append(f)
    by_hot = sorted(pool, key=lambda f: (-f_weight[f], -connect_score(f), f))
    for f in by_hot:
        if len(selected) >= 22:
            break
        if f_weight[f] >= 2.0 and f not in selected:
            selected.append(f)
    for f in sorted(pool, key=lambda f: (-(connect_score(f) + min(f_weight[f], 20)), f)):
        if len(selected) >= 24:
            break
        if f not in selected:
            selected.append(f)
    if not selected and files:
        selected = sorted(files, key=lambda f: (-f_weight[f], f))[:24]

    sel_set = set(selected)
    mod_edges: list[tuple[str, str]] = sorted(
        {(s, t) for s, t in edges if s in sel_set and t in sel_set and s != t}
    )
    if len(mod_edges) > 60:
        # Keep edges between the most connected / highest-signal nodes.
        mod_edges = sorted(
            mod_edges,
            key=lambda e: (-(f_weight[e[0]] + f_weight[e[1]]) - 0.1 * (len(in_deg[e[0]]) + len(out_deg[e[0]])), e),
        )[:60]
        mod_edges.sort()

    # Assign layers by BFS from entry-like modules (importers -> imported).
    adj: dict[str, list[str]] = defaultdict(list)
    for s, t in mod_edges:
        adj[s].append(t)

    def is_entry(f: str) -> bool:
        name = PurePosixPath(f).stem.lower()
        low = f.lower()
        return (
            name in ("main", "cli", "app", "api", "__init__", "index", "server", "client")
            or "route" in low
            or "controller" in low
            or (len(out_deg[f]) >= 2 and len(in_deg[f]) <= 1)
        )

    entries = [f for f in selected if is_entry(f)]
    if not entries and selected:
        entries = sorted(selected, key=lambda f: (-len(out_deg[f]), f))[:2]
    layers: dict[str, int] = {}
    q = deque()
    for e in sorted(entries):
        layers[e] = 0
        q.append(e)
    while q:
        cur = q.popleft()
        for nxt in sorted(adj.get(cur, [])):
            if nxt not in layers:
                layers[nxt] = min(4, layers[cur] + 1)
                q.append(nxt)
    max_known = max(layers.values(), default=0)
    for f in selected:
        if f not in layers:
            layers[f] = min(4, max_known + 1)
    # Compress to at most 5 columns (0..4) so nodes have room to breathe.
    if layers:
        max_l = max(layers.values())
        if max_l > 4:
            for f in layers:
                layers[f] = int(round(layers[f] * 4 / max_l))

    # Short, unique labels for SVG rendering (full path stays in `id`).
    name_counts = Counter(PurePosixPath(f).name for f in selected)

    def make_label(f: str) -> str:
        p = PurePosixPath(f)
        if p.name in ("__init__.py", "index.ts", "index.js", "index.tsx", "mod.py") or name_counts[p.name] > 1:
            parts = [seg for seg in p.parts[:-1] if seg not in ("src", "lib")] + [p.name]
            label = "/".join(parts[-2:])
        else:
            label = p.name
        if len(label) > 18:
            stem, dot, ext = label.rpartition(".")
            if dot and len(ext) <= 4:
                label = stem[: 14 - len(ext)] + "…" + ext
            else:
                label = label[:17] + "…"
        return label

    used_labels: set[str] = set()

    layer_buckets: dict[int, list[str]] = defaultdict(list)
    for f in selected:
        layer_buckets[layers[f]].append(f)

    max_layer = max(layers.values(), default=0) or 1
    positions: dict[str, tuple[float, float]] = {}
    for layer_idx in sorted(layer_buckets.keys()):
        members = sorted(layer_buckets[layer_idx], key=lambda f: (-f_weight[f], f))
        # Split crowded layers into sub-columns of at most 5 nodes each.
        sub_count = (len(members) + 4) // 5
        base_x = -2.5 + 5.0 * (layer_idx / max_layer) if len(layer_buckets) > 1 else 0.0
        for k in range(sub_count):
            chunk = members[k * 5 : (k + 1) * 5]
            sub_x = base_x + (k - (sub_count - 1) / 2) * 0.64 if sub_count > 1 else base_x
            n_in = len(chunk)
            step = 4.2 / (n_in - 1) if n_in > 1 else 0.0
            # Stagger odd sub-columns vertically to avoid label collisions.
            y_off = 0.4 if (k % 2 == 1 and n_in > 1) else 0.0
            for idx, f in enumerate(chunk):
                if n_in == 1:
                    y = 0.0
                else:
                    y = 2.1 - step * idx - y_off
                positions[f] = (round(max(-2.9, min(2.9, sub_x)), 3), round(max(-2.35, min(2.35, y)), 3))

    nodes: list[dict] = []
    for layer_idx in sorted(layer_buckets.keys()):
        members = sorted(layer_buckets[layer_idx], key=lambda f: (-f_weight[f], f))
        for f in members:
            x, y = positions[f]

            label = make_label(f)
            base_label = label
            n_suffix = 2
            while label in used_labels:
                label = f"{base_label[:20]}~{n_suffix}"
                n_suffix += 1
            used_labels.add(label)

            fh = file_health.get(f, 85)
            if has_crit[f] or fh < 40:
                risk = "critical"
            elif has_high[f] or fh < 55:
                risk = "high"
            elif sec_rel_med[f] >= 1 or med_count[f] >= 3 or fh < 72:
                risk = "medium"
            else:
                risk = "low"

            low_f = f.lower()
            p_stem = PurePosixPath(f).stem.lower()
            if any(tok in low_f for tok in ("route", "api/", "controller", "endpoint", "views.py")):
                kind = "api"
            elif p_stem in ("db", "database", "models", "model", "store") or "sqlite" in low_f:
                kind = "database"
            elif any(tok in low_f for tok in ("service", "client", "core")):
                kind = "service"
            else:
                kind = "module"

            nodes.append(
                {
                    "id": f,
                    "label": label,
                    "kind": kind,
                    "risk": risk,
                    "x": x,
                    "y": y,
                }
            )

    return {
        "nodes": nodes,
        "edges": [{"source": s, "target": t, "kind": "imports"} for s, t in mod_edges],
    }


def cycle_findings(cycles: list[list[str]], file_raw_lookup: dict[str, list[str]]) -> list[RawFinding]:
    """Convert cycles into report findings (capped, with size-based severity)."""
    findings: list[RawFinding] = []
    for idx, comp in enumerate(cycles[:8]):
        anchor = comp[0]
        raw = file_raw_lookup.get(anchor, [])
        # Find an import line in anchor that points to another cycle member.
        import_line = 1
        snippet = raw[:3] if raw else [anchor]
        for ln, line in enumerate(raw, start=1):
            if line.strip().startswith(("import ", "from ")):
                mod_part = line.replace("import", " ").replace("from", " ").strip().split()[0] if line.strip() else ""
                last_mod = mod_part.rsplit(".", 1)[-1]
                if any(last_mod in m for m in comp[1:]):
                    import_line = ln
                    snippet = [line]
                    break
        findings.append(
            RawFinding(
                rule_id="ARCH-CYCLE",
                category="architecture",
                severity="medium" if len(comp) <= 6 else "high",
                confidence=0.95,
                title=f"Circular dependency across {len(comp)} modules",
                description=f"Modules form an import cycle: {' -> '.join(p.split('/')[-1] for p in comp[:5])}{' -> ...' if len(comp) > 5 else ''}.",
                impact="Import cycles couple modules so tightly that changing or testing one pulls in the whole cycle. They often cause partial initialization errors.",
                remediation="Break the cycle by moving shared interfaces or data types into a small independent module, or invert the dependency.",
                file_path=anchor,
                line_start=import_line,
                line_end=import_line,
                snippet="\n".join(snippet[:4]) if isinstance(snippet, list) else str(snippet),
            )
        )
    return findings
