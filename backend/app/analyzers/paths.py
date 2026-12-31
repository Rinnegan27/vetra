"""Shared path resolution helpers for imports."""

from __future__ import annotations

from pathlib import PurePosixPath


JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".json", ".d.ts")


def resolve_js_relative(from_rel: str, specifier: str, file_set: set[str]) -> str | None:
    """Resolve a relative JS/TS import specifier to a repository file path."""
    base = PurePosixPath(from_rel).parent
    target = base / specifier
    parts: list[str] = []
    for part in target.parts:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    if not parts:
        return None
    norm = "/".join(parts)

    candidates = [norm]
    for ext in JS_EXTENSIONS:
        candidates.append(norm + ext)
    for ext in JS_EXTENSIONS:
        candidates.append(f"{norm}/index{ext}")

    for cand in candidates:
        if cand in file_set:
            return cand
    # Also handle imports without extension that map to .js emitted names.
    if norm.endswith(".js"):
        for ext in (".ts", ".tsx", ".jsx"):
            alt = norm[:-3] + ext
            if alt in file_set:
                return alt
    return None


def package_root_of(specifier: str) -> str:
    """Return the package root of a bare JS import specifier."""
    parts = specifier.split("/")
    if specifier.startswith("@") and len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0]
