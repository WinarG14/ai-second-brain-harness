#!/usr/bin/env python3
"""Offline Self-Improvement Memory (SIM) CLI for continual harness optimization.

Adapted from arXiv:2611.18856 (Self-Improvement Memory Enables Continual Recursive
Self-Improvement, Appendix D.3):
- Stored in local/logs/sim_memory.json (git-ignored, optimizer-only, never loaded at Turn 0).
- Keyed by root-cause hypothesis (P001, P002, ...).
- Tracks ordered attempts with explicit model provenance (runtime, policy_model, domain),
  pre-edit predictions (`predicted`), post-run measured outcomes (`fixed`, `missed`, `evidence`),
  and explicit `retired`/`superseded` lifecycle so negative results and model-specific edits
  stay visible across model transitions.

Usage:
  python3 core/scripts/sim.py validate
  python3 core/scripts/sim.py list
  python3 core/scripts/sim.py transfer-audit --target-model <model>
  python3 core/scripts/sim.py add-problem --root-cause "..." --runtime claude --model ... --domain ... --edit "..." --rationale "..." --predicted case1 case2
  python3 core/scripts/sim.py add-attempt --problem-id P001 --runtime ... --model ... --domain ... --edit "..." --rationale "..." --predicted case1
  python3 core/scripts/sim.py score-attempt --problem-id P001 --fixed case1 --missed case2 --evidence "..."
  python3 core/scripts/sim.py retire --problem-id P001 --reason "..."
"""
from __future__ import annotations
import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

DEFAULT_PATH = ROOT / 'local/logs/sim_memory.json'
VALID_STATUSES = {'open', 'partial', 'verified', 'retired'}
VALID_OUTCOMES = {'pending', 'fixed', 'partial', 'missed', 'regressed', 'superseded'}
SCORED_OUTCOMES = {'fixed', 'partial', 'missed', 'regressed'}


