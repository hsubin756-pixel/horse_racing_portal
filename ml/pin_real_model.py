"""Copy trusted existing service artifacts and bind scope to their original training CSV hashes."""
import argparse
import json
from pathlib import Path
import shutil
from history_store import read_csvs, sha, atomic_json


def pin(source, paths, destination):
    source, destination = Path(source), Path(destination)
    report = json.loads((source / 'real-model-report.json').read_text())
    provided = {Path(p).name: p for p in paths}
    if len(provided) != len(paths):
        raise ValueError('Ambiguous CSV basenames')
    expected = report['dataFiles']
    if any(item['path'] not in provided or sha(provided[item['path']]) != item['sha256'] for item in expected):
        raise ValueError('Original model training CSV hash differs or is missing')
    races, _ = read_csvs([provided[item['path']] for item in expected])
    if len(races) != report['trainingRaces'] or max(rs[0][0] for rs in races.values()) != report['cutoffDate']:
        raise ValueError('Training scope/count/cutoff differs')
    names = ('real-model.joblib', 'real-model-report.json', 'real-history.json')
    original = {n: sha(source / n) for n in names}
    destination.mkdir(parents=True, exist_ok=False)
    try:
        for name in names:
            shutil.copyfile(source / name, destination / name)
            (destination / name).chmod(0o644)
        if original != {n: sha(destination / n) for n in names} or original != {n: sha(source / n) for n in names}:
            raise ValueError('Model files changed while pinning')
        scope = {'modelSha256': original['real-model.joblib'],
                 'trainingMeets': sorted({k.split(':')[0] for k in races}), 'artifactHashes': original}
        atomic_json(destination / 'real-model-policy.json', scope)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return scope


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('csv', nargs='+', type=Path)
    args = parser.parse_args()
    print(json.dumps(pin(args.source, args.csv, args.output), ensure_ascii=False))
