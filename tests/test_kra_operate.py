import importlib.util
import json
from pathlib import Path
from datetime import date
import tempfile
import unittest
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('kra_operate', Path(__file__).resolve().parents[1] / 'scripts/kra_operate.py')
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


class CallLedgerTests(unittest.TestCase):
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
