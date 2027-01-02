"""Retrospective comparison of a trusted service artifact and fixed retraining cohorts.

No downloads or service artifact writes. Test inference uses the service feature
builder with histories frozen at each model's cutoff. Never load untrusted pickle.
"""
import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier

import app as service
from evaluate_extended import build, SETS
from evaluate_tracks import COHORTS
from experiment import audit, paired_delta, ranking, read, PARAMS, LIMITS
from train_real import history

FEATURES = SETS['base+connections+physical']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def optional_number(value, integer=False):
    if value in (None, ''):
        return None
    number = float(value)
    if not math.isfinite(number) or (integer and number != int(number)):
        raise ValueError('Non-finite or fractional integer service input')
    return int(number) if integer else number


def request(rows):
    return service.RealRequest(raceDate=rows[0]['race_date'], distance=rows[0]['distance'], horses=[
        service.RealHorse(horseId=r['horse_id'], kraId=str(r['horse_id']),
            carriedWeight=optional_number(r.get('carried_weight')),
            bodyWeight=optional_number(r.get('horse_weight'), True),
            gate=optional_number(r.get('gate'), True), birthDate=r.get('birth_date') or None,
            sex=r.get('sex') or None, jockey=r.get('jockey') or None, trainer=r.get('trainer') or None)
        for r in rows])


def score(real, races):
    if any(rs[0]['race_date'].isoformat() <= real['history']['cutoffDate'] for rs in races.values()):
        raise ValueError('Test races must be strictly after model training cutoff')
    features, known, labels, groups, market = [], [], [], [], []
    for key, rows in sorted(races.items()):
        rows = sorted(rows, key=lambda r: r['horse_id'])
        x, starts = service.real_features(real, request(rows))
        features.extend(x); known.extend(starts)
        labels.extend(int(r['finish_position'] <= 3) for r in rows)
        groups.extend([key] * len(rows))
        odds = [optional_number(r.get('win_odds')) for r in rows]
        complete = all(o is not None and o >= 1 for o in odds)
        market.extend([1 / (1 + sum(other < o for other in odds)) for o in odds]
                      if complete else [math.nan] * len(rows))
    return {'y': np.array(labels), 'groups': np.array(groups), 'market': np.array(market),
            'scores': real['model'].predict_proba(np.array(features))[:, 1], 'knownStarts': np.array(known)}


def fit(races, start, tracks):
    training = {k: rs for k, rs in races.items()
                if k.split(':')[0] in tracks and rs[0]['race_date'].isoformat() < start}
    if len({rs[0]['race_date'] for rs in training.values()}) < 20:
        return None, len(training)
    table, y, _, _, _ = build(training)
    x = np.array([[r[c] for c in FEATURES] for r in table])
    model = RandomForestClassifier(**PARAMS).fit(x, y)
    horses, people = history(training)
    cutoff = max(rs[0]['race_date'].isoformat() for rs in training.values())
    return {'model': model, 'history': {'cutoffDate': cutoff, 'horses': horses, 'people': people},
            'report': {'features': FEATURES}}, len(training)


