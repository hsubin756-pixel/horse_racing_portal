import csv
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from fastapi.testclient import TestClient
import app as service
import future_history_validation as future
import history_store as store
from pin_real_model import pin
from test_model_real import fixture
from train_real import train


def extension(source, output, start):
    with source.open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    selected = sorted({r['race_date'] for r in rows})[:6]
    chosen = []
    for row in rows:
        if row['race_date'] in selected:
            day = start + timedelta(days=selected.index(row['race_date']))
            row['race_date'] = day.isoformat()
            row['race_id'] = '1:' + day.strftime('%Y%m%d') + ':' + row['race_id'].split(':')[2]
            chosen.append(row)
    with output.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(chosen[0])); writer.writeheader(); writer.writerows(chosen)
    return chosen


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.base = cls.root / 'base.csv'; fixture(cls.base)
        train([cls.base], 'generated fixture', cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.model = self.work / 'model'
        pin(self.root, [self.base], self.model)
        self.folder = self.work / 'history'
        self.first = store.publish(self.model, [self.base], self.folder, date(2025, 9, 1))

    def test_atomic_append_and_weights_unchanged(self):
        previous = store.sha(self.model / 'real-model.joblib')
        self.assertEqual(store.publish(self.model, [self.base], self.folder, date(2025, 9, 1)), self.first)
        extra = self.work / 'extra.csv'; extension(self.base, extra, date(2025, 9, 1))
        updated = store.publish(self.model, [self.base, extra], self.folder, date(2025, 9, 8))
        self.assertNotEqual(updated['version'], self.first['version'])
        self.assertEqual(previous, store.sha(self.model / 'real-model.joblib'))
        self.assertEqual(len(list((self.folder / 'versions').glob('*.json'))), 2)

    def test_failed_updates_preserve_active_version_and_original_records(self):
        extra = self.work / 'extra.csv'; extension(self.base, extra, date(2025, 9, 1))
        with self.assertRaisesRegex(ValueError, 'discard baseline'):
            store.publish(self.model, [extra], self.folder)
        with self.assertRaisesRegex(ValueError, 'future'):
            store.publish(self.model, [self.base], self.folder, store.today() + timedelta(days=1))
        self.assertEqual(store.load_active(self.folder, self.first['modelVersion'])[1], self.first['version'])

    def test_conflicting_and_duplicate_input_are_rejected(self):
        copy = self.work / 'duplicate.csv'
        rows = extension(self.base, copy, date(2025, 9, 1))
        with copy.open('a', newline='') as stream:
            csv.DictWriter(stream, fieldnames=list(rows[0])).writerow(rows[0])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            store.publish(self.model, [self.base, copy], self.folder)
        store.publish(self.model, [self.base, self.base], self.folder, date(2025, 9, 1))

    def test_live_reload_scope_and_broken_snapshot_fail_closed(self):
        extra = self.work / 'extra.csv'; rows = extension(self.base, extra, date(2025, 9, 1))
        horse = rows[0]['horse_id']
        body = {'meet': '1', 'raceDate': '2025-10-01', 'distance': 1200,
                'horses': [{'horseId': 1, 'kraId': str(horse)}]}
        with mock.patch.dict('os.environ', {'REAL_MODEL_ROOT': str(self.model), 'REAL_HISTORY_ROOT': str(self.folder)}), TestClient(service.app) as client:
            model = service.app.state.real['model']
            first = client.post('/predict/real', json=body).json()
            updated = store.publish(self.model, [self.base, extra], self.folder, date(2025, 9, 8))
            second = client.post('/predict/real', json=body).json()
            self.assertIs(model, service.app.state.real['model'])
            self.assertGreater(second['scores'][0]['knownStarts'], first['scores'][0]['knownStarts'])
            self.assertEqual(first['modelVersion'], second['modelVersion'])
            self.assertNotEqual(first['historyVersion'], second['historyVersion'])
            self.assertEqual(second['cutoffDate'], '2025-08-31')
            self.assertEqual(second['historyCutoffDate'], '2025-09-06')
            self.assertEqual(client.post('/predict/real', json={**body, 'meet': '2'}).status_code, 400)
            self.assertEqual(client.post('/predict/real', json={k: v for k, v in body.items() if k != 'meet'}).status_code, 400)
            self.assertEqual(client.get('/models/real').json()['supportedMeets'], ['1'])
            (self.folder / 'versions' / (updated['version'] + '.json')).write_text('{}')
            self.assertEqual(client.post('/predict/real', json=body).status_code, 409)

    def test_model_scope_is_bound_to_exact_training_csv(self):
        wrong = self.work / 'wrong.csv'; wrong.write_text(self.base.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'hash differs'):
            pin(self.root, [wrong], self.work / 'bad-model')
        policy = json.loads((self.model / 'real-model-policy.json').read_text())
        policy['modelSha256'] = '0' * 64
        store.atomic_json(self.model / 'real-model-policy.json', policy)
        with self.assertRaisesRegex(ValueError, 'different weights'):
            service.load_real(self.model)

    def test_future_bundle_blocks_early_scores_and_preserves_code(self):
        bundle = self.work / 'bundle'
        with mock.patch.object(future, 'today', return_value=date(2027, 1, 2)):
            plan = future.prepare(self.model, self.folder, bundle, date(2027, 2, 1), date(2027, 3, 1))
            self.assertEqual(future.verify(bundle), plan)
            with self.assertRaisesRegex(ValueError, 'has not ended'):
                future.final(bundle, [], self.work / 'missing.json')
            with self.assertRaises(FileExistsError):
                future.prepare(self.model, self.folder, bundle, date(2027, 2, 1), date(2027, 3, 1))
        (bundle / 'model/real-history.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed'):
            future.verify(bundle)

    def test_future_final_is_history_only_and_never_promotes(self):
        bundle = self.work / 'bundle'
        with mock.patch.object(future, 'today', return_value=date(2027, 1, 2)):
            future.prepare(self.model, self.folder, bundle, date(2027, 2, 1), date(2027, 3, 1))
        extra = self.work / 'future.csv'; extension(self.base, extra, date(2027, 2, 1))
        coverage = self.work / 'coverage.json'
        store.atomic_json(coverage, {'tasks': {f'1:202702{d:02}': {'site': '反映 完了', 'training': '수집 완료'} for d in range(1, 29)}})
        with mock.patch.object(future, 'today', return_value=date(2027, 3, 1)):
            with self.assertRaisesRegex(ValueError, 'coverage'):
                future.final(bundle, [extra], coverage)
            data = json.loads(coverage.read_text())
            for value in data['tasks'].values(): value['site'] = '반영 완료'
            store.atomic_json(coverage, data)
            result = future.final(bundle, [extra], coverage)
            self.assertFalse(result['promoted'])
            self.assertFalse(result['preRaceAvailabilityVerified'])
            self.assertEqual(result['races'], 18)
            with self.assertRaises(FileExistsError):
                future.final(bundle, [extra], coverage)


if __name__ == '__main__':
    unittest.main()
