"""Freeze one history-only candidate before a future period; never promote weights."""
import argparse
from datetime import date, timedelta
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import sys
import numpy as np
import app as service
import evaluate_service as ev
import experiment as exp
from history_store import aggregate, atomic_json, digest, load_active, read_csvs, sha, today, writer_lock

CODE = ('app.py', 'history_store.py', 'evaluate_service.py', 'evaluate_extended.py', 'evaluate.py',
        'evaluate_tracks.py', 'experiment.py', 'train_real.py', 'future_history_validation.py', 'requirements.lock')
ARTIFACTS = ('real-model.joblib', 'real-model-report.json', 'real-history.json', 'real-model-policy.json')


def environment():
    return {'python': list(sys.version_info[:2]), 'packages': {p: version(p) for p in
            ('numpy', 'scikit-learn', 'scipy', 'joblib', 'threadpoolctl', 'fastapi', 'pydantic', 'pydantic_core')}}


def prepare(model_root, history_root, output, start, end):
    output, model_root = Path(output), Path(model_root)
    if not today() < start < end or (end - start).days > 90:
        raise ValueError('Reserve a future period of at most 90 days')
    real = service.load_real(model_root)
    if real['supportedMeets'] != ['1']:
        raise ValueError('This plan preserves exactly one Seoul history-only candidate')
    snapshot, history_version = load_active(history_root, real['modelVersion'])
    if snapshot['history']['cutoffDate'] >= start.isoformat():
        raise ValueError('Initial history overlaps reserved period')
    plan = {'kind': 'future_history_only_v1', 'createdAt': str(today()),
        'start': start.isoformat(), 'endExclusive': end.isoformat(), 'supportedMeets': ['1'],
        'modelVersion': real['modelVersion'], 'weightCutoffDate': real['report']['cutoffDate'],
        'initialHistoryVersion': history_version, 'initialHistoryCutoff': snapshot['history']['cutoffDate'],
        'candidate': 'Existing Seoul weights; history adds strictly earlier dates including gap/test dates',
        'baseline': 'Same weights and original embedded frozen history',
        'decision': 'review_only only if paired recall delta mean and 95% lower > 0 versus both baseline and market',
        'minimumTestDates': 5, 'automaticPromotion': False,
        'limitation': 'Retrospective result CSV inputs: publication timestamps and pre-race roster selection remain unverified.'}
    output.mkdir(parents=True, exist_ok=False)
    try:
        (output / 'model').mkdir(); (output / 'code').mkdir()
        for name in ARTIFACTS:
            shutil.copyfile(model_root / name, output / 'model' / name)
        for name in CODE:
            shutil.copyfile(Path(__file__).with_name(name), output / 'code' / name)
        atomic_json(output / 'initial-history.json', snapshot)
        atomic_json(output / 'plan.json', plan)
        atomic_json(output / 'environment.json', environment())
        files = sorted(p for p in output.rglob('*') if p.is_file())
        atomic_json(output / 'manifest.json', {str(p.relative_to(output)): sha(p) for p in files})
        verify(output)
    except BaseException:
        shutil.rmtree(output)
        raise
    return plan


def verify(folder):
    folder = Path(folder)
    expected = {'initial-history.json', 'plan.json', 'environment.json',
                *(f'model/{n}' for n in ARTIFACTS), *(f'code/{n}' for n in CODE)}
    manifest = json.loads((folder / 'manifest.json').read_text())
    if set(manifest) != expected:
        raise ValueError('Invalid bundle payload list')
    for relative, expected_hash in manifest.items():
        path = folder / relative
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != folder.parent) or sha(path) != expected_hash:
            raise ValueError('Frozen validation bundle changed')
    plan = json.loads((folder / 'plan.json').read_text())
    if plan['modelVersion'] != sha(folder / 'model/real-model.joblib'):
        raise ValueError('Frozen model differs')
    if plan['initialHistoryVersion'] != digest(json.loads((folder / 'initial-history.json').read_text())):
        raise ValueError('Frozen history differs')
    result_path = folder / 'final-result.json'
    if result_path.exists():
        result = json.loads(result_path.read_text())
        if result.get('resultSha256') != digest({k: v for k, v in result.items() if k != 'resultSha256'}):
            raise ValueError('Final result changed')
    return plan


