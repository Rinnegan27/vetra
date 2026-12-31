"""Hardcoded credential detection."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from app.analyzers.base import RawFinding
from app.ingestion.profile import RepoProfile, is_example_or_doc_path, is_test_path


# High-signal provider token prefixes.
PREFIX_PATTERNS = [
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{18,}\b")),
    ("OpenAI-style API key", re.compile(r"\bsk-[A-Za-z0-9_\-]{24,}\b")),
    ("Stripe live key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b")),
    ("AWS access key ID", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
]

ASSIGN_PATTERN = re.compile(
    r"""(?ix)
    \b(api[_-]?key|secret[_-]?key|secret|access[_-]?token|auth[_-]?token|private[_-]?key|password|passwd|client[_-]?secret)\b
    \s*[:=]\s*
    ["']([^"'\n]{10,160})["']
    """
)

PLACEHOLDER_WORDS = {
    "password", "passwd", "secret", "changeme", "change-me", "example", "sample", "placeholder",
    "dummy", "redacted", "not-a-real-key", "your-api-key", "your_api_key", "your-token", "insert-key",
    "todo", "fixme", "none", "null", "undefined", "true", "false", "test-token", "fake-key", "foobar",
    "your-key-here", "replace-me", "replace-me-with-key",
}


def shannon_entropy(value: str) -> float:
    """Compute Shannon entropy in bits per character."""
    if not value:
        return 0.0
    counts = Counter(value)
    n = len(value)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _looks_placeholder(value: str) -> bool:
    low = value.lower().strip()
    if low in PLACEHOLDER_WORDS:
        return True
    if any(marker in low for marker in ("example", "your_", "your-", "placeholder", "dummy", "changeme", "xxx", "test_", "test-", "fake", "sample")):
        return True
    # Common fixture passwords and phrases used in unit tests.
    if low.startswith(("password", "passwd", "secret")) and len(low) <= 20 and not any(c in value for c in ("$", "{", "!")):
        if low.rstrip("0123456789") in ("password", "passwd", "secret", "mypassword", "mysecret"):
            return True
    if value.startswith(("${", "<", "{{", "os.environ", "process.env")):
        return True
    if len(set(value)) < 4:
        return True
    # Short pure-alphabetic words are English words or passphrases, not random credentials.
    if value.isalpha() and len(value) < 24:
        return True
    return False


def scan_secrets(profile: RepoProfile) -> list[RawFinding]:
    """Scan source files for hardcoded secrets and credentials."""
    findings: list[RawFinding] = []
    for full_path, rel in profile.source_files:
        is_test = is_test_path(rel) or is_example_or_doc_path(rel)
        try:
            lines = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        for idx, line in enumerate(lines, start=1):
            # Ignore URLs with basic auth in comments only partially; check prefixes first.
            matched_prefix: str | None = None
            matched_value = ""
            for label, pattern in PREFIX_PATTERNS:
                m = pattern.search(line)
                if m:
                    matched_prefix = label
                    matched_value = m.group(0)
                    break
            if matched_prefix:
                if "EXAMPLE" in matched_value or matched_value.startswith("-----BEGIN"):
                    if matched_value.startswith("-----BEGIN") and is_test:
                        continue
                    if "EXAMPLE" in matched_value:
                        continue
                findings.append(
                    RawFinding(
                        rule_id="SEC-SECRET-PREFIX",
                        category="security",
                        severity="low" if is_test else "critical",
                        confidence=0.35 if is_test else 0.95,
                        title=f"Hardcoded {matched_prefix} in source" + (" (test/example)" if is_test else ""),
                        description=f"A value matching the format of a {matched_prefix} is assigned in source code.",
                        impact="Committed credentials can be read by anyone with repository access and abused to access external services.",
                        remediation="Revoke and rotate the exposed credential immediately. Load secrets from environment variables or a secret manager.",
                        file_path=rel,
                        line_start=idx,
                        line_end=idx,
                        snippet=line.strip()[:220],
                    )
                )
                continue

            for m in ASSIGN_PATTERN.finditer(line):
                key_name, value = m.group(1), m.group(2)
                if _looks_placeholder(value):
                    continue
                # Skip URLs that merely contain a word like secret in query strings.
                if value.startswith(("http://", "https://")) and "@" not in value:
                    continue
                entropy = shannon_entropy(value)
                if is_test:
                    # Test fixtures and docs rarely hold real credentials; require long, high-entropy values.
                    if len(value) < 18 or entropy < 4.0:
                        continue
                elif entropy < 3.2:
                    continue
                findings.append(
                    RawFinding(
                        rule_id="SEC-SECRET-GENERIC",
                        category="security",
                        severity="low" if is_test else "high",
                        confidence=0.4 if is_test else 0.85,
                        title=f"Possible hardcoded credential in '{key_name}'" + (" (test/example)" if is_test else ""),
                        description=f"The variable '{key_name}' is assigned a high-entropy literal value of {len(value)} characters.",
                        impact="Hardcoded credentials are exposed to anyone with source access and are difficult to rotate without code changes.",
                        remediation="Replace the literal with an environment variable or secret manager lookup, and rotate the credential if it is real.",
                        file_path=rel,
                        line_start=idx,
                        line_end=idx,
                        snippet=line.strip()[:220],
                    )
                )
                break  # One credential finding per line is enough.

    # Cap test/example secret findings to avoid noise on fixture-heavy repos.
    prod = [f for f in findings if f.severity != "low"]
    test_ex = [f for f in findings if f.severity == "low"][:3]
    return prod + test_ex
