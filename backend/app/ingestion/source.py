"""Repository ingestion.

This module clones GitHub and GitLab repositories and extracts ZIP archives
into isolated per-scan workspaces. It never executes target repository code.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import os
import re
import shutil
import socket
import stat
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from app.core.config import settings


class IngestionError(ValueError):
    """Raised when a repository cannot be safely ingested."""


DEFAULT_IGNORE_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "bower_components", ".venv", "venv",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".nox",
    "dist", "build", ".next", ".nuxt", ".output", "out", "coverage", ".cache",
    ".parcel-cache", ".turbo", ".gradle", "target", "vendor", ".idea", ".vscode",
    "Pods", ".eggs", ".serverless", "__MACOSX",
}
DEFAULT_IGNORE_SUFFIXES = (
    ".min.js", ".min.css", ".bundle.js", ".bundle.ts", ".map", ".lock",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".woff", ".woff2",
    ".ttf", ".otf", ".pdf", ".zip", ".tar", ".gz", ".pyc", ".pyo", ".so", ".dylib",
    ".dll", ".class", ".jar", ".wasm", ".mp4", ".mp3", ".mov",
)
DEFAULT_IGNORE_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock",
    "uv.lock", "Cargo.lock", "go.sum", "composer.lock", ".DS_Store",
}


def validate_repo_url(raw_url: str, source_type: str) -> str:
    """Validate and normalize a repository URL.

    Only HTTPS URLs on public hosts are accepted. Embedded credentials and
    loopback or private network hosts are rejected to prevent SSRF.
    """
    url = (raw_url or "").strip()
    if url.startswith("git@") or url.startswith("ssh://"):
        raise IngestionError("Use an HTTPS repository URL, not SSH.")
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise IngestionError("Repository URL must use HTTPS.")
    if parsed.username or parsed.password:
        raise IngestionError("Do not embed credentials in the URL. Use the access token field.")
    host = (parsed.hostname or "").lower()
    if not host:
        raise IngestionError("Repository URL has no host name.")

    if source_type == "github" and host not in {"github.com", "www.github.com"}:
        raise IngestionError("GitHub scans require a https://github.com/... URL.")

    # Reject private, loopback, and link-local addresses.
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as error:
        raise IngestionError(f"Cannot resolve host {host}.") from error
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise IngestionError("Repository host resolves to a non-public network address.")

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2 or any(p == ".." for p in parts):
        raise IngestionError("Repository URL must include an owner and repository name, such as /owner/repo.")
    clean_path = "/".join(parts)
    if clean_path.endswith(".git"):
        clean_path = clean_path[:-4]
    canonical_host = "github.com" if host == "www.github.com" else host
    return f"https://{canonical_host}/{clean_path}"


def redact(text: str, secrets: list[str | None]) -> str:
    """Remove secret values from text before logging."""
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "***")
    return result


def dir_size_bytes(path: Path) -> int:
    """Return total file size under a directory."""
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def clone_repository(
    repository_url: str,
    source_type: str,
    branch: str | None,
    token: str | None,
    target_dir: Path,
) -> str | None:
    """Clone a repository over HTTPS without executing hooks or storing tokens.

    Returns the checked-out commit SHA.
    """
    url = validate_repo_url(repository_url, source_type)
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if target_dir.exists():
        shutil.rmtree(target_dir)

    cmd = [
        "git",
        "-c", "core.hooksPath=/dev/null",
        "-c", "credential.helper=",
        "-c", "protocol.file.allow=never",
    ]
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    # Pass Authorization headers through git config environment variables rather
    # than -c arguments so tokens never appear in process command lines.
    if token:
        import base64

        if source_type == "gitlab":
            basic = base64.b64encode(f"oauth2:{token}".encode()).decode()
            auth_header = f"Authorization: Basic {basic}"
        else:
            auth_header = f"Authorization: Bearer {token}"
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = auth_header

    cmd += ["clone", "--depth", "100", "--no-tags", "--single-branch"]
    if branch:
        cmd += ["--branch", branch]
    cmd += [url, str(target_dir)]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=settings.git_clone_timeout_seconds,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise IngestionError("Repository clone timed out.") from error

    if proc.returncode != 0:
        shutil.rmtree(target_dir, ignore_errors=True)
        detail = redact(proc.stderr.strip(), [token, url])[-500:]
        raise IngestionError(f"git clone failed: {detail or 'check URL, branch, or access token'}")

    # Enforce a post-clone size ceiling.
    max_bytes = settings.max_clone_mb * 1024 * 1024
    size = dir_size_bytes(target_dir)
    if size > max_bytes:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise IngestionError(f"Cloned repository is larger than {settings.max_clone_mb} MB.")

    # Remove git hooks from the local clone and read commit SHA.
    hooks_dir = target_dir / ".git" / "hooks"
    if hooks_dir.exists():
        shutil.rmtree(hooks_dir, ignore_errors=True)

    sha_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(target_dir),
        capture_output=True,
        text=True,
        timeout=15,
    )
    return sha_proc.stdout.strip() if sha_proc.returncode == 0 else None


def _safe_zip_member_name(raw_name: str) -> PurePosixPath:
    """Validate one ZIP member path and return a safe relative path."""
    normalized = raw_name.replace("\\", "/")
    if "\x00" in normalized:
        raise IngestionError("ZIP contains a file name with a null byte.")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise IngestionError(f"ZIP contains an absolute path: {raw_name}")
    pure = PurePosixPath(normalized)
    parts = [part for part in pure.parts if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise IngestionError(f"ZIP contains a path traversal entry: {raw_name}")
    if not parts:
        raise IngestionError(f"ZIP contains an empty path entry: {raw_name}")
    return PurePosixPath(*parts)


def extract_zip_safe(zip_path: Path, destination: Path) -> Path:
    """Extract a ZIP archive safely and return the repository root directory.

    The function rejects traversal paths, symlinks, and size bombs.
    """
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)

    max_uncompressed = settings.max_uncompressed_mb * 1024 * 1024
    try:
        archive = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as error:
        raise IngestionError("Uploaded file is not a valid ZIP archive.") from error

    with archive:
        infos = archive.infolist()
        if not infos:
            raise IngestionError("ZIP archive is empty.")
        if len(infos) > settings.max_zip_entries:
            raise IngestionError(f"ZIP contains more than {settings.max_zip_entries} entries.")

        total_size = 0
        for info in infos:
            rel = _safe_zip_member_name(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise IngestionError(f"ZIP contains a symbolic link, which is not allowed: {info.filename}")
            total_size += info.file_size
            if total_size > max_uncompressed:
                shutil.rmtree(destination, ignore_errors=True)
                raise IngestionError(f"ZIP uncompressed size exceeds {settings.max_uncompressed_mb} MB.")

            target = destination / Path(*rel.parts)
            resolved_target = target.resolve()
            if not str(resolved_target).startswith(str(destination.resolve()) + os.sep):
                shutil.rmtree(destination, ignore_errors=True)
                raise IngestionError(f"ZIP entry escapes destination: {info.filename}")

            if info.is_dir() or rel.name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with archive.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 128)
            except (zipfile.BadZipFile, RuntimeError, OSError) as error:
                shutil.rmtree(destination, ignore_errors=True)
                raise IngestionError(f"Failed to read ZIP entry {info.filename}: {error}") from error

    return find_repo_root(destination)


def find_repo_root(base: Path) -> Path:
    """Find the repository root inside an extracted archive."""
    marker_names = {
        "pyproject.toml", "package.json", "setup.py", "requirements.txt",
        "Cargo.toml", "go.mod", ".gitignore", "README.md",
    }
    current = base
    for _ in range(4):
        children = [p for p in current.iterdir() if p.name != "__MACOSX" and p.name != ".DS_Store"]
        dirs = [p for p in children if p.is_dir()]
        files = {p.name for p in children if p.is_file()}
        if files & marker_names or ".git" in {p.name for p in children}:
            return current
        if len(dirs) == 1 and not files:
            current = dirs[0]
            continue
        return current
    return current


class IgnoreMatcher:
    """Filter files and directories using default rules and .gitignore."""

    def __init__(self, root: Path) -> None:
        """Build ignore rules for a repository root."""
        self.root = root
        self.patterns: list[str] = []
        gitignore = root / ".gitignore"
        if gitignore.is_file():
            try:
                for line in gitignore.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and not line.startswith("!"):
                        self.patterns.append(line)
            except OSError:
                pass

    def is_ignored_dir(self, rel_dir: str, name: str) -> bool:
        """Return True when a directory must be skipped."""
        if name in DEFAULT_IGNORE_DIRS or name.endswith(".egg-info"):
            return True
        rel_posix = rel_dir.replace(os.sep, "/").strip("/")
        for pattern in self.patterns:
            clean = pattern.rstrip("/")
            if "/" not in clean:
                if fnmatch.fnmatch(name, clean):
                    return True
            elif PurePosixPath(rel_posix).match(clean) or PurePosixPath(rel_posix).match(clean.lstrip("/")):
                return True
        return False

    def is_ignored_file(self, rel_file: str, name: str) -> bool:
        """Return True when a file must be skipped."""
        lower = name.lower()
        if name in DEFAULT_IGNORE_NAMES or lower.endswith(DEFAULT_IGNORE_SUFFIXES):
            return True
        rel_posix = rel_file.replace(os.sep, "/")
        for pattern in self.patterns:
            clean = pattern.rstrip("/")
            if "/" not in clean:
                if fnmatch.fnmatch(name, clean):
                    return True
            elif PurePosixPath(rel_posix).match(clean) or PurePosixPath(rel_posix).match(clean.lstrip("/")):
                return True
        return False


def collect_source_files(root: Path) -> list[tuple[Path, str]]:
    """Return filtered Python, JS, and TS files as (absolute_path, relative_posix_path)."""
    matcher = IgnoreMatcher(root)
    exts = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
    found: list[tuple[Path, str]] = []
    for current_root, dirs, files in os.walk(root):
        current_path = Path(current_root)
        rel_dir = str(current_path.relative_to(root)) if current_path != root else ""
        keep_dirs = []
        for d in sorted(dirs):
            full_rel = f"{rel_dir}/{d}" if rel_dir else d
            if not matcher.is_ignored_dir(full_rel, d):
                keep_dirs.append(d)
        dirs[:] = keep_dirs
        for fname in sorted(files):
            if Path(fname).suffix.lower() not in exts:
                continue
            rel_file = f"{rel_dir}/{fname}" if rel_dir else fname
            if matcher.is_ignored_file(rel_file, fname):
                continue
            full_path = current_path / fname
            try:
                if full_path.is_symlink() or full_path.stat().st_size > settings.max_source_file_kb * 1024:
                    continue
            except OSError:
                continue
            found.append((full_path, rel_file.replace(os.sep, "/")))
            if len(found) >= settings.max_files:
                return found
    return found
