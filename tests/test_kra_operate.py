import importlib.util
import contextlib
import io
import json
import os
import sys
from pathlib import Path
from datetime import date, datetime, timedelta
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('kra_operate', Path(__file__).resolve().parents[1] / 'scripts/kra_operate.py')
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


class CallLedgerTests(unittest.TestCase):
    def test_failure_stdout_exposes_safe_structured_retry_status_without_provider_calls(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
        import kra
        import kra_sync as sync
        import backup
        details = {'kind': 'http', 'httpStatus': 504, 'elapsedSeconds': 60.1,
                   'timeoutSeconds': 75, 'path': '/B551015/API155/raceResult'}
        error = kra.KraTransportError('API HTTP error 504.', details)
        end = datetime.now(ZoneInfo('Asia/Seoul')).date() - timedelta(days=1)
        out, err = io.StringIO(), io.StringIO()
        previous = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ), patch.object(sys, 'path', sys.path.copy()):
                root = Path(temp)
                (root / 'scripts').mkdir()
                (root / 'scripts/kra_sync.py').touch()
                args = SimpleNamespace(project_root=root, daily_cap=3, mode='backfill',
                                       max_calls=1, start=end, end=end, prepare_only=False, retry_failed=False)
                with patch.object(backup, 'mysql', return_value='1') as sql, \
                        patch.object(ops, 'reconcile'), patch.object(sync, 'run', side_effect=error) as collect, \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(ops.run(args), 1)
                result = json.loads(out.getvalue().splitlines()[-1])
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(result['requestFailure'], details)
                self.assertEqual(result['callsThisRun'], 0)
                self.assertIn('finishedAt', result)
                sql.assert_called_once_with('SELECT 1;', 'keiba')
                collect.assert_called_once()
        finally:
            os.chdir(previous)

    def test_completion_distinguishes_provider_holds_from_unfetched_or_failed_work(self):
        done = {'site': '반영 완료', 'training': '수집 완료'}
        held = {'site': '보류 있음', 'training': '수집 완료', 'races': {'1': {'error': 'ord missing'}}}
        self.assertEqual(ops.completion_status([done]), 'complete')
        self.assertEqual(ops.completion_status([done, held]), 'collected_with_holds')
        self.assertEqual(ops.completion_status([done, {}]), 'partial')
        self.assertEqual(ops.completion_status([{'site': '보류 있음', 'training': '수집 완료', 'site_error': 'network'}]), 'partial')
        self.assertEqual(ops.completion_status([{}], True), 'prepared')

    def test_shared_limit_blocks_request_and_restores_original_budget(self):
        class Budget:
            def __init__(self, limit):
                self.calls, self.limit = 0, limit
            def take(self):
                self.calls += 1
        class Reached(Exception):
            pass
        sync = SimpleNamespace(Budget=Budget, BudgetReached=Reached)
        with tempfile.TemporaryDirectory() as tmp:
            ledger = ops.CallLedger(Path(tmp), 1, 'daily', lambda: date(2027, 1, 2))
            with ops.guarded_budget(sync, ledger):
                budget = sync.Budget(10)
                budget.take()
                with self.assertRaises(Reached):
                    budget.take()
                self.assertEqual(budget.calls, 1)
            self.assertIs(sync.Budget, Budget)

    def test_budget_is_shared_across_restarts_and_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = lambda: date(2027, 1, 2)
            ops.CallLedger(root, 3, 'daily', day).reserve()
            second = ops.CallLedger(root, 3, 'backfill', day)
            second.reserve(); second.reserve()
            with self.assertRaises(ops.DayLimitReached):
                ops.CallLedger(root, 3, 'daily', day).reserve()
            self.assertEqual(second.read()[1]['operations'], {'daily': 1, 'backfill': 2})

    def test_day_rollover_uses_a_separate_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ops.CallLedger(root, 1, 'daily', lambda: date(2027, 1, 2)).reserve()
            newer = ops.CallLedger(root, 1, 'daily', lambda: date(2027, 1, 3))
            newer.reserve()
            self.assertEqual(newer.read()[1]['calls'], 1)
            self.assertEqual(len(list(root.glob('calls-*.json'))), 2)

    def test_changed_cap_and_invalid_accounting_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = lambda: date(2027, 1, 2)
            ledger = ops.CallLedger(root, 2, 'daily', day)
            ledger.reserve()
            with self.assertRaises(ValueError):
                ops.CallLedger(root, 3, 'daily', day).reserve()
            path, value = ledger.read()
            value['calls'] = 0
            path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                ledger.reserve()
