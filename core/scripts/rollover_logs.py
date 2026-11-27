#!/usr/bin/env python3
"""Roll over old local/ status, run-ledger, and closed learning-log entries into local/logs/archive/.

Keeps live local/ files small without deleting history. Cross-platform (macOS, Linux, Windows).

Usage:
  python3 core/scripts/rollover_logs.py            # dry run
  python3 core/scripts/rollover_logs.py --write    # archive old entries
"""
from __future__ import annotations
import argparse
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

DATE_RX = re.compile(r'(20\d\d)-(\d\d)-(\d\d)')
CLOSED_RX = re.compile(r'\[(done→|done->|archived→|archived->)[^\]]*\]\s*$')
POINTER = '> Older entries: `local/logs/archive/` (moved by `core/scripts/rollover_logs.py`; nothing is deleted).'


def first_date(text: str) -> date | None:
    m = DATE_RX.search(text)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def quarter(d: date) -> str:
    return f'{d.year}-Q{(d.month - 1) // 3 + 1}'


def split_status(text: str, cutoff: date):
    lines = text.splitlines()
    head = next((i for i, l in enumerate(lines) if l.lower().startswith('## session log')), None)
    if head is None:
        return text, {}, 0
    tail_idx = next((i for i in range(head + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
    keep, moved, entries, cur, cur_date = lines[:head + 1], {}, [], None, None
    for l in lines[head + 1:tail_idx]:
        if l.startswith('- '):
            d = first_date(l[:40]) or cur_date
            cur, cur_date = [l], d
            entries.append((d, cur))
        elif cur is not None:
            cur.append(l)
        else:
            entries.append((None, [l]))
    n = 0
    for d, block in entries:
        if d is not None and d < cutoff and block[0].startswith('- '):
            moved.setdefault(quarter(d), []).extend(block)
            n += 1
        else:
            keep.extend(block)
    if n and POINTER not in keep:
        keep[head + 1:head + 1] = ['', POINTER]
    keep.extend(lines[tail_idx:])
    return '\n'.join(keep) + '\n', moved, n


def split_ledger(text: str, cutoff: date):
    lines = text.splitlines()
    sep = next((i for i, l in enumerate(lines) if re.match(r'^\|\s*-', l)), None)
    if sep is None:
        return text, {}, 0, []
    header = lines[sep - 1:sep + 1]
    keep, moved, n = lines[:sep + 1], {}, 0
    for l in lines[sep + 1:]:
        d = first_date(l[:18]) if l.startswith('| 20') else None
        if d is not None and d < cutoff:
            moved.setdefault(quarter(d), []).append(l)
            n += 1
        else:
            keep.append(l)
    if n and POINTER not in keep:
        keep.insert(1, '')
        keep.insert(2, POINTER)
    return '\n'.join(keep) + '\n', moved, n, header


def split_learning(text: str, run_q: str):
    parts = re.split(r'(?m)^(?=## )', text)
    keep, moved, n = [parts[0]], [], 0
    for p in parts[1:]:
        title = p.split('\n', 1)[0]
        if CLOSED_RX.search(title):
            moved.append(p.rstrip('\n') + '\n')
            n += 1
        else:
            keep.append(p)
    out = ''.join(keep)
    return out, ({run_q: moved} if n else {}), n


def append_archive(path: Path, title: str, preamble: list[str], blocks: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = path.read_text(encoding='utf-8-sig')
        sep = '' if existing.endswith('\n') else '\n'
        path.write_text(existing + sep + '\n'.join(blocks).rstrip('\n') + '\n', encoding='utf-8', newline='\n')
    else:
        path.write_text('\n'.join([title, '', *preamble, *blocks]).rstrip('\n') + '\n', encoding='utf-8', newline='\n')


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--status-days', type=int, default=7)
    ap.add_argument('--ledger-days', type=int, default=14)
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    today = date.today()
    arch = ROOT / 'local/logs/archive'

    st_path = ROOT / 'local/STATUS.md'
    lg_path = ROOT / 'local/logs/run_ledger.md'
    ll_path = ROOT / 'local/logs/learning_log.md'

    summary = []
    if st_path.is_file():
        st_new, st_moved, st_n = split_status(st_path.read_text(encoding='utf-8-sig'), today - timedelta(days=a.status_days))
        summary.append(f'local/STATUS.md: {st_n} entries older than {a.status_days}d -> {sorted(st_moved)}')
        if a.write and st_n:
            for q, blocks in st_moved.items():
                append_archive(arch / f'STATUS_session_log_{q}.md', f'# STATUS session log archive ({q})', [], blocks)
            st_path.write_text(st_new, encoding='utf-8', newline='\n')
    if lg_path.is_file():
        lg_new, lg_moved, lg_n, lg_head = split_ledger(lg_path.read_text(encoding='utf-8-sig'), today - timedelta(days=a.ledger_days))
        summary.append(f'local/logs/run_ledger.md: {lg_n} rows older than {a.ledger_days}d -> {sorted(lg_moved)}')
        if a.write and lg_n:
            for q, rows in lg_moved.items():
                append_archive(arch / f'run_ledger_{q}.md', f'# Run ledger archive ({q})', lg_head, rows)
            lg_path.write_text(lg_new, encoding='utf-8', newline='\n')
    if ll_path.is_file():
        ll_new, ll_moved, ll_n = split_learning(ll_path.read_text(encoding='utf-8-sig'), quarter(today))
        summary.append(f'local/logs/learning_log.md: {ll_n} closed entries -> {sorted(ll_moved)}')
        if a.write and ll_n:
            for q, blocks in ll_moved.items():
                append_archive(arch / f'learning_log_closed_{q}.md', f'# Learning log closed archive ({q})', [], blocks)
            ll_path.write_text(ll_new, encoding='utf-8', newline='\n')

    print(('WROTE' if a.write else 'DRY RUN') + f' ({today.isoformat()})')
    for line in summary:
        print('  ' + line)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
