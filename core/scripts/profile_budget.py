#!/usr/bin/env python3
"""Profile Turn-0 context size and hard-directive density to prevent context rot.

Measures always-on policy, boot card, router, and local memory index files.
Warns when Turn-0 tokens or simultaneous hard directives exceed recommended budgets.

Usage:
  python3 core/scripts/profile_budget.py
  python3 core/scripts/profile_budget.py --json
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

DIRECTIVE_RX = re.compile(
    r"\b(must|never|always|do not|don't|confirm first|confirm-first|forbid|required|mandatory|binding)\b",
    re.I,
)

TURN0_FILES = [
    'AGENTS.md',
    'CLAUDE.md',
    'core/boot_card.md',
    'local/memory/INDEX.md',
]
ON_DEMAND_FILES = [
    'core/router.md',
    'local/STATUS.md',
    'local/logs/learning_log.md',
    'local/logs/run_ledger.md',
    'local/logs/sim_memory.json',
]
TURN0_TOKEN_WARN = 6000
TURN0_DIRECTIVE_WARN = 60


def measure(rel: str) -> dict:
    p = ROOT / rel
    if not p.is_file():
        return {'path': rel, 'exists': False, 'lines': 0, 'bytes': 0, 'tokens': 0, 'directives': 0}
    txt = p.read_text(encoding='utf-8-sig', errors='replace')
    b = len(txt.encode('utf-8'))
    return {
        'path': rel,
        'exists': True,
        'lines': txt.count('\n') + 1,
        'bytes': b,
        'tokens': b // 4,
        'directives': len(DIRECTIVE_RX.findall(txt)),
    }


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    turn0 = [measure(r) for r in TURN0_FILES]
    on_demand = [measure(r) for r in ON_DEMAND_FILES]
    t0_bytes = sum(x['bytes'] for x in turn0)
    t0_tok = sum(x['tokens'] for x in turn0)
    t0_dir = sum(x['directives'] for x in turn0)

    warnings = []
    if t0_tok > TURN0_TOKEN_WARN:
        warnings.append(f'Turn-0 load is ~{t0_tok} tokens (soft budget {TURN0_TOKEN_WARN}); move niche rules to packs.')
    if t0_dir > TURN0_DIRECTIVE_WARN:
        warnings.append(f'Turn-0 has {t0_dir} hard directives (soft budget {TURN0_DIRECTIVE_WARN}); prune or enforce via scripts.')

    if args.json:
        print(json.dumps({
            'turn0': turn0,
            'on_demand': on_demand,
            'turn0_totals': {'bytes': t0_bytes, 'tokens': t0_tok, 'directives': t0_dir},
            'warnings': warnings,
        }, indent=2))
        return 0

    print(f'{"FILE":<30} {"TIER":<10} {"LINES":>6} {"BYTES":>8} {"~TOK":>6} {"DIR":>4}')
    print('-' * 70)
    for x in turn0:
        if x['exists']:
            print(f'{x["path"]:<30} {"turn-0":<10} {x["lines"]:>6} {x["bytes"]:>8,} {x["tokens"]:>6,} {x["directives"]:>4}')
    for x in on_demand:
        if x['exists']:
            print(f'{x["path"]:<30} {"on-demand":<10} {x["lines"]:>6} {x["bytes"]:>8,} {x["tokens"]:>6,} {x["directives"]:>4}')
    print('-' * 70)
    print(f'Turn-0 total: {t0_bytes:,} bytes (~{t0_tok:,} tokens), {t0_dir} hard directives')
    for w in warnings:
        print(f'WARN: {w}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
