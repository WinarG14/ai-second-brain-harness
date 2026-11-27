#!/usr/bin/env python3
"""Offline Self-Improvement Memory (SIM) CLI for continual harness optimization.

Adapted from arXiv:2611.18856 (Self-Improvement Memory Enables Continual Recursive
Self-Improvement, Appendix D.3):
- Stored in local/logs/sim_memory.json (git-ignored, optimizer-only, never loaded at Turn 0).
- Keyed by root-cause hypothesis (P001, P002, ...).
- Tracks ordered attempts with provenance (runtime, policy_model, domain), pre-edit
  predictions (`predicted`), post-run measured outcomes (`fixed`, `missed`), and explicit
  `retired`/`superseded` lifecycle so negative results and model-specific edits stay visible.

Usage:
  python3 core/scripts/sim.py validate
  python3 core/scripts/sim.py list
  python3 core/scripts/sim.py transfer-audit --target-model <model>
  python3 core/scripts/sim.py add-problem --root-cause "..." --runtime claude --model ... --domain ... --edit "..." --rationale "..." --predicted case1 case2
  python3 core/scripts/sim.py add-attempt --problem-id P001 --runtime ... --model ... --domain ... --edit "..." --rationale "..." --predicted case1
  python3 core/scripts/sim.py score-attempt --problem-id P001 --fixed case1 --missed case2
  python3 core/scripts/sim.py retire --problem-id P001 --reason "..."
"""
from __future__ import annotations
import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

DEFAULT_PATH = ROOT / 'local/logs/sim_memory.json'
VALID_STATUSES = {'open', 'partial', 'verified', 'retired'}
VALID_OUTCOMES = {'pending', 'fixed', 'partial', 'missed', 'regressed', 'superseded'}


