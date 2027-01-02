import copy
from datetime import date, timedelta
import unittest

import numpy as np

from evaluate_service import compare, fit, score


def races():
    result = {}
    for day in range(90):
        stamp = date(2025, 1, 1) + timedelta(days=day)
        key = f'1:{stamp:%Y%m%d}:1'
        result[key] = [{'race_id': key, 'race_date': stamp, 'horse_id': h, 'distance': 1200,
                        'finish_position': (h + day) % 6 + 1, 'win_odds': str(h + 1),
                        'gate': str(h), 'jockey': f'J{h}', 'trainer': 'T1'} for h in range(1, 7)]
    return result


class ServiceEvaluationTests(unittest.TestCase):
    def test_test_results_cannot_change_training_weights_or_frozen_histories(self):
        original = races()
        altered = copy.deepcopy(original)
        for rows in altered.values():
            if rows[0]['race_date'] >= date(2025, 3, 1):
                for row in rows:
                    row['finish_position'] = 7 - row['finish_position']
        before, count = fit(original, '2025-03-01', ('1',))
        after, changed_count = fit(altered, '2025-03-01', ('1',))
        self.assertEqual(count, changed_count)
        self.assertEqual(before['history'], after['history'])
        tests = {k: rows for k, rows in original.items() if rows[0]['race_date'] >= date(2025, 3, 1)}
        np.testing.assert_array_equal(score(before, tests)['scores'], score(after, tests)['scores'])
        self.assertTrue(all(day < '2025-03-01' for records in before['history']['horses'].values() for day, _ in records))

    def test_in_sample_or_same_day_artifact_scoring_is_rejected(self):
        data = races()
        incumbent, _ = fit(data, '2025-02-01', ('1',))
        with self.assertRaisesRegex(ValueError, 'strictly after'):
            score(incumbent, data)

    def test_result_order_and_test_date_history_do_not_affect_service_inputs(self):
        data = races()
        incumbent, _ = fit(data, '2025-02-01', ('1',))
        tests = {k: r for k, r in data.items() if r[0]['race_date'] >= date(2025, 3, 1)}
        altered = {k: list(reversed(rs)) for k, rs in tests.items()}
        left, right = score(incumbent, tests), score(incumbent, altered)
        np.testing.assert_array_equal(left['scores'], right['scores'])
        self.assertEqual(len(set(left['knownStarts'])), 1)

    def test_market_missing_race_is_excluded_from_both_matched_scores(self):
        data = races()
        incumbent, _ = fit(data, '2025-02-01', ('1',))
        for row in data['1:20250301:1']:
            row['win_odds'] = ''
        result = compare(data, incumbent, '2025-03-01', '2025-03-20')
        track = result['cohorts']['seoul']['byTrack']['1']
        self.assertEqual(track['races'], 19)
        self.assertEqual(track['marketRaces'], 18)
        self.assertEqual(track['market']['races'], track['retrained']['matchedMarket']['races'])
        self.assertEqual(track['incumbent']['matchedMarket']['races'], 18)
        self.assertEqual(result['cohorts']['jeju']['status'], 'insufficient_data')

    def test_short_track_window_is_only_descriptive(self):
        data = races()
        incumbent, _ = fit(data, '2025-02-01', ('1',))
        result = compare(data, incumbent, '2025-03-01', '2025-03-05')
        track = result['cohorts']['seoul']['byTrack']['1']
        self.assertEqual(track['evidenceStatus'], 'descriptive_only_too_few_dates')


if __name__ == '__main__':
    unittest.main()
