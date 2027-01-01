"""Regression checks for the isolated load-test lifecycle (no Docker required)."""
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

import scale


class ScaleSetupTest(unittest.TestCase):
    def run_scale(self, counts=None, migration_error=None):
        counts = counts or {'horse': 10040, 'race': 1008, 'entry': 20096}
        events = []

        def sql(statement, database=None):
            events.append(('sql', statement, database))
            if statement.startswith('SELECT COUNT(*)'):
                return str(counts[statement.split()[3].rstrip(';')])
            return ''

        def ready(*args):
            events.append(('migrated',))
            if migration_error:
                raise migration_error

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.runtime').mkdir()

            def command(args, **kwargs):
                events.append(('command', args, kwargs))
                if 'tests/performance.py' in args:
                    (root / '.runtime/performance-scale.json').write_text('{"errors": 0}')

            response = io.StringIO('{"totalElements": 10040}')
            inspect = [json.dumps([{'NetworkSettings': {'Networks': {'test-network': {}}}}]).encode(),
                       json.dumps([{'NetworkSettings': {'Ports': {'8080/tcp': [{'HostPort': '12345'}]}}}]).encode()]
            with patch.object(scale, 'ROOT', root), patch.object(scale.os, 'chdir'), \
                 patch.object(scale, 'mysql', side_effect=sql), \
                 patch.object(scale, 'wait_ready', side_effect=ready), \
                 patch.object(scale, 'command', side_effect=command), \
                 patch.object(scale.subprocess, 'check_output', side_effect=inspect), \
                 patch.object(scale.subprocess, 'run') as cleanup, \
                 patch.object(scale, 'urlopen', return_value=response), \
                 patch('sys.stdout', new_callable=io.StringIO):
                try:
                    scale.main()
                except Exception as exc:
                    return events, cleanup.call_args_list, exc, None
                report = json.loads((root / '.runtime/performance-scale.json').read_text())
                return events, cleanup.call_args_list, None, report

    def test_flyway_finishes_before_fixtures_and_load(self):
        events, cleanup, error, report = self.run_scale()
        self.assertIsNone(error)
        migrated = events.index(('migrated',))
        inserts = [(i, event) for i, event in enumerate(events)
                   if event[0] == 'sql' and event[1].startswith('INSERT')]
        self.assertTrue(all(i > migrated for i, _ in inserts))
        self.assertTrue(all(event[2].startswith('scale_check_') for _, event in inserts))
        self.assertFalse(any(e[0] == 'sql' and e[1].startswith('ALTER') for e in events))
        docker = next(e[1] for e in events if e[0] == 'command' and e[1][0] == 'docker')
        self.assertNotIn('SPRING_FLYWAY_ENABLED=false', docker)
        self.assertEqual(report['fixtureCounts'], {'horse': 10040, 'race': 1008, 'entry': 20096})
        self.assertTrue(any("'OFFICIAL'" in e[1] for _, e in inserts))
        self.assertTrue(any("'FINISHED'" in e[1] for _, e in inserts))
        self.assertEqual(cleanup[0].args[0][:3], ['docker', 'rm', '-f'])
        self.assertTrue(events[-2][1].startswith('DROP DATABASE IF EXISTS scale_check_'))
        self.assertTrue(events[-1][1].startswith('REVOKE ALL PRIVILEGES ON scale_check_'))

    def test_failed_migration_cleans_up_without_seeding_or_load(self):
        failure = RuntimeError('migration failed')
        events, cleanup, error, _ = self.run_scale(migration_error=failure)
        self.assertIs(error, failure)
        self.assertFalse(any(e[0] == 'sql' and e[1].startswith('INSERT') for e in events))
        self.assertFalse(any(e[0] == 'command' and 'tests/performance.py' in e[1] for e in events))
        self.assertTrue(cleanup)
        self.assertTrue(events[-2][1].startswith('DROP DATABASE'))

    def test_wrong_fixture_count_stops_before_load_and_cleans_up(self):
        events, cleanup, error, _ = self.run_scale(counts={'horse': 10039, 'race': 1008, 'entry': 20096})
        self.assertRegex(str(error), 'Unexpected scale fixture counts')
        self.assertFalse(any(e[0] == 'command' and 'tests/performance.py' in e[1] for e in events))
        self.assertTrue(cleanup)
        self.assertTrue(events[-2][1].startswith('DROP DATABASE'))

    def test_stopped_backend_shows_logs_without_waiting_for_timeout(self):
        with patch.object(scale, 'urlopen', side_effect=OSError), \
             patch.object(scale.subprocess, 'run', return_value=Mock(stdout='false')) as run, \
             patch.object(scale.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'Flyway migration'):
                scale.wait_ready('http://localhost:12345/api', 'temporary-backend')
            sleep.assert_not_called()
            self.assertEqual(run.call_args.args[0], ['docker', 'logs', '--tail', '80', 'temporary-backend'])


if __name__ == '__main__':
    unittest.main()
