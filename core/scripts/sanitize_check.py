#!/usr/bin/env python3
"""Sanitizer and secret/privacy gate for public second-brain repositories.

Scans workspace files (or exact git-staged index blobs via --staged) for:
  - Hardcoded macOS/Linux/Windows home directory paths
  - Non-example email addresses
  - Common API/PAT/bot tokens and private key headers (GitHub, GitLab, OpenAI, Slack, AWS, Google, PEM)
  - Optional Unicode em/en dashes (--no-dashes)
  - Optional user-supplied private patterns from local/settings/privacy_patterns.txt
    and/or --extra-patterns-file (kept git-ignored so company or personal terms never enter git)

Never echoes matched secret text to stdout (prints file:line and rule label only).

Usage:
  python3 core/scripts/sanitize_check.py
  python3 core/scripts/sanitize_check.py --staged
  python3 core/scripts/sanitize_check.py --extra-patterns-file /path/to/private_terms.txt
  python3 core/scripts/sanitize_check.py --install-hook [--force]
"""
from __future__ import annotations
import argparse
import re
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

TOP_SKIP = {'.git', 'local', 'work'}
ANY_SKIP = {'__pycache__', 'node_modules', '.git'}
ALLOWED_EMAIL = re.compile(r'@example\.(?:com|org|net)$', re.I)

