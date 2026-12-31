"""Python AST analyzer.

This module inspects Python source with the standard ast module.
It checks structure, imports, reliability risks, and AI code patterns.
It never imports or executes target modules.
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from collections import Counter
from pathlib import Path

from app.analyzers.base import RawFinding, snippet_from_lines
from app.ingestion.profile import RepoProfile, is_example_or_doc_path, is_test_path


STDLIB_MODULES = set(getattr(sys, "stdlib_module_names", set())) | {"__future__", "_typeshed"}

# Well-known top-level imports that ship inside larger distributions.
DIST_ALIAS = {
    "yaml": "pyyaml",
    "pil": "pillow",
    "bs4": "beautifulsoup4",
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "multipart": "python-multipart",
    "psycopg2": "psycopg2-binary",
    "jwt": "pyjwt",
    "attr": "attrs",
    "google": "google-cloud",  # Namespace packages handled by prefix below.
}

GOOGLE_NAMESPACE_PREFIXES = ("google.cloud", "google.protobuf", "google.auth", "google.oauth2", "google.api_core")

STUB_DOCSTRING_RE = re.compile(r"\b(todo|fixme|placeholder|stub|not implemented yet|your code here)\b", re.I)
REDUNDANT_COMMENT_PREFIXES = (
    "# initialize", "# initialise", "# set the", "# loop through", "# iterate",
    "# return the", "# return result", "# call the", "# call function", "# check if",
    "# create a", "# define a", "# import", "# get the", "# this function",
)


def _func_complexity(node: ast.AST) -> int:
    """Compute cyclomatic complexity of one function body."""
    score = 1
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension)):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(1, len(child.values) - 1)
        elif isinstance(child, ast.Match):
            score += len(child.cases)
    return score


def _max_nesting(node: ast.AST, depth: int = 0) -> int:
    """Return maximum branch/loop nesting depth inside a body."""
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)):
            best = max(best, _max_nesting(child, depth + 1))
        else:
            best = max(best, _max_nesting(child, depth))
    return best


def _is_docstring_node(stmt: ast.stmt) -> bool:
    """Return True when the statement is a string literal docstring."""
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _is_not_implemented_raise(stmt: ast.stmt) -> bool:
    """Return True when a statement raises NotImplementedError."""
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc
    target = exc.func if isinstance(exc, ast.Call) else exc
    if isinstance(target, ast.Name):
        return target.id == "NotImplementedError"
    if isinstance(target, ast.Attribute):
        return target.attr == "NotImplementedError"
    return False


def _is_placeholder_body(body: list[ast.stmt]) -> tuple[bool, str]:
    """Check whether a function body is a placeholder or stub.

    Bare 'return None' is not a stub on its own: cleanup methods and hooks often
    intentionally do nothing and return None. Interface and abstract methods are
    filtered out by the caller.
    """
    stmts = body[1:] if body and _is_docstring_node(body[0]) else body
    doc = ""
    if body and _is_docstring_node(body[0]) and isinstance(body[0].value, ast.Constant):
        doc = str(body[0].value.value)
    if len(stmts) == 1:
        only = stmts[0]
        if isinstance(only, ast.Pass):
            return True, "body is only pass"
        if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
            return True, "body is only ..."
        if _is_not_implemented_raise(only):
            return True, "raises NotImplementedError without implementation"
        if isinstance(only, ast.Return) and isinstance(only.value, (ast.Dict, ast.List)):
            is_empty = not only.value.keys if isinstance(only.value, ast.Dict) else not only.value.elts
            if is_empty and STUB_DOCSTRING_RE.search(doc):
                return True, "returns an empty literal in a documented stub"
    return False, ""


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Collect simple names of decorators on a function."""
    out: set[str] = set()
    for d in node.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Name):
            out.add(target.id)
        elif isinstance(target, ast.Attribute):
            out.add(target.attr)
    return out


def _base_last_name(base: ast.expr) -> str:
    """Return the last identifier of a base class expression (Name, Attribute, Subscript)."""
    cur = base
    while isinstance(cur, ast.Subscript):
        cur = cur.value
    if isinstance(cur, ast.Name):
        return cur.id
    if isinstance(cur, ast.Attribute):
        return cur.attr
    return ""


def _exc_type_names(type_node: ast.expr | None) -> set[str]:
    """Return exception class names from an except handler type node."""
    if type_node is None:
        return {"BaseException"}
    if isinstance(type_node, ast.Name):
        return {type_node.id}
    if isinstance(type_node, ast.Attribute):
        return {type_node.attr}
    if isinstance(type_node, ast.Tuple):
        names: set[str] = set()
        for elt in type_node.elts:
            names |= _exc_type_names(elt)
        return names or {"BaseException"}
    return {"Exception"}


