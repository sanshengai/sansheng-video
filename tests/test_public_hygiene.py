"""Public repository hygiene & secret/private-topology scrubbing gate."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]

_HOME_PREFIX = "/" + "Users" + "/"
_PK_HDR = "-----" + "BEGIN " + "(?:RSA |EC |OPENSSH )?PRIVATE KEY" + "-----"

# Generic leak patterns forbidden anywhere in the open-source sansheng-video repo
GENERIC_FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("private_loopback_proxy_port", re.compile(r"127\.0\.0\.1:17[89]\d\d")),
    ("windows_drive_path", re.compile(r"(?<![A-Za-z0-9_])[D-Z]:\\(?![sdwWbBnrtv0-9]\b)[A-Za-z0-9_\u4e00-\u9fff]{2,}")),
    ("private_mac_home_path", re.compile(_HOME_PREFIX + r"(?!<user>|alice|bob|example)[A-Za-z0-9_.-]+/")),
    ("public_non_doc_ipv4", re.compile(
        r"\b(?!(?:127\.0\.0\.1|0\.0\.0\.0|192\.0\.2\.\d+|198\.51\.100\.\d+|203\.0\.113\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+)\b)"
        r"(?:[1-9]\d?|1\d\d|2[01]\d|22[0-3])\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"
    )),
    ("private_key_header", re.compile(_PK_HDR)),
]

# Skip binary/vendored/history/gitignored dirs and this test file itself
SKIP_DIRS = {".git", ".local", ".pytest_cache", "__pycache__", "node_modules", "profile", "assets"}
SKIP_FILES = {"CHANGELOG.md", "test_public_hygiene.py"}
TEXT_EXTS = {".md", ".py", ".json", ".txt", ".yml", ".yaml", ".mjs", ".js", ".sh", ".example"}
AUTHOR_EMAIL_ALLOWED_PATHS = {"README.md", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"}


def _declared_author_email() -> str | None:
    pj = ROOT / ".claude-plugin" / "plugin.json"
    if not pj.is_file():
        return None
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
        return str((data.get("author") or {}).get("email") or "").strip() or None
    except (OSError, json.JSONDecodeError):
        return None


def scan_text(text: str, source: str = "<mem>", *, allowed_email: str | None = None) -> list[str]:
    findings: list[str] = []
    for label, pat in GENERIC_FORBIDDEN_PATTERNS:
        for m in pat.finditer(text):
            hit = m.group(0)
            if label == "email_address" and allowed_email and hit == allowed_email:
                continue
            findings.append(f"{source}: [{label}] {hit!r}")
    return findings


def _repo_candidate_files() -> list[Path]:
    files: list[Path] = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if p.name in SKIP_FILES:
            continue
        if p.suffix.lower() not in TEXT_EXTS:
            continue
        files.append(p)
    return sorted(files)


def test_public_repo_has_zero_private_leaks():
    author_email = _declared_author_email()
    findings: list[str] = []
    for p in _repo_candidate_files():
        rel = str(p.relative_to(ROOT))
        chk = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", rel])
        if chk.returncode == 0:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        allowed = author_email if rel in AUTHOR_EMAIL_ALLOWED_PATHS else None
        findings.extend(scan_text(text, source=rel, allowed_email=allowed))
    assert findings == [], "Private leaks detected in public repo:\n" + "\n".join(findings)


def test_scanner_catches_synthetic_leaks_and_ignores_rfc5737_and_empty():
    assert scan_text("", "<empty>") == []
    assert scan_text("Use doc IP 192.0.2.10 and user@example.com", "<clean>") == []

    fake_home = "/" + "Users" + "/realuser/repo"
    fake_drive = "H:" + "\\runner\\x.ps1"
    leaks = scan_text(
        f"Connect http://127.0.0.1:17801 as realperson@gmail.com from {fake_home} and {fake_drive} via 1.2.3.4",
        "<synthetic>",
    )
    labels = " ".join(leaks)
    assert "private_loopback_proxy_port" in labels
    assert "email_address" in labels
    assert "private_mac_home_path" in labels
    assert "windows_drive_path" in labels
    assert "public_non_doc_ipv4" in labels