def final(folder, paths, coverage):
    folder = Path(folder)
    plan = verify(folder)
    if (folder / 'final-result.json').exists():
        raise FileExistsError('Final results already exist; never rerun or replace')
    if today().isoformat() < plan['endExclusive']:
        raise ValueError('Reserved period has not ended; no interim scores')
    if environment() != json.loads((folder / 'environment.json').read_text()):
        raise ValueError('Use the preserved environment')
    # Always execute the preserved runner, rather than silently accepting changed evaluator code.
    if sha(__file__) != sha(folder / 'code/future_history_validation.py'):
        raise ValueError('Use the preserved code/future_history_validation.py runner')
    state = json.loads(Path(coverage).read_text())
    day, end = date.fromisoformat(plan['start']), date.fromisoformat(plan['endExclusive'])
    while day < end:
        task = state.get('tasks', {}).get(f'1:{day:%Y%m%d}', {})
        if task.get('training') != '수집 완료' or task.get('site') not in ('반영 완료', '자료 없음'):
            raise ValueError('Full reserved-period collection coverage required')
        day += timedelta(days=1)
    source, hashes = read_csvs(paths)
    initial = json.loads((folder / 'initial-history.json').read_text())['races']
    if any(key in source and source[key] != rows for key, rows in initial.items()):
        raise ValueError('Previously frozen results changed')
    ledger = {**initial, **{k: rs for k, rs in source.items() if k.startswith('1:')}}
    races, _ = exp.read(paths)
    tests = {k: rs for k, rs in races.items() if k.startswith('1:')
             and plan['start'] <= rs[0]['race_date'].isoformat() < plan['endExclusive']}
    days = sorted({rs[0]['race_date'].isoformat() for rs in tests.values()})
    if len(days) < plan['minimumTestDates']:
        raise ValueError('Insufficient completed race dates')
    baseline = service.load_real(folder / 'model')
    values = {k: [] for k in ('y', 'groups', 'market', 'baseline', 'candidate')}
    for day in days:
        earlier = {k: rs for k, rs in ledger.items() if rs[0][0] < day}
        candidate = {**baseline, 'history': aggregate(earlier)}
        test = {k: rs for k, rs in tests.items() if rs[0]['race_date'].isoformat() == day}
        old, new = ev.score(baseline, test), ev.score(candidate, test)
        for name in ('y', 'groups', 'market'):
            values[name].extend(old[name])
        values['baseline'].extend(old['scores']); values['candidate'].extend(new['scores'])
    values = {k: np.array(v) for k, v in values.items()}
    y, groups, market = (values[k] for k in ('y', 'groups', 'market'))
    mask = np.isfinite(market)
    delta = {name: exp.paired_delta(y[mask], values['candidate'][mask], values[name][mask], groups[mask])
             for name in ('baseline', 'market')}
    passed = all(d and d['top3RecallDelta'] > 0 and d['pairedRaceBootstrap95'][0] > 0 for d in delta.values())
    result = {'plan': plan, 'inputHashes': hashes, 'coverageSha256': sha(coverage),
        'races': len(set(groups)), 'marketRaces': len(set(groups[mask])),
        'matchedMetrics': {k: exp.ranking(y[mask], values[k][mask], groups[mask]) for k in ('baseline', 'candidate', 'market')},
        'deltas': delta, 'decision': 'review_only' if passed else 'do_not_promote',
        'coverageVerifiedFromProgress': True, 'preRaceAvailabilityVerified': False, 'promoted': False}
    result['resultSha256'] = digest(result)
    verify(folder)
    if hashes != {str(p): sha(p) for p in paths}:
        raise ValueError('Inputs changed during final evaluation')
    with writer_lock(folder):
        with (folder / 'final-result.json').open('x', encoding='utf-8') as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('--model-root', type=Path, required=True); p.add_argument('--history-root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--start', type=date.fromisoformat, required=True); p.add_argument('--end', type=date.fromisoformat, required=True)
    v = commands.add_parser('verify'); v.add_argument('folder', type=Path)
    f = commands.add_parser('final'); f.add_argument('folder', type=Path)
    f.add_argument('csv', nargs='+', type=Path); f.add_argument('--coverage', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        print(json.dumps(prepare(args.model_root, args.history_root, args.output, args.start, args.end), ensure_ascii=False))
    elif args.command == 'verify':
        print(json.dumps(verify(args.folder), ensure_ascii=False))
    else:
        print(json.dumps(final(args.folder, args.csv, args.coverage), ensure_ascii=False))