def compare(races, incumbent, start, end):
    if date.fromisoformat(start) >= date.fromisoformat(end):
        raise ValueError('Empty/reversed test window')
    report = {'start': start, 'endExclusive': end, 'cohorts': {}}
    for cohort, tracks in COHORTS.items():
        tests = {k: rs for k, rs in races.items() if k.split(':')[0] in tracks
                 and start <= rs[0]['race_date'].isoformat() < end}
        candidate, count = fit(races, start, tracks)
        if candidate is None or not tests or any(not any(k.startswith(t + ':') for k in tests) for t in tracks):
            report['cohorts'][cohort] = {'status': 'insufficient_data', 'trainingRaces': count}
            continue
        current, updated = score(incumbent, tests), score(candidate, tests)
        assert np.array_equal(current['groups'], updated['groups'])
        assert np.array_equal(current['y'], updated['y'])
        result = {'status': 'evaluated', 'trainingRaces': count,
                  'candidateCutoff': candidate['history']['cutoffDate'],
                  'trainingDaysByTrack': {t: len({rs[0]['race_date'] for k, rs in races.items()
                      if k.startswith(t + ':') and rs[0]['race_date'].isoformat() < start}) for t in tracks},
                  'byTrack': {}}
        y, groups, market = current['y'], current['groups'], current['market']
        for track in tracks:
            mask = np.array([g.startswith(track + ':') for g in groups])
            matched = mask & np.isfinite(market)
            entry = {'testDays': len({r[0]['race_date'] for k, r in tests.items() if k.startswith(track + ':')}),
                     'races': len(set(groups[mask])), 'marketRaces': len(set(groups[matched])),
                     'market': ranking(y[matched], market[matched], groups[matched])}
            entry['evidenceStatus'] = 'descriptive_only_too_few_dates' if entry['testDays'] < 5 else 'retrospective'
            for name, data in (('incumbent', current), ('retrained', updated)):
                values = data['scores']
                entry[name] = {'allRaces': ranking(y[mask], values[mask], groups[mask]),
                    'matchedMarket': ranking(y[matched], values[matched], groups[matched]),
                    'zeroHistoryRate': float(np.mean(data['knownStarts'][mask] == 0)),
                    'deltaAgainstMarket': paired_delta(y[matched], values[matched], market[matched], groups[matched])}
            entry['retrained']['deltaAgainstIncumbent'] = paired_delta(
                y[mask], updated['scores'][mask], current['scores'][mask], groups[mask])
            result['byTrack'][track] = entry
        report['cohorts'][cohort] = result
    return report


def evaluate(paths, artifact_root, plan_path):
    artifact_root, plan_path = Path(artifact_root), Path(plan_path)
    plan_bytes = plan_path.read_bytes(); plan = json.loads(plan_bytes)
    names = ('real-model.joblib', 'real-history.json', 'real-model-report.json', 'app.py')
    artifacts = {n: sha(artifact_root / n) for n in names}
    if artifacts['app.py'] != sha(Path(service.__file__)):
        raise ValueError('Service app source differs; evaluate with the preserved matching source')
    incumbent = service.load_real(artifact_root)
    if incumbent['report']['features'] != FEATURES:
        raise ValueError('Incumbent feature schema differs')
    if incumbent['history']['cutoffDate'] != incumbent['report']['cutoffDate']:
        raise ValueError('Incumbent cutoff metadata differs')
    if plan['features'] != 'same 13 market-free incumbent features' or plan['params'] != PARAMS:
        raise ValueError('Plan parameters differ')
    if plan['candidateCohorts'] != list(COHORTS) or plan['automaticPromotion'] or plan['tuning']:
        raise ValueError('Unsupported evaluation policy')
    races, hashes = read(paths)
    primary = compare(races, incumbent, *plan['primaryWindow'])
    windows = [compare(races, incumbent, *window) for window in plan['rollingWindows']]
    if hashes != {str(p): sha(p) for p in paths} or artifacts != {n: sha(artifact_root / n) for n in names} or plan_bytes != plan_path.read_bytes():
        raise ValueError('Inputs changed during evaluation')
    return {'kind': 'retrospective_service_comparison', 'inputHashes': hashes, 'artifactHashes': artifacts,
        'planSha256': sha(plan_path), 'plan': plan, 'dataAudit': audit(races),
        'incumbent': {k: incumbent['report'][k] for k in ('cutoffDate', 'trainingRaces', 'dataFiles', 'features')},
        'primary': primary, 'windows': windows, 'promoted': False,
        'limitations': [*LIMITS[:4], 'Service person histories use unscoped names; same-name and cross-track collisions remain possible.',
            'Service histories are frozen for both incumbent and candidate at each training cutoff.',
            'Ties use canonical KRA horse ID, not CSV finishing order; live database IDs can differ.',
            'This is retrospective; no pre-period validation bundle was found and no confirmatory final-test claim is made.',
            'Candidate weights are never trained on test dates. No tuning or automatic promotion.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', nargs='+', type=Path)
    parser.add_argument('--incumbent', type=Path, required=True, help='Trusted service-generated artifacts only')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; keep earlier results')
    result = evaluate(args.csv, args.incumbent, args.plan)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print('보고서:', args.output, '/ API 호출·서비스 모델 변경 없음')


if __name__ == '__main__':
    main()
