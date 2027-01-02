"""Versioned result history, independent of trusted locally trained model weights."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

NAMES = {'1': '서울', '2': '제주', '3': '부산경남'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def today():
    return datetime.now(ZoneInfo('Asia/Seoul')).date()


def policy(root, report):
    root = Path(root)
    model_hash = sha(root / 'real-model.joblib')
    source = root / 'real-model-policy.json'
    data = json.loads(source.read_text()) if source.exists() else report
    if source.exists() and data.get('modelSha256') != model_hash:
        raise ValueError('Model policy belongs to different weights')
    meets = data.get('trainingMeets', [])
    if not isinstance(meets, list) or any(m not in NAMES for m in meets):
        raise ValueError('Invalid model meet scope')
    return {'modelVersion': model_hash, 'supportedMeets': sorted(set(meets))}


def read_csvs(paths):
    races, hashes = {}, {}
    for path in paths:
        hashes[str(path)] = sha(path)
        seen = set()
        with Path(path).open(newline='', encoding='utf-8-sig') as stream:
            for raw in csv.DictReader(stream):
                key = raw['race_id']; parts = key.split(':')
                day = date.fromisoformat(raw['race_date'])
                horse, finish = int(raw['horse_id']), int(raw['finish_position'])
                if (key, horse) in seen:
                    raise ValueError('Duplicate starter within CSV')
                seen.add((key, horse))
                if len(parts) != 3 or parts[0] not in NAMES or parts[1] != day.strftime('%Y%m%d') or not parts[2].isdigit() or horse <= 0:
                    raise ValueError('Invalid race identity/date')
                row = [day.isoformat(), horse, finish, raw.get('jockey', ''), raw.get('trainer', '')]
                race = races.setdefault(key, {})
                if horse in race and race[horse] != row:
                    raise ValueError('Conflicting race starter across CSVs')
                race[horse] = row
    for key, race in races.items():
        if not 4 <= len(race) <= 100 or sorted(row[2] for row in race.values()) != list(range(1, len(race) + 1)):
            raise ValueError('Require complete races with unique ranks')
    if hashes != {str(p): sha(p) for p in paths}:
        raise ValueError('CSV changed while reading')
    return {key: [rows[h] for h in sorted(rows)] for key, rows in sorted(races.items())}, hashes


def aggregate(races):
    horses, people = defaultdict(list), defaultdict(list)
    for rows in races.values():
        for day, horse, finish, jockey, trainer in rows:
            horses[str(horse)].append([day, finish])
            for role, name in (('J', jockey), ('T', trainer)):
                if name:
                    people[role + ':' + name].append([day, int(finish <= 3)])
    return {'cutoffDate': max(row[0] for rows in races.values() for row in rows),
            'horses': {k: sorted(v) for k, v in horses.items()},
            'people': {k: sorted(v) for k, v in people.items()}}


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.history-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encoded(value)); stream.flush(); os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def writer_lock(folder):
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / '.publish-lock'
    lock.mkdir()  # Refuse concurrent publishers; never remove another writer's lock.
    try:
        yield
    finally:
        lock.rmdir()


def load_active(folder, model_hash):
    folder = Path(folder)
    active = json.loads((folder / 'active.json').read_text())
    version = active['version']
    if len(version) != 64 or any(c not in '0123456789abcdef' for c in version):
        raise ValueError('Invalid history version')
    raw = (folder / 'versions' / (version + '.json')).read_bytes()
    if hashlib.sha256(raw).hexdigest() != version:
        raise ValueError('History checksum mismatch')
    snapshot = json.loads(raw)
    if snapshot['modelSha256'] != model_hash or snapshot['history']['cutoffDate'] >= snapshot['availableBefore']:
        raise ValueError('History model or date boundary mismatch')
    if aggregate(snapshot['races']) != snapshot['history']:
        raise ValueError('History ledger differs from aggregates')
    return snapshot, version


def publish(root, paths, destination, before=None):
    root, destination = Path(root), Path(destination)
    before = before or today()
    if before > today():
        raise ValueError('History boundary cannot be in the future')
    report = json.loads((root / 'real-model-report.json').read_text())
    scope = policy(root, report)
    if not scope['supportedMeets']:
        raise ValueError('Model training scope is undeclared')
    model_hash, report_hash = scope['modelVersion'], sha(root / 'real-model-report.json')
    races, hashes = read_csvs(paths)
    selected = {k: rows for k, rows in races.items() if k.split(':')[0] in scope['supportedMeets']}
    if not selected or any(rows[0][0] >= before.isoformat() for rows in selected.values()):
        raise ValueError('No supported history or results at/after availability boundary')
    value = aggregate(selected)
    # The complete baseline is required; never replace a history with only the latest week.
    baseline = json.loads((root / 'real-history.json').read_text())
    for kind in ('horses', 'people'):
        from collections import Counter
        for key, records in baseline[kind].items():
            old = Counter(tuple(r) for r in records)
            current = Counter(tuple(r) for r in value[kind].get(key, []))
            if old - current:
                raise ValueError('History would discard baseline records')
    snapshot = {'schema': 1, 'modelSha256': model_hash, 'supportedMeets': scope['supportedMeets'],
        'availableBefore': before.isoformat(), 'races': selected, 'history': value, 'sourceHashes': hashes}
    version = digest(snapshot)
    with writer_lock(destination):
        if (destination / 'active.json').exists():
            previous, _ = load_active(destination, model_hash)
            if any(key not in selected or selected[key] != rows for key, rows in previous['races'].items()):
                raise ValueError('History update would remove/change previously published races')
        if model_hash != sha(root / 'real-model.joblib') or report_hash != sha(root / 'real-model-report.json') or hashes != {str(p): sha(p) for p in paths}:
            raise ValueError('Model or CSV changed before publication')
        path = destination / 'versions' / (version + '.json')
        if path.exists() and sha(path) != version:
            raise ValueError('Existing history version is corrupt')
        if not path.exists():
            atomic_json(path, snapshot)
        atomic_json(destination / 'active.json', {'version': version})
    return {'version': version, 'modelVersion': model_hash, 'historyCutoffDate': value['cutoffDate'],
            'supportedMeets': scope['supportedMeets'], 'races': len(selected), 'weightsChanged': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', nargs='+', type=Path)
    parser.add_argument('--model-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--before', type=date.fromisoformat)
    args = parser.parse_args()
    try:
        print(json.dumps(publish(args.model_root, args.csv, args.output, args.before), ensure_ascii=False))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f'History publication stopped: {exc}\n')


if __name__ == '__main__':
    main()