def load_sim(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save_sim(path: Path, data: dict) -> None:
    """Atomically write LF-normalized UTF-8 JSON (safe on synced drives and Windows)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
    fd, tmp_name = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_string_list(val, label: str, errs: list[str]) -> list[str] | None:
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        errs.append(f'{label} must be a list of non-empty strings')
        return None
    if len(set(val)) != len(val):
        errs.append(f'{label} contains duplicate entries')
        return None
    return val


def validate_data(data: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(data, dict):
        return ['Root JSON must be an object']
    for k in ('schema_version', 'next_id', 'aliases', 'problems'):
        if k not in data:
            errs.append(f'Missing top-level key: {k}')
    if errs:
        return errs

    sv = data.get('schema_version')
    if not isinstance(sv, str) or not sv.strip():
        errs.append(f'schema_version must be a non-empty string, got {sv!r}')

    next_id = data.get('next_id')
    if type(next_id) is not int or next_id < 1:
        errs.append(f'next_id must be a positive integer, got {next_id!r}')

    aliases = data.get('aliases')
    if not isinstance(aliases, dict):
        errs.append('aliases must be a JSON object')
        aliases = {}

    problems = data['problems']
    if not isinstance(problems, list):
        return errs + ['problems must be a list']

    seen_ids: set[str] = set()
    max_num = 0
    for idx, p in enumerate(problems):
        if not isinstance(p, dict):
            errs.append(f'problem at index {idx} must be a JSON object, got {type(p).__name__}')
            continue
        pid = p.get('id', f'<index {idx}>')
        if pid in seen_ids:
            errs.append(f'Duplicate problem id: {pid}')
        seen_ids.add(pid)
        if isinstance(pid, str) and pid.startswith('P') and pid[1:].isdigit():
            max_num = max(max_num, int(pid[1:]))
        else:
            errs.append(f'Invalid problem id format (expected P001): {pid}')
        rc = p.get('root_cause')
        if not isinstance(rc, str) or not rc.strip():
            errs.append(f'{pid}: missing root_cause')
        if p.get('status') not in VALID_STATUSES:
            errs.append(f'{pid}: invalid status {p.get("status")!r}')
        attempts = p.get('attempts')
        if not isinstance(attempts, list) or not attempts:
            errs.append(f'{pid}: must have at least one attempt')
            continue
        seen_att_ids: set[int] = set()
        for a_idx, a in enumerate(attempts, 1):
            apfx = f'{pid} attempt #{a_idx}'
            if not isinstance(a, dict):
                errs.append(f'{apfx}: must be a JSON object')
                continue
            aid = a.get('attempt_id')
            if aid is not None:
                if type(aid) is not int or aid < 1:
                    errs.append(f'{apfx}: attempt_id must be a positive integer')
                elif aid in seen_att_ids:
                    errs.append(f'{apfx}: duplicate attempt_id {aid}')
                else:
                    seen_att_ids.add(aid)
            for req in ('date', 'runtime', 'policy_model', 'domain', 'edit', 'rationale'):
                v = a.get(req)
                if not isinstance(v, str) or not v.strip():
                    errs.append(f'{apfx}: missing {req}')
            pm = str(a.get('policy_model') or '').strip().lower()
            if pm == 'all':
                errs.append(f'{apfx}: policy_model must name concrete model(s), not "all" (breaks transfer-audit)')
            if not isinstance(a.get('files'), list):
                errs.append(f'{apfx}: files must be a list')
            pred = _check_string_list(a.get('predicted'), f'{apfx}: predicted', errs)
            if pred is not None and not pred:
                errs.append(f'{apfx}: predicted must be a non-empty list')
            fixed = _check_string_list(a.get('fixed'), f'{apfx}: fixed', errs)
            missed = _check_string_list(a.get('missed'), f'{apfx}: missed', errs)
            outcome = a.get('outcome')
            if outcome not in VALID_OUTCOMES:
                errs.append(f'{apfx}: invalid outcome {outcome!r}')
            if pred is not None and fixed is not None and missed is not None:
                pred_set, fixed_set, missed_set = set(pred), set(fixed), set(missed)
                overlap = fixed_set & missed_set
                if overlap:
                    errs.append(f'{apfx}: cases appear in both fixed and missed: {sorted(overlap)}')
                unknown = (fixed_set | missed_set) - pred_set
                if unknown:
                    errs.append(f'{apfx}: unregistered cases in fixed/missed: {sorted(unknown)}')
                if outcome in SCORED_OUTCOMES:
                    unscored = pred_set - (fixed_set | missed_set)
                    if unscored:
                        errs.append(f'{apfx}: outcome={outcome} leaves predicted cases unscored: {sorted(unscored)}')
                if outcome == 'fixed':
                    if missed_set or fixed_set != pred_set:
                        errs.append(f'{apfx}: outcome=fixed requires all predicted cases in fixed and none missed')
                    ev = a.get('evidence')
                    if not isinstance(ev, str) or not ev.strip():
                        errs.append(f'{apfx}: outcome=fixed requires non-empty evidence')
    if type(next_id) is int and next_id <= max_num:
        errs.append(f'next_id ({next_id}) must exceed highest problem id ({max_num})')
    for alias, target in aliases.items():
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
    print(f'{"ID":<6} {"STATUS":<10} {"ATT":>3} {"LATEST_MODEL":<24} {"FIXED/PRED":>10}  ROOT CAUSE')
    print('-' * 98)
    for p in data['problems']:
        last = p['attempts'][-1]
        ratio = f'{len(last["fixed"])}/{len(last["predicted"])}'
        pm = last['policy_model']
        if len(pm) > 24:
            pm = pm[:21] + '...'
        rc = p['root_cause']
        if len(rc) > 46:
            rc = rc[:43] + '...'
        print(f'{p["id"]:<6} {p["status"]:<10} {len(p["attempts"]):>3} {pm:<24} {ratio:>10}  {rc}')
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
        if not any(target in m.lower() for m in models):
            flagged.append((p['id'], p['status'], models, p['root_cause']))
    if not flagged:
        print(f'No cross-model transfer risks flagged for target model {args.target_model!r}.')
        return 0
    print(f'Cross-model transfer audit for target={args.target_model} ({len(flagged)} entries to reassess):')
    for pid, st, models, rc in flagged:
        print(f'  - {pid} [{st}] evolved_on={", ".join(models)}: {rc}')
    return 0


def cmd_add_problem(args) -> int:
    if args.model.strip().lower() == 'all':
        print('ERROR: --model must name concrete model(s), not "all"', file=sys.stderr)
        return 1
    if len(set(args.predicted)) != len(args.predicted):
        print('ERROR: --predicted contains duplicate case names', file=sys.stderr)
        return 1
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
    errs = validate_data(data)
    if errs:
        print('ERROR: ' + '; '.join(errs), file=sys.stderr)
        return 1
    save_sim(path, data)
    print(f'Added {pid}: {args.root_cause}')
    return 0


def cmd_add_attempt(args) -> int:
    if args.model.strip().lower() == 'all':
        print('ERROR: --model must name concrete model(s), not "all"', file=sys.stderr)
        return 1
    if len(set(args.predicted)) != len(args.predicted):
        print('ERROR: --predicted contains duplicate case names', file=sys.stderr)
        return 1
    path = Path(args.path)
    data = load_sim(path)
    prob = next((p for p in data['problems'] if p['id'] == args.problem_id), None)
    if not prob:
        print(f'ERROR: problem {args.problem_id} not found', file=sys.stderr)
        return 1
    if prob.get('status') == 'retired' and not getattr(args, 'reopen', False):
        print(f'ERROR: problem {args.problem_id} is retired; pass --reopen to add a new attempt', file=sys.stderr)
        return 1
    for prev in prob['attempts']:
        if prev.get('outcome') == 'pending':
            prev['outcome'] = 'superseded'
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
    errs = validate_data(data)
    if errs:
        print('ERROR: ' + '; '.join(errs), file=sys.stderr)
        return 1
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

    fixed = args.fixed or []
    missed = args.missed or []
    predicted = att.get('predicted') or []
    if len(set(fixed)) != len(fixed) or len(set(missed)) != len(missed):
        print('ERROR: duplicate case names in --fixed or --missed', file=sys.stderr)
        return 1
    pred_set, fixed_set, missed_set = set(predicted), set(fixed), set(missed)
    overlap = fixed_set & missed_set
    if overlap:
        print(f'ERROR: cases cannot be both fixed and missed: {sorted(overlap)}', file=sys.stderr)
        return 1
    unknown = (fixed_set | missed_set) - pred_set
    if unknown:
        print(f'ERROR: unregistered case(s) not in predicted {predicted}: {sorted(unknown)}', file=sys.stderr)
        return 1
    unscored = pred_set - (fixed_set | missed_set)
    if unscored:
        print(f'ERROR: incomplete scoring; unscored predicted case(s): {sorted(unscored)}', file=sys.stderr)
        return 1

    if args.regressed:
        new_outcome = 'regressed'
        new_status = 'open'
    elif fixed_set == pred_set and not missed_set:
        if not (args.evidence or att.get('evidence', '')).strip():
            print('ERROR: --evidence is required when scoring an attempt as fixed', file=sys.stderr)
            return 1
        new_outcome = 'fixed'
        new_status = 'verified'
    elif fixed_set and missed_set:
        new_outcome = 'partial'
        new_status = 'partial'
    else:
        new_outcome = 'missed'
        new_status = 'open'

    att['fixed'] = fixed
    att['missed'] = missed
    if args.evidence:
        att['evidence'] = args.evidence
    att['outcome'] = new_outcome

    is_latest = att is prob['attempts'][-1]
    if is_latest and prob.get('status') != 'retired':
        prob['status'] = new_status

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
            p.add_argument('--reopen', action='store_true', help='Allow adding an attempt to a retired problem')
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