def load_sim(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save_sim(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def validate_data(data: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(data, dict):
        return ['Root JSON must be an object']
    for k in ('schema_version', 'next_id', 'aliases', 'problems'):
        if k not in data:
            errs.append(f'Missing top-level key: {k}')
    if errs:
        return errs
    problems = data['problems']
    if not isinstance(problems, list):
        return ['problems must be a list']
    seen_ids: set[str] = set()
    max_num = 0
    for idx, p in enumerate(problems):
        pid = p.get('id', f'<index {idx}>')
        if pid in seen_ids:
            errs.append(f'Duplicate problem id: {pid}')
        seen_ids.add(pid)
        if isinstance(pid, str) and pid.startswith('P') and pid[1:].isdigit():
            max_num = max(max_num, int(pid[1:]))
        else:
            errs.append(f'Invalid problem id format (expected P001): {pid}')
        if not str(p.get('root_cause', '')).strip():
            errs.append(f'{pid}: missing root_cause')
        if p.get('status') not in VALID_STATUSES:
            errs.append(f'{pid}: invalid status {p.get("status")!r}')
        attempts = p.get('attempts')
        if not isinstance(attempts, list) or not attempts:
            errs.append(f'{pid}: must have at least one attempt')
            continue
        for a_idx, a in enumerate(attempts, 1):
            apfx = f'{pid} attempt #{a_idx}'
            for req in ('date', 'runtime', 'policy_model', 'domain', 'edit', 'rationale'):
                if not str(a.get(req, '')).strip():
                    errs.append(f'{apfx}: missing {req}')
            if not isinstance(a.get('files'), list):
                errs.append(f'{apfx}: files must be a list')
            if not isinstance(a.get('predicted'), list) or not a['predicted']:
                errs.append(f'{apfx}: predicted must be a non-empty list')
            for arr in ('fixed', 'missed'):
                if not isinstance(a.get(arr), list):
                    errs.append(f'{apfx}: {arr} must be a list')
            if a.get('outcome') not in VALID_OUTCOMES:
                errs.append(f'{apfx}: invalid outcome {a.get("outcome")!r}')
    if isinstance(data.get('next_id'), int) and data['next_id'] <= max_num:
        errs.append(f'next_id ({data["next_id"]}) must exceed highest problem id ({max_num})')
    for alias, target in (data.get('aliases') or {}).items():
        if target not in seen_ids:
            errs.append(f'Alias {alias} -> {target} points to unknown problem id')
    return errs


def cmd_validate(args) -> int:
    path = Path(args.path)
    if not path.is_file():
        print(f'FAIL: SIM file not found: {path}')
        return 1
    try:
        data = load_sim(path)
    except ValueError as exc:
        print(f'FAIL: invalid JSON: {exc}')
        return 1
    errs = validate_data(data)
    if errs:
        print('\n'.join('FAIL: ' + e for e in errs))
        return 1
    total_attempts = sum(len(p['attempts']) for p in data['problems'])
    print(f'PASS: {len(data["problems"])} SIM problems, {total_attempts} attempts valid ({path.name})')
    return 0


def cmd_list(args) -> int:
    data = load_sim(Path(args.path))
    if not data['problems']:
        print('SIM memory is empty (0 problems recorded).')
        return 0
    print(f'{"ID":<6} {"STATUS":<10} {"ATT":>3} {"LATEST_MODEL":<22} {"FIXED/PRED":>10}  ROOT CAUSE')
    print('-' * 92)
    for p in data['problems']:
        last = p['attempts'][-1]
        ratio = f'{len(last["fixed"])}/{len(last["predicted"])}'
        rc = p['root_cause']
        if len(rc) > 46:
            rc = rc[:43] + '...'
        print(f'{p["id"]:<6} {p["status"]:<10} {len(p["attempts"]):>3} {last["policy_model"]:<22} {ratio:>10}  {rc}')
    return 0


def cmd_transfer_audit(args) -> int:
    """Flag active entries evolved on another model so cross-model negative transfer is reassessed."""
    data = load_sim(Path(args.path))
    target = args.target_model.lower()
    flagged = []
    for p in data['problems']:
        if p['status'] == 'retired':
            continue
        models = sorted({a['policy_model'] for a in p['attempts']})
        if not any(target in m.lower() or m.lower() == 'all' for m in models):
            flagged.append((p['id'], p['status'], models, p['root_cause']))
    if not flagged:
        print(f'No cross-model transfer risks flagged for target model {args.target_model!r}.')
        return 0
    print(f'Cross-model transfer audit for target={args.target_model} ({len(flagged)} entries to reassess):')
    for pid, st, models, rc in flagged:
        print(f'  - {pid} [{st}] evolved_on={", ".join(models)}: {rc}')
    return 0


def cmd_add_problem(args) -> int:
    path = Path(args.path)
    data = load_sim(path)
    pid = f'P{data["next_id"]:03d}'
    data['next_id'] += 1
    entry = {
        'id': pid,
        'root_cause': args.root_cause,
        'opened_date': date.today().isoformat(),
        'status': 'open',
        'attempts': [{
            'attempt_id': 1,
            'date': date.today().isoformat(),
            'runtime': args.runtime,
            'policy_model': args.model,
            'domain': args.domain,
            'edit': args.edit,
            'files': args.files or [],
            'rationale': args.rationale,
            'predicted': args.predicted,
            'fixed': [],
            'missed': [],
            'outcome': 'pending',
        }],
    }
    data['problems'].append(entry)
    save_sim(path, data)
    print(f'Added {pid}: {args.root_cause}')
    return 0


def cmd_add_attempt(args) -> int:
    path = Path(args.path)
    data = load_sim(path)
    prob = next((p for p in data['problems'] if p['id'] == args.problem_id), None)
    if not prob:
        print(f'ERROR: problem {args.problem_id} not found', file=sys.stderr)
        return 1
    next_att = max((a.get('attempt_id', 0) for a in prob['attempts']), default=0) + 1
    prob['attempts'].append({
        'attempt_id': next_att,
        'date': date.today().isoformat(),
        'runtime': args.runtime,
        'policy_model': args.model,
        'domain': args.domain,
        'edit': args.edit,
        'files': args.files or [],
        'rationale': args.rationale,
        'predicted': args.predicted,
        'fixed': [],
        'missed': [],
        'outcome': 'pending',
    })
    prob['status'] = 'open'
    save_sim(path, data)
    print(f'Appended attempt #{next_att} to {prob["id"]}')
    return 0


def cmd_score_attempt(args) -> int:
    path = Path(args.path)
    data = load_sim(path)
    prob = next((p for p in data['problems'] if p['id'] == args.problem_id), None)
    if not prob:
        print(f'ERROR: problem {args.problem_id} not found', file=sys.stderr)
        return 1
    att = prob['attempts'][-1] if args.attempt is None else next(
        (a for a in prob['attempts'] if a.get('attempt_id') == args.attempt), None
    )
    if not att:
        print('ERROR: attempt not found', file=sys.stderr)
        return 1
    att['fixed'] = args.fixed or []
    att['missed'] = args.missed or []
    if args.evidence:
        att['evidence'] = args.evidence
    if args.regressed:
        att['outcome'] = 'regressed'
        prob['status'] = 'open'
    elif att['fixed'] and not att['missed']:
        att['outcome'] = 'fixed'
        prob['status'] = 'verified'
    elif att['fixed'] and att['missed']:
        att['outcome'] = 'partial'
        prob['status'] = 'partial'
    else:
        att['outcome'] = 'missed'
        prob['status'] = 'open'
    save_sim(path, data)
    print(f'Scored {prob["id"]} attempt #{att["attempt_id"]}: outcome={att["outcome"]}, status={prob["status"]}')
    return 0


def cmd_retire(args) -> int:
    path = Path(args.path)
    data = load_sim(path)
    prob = next((p for p in data['problems'] if p['id'] == args.problem_id), None)
    if not prob:
        print(f'ERROR: problem {args.problem_id} not found', file=sys.stderr)
        return 1
    prob['status'] = 'retired'
    prob['retired_date'] = date.today().isoformat()
    prob['retired_reason'] = args.reason
    save_sim(path, data)
    print(f'Retired {prob["id"]}: {args.reason}')
    return 0


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)

    p_val = sub.add_parser('validate')
    p_val.add_argument('--path', default=str(DEFAULT_PATH))
    p_val.set_defaults(func=cmd_validate)

    p_ls = sub.add_parser('list')
    p_ls.add_argument('--path', default=str(DEFAULT_PATH))
    p_ls.set_defaults(func=cmd_list)

    p_ta = sub.add_parser('transfer-audit')
    p_ta.add_argument('--path', default=str(DEFAULT_PATH))
    p_ta.add_argument('--target-model', required=True)
    p_ta.set_defaults(func=cmd_transfer_audit)

    for name, fn in (('add-problem', cmd_add_problem), ('add-attempt', cmd_add_attempt)):
        p = sub.add_parser(name)
        p.add_argument('--path', default=str(DEFAULT_PATH))
        if name == 'add-problem':
            p.add_argument('--root-cause', required=True)
        else:
            p.add_argument('--problem-id', required=True)
        p.add_argument('--runtime', required=True)
        p.add_argument('--model', required=True)
        p.add_argument('--domain', required=True)
        p.add_argument('--edit', required=True)
        p.add_argument('--rationale', required=True)
        p.add_argument('--files', nargs='*', default=[])
        p.add_argument('--predicted', nargs='+', required=True)
        p.set_defaults(func=fn)

    p_sc = sub.add_parser('score-attempt')
    p_sc.add_argument('--path', default=str(DEFAULT_PATH))
    p_sc.add_argument('--problem-id', required=True)
    p_sc.add_argument('--attempt', type=int, default=None)
    p_sc.add_argument('--fixed', nargs='*', default=[])
    p_sc.add_argument('--missed', nargs='*', default=[])
    p_sc.add_argument('--evidence', default='')
    p_sc.add_argument('--regressed', action='store_true')
    p_sc.set_defaults(func=cmd_score_attempt)

    p_ret = sub.add_parser('retire')
    p_ret.add_argument('--path', default=str(DEFAULT_PATH))
    p_ret.add_argument('--problem-id', required=True)
    p_ret.add_argument('--reason', required=True)
    p_ret.set_defaults(func=cmd_retire)

    args = ap.parse_args()
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