BUILTIN_PATTERNS = [
    ('unix home path', re.compile(r'/(?:Users|home)/(?!<)[^\s/\\<>:"|?*`\'"]+')),
    ('windows home path', re.compile(r'(?<![A-Za-z])[A-Za-z]:[/\\]Users[/\\](?!<)[^\s/\\<>:"|?*`\'"]+', re.I)),
    ('email address', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')),
    ('secret token', re.compile(
        r'\b(?:glpat-[A-Za-z0-9_-]{10,}|gh[pos]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|'
        r'sk-[A-Za-z0-9_-]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,})\b|'
        r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'
    )),
]


def load_pattern_file(path: Path, label: str) -> list[tuple[str, re.Pattern]]:
    if not path.is_file():
        return []
    out = []
    for raw in path.read_text(encoding='utf-8-sig').splitlines():
        s = raw.strip()
        if not s or s.startswith('#'):
            continue
        out.append((label, re.compile(s, re.I)))
    return out


def collect_staged_blobs() -> list[tuple[str, bytes]]:
    """Read exact staged blob bytes directly from Git's index (never the working tree)."""
    p = subprocess.run(
        ['git', '-C', str(ROOT), 'diff', '--cached', '--name-only', '-z', '--diff-filter=ACMR'],
        capture_output=True, check=False,
    )
    if p.returncode != 0:
        raise RuntimeError(f'git diff --cached failed: {p.stderr.decode("utf-8", "replace").strip()}')
    names = [b.decode('utf-8', 'surrogateescape') for b in p.stdout.split(b'\x00') if b]
    if not names:
        return []
    # Resolve exact index SHA for each staged path via ls-files --stage -z
    p2 = subprocess.run(
        ['git', '-C', str(ROOT), 'ls-files', '--stage', '-z', '--', *names],
        capture_output=True, check=False,
    )
    if p2.returncode != 0:
        raise RuntimeError(f'git ls-files --stage failed: {p2.stderr.decode("utf-8", "replace").strip()}')
    blobs: list[tuple[str, bytes]] = []
    for entry in p2.stdout.split(b'\x00'):
        if not entry or b'\t' not in entry:
            continue
        meta, raw_path = entry.split(b'\t', 1)
        parts = meta.decode('ascii', 'replace').split()
        if len(parts) < 2:
            continue
        sha = parts[1]
        rel = raw_path.decode('utf-8', 'replace')
        cat = subprocess.run(['git', '-C', str(ROOT), 'cat-file', 'blob', sha], capture_output=True, check=False)
        if cat.returncode != 0:
            raise RuntimeError(f'git cat-file blob failed for {rel}: {cat.stderr.decode("utf-8", "replace").strip()}')
        blobs.append((rel, cat.stdout))
    return sorted(blobs, key=lambda x: x[0])


def collect_workspace_blobs() -> list[tuple[str, bytes]]:
    blobs: list[tuple[str, bytes]] = []
    for f in sorted(ROOT.rglob('*')):
        parts = f.relative_to(ROOT).parts
        if parts[0] in TOP_SKIP or (ANY_SKIP & set(parts)):
            continue
        rel = f.relative_to(ROOT).as_posix()
        if f.is_symlink():
            blobs.append((rel, str(f.readlink()).encode('utf-8', 'replace')))
        elif f.is_file():
            blobs.append((rel, f.read_bytes()))
    return blobs


def scan_blobs(blobs: list[tuple[str, bytes]], extra_patterns: list[tuple[str, re.Pattern]], no_dashes: bool) -> tuple[list[str], list[str], list[str]]:
    hits: list[str] = []
    skipped_binary: list[str] = []
    non_utf8: list[str] = []
    pats = BUILTIN_PATTERNS + extra_patterns
    if no_dashes:
        pats = pats + [('em/en dash', re.compile(r'[\u2013\u2014]'))]
    for rel, raw in blobs:
        if b'\x00' in raw:
            skipped_binary.append(rel)
            continue
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            non_utf8.append(rel)
            text = raw.decode('latin-1')
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, rx in pats:
                for m in rx.finditer(line):
                    if label == 'email address' and ALLOWED_EMAIL.search(m.group(0)):
                        continue
                    hits.append(f'{rel}:{lineno}: [{label}]')
    return hits, skipped_binary, non_utf8


def install_pre_commit_hook(force: bool) -> int:
    p = subprocess.run(
        ['git', '-C', str(ROOT), 'rev-parse', '--git-path', 'hooks/pre-commit'],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        print('ERROR: not a git repository; cannot resolve hooks/pre-commit.', file=sys.stderr)
        return 2
    hook_path = Path(p.stdout.strip())
    if not hook_path.is_absolute():
        hook_path = (ROOT / hook_path).resolve()
    if hook_path.exists() and not force:
        existing = hook_path.read_text(encoding='utf-8', errors='replace')
        if 'core/scripts/sanitize_check.py --staged' not in existing:
            print(f'ERROR: existing pre-commit hook at {hook_path}; pass --force to overwrite.', file=sys.stderr)
            return 2
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_body = (
        '#!/bin/sh\n'
        '# Installed by core/scripts/sanitize_check.py --install-hook\n'
        'set -e\n'
        'if command -v py >/dev/null 2>&1 && py -3 --version >/dev/null 2>&1; then\n'
        '  exec py -3 core/scripts/sanitize_check.py --staged\n'
        'elif command -v python3 >/dev/null 2>&1; then\n'
        '  exec python3 core/scripts/sanitize_check.py --staged\n'
        'else\n'
        '  exec python core/scripts/sanitize_check.py --staged\n'
        'fi\n'
    )
    hook_path.write_text(hook_body, encoding='utf-8', newline='\n')
    try:
        st = hook_path.stat()
        hook_path.chmod(st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    print(f'INSTALLED pre-commit hook: {hook_path}')
    return 0


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--staged', action='store_true', help='Scan exact git-staged index blobs')
    ap.add_argument('--no-dashes', action='store_true', help='Also fail on Unicode em/en dashes (U+2013, U+2014)')
    ap.add_argument('--extra-patterns-file', type=Path, default=None, help='Optional external file of extra regex lines to block')
    ap.add_argument('--install-hook', action='store_true', help='Install a local pre-commit hook running --staged')
    ap.add_argument('--force', action='store_true', help='Allow --install-hook to overwrite an existing hook')
    args = ap.parse_args()

    if args.install_hook:
        return install_pre_commit_hook(args.force)

    extra = load_pattern_file(ROOT / 'local/settings/privacy_patterns.txt', 'local privacy pattern')
    if args.extra_patterns_file is not None:
        if not args.extra_patterns_file.is_file():
            print(f'ERROR: missing --extra-patterns-file: {args.extra_patterns_file}', file=sys.stderr)
            return 2
        extra += load_pattern_file(args.extra_patterns_file, 'extra blocked pattern')

    blobs = collect_staged_blobs() if args.staged else collect_workspace_blobs()
    hits, skipped_binary, non_utf8 = scan_blobs(blobs, extra, args.no_dashes)
    for rel in non_utf8:
        print(f'WARN: non-UTF-8 text scanned via latin-1 fallback: {rel}')
    scope = 'staged blobs' if args.staged else 'workspace files'
    bin_note = f', {len(skipped_binary)} binary skipped' if skipped_binary else ''
    if hits:
        print(f'FAIL: sanitizer found {len(hits)} issue(s) across {len(blobs)} {scope}{bin_note}:')
        for h in hits:
            print('  ' + h)
        return 1
    print(f'PASS: sanitizer clean ({len(blobs)} {scope} scanned{bin_note}, 0 leaks).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