def _type_checking_lines(tree: ast.AST) -> set[int]:
    """Return line numbers inside `if TYPE_CHECKING:` blocks."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            t = node.test
            is_tc = (isinstance(t, ast.Name) and t.id == "TYPE_CHECKING") or (
                isinstance(t, ast.Attribute) and t.attr == "TYPE_CHECKING"
            )
            if is_tc and node.body:
                start = node.body[0].lineno
                end = max(getattr(s, "end_lineno", s.lineno) or s.lineno for s in node.body)
                lines.update(range(start, end + 1))
    return lines


def _guarded_try_import_lines(tree: ast.AST) -> set[int]:
    """Return line numbers inside try blocks guarded by except ImportError/ModuleNotFoundError."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and node.body:
            optional_guard = any(
                (_exc_type_names(h.type) & {"ImportError", "ModuleNotFoundError"}) for h in node.handlers
            )
            if optional_guard:
                start = node.body[0].lineno
                end = max(getattr(s, "end_lineno", s.lineno) or s.lineno for s in node.body)
                lines.update(range(start, end + 1))
    return lines


def _string_annotation_names(tree: ast.AST) -> set[str]:
    """Collect identifier names used in quoted type annotations (PEP 563 / TYPE_CHECKING imports)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        ann: ast.expr | None = None
        if isinstance(node, ast.AnnAssign):
            ann = node.annotation
        elif isinstance(node, ast.arg):
            ann = node.annotation
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            ann = node.returns
        if ann is not None:
            for sub in ast.walk(ann):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    names.update(re.findall(r"[A-Za-z_]\w*", sub.value))
    return names


def _module_assert_helpers(tree: ast.AST) -> set[str]:
    """Find module-level helper functions in this file that perform assertions themselves."""
    helpers: set[str] = set()
    for node in tree.body if isinstance(tree, ast.Module) else []:
        if isinstance(node, ast.FunctionDef):
            has_assert = any(isinstance(n, ast.Assert) for n in ast.walk(node))
            has_fail_or_raises = any(
                (isinstance(n, ast.Attribute) and n.attr in ("raises", "warns", "fail", "fail_unless", "assert_"))
                or (isinstance(n, ast.Name) and n.id.startswith("assert"))
                for n in ast.walk(node)
            )
            if has_assert or has_fail_or_raises:
                helpers.add(node.name)
    return helpers


def _resolve_local_module(module_name: str, rel_file: str, local_modules: set[str]) -> str | None:
    """Resolve an absolute Python module name to a repo file path."""
    parts = module_name.split(".")
    # Try matching full path from repo root, or from src/ layouts.
    candidates = [
        "/".join(parts) + ".py",
        "/".join(parts) + "/__init__.py",
        "src/" + "/".join(parts) + ".py",
        "src/" + "/".join(parts) + "/__init__.py",
    ]
    # Also match by trailing module path for packages under a subfolder (e.g. app/).
    for f in local_modules:
        f_parts = f[:-3].split("/") if f.endswith(".py") else []
        if f.endswith("/__init__.py"):
            f_parts = f[:-12].split("/")
        elif f.endswith(".py"):
            f_parts = f[:-3].split("/")
        for cand_parts in (parts, parts[-2:], parts[-1:]):
            if len(cand_parts) <= len(f_parts) and f_parts[-len(cand_parts):] == cand_parts:
                if len(cand_parts) >= 2 or f_parts[0] == cand_parts[0]:
                    return f
    for c in candidates:
        if c in local_modules:
            return c
    return None


def _resolve_relative_import(current_rel: str, module: str | None, level: int, local_set: set[str]) -> str | None:
    """Resolve a relative Python import to a repo file path."""
    if level == 0:
        return None
    pkg_parts = current_rel.split("/")[:-1]
    up = level - 1
    if up > len(pkg_parts):
        return None
    base = pkg_parts[: len(pkg_parts) - up]
    if module:
        base += module.split(".")
    as_file = "/".join(base) + ".py"
    as_init = "/".join(base) + "/__init__.py"
    if as_file in local_set:
        return as_file
    if as_init in local_set:
        return as_init
    return None


def _resolve_import_targets(
    rel: str,
    node: ast.Import | ast.ImportFrom,
    local_files: set[str],
    dotted_to_file: dict[str, str],
    single_counts: Counter,
) -> list[str]:
    """Resolve an import statement to the concrete repository files it depends on.

    `from . import mod` and `from pkg import mod` resolve to `pkg/mod.py` when that
    submodule exists, instead of collapsing everything onto `pkg/__init__.py`.
    """
    out: list[str] = []

    def add(path: str | None) -> None:
        if path and path != rel and path not in out:
            out.append(path)

    def sub_file(dir_prefix: str, name: str) -> str | None:
        sub = f"{dir_prefix}/{name}" if dir_prefix else name
        f1 = sub + ".py"
        f2 = sub + "/__init__.py"
        if f1 in local_files:
            return f1
        if f2 in local_files:
            return f2
        return None

    if isinstance(node, ast.Import):
        for alias in node.names:
            t = dotted_to_file.get(alias.name)
            if not t:
                top = alias.name.split(".")[0]
                if single_counts.get(top, 0) == 1:
                    t = next(
                        (
                            f for f in sorted(local_files)
                            if _module_file_candidates(f)[-1] == top and (top + ".py" in f or top + "/__init__.py" in f)
                        ),
                        None,
                    )
            add(t)
        return out

    # ast.ImportFrom
    if node.level and node.level > 0:
        pkg_parts = rel.split("/")[:-1]
        up = node.level - 1
        if up > len(pkg_parts):
            return out
        base_parts = pkg_parts[: len(pkg_parts) - up]
        if node.module:
            mod_parts = base_parts + node.module.split(".")
            mod_file = "/".join(mod_parts) + ".py"
            if mod_file in local_files:
                add(mod_file)
                # Also check imported names that are submodules of this module's package? Not applicable.
            else:
                mod_init = "/".join(mod_parts) + "/__init__.py"
                if mod_init in local_files:
                    add(mod_init)
                    mod_dir = "/".join(mod_parts)
                    for alias in node.names:
                        if alias.name != "*":
                            add(sub_file(mod_dir, alias.name))
        else:
            pkg_init = "/".join(base_parts) + "/__init__.py" if base_parts else "__init__.py"
            if pkg_init in local_files:
                add(pkg_init)
            pkg_dir = "/".join(base_parts)
            for alias in node.names:
                if alias.name != "*":
                    add(sub_file(pkg_dir, alias.name))
        return out

    mod = node.module or ""
    t = dotted_to_file.get(mod)
    top = mod.split(".")[0] if mod else ""
    if not t and top and single_counts.get(top, 0) == 1:
        t = next(
            (
                f for f in sorted(local_files)
                if _module_file_candidates(f)[-1] == top and (top + ".py" in f or top + "/__init__.py" in f)
            ),
            None,
        )
    # Prefer concrete submodule files for `from pkg import submod` when present.
    sub_targets: list[str] = []
    for alias in node.names:
        if alias.name != "*" and mod:
            st = dotted_to_file.get(f"{mod}.{alias.name}")
            if st and st != t:
                sub_targets.append(st)
    if sub_targets and t and t.endswith("__init__.py"):
        for st in sub_targets:
            add(st)
        return out
    add(t)
    for st in sub_targets:
        add(st)
    return out


def _module_file_candidates(rel: str) -> tuple[str, ...]:
    """Build dotted suffixes for a Python repo file for absolute import matching."""
    p = rel[:-3]
    if p.endswith("/__init__"):
        p = p[:-9]
    parts = p.split("/")
    out = [p]
    for i in range(1, len(parts)):
        out.append(".".join(parts[i:]))
    return tuple(out)


def scan_python(profile: RepoProfile) -> tuple[list[RawFinding], list[tuple[str, str]], dict[str, float], dict[str, int]]:
    """Run Python AST checks.

    Returns (findings, import_edges, avg_complexity_by_file, max_cc_by_file).
    """
    findings: list[RawFinding] = []
    edges: list[tuple[str, str]] = []
    avg_cc: dict[str, float] = {}
    max_cc: dict[str, int] = {}

    local_files = {rel for _, rel in profile.source_files if rel.endswith(".py")}
    # Map dotted module path -> file path (deterministic preference for non-test, shallow modules).
    dotted_to_file: dict[str, str] = {}
    ordered_local = sorted(local_files, key=lambda r: (is_test_path(r), r.count("/"), len(r), r))
    for rel in ordered_local:
        for dotted in _module_file_candidates(rel):
            dotted_to_file.setdefault(dotted, rel)

    # Resolve ambiguity for single-segment names: keep only unique matches.
    single_counts = Counter(
        dotted for rel in local_files for dotted in {_module_file_candidates(rel)[-1]}
    )

    py_declared = set(profile.python_deps)
    declared_top = {d.replace("-", "_").lower() for d in py_declared} | profile.python_import_names

    for full_path, rel in profile.source_files:
        if not rel.endswith(".py"):
            continue
        try:
            source = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = source.splitlines()
        is_test = is_test_path(rel)
        is_doc_or_ex = is_example_or_doc_path(rel)
        try:
            tree = ast.parse(source)
        except SyntaxError as err:
            findings.append(
                RawFinding(
                    rule_id="PY-SYNTAX-ERROR",
                    category="reliability",
                    severity="high",
                    confidence=1.0,
                    title="Python file does not parse",
                    description=f"Python AST parsing failed: {err.msg} at line {err.lineno or 1}.",
                    impact="The module fails to import, which breaks execution and test collection.",
                    remediation="Fix the syntax error and run a Python parser check in CI.",
                    file_path=rel,
                    line_start=err.lineno or 1,
                    line_end=err.lineno or 1,
                    snippet=snippet_from_lines(lines, (err.lineno or 1) - 1, (err.lineno or 1) + 1, 3),
                )
            )
            continue

        file_functions = 0
        file_cc_sum = 0
        file_max_cc = 0
        imported_names: dict[str, tuple[int, str]] = {}
        used_names: set[str] = set(_string_annotation_names(tree))
        tc_lines = _type_checking_lines(tree)
        try_guard_lines = _guarded_try_import_lines(tree)

        # Import resolution and hallucinated/undeclared dependency check.
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                used_names.add(node.id)
            elif isinstance(node, ast.Attribute):
                pass

            if isinstance(node, ast.Import):
                targets = _resolve_import_targets(rel, node, local_files, dotted_to_file, single_counts)
                target = targets[0] if targets else None
                if node.lineno not in tc_lines:
                    for t in targets:
                        edges.append((rel, t))
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    local_name = alias.asname or top
                    imported_names[local_name] = (node.lineno, f"import {alias.name}")
                    if (
                        top not in STDLIB_MODULES
                        and target is None
                        and top.lower() not in declared_top
                        and node.lineno not in tc_lines
                        and node.lineno not in try_guard_lines
                        and not (is_test and top.lower() in ("pytest", "pytest_asyncio"))
                        and not _is_local_root(top, local_files, local_set_cache=local_files)
                    ):
                        findings.append(
                            RawFinding(
                                rule_id="SLOP-UNDECLARED-IMPORT",
                                category="ai_slop",
                                severity="low" if is_test else "medium",
                                confidence=0.55 if is_test else 0.78,
                                title=f"Import '{top}' is not declared in project dependencies",
                                description=f"The module imports '{alias.name}', which is neither standard library, local code, nor declared in dependency manifests.",
                                impact="Undeclared or hallucinated packages cause ModuleNotFoundError on clean installs.",
                                remediation="Add the real package to the dependency manifest, or replace the import with an existing project dependency.",
                                file_path=rel,
                                line_start=node.lineno,
                                line_end=node.end_lineno or node.lineno,
                                snippet=snippet_from_lines(lines, node.lineno, node.end_lineno or node.lineno, 3),
                                slop_signal=not is_test,
                            )
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if any(alias.name == "*" for alias in node.names) and not rel.endswith("__init__.py") and not is_test:
                    findings.append(
                        RawFinding(
                            rule_id="MAINT-WILDCARD-IMPORT",
                            category="maintainability",
                            severity="low",
                            confidence=0.95,
                            title="Wildcard import obscures symbol origin",
                            description=f"'from {mod} import *' imports an unknown set of names into module scope.",
                            impact="Wildcard imports hide undefined names and make static checks unreliable.",
                            remediation="Import only the specific names used.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, node.lineno, 1),
                        )
                    )
                targets = _resolve_import_targets(rel, node, local_files, dotted_to_file, single_counts)
                target = targets[0] if targets else None
                if node.lineno not in tc_lines:
                    for t in targets:
                        edges.append((rel, t))
                if node.level and node.level > 0:
                    pass
                else:
                    top = mod.split(".")[0]
                    # Skip relative-style imports from package roots that exist locally.
                    is_local_pkg = top in {p.split("/")[0] for p in local_files} or any(
                        f.startswith(f"{top}/") or f"/{top}/" in f for f in local_files
                    )
                    if (
                        top
                        and top not in STDLIB_MODULES
                        and target is None
                        and not is_local_pkg
                        and top.lower() not in declared_top
                        and top not in ("google",)
                        and node.lineno not in tc_lines
                        and node.lineno not in try_guard_lines
                        and not (is_test and top.lower() in ("pytest", "pytest_asyncio"))
                    ):
                        findings.append(
                            RawFinding(
                                rule_id="SLOP-UNDECLARED-IMPORT",
                                category="ai_slop",
                                severity="low" if is_test else "medium",
                                confidence=0.55 if is_test else 0.75,
                                title=f"Import from '{mod}' has no declared dependency",
                                description=f"The module imports from '{mod}', which does not match local files or declared dependencies.",
                                impact="The import can fail at runtime in a clean environment.",
                                remediation="Declare the dependency in pyproject.toml or requirements.txt, or fix the module path.",
                                file_path=rel,
                                line_start=node.lineno,
                                line_end=node.lineno,
                                snippet=snippet_from_lines(lines, node.lineno, node.lineno, 1),
                                slop_signal=not is_test,
                            )
                        )
                for alias in node.names:
                    if alias.name != "*" and mod != "__future__":
                        local_name = alias.asname or alias.name
                        imported_names[local_name] = (node.lineno, f"from {mod} import {alias.name}")

        # Function-level checks. Identify abstract/interface classes and interface methods.
        class_defs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        abstract_classes: set[str] = set()
        interface_funcs: set[int] = set()  # id() of FunctionDef nodes inside interface classes
        for cls in class_defs.values():
            has_abstract_base = any(_base_last_name(b) in ("ABC", "Protocol") for b in cls.bases)
            has_contract_method = False
            for item in cls.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    decs = _decorator_names(item)
                    stmts = [s for s in item.body if not _is_docstring_node(s)]
                    raises_ni = any(_is_not_implemented_raise(s) for s in stmts) or any(
                        _is_not_implemented_raise(s) for n in item.body for s in ast.walk(n)
                    )
                    if decs & {"abstractmethod", "abstractproperty", "overload"} or raises_ni:
                        has_contract_method = True
                    if decs & {"abstractmethod", "abstractproperty", "overload"} or raises_ni or _is_placeholder_body(item.body)[0]:
                        interface_funcs.add(id(item))
            if has_abstract_base or has_contract_method:
                abstract_classes.add(cls.name)
                for item in cls.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        interface_funcs.add(id(item))

        parent_map = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                file_functions += 1
                cc = _func_complexity(node)
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                file_cc_sum += cc
                file_max_cc = max(file_max_cc, cc)
                max_cc[rel] = file_max_cc

                args = node.args
                pos_args = list(args.posonlyargs) + list(args.args)
                non_self = [a for a in pos_args if a.arg not in ("self", "cls")]
                total_args = len(non_self) + len(args.kwonlyargs) + (1 if args.vararg else 0) + (1 if args.kwarg else 0)
                defaults_offset = len(pos_args) - len(args.defaults)
                for idx, default in enumerate(args.defaults):
                    if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                        arg_name = pos_args[defaults_offset + idx].arg if defaults_offset + idx < len(pos_args) else "arg"
                        findings.append(
                            RawFinding(
                                rule_id="REL-MUTABLE-DEFAULT",
                                category="reliability",
                                severity="medium",
                                confidence=0.98,
                                title=f"Mutable default argument '{arg_name}'",
                                description=f"Function '{node.name}' uses a mutable literal as a default argument value.",
                                impact="The same list or dict instance is shared across calls, causing state leaks between requests.",
                                remediation="Use None as the default and create a new list or dict inside the function.",
                                file_path=rel,
                                line_start=default.lineno,
                                line_end=default.end_lineno or default.lineno,
                                snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 3), 4),
                            )
                        )

                if total_args > 8 and not is_test:
                    findings.append(
                        RawFinding(
                            rule_id="MAINT-MANY-PARAMS",
                            category="maintainability",
                            severity="low",
                            confidence=0.9,
                            title=f"Function '{node.name}' takes {total_args} parameters",
                            description=f"The function signature has {total_args} parameters, which exceeds the recommended limit of 8.",
                            impact="Long parameter lists signal mixed responsibilities and make call sites error-prone.",
                            remediation="Group related parameters into a dataclass or Pydantic model.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=min(node.end_lineno or node.lineno, node.lineno + 5),
                            snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 4), 5),
                        )
                    )

                if length > 120 and not is_test:
                    findings.append(
                        RawFinding(
                            rule_id="MAINT-LONG-FUNCTION",
                            category="maintainability",
                            severity="medium" if length > 200 else "low",
                            confidence=0.95,
                            title=f"Long function '{node.name}' ({length} lines)",
                            description=f"The function spans {length} lines with cyclomatic complexity {cc}.",
                            impact="Long functions combine multiple decisions and are hard to review and test.",
                            remediation="Extract cohesive blocks into smaller functions with single responsibilities.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.end_lineno or node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 12), 12),
                        )
                    )

                nesting = _max_nesting(node)
                if nesting >= 6 and not is_test:
                    findings.append(
                        RawFinding(
                            rule_id="MAINT-DEEP-NESTING",
                            category="maintainability",
                            severity="medium" if nesting >= 7 else "low",
                            confidence=0.95,
                            title=f"Deeply nested control flow in '{node.name}' (depth {nesting})",
                            description=f"Control flow inside '{node.name}' reaches nesting depth {nesting}.",
                            impact="Deep nesting increases cognitive load and hides edge cases.",
                            remediation="Use guard clauses with early returns and extract inner loops into helpers.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.end_lineno or node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 10), 10),
                        )
                    )

                # Placeholder check: skip abstract/interface classes, overloads, decorated callbacks,
                # doc/example scripts, and lifecycle dunder hooks.
                decorators = _decorator_names(node)
                in_interface = id(node) in interface_funcs
                is_dunder = node.name.startswith("__") and node.name.endswith("__")
                is_stub, reason = _is_placeholder_body(node.body)
                has_decorators = bool(node.decorator_list)
                if (
                    is_stub
                    and not in_interface
                    and "overload" not in decorators
                    and not is_dunder
                    and not (decorators & {"abstractmethod", "abstractproperty"})
                    and not (has_decorators and "NotImplementedError" not in reason)
                    and not (is_doc_or_ex and "NotImplementedError" not in reason)
                ):
                    raises_ni = "NotImplementedError" in reason
                    has_todo_doc = bool(STUB_DOCSTRING_RE.search(ast.get_docstring(node) or ""))
                    if is_test or is_doc_or_ex or node.name.startswith("_"):
                        sev = "low"
                        conf = 0.55
                    elif raises_ni or has_todo_doc:
                        sev = "medium"
                        conf = 0.8
                    else:
                        # Bare pass / ... without an explicit stub marker can be a valid no-op hook.
                        sev = "low"
                        conf = 0.6
                    findings.append(
                        RawFinding(
                            rule_id="SLOP-PLACEHOLDER-FUNCTION",
                            category="ai_slop",
                            severity=sev,
                            confidence=conf,
                            title=f"Unimplemented function body in '{node.name}'",
                            description=f"Function '{node.name}' has no real logic: {reason}.",
                            impact="Callers receive empty results or runtime errors instead of the promised behavior.",
                            remediation="Implement the documented behavior, or remove the unused function.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.end_lineno or node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, node.end_lineno or node.lineno, 10),
                            slop_signal=sev == "medium",
                        )
                    )

        # Class-level and statement checks.
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                body = [s for s in node.body if not _is_docstring_node(s)]
                is_pass_only = len(body) == 1 and isinstance(body[0], ast.Pass)
                is_continue_only = len(body) == 1 and isinstance(body[0], ast.Continue)
                exc_names = _exc_type_names(node.type)
                exc_name = ", ".join(sorted(exc_names)) if exc_names else "BaseException"
                # Optional-dependency guards (`except ImportError: pass`) are idiomatic, not silent failures.
                is_optional_import = exc_names and exc_names.issubset({"ImportError", "ModuleNotFoundError"})
                broad = bool(exc_names & {"Exception", "BaseException", "ExceptionGroup"})
                # Loop control via `except KeyError: continue` is normal control flow.
                specific_loop_skip = is_continue_only and not broad
                # Destructors (__del__) must never raise exceptions into interpreter shutdown.
                enclosing = parent_map.get(node)
                in_del = False
                while enclosing is not None:
                    if isinstance(enclosing, (ast.FunctionDef, ast.AsyncFunctionDef)) and enclosing.name == "__del__":
                        in_del = True
                        break
                    enclosing = parent_map.get(enclosing)
                is_bare = node.type is None
                if (is_pass_only or is_continue_only) and not is_optional_import and not specific_loop_skip and not in_del:
                    if is_bare:
                        sev = "medium" if not is_test else "low"
                        conf = 0.9
                    else:
                        # `except Exception: pass` is often intentional best-effort cleanup or caching;
                        # report as low-confidence hygiene rather than a high/medium reliability defect.
                        sev = "low"
                        conf = 0.58 if broad else 0.5
                    findings.append(
                        RawFinding(
                            rule_id="REL-SWALLOWED-EXCEPTION",
                            category="reliability",
                            severity=sev,
                            confidence=conf,
                            title=f"Exception '{exc_name}' is silently swallowed",
                            description="The except block does nothing except pass or continue.",
                            impact="Failures disappear without logs or signals. Bugs remain invisible until data is corrupted.",
                            remediation="Log the exception with context and either handle it explicitly or re-raise it. Catch specific exception types.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.end_lineno or node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, node.end_lineno or node.lineno, 6),
                            slop_signal=False,
                        )
                    )
                elif isinstance(node.type, ast.Name) and node.type.id == "Exception" and not is_test:
                    # Check if handler only logs/returns without re-raise — lower signal, skip to avoid noise.
                    pass

            # Over-defensive broad try/except wrapping entire function body (AI pattern).
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body[1:] if node.body and _is_docstring_node(node.body[0]) else node.body
                if len(body) == 1 and isinstance(body[0], ast.Try):
                    handlers = body[0].handlers
                    if handlers and all(
                        h.type is None or (isinstance(h.type, ast.Name) and h.type.id in ("Exception", "BaseException"))
                        for h in handlers
                    ):
                        findings.append(
                            RawFinding(
                                rule_id="SLOP-BLANKET-TRY",
                                category="ai_slop",
                                severity="low",
                                confidence=0.78,
                                title=f"Function '{node.name}' wraps its whole body in try/except Exception",
                                description="A single try block catches broad Exception around all function statements.",
                                impact="Blanket exception handling hides programming errors such as TypeError and KeyError alongside expected I/O errors.",
                                remediation="Remove the blanket wrapper or catch only the specific exceptions raised by the operation that can fail.",
                                file_path=rel,
                                line_start=body[0].lineno,
                                line_end=body[0].end_lineno or body[0].lineno,
                                snippet=snippet_from_lines(lines, body[0].lineno, min(body[0].end_lineno or body[0].lineno, body[0].lineno + 8), 8),
                                slop_signal=True,
                            )
                        )

            # Dangerous dynamic execution calls not always caught by bandit rulesets.
            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                if func_name in ("eval", "exec"):
                    findings.append(
                        RawFinding(
                            rule_id="SEC-EVAL-EXEC",
                            category="security",
                            severity="high" if not is_test else "low",
                            confidence=0.92,
                            title=f"Dynamic code execution via '{func_name}'",
                            description=f"The code calls {func_name}(), which executes strings as Python code.",
                            impact="If any input influences the string, an attacker can run arbitrary code.",
                            remediation="Replace eval/exec with structured parsing (json.loads, ast.literal_eval, or explicit dispatch tables).",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.end_lineno or node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 3), 3),
                        )
                    )
                if func_name == "loads" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "pickle":
                    # pickle.loads(pickle.dumps(x)) is an in-memory round-trip test of own objects, lower risk.
                    is_roundtrip = bool(
                        node.args
                        and isinstance(node.args[0], ast.Call)
                        and isinstance(node.args[0].func, ast.Attribute)
                        and node.args[0].func.attr == "dumps"
                    )
                    sev = "high" if not is_test else "low"
                    if is_roundtrip and not is_test:
                        sev = "medium"
                    findings.append(
                        RawFinding(
                            rule_id="SEC-UNSAFE-DESERIALIZE",
                            category="security",
                            severity=sev,
                            confidence=0.55 if is_roundtrip else 0.86,
                            title="Unsafe pickle deserialization",
                            description="pickle.loads deserializes arbitrary Python objects from bytes.",
                            impact="Untrusted pickle data can execute arbitrary code during loading. Safe only for trusted in-process data.",
                            remediation="Use JSON or another data-only format for untrusted input.",
                            file_path=rel,
                            line_start=node.lineno,
                            line_end=node.lineno,
                            snippet=snippet_from_lines(lines, node.lineno, node.lineno, 1),
                        )
                    )

        # Fake or assertion-free tests.
        if is_test:
            assert_helpers = _module_assert_helpers(tree)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                    stmts = [s for s in node.body if not _is_docstring_node(s)]
                    has_assert = any(isinstance(s, ast.Assert) for s in ast.walk(node))
                    has_pytest_raises = any(
                        isinstance(n, ast.Attribute) and n.attr in ("raises", "warns") for n in ast.walk(node)
                    )
                    has_assert_call = any(
                        isinstance(n, ast.Call)
                        and (
                            (
                                isinstance(n.func, ast.Name)
                                and (
                                    n.func.id.startswith(("assert", "expect_"))
                                    or n.func.id in assert_helpers
                                )
                            )
                            or (
                                isinstance(n.func, ast.Attribute)
                                and (
                                    n.func.attr.startswith("assert")
                                    or n.func.attr in ("raises", "warns", "fail", "fail_unless")
                                    or "snapshot" in n.func.attr.lower()
                                )
                            )
                        )
                        for n in ast.walk(node)
                    )
                    trivial_assert = any(
                        isinstance(s, ast.Assert)
                        and isinstance(s.test, ast.Constant)
                        for s in stmts
                    ) or any(
                        isinstance(s, ast.Assert)
                        and isinstance(s.test, ast.Compare)
                        and isinstance(s.test.left, ast.Constant)
                        and len(s.test.comparators) == 1
                        and isinstance(s.test.comparators[0], ast.Constant)
                        and s.test.comparators[0].value == s.test.left.value
                        for s in stmts
                    )
                    if trivial_assert:
                        line = next(s.lineno for s in stmts if isinstance(s, ast.Assert))
                        findings.append(
                            RawFinding(
                                rule_id="SLOP-TRIVIAL-TEST",
                                category="ai_slop",
                                severity="medium",
                                confidence=0.97,
                                title=f"Test '{node.name}' asserts a constant condition",
                                description=f"Test '{node.name}' contains assert True or an equal-constant comparison.",
                                impact="The test passes even when the production code is broken.",
                                remediation="Assert the actual output or side effect of the unit under test.",
                                file_path=rel,
                                line_start=line,
                                line_end=line,
                                snippet=snippet_from_lines(lines, line, line, 1),
                                slop_signal=True,
                            )
                        )
                    elif not (has_assert or has_pytest_raises or has_assert_call) and len(stmts) >= 3:
                        findings.append(
                            RawFinding(
                                rule_id="SLOP-NO-ASSERT-TEST",
                                category="ai_slop",
                                severity="low",
                                confidence=0.5,
                                title=f"Test '{node.name}' has no direct assertions",
                                description=f"Test '{node.name}' runs code without a direct assert, raises check, or known assertion helper.",
                                impact="If the test also does not delegate to an assertion helper, behavioral regressions that do not raise will pass.",
                                remediation="Verify that assertions run (directly, via snapshot, or through a helper) on the observed result.",
                                file_path=rel,
                                line_start=node.lineno,
                                line_end=node.end_lineno or node.lineno,
                                snippet=snippet_from_lines(lines, node.lineno, min(node.end_lineno or node.lineno, node.lineno + 8), 8),
                                slop_signal=False,
                            )
                        )

        # Unused imports (conservative: skip __init__.py and __all__ re-exports).
        if not rel.endswith("__init__.py"):
            all_names: set[str] = set()
            for n in ast.walk(tree):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name) and t.id == "__all__" and isinstance(n.value, (ast.List, ast.Tuple)):
                            for elt in n.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    all_names.add(elt.value)
            unused = [
                (line_no, stmt_text, name)
                for name, (line_no, stmt_text) in imported_names.items()
                if name not in used_names
                and name not in all_names
                and not name.startswith("_")
                and not (0 < line_no <= len(lines) and "# noqa" in lines[line_no - 1].lower())
            ]
            # Group per line to avoid duplicate findings on multi-import lines.
            reported_lines: set[int] = set()
            for line_no, stmt_text, name in sorted(unused)[:6]:
                if line_no in reported_lines:
                    continue
                reported_lines.add(line_no)
                findings.append(
                    RawFinding(
                        rule_id="MAINT-UNUSED-IMPORT",
                        category="hygiene",
                        severity="low",
                        confidence=0.88,
                        title=f"Unused import '{name}'",
                        description=f"'{name}' is imported in '{stmt_text}' but never referenced in this module.",
                        impact="Unused imports add cognitive noise and often indicate leftover generated code.",
                        remediation="Remove the unused import.",
                        file_path=rel,
                        line_start=line_no,
                        line_end=line_no,
                        snippet=snippet_from_lines(lines, line_no, line_no, 1),
                    )
                )

        # Redundant AI-style comment density (file-level signal, only when strong).
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
            comment_lines = [t.start[0] for t in tokens if t.type == tokenize.COMMENT and not t.string.startswith("#!")]
            redundant = []
            for t in tokens:
                if t.type == tokenize.COMMENT:
                    low = t.string.lower().strip()
                    if low.endswith("*/"):
                        continue
                    if any(low.startswith(p) for p in REDUNDANT_COMMENT_PREFIXES) and len(low.split()) <= 10:
                        redundant.append((t.start[0], t.string.strip()))
            non_blank = [ln for ln in lines if ln.strip()]
            if len(non_blank) >= 40 and len(redundant) >= 10 and len(redundant) / max(1, len(non_blank)) >= 0.22 and not is_test:
                first_line, _ = redundant[0]
                findings.append(
                    RawFinding(
                        rule_id="SLOP-NARRATING-COMMENTS",
                        category="ai_slop",
                        severity="low",
                        confidence=0.8,
                        title=f"High density of narrating comments ({len(redundant)} lines)",
                        description=f"{len(redundant)} comments narrate obvious code actions (for example 'initialize', 'loop through', 'return').",
                        impact="Restating syntax adds maintenance cost: comments drift out of date when logic changes.",
                        remediation="Delete comments that repeat the code. Keep only comments that explain constraints and non-obvious decisions.",
                        file_path=rel,
                        line_start=first_line,
                        line_end=first_line,
                        snippet="\n".join(f"{ln}: {txt}" for ln, txt in redundant[:5]),
                        slop_signal=True,
                    )
                )
        except (tokenize.TokenError, IndentationError):
            pass

        # TODO / FIXME markers (only report aggregate per file, low noise).
        todo_lines = []
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("#") and any(m in stripped.upper() for m in ("TODO", "FIXME", "XXX")):
                todo_lines.append((idx, stripped[:140]))
        if len(todo_lines) >= 5:
            findings.append(
                RawFinding(
                    rule_id="HYG-TODO-BACKLOG",
                    category="hygiene",
                    severity="low",
                    confidence=0.95,
                    title=f"{len(todo_lines)} unfinished TODO/FIXME comments in file",
                    description=f"The file contains {len(todo_lines)} TODO or FIXME markers.",
                    impact="Accumulated TODOs mark unfinished error handling, edge cases, or cleanup work.",
                    remediation="Triage the markers into tracked issues and remove completed markers.",
                    file_path=rel,
                    line_start=todo_lines[0][0],
                    line_end=todo_lines[-1][0],
                    snippet="\n".join(txt for _, txt in todo_lines[:4]),
                )
            )

        avg_cc[rel] = round(file_cc_sum / file_functions, 2) if file_functions else 0.0
        max_cc[rel] = file_max_cc

    # Deduplicate undeclared-import findings per (file, top package) so 5 imports from one
    # undeclared package produce one clear finding, not five.
    deduped: list[RawFinding] = []
    seen_pkg: set[tuple[str, str]] = set()
    for f in findings:
        if f.rule_id == "SLOP-UNDECLARED-IMPORT":
            key = (f.file_path, f.title.split("'")[1] if "'" in f.title else f.title)
            if key in seen_pkg:
                continue
            seen_pkg.add(key)
        deduped.append(f)
    return deduped, edges, avg_cc, max_cc


_LOCAL_ROOT_CACHE: set[tuple[int, str]] = set()


def _is_local_root(top: str, local_files: set[str], local_set_cache: set[str]) -> bool:
    """Return True when a top-level name matches any local package directory or file."""
    for f in local_files:
        parts = f.split("/")
        if top in parts[:-1] or f == f"{top}.py":
            return True
        if len(parts) >= 2 and parts[0] == "src" and parts[1] == top:
            return True
    return False
