#!/usr/bin/env python3
"""Render canonical global prompts (core + optional local overlay + runtime delta) to Gemini, Claude, and Codex.

Cross-platform (macOS, Linux, Windows). Uses Python standard library only.
Preflights all source and destination targets before writing any file, refuses to overwrite
or pass --check on symlinks, preserves existing restrictive permissions, and supports --check drift mode.

Usage:
  python3 core/scripts/sync_global_prompts.py --src templates/global_prompts --overlay local/global_prompts/overlay.md --out tmp/rendered
  python3 core/scripts/sync_global_prompts.py --src templates/global_prompts --overlay local/global_prompts/overlay.md --live
  python3 core/scripts/sync_global_prompts.py --src templates/global_prompts --overlay local/global_prompts/overlay.md --live --check
"""
from __future__ import annotations
import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

TARGETS = {
    'gemini': ('delta_gemini.md', 'gemini_GEMINI.md', Path('~/.gemini/GEMINI.md')),
    'claude': ('delta_claude.md', 'claude_CLAUDE.md', Path('~/.claude/CLAUDE.md')),
    'codex': ('delta_codex.md', 'codex_AGENTS.md', Path('~/.codex/AGENTS.md')),
}

COMMENT_ONLY_RX = re.compile(r'^\s*(?:<!--[\s\S]*?-->\s*)*$')


def preflight_destinations(dests: dict[str, Path]) -> None:
    """Validate all target paths before writing any single file so partial writes cannot occur."""
    for rt, dst in dests.items():
        if dst.is_symlink():
            raise RuntimeError(f'Refusing to touch symlink target [{rt}]: {dst}')
        if dst.is_dir():
            raise RuntimeError(f'Refusing to overwrite directory target [{rt}]: {dst}')


def atomic_write_lf(dst: Path, content: str) -> None:
    if dst.is_symlink():
        raise RuntimeError(f'Refusing to overwrite symlink target: {dst}')
    if dst.is_dir():
        raise RuntimeError(f'Refusing to overwrite directory target: {dst}')
    existing_mode: int | None = None
    if dst.is_file():
        try:
            existing_mode = dst.stat().st_mode & 0o777
        except OSError:
            existing_mode = None
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.sync_prompt_', dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(content)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp_path, existing_mode if existing_mode is not None else 0o644)
        except OSError:
            pass
        os.replace(tmp_path, dst)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def render_all(src_dir: Path, overlay_path: Path | None = None) -> dict[str, str]:
    core_path = src_dir / 'core.md'
    if not core_path.is_file():
        raise FileNotFoundError(f'Missing canonical core prompt: {core_path}')
    core = core_path.read_text(encoding='utf-8-sig').strip()
    if not core:
        raise ValueError(f'Empty canonical core prompt: {core_path}')

    overlay_body = ''
    if overlay_path is not None:
        if not overlay_path.is_file():
            raise FileNotFoundError(f'Missing explicit --overlay file: {overlay_path}')
        raw_ov = overlay_path.read_text(encoding='utf-8-sig')
        if not COMMENT_ONLY_RX.match(raw_ov):
            overlay_body = raw_ov.strip()
    else:
        default_ov = src_dir / 'overlay.md'
        if default_ov.is_file():
            raw_ov = default_ov.read_text(encoding='utf-8-sig')
            if not COMMENT_ONLY_RX.match(raw_ov):
                overlay_body = raw_ov.strip()

    rendered: dict[str, str] = {}
    for rt, (delta_name, _, _) in TARGETS.items():
        delta_path = src_dir / delta_name
        if not delta_path.is_file():
            raise FileNotFoundError(f'Missing runtime delta: {delta_path}')
        delta = delta_path.read_text(encoding='utf-8-sig').strip()
        parts = [core]
        if overlay_body:
            parts.append(overlay_body)
        if delta:
            parts.append(delta)
        rendered[rt] = '\n\n'.join(parts) + '\n'
    return rendered


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--src', type=Path, required=True, help='Directory holding core.md and delta_<runtime>.md')
    ap.add_argument('--overlay', type=Path, default=None, help='Optional explicit local overlay Markdown file (fails if missing)')
    ap.add_argument('--out', type=Path, default=None, help='Output directory for rendered files')
    ap.add_argument('--live', action='store_true', help='Write or check live ~/.gemini/GEMINI.md, ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md')
    ap.add_argument('--check', action='store_true', help='Check for drift only; exit 1 if any target differs, is missing, or is a symlink')
    args = ap.parse_args()

    if args.live and args.out is not None:
        ap.error('Specify either --live or --out, not both')
    if not args.live and args.out is None:
        ap.error('Specify either --live or --out')

    src_dir = args.src.expanduser().resolve()
    ov_path = args.overlay.expanduser().resolve() if args.overlay is not None else None
    rendered = render_all(src_dir, ov_path)
    dests = {
        rt: (live_path.expanduser() if args.live else (args.out.expanduser() / out_name))
        for rt, (_, out_name, live_path) in TARGETS.items()
    }

    if args.check:
        drifted = False
        for rt, dst in dests.items():
            if dst.is_symlink():
                print(f'DRIFT [{rt}]: symlink target refused ({dst})')
                drifted = True
            elif not dst.is_file():
                print(f'DRIFT [{rt}]: missing {dst}')
                drifted = True
            else:
                actual = dst.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
                if actual != rendered[rt]:
                    print(f'DRIFT [{rt}]: {dst} differs from canonical source')
                    drifted = True
        if drifted:
            return 1
        print('OK: all 3 global prompts match canonical source.')
        return 0

    preflight_destinations(dests)
    for rt, dst in dests.items():
        expected = rendered[rt]
        atomic_write_lf(dst, expected)
        b = len(expected.encode('utf-8'))
        lines = expected.count('\n')
        print(f'SYNCED [{rt}]: {dst} ({b} B, {lines} lines)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
