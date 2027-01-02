#!/usr/bin/env python3
"""Scheduled collection/backfill with DB preflight, durable daily budget and explicit completion status."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from zoneinfo import ZoneInfo


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.ops-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class DayLimitReached(Exception):
    pass


class CallLedger:
    """Reserve before each physical request, including failed requests, across runner modes."""
    def __init__(self, directory, limit, operation, today=None):
        self.directory, self.limit, self.operation = directory, limit, operation
        self.today = today or (lambda: datetime.now(ZoneInfo('Asia/Seoul')).date())

    def read(self):
        path = self.directory / ('calls-' + self.today().strftime('%Y%m%d') + '.json')
        value = json.loads(path.read_text()) if path.exists() else {
            'date': self.today().isoformat(), 'limit': self.limit, 'calls': 0, 'operations': {}}
        if (value.get('date') != self.today().isoformat() or value.get('limit') != self.limit
                or type(value.get('calls')) is not int or not 0 <= value['calls'] <= self.limit
                or not isinstance(value.get('operations'), dict)
                or any(type(n) is not int or n < 0 for n in value['operations'].values())
                or sum(value['operations'].values()) != value['calls']):
            raise ValueError('호출 장부가 올바르지 않거나 오늘 상한과 다릅니다. 장부를 초기화하지 마세요.')
        return path, value

    def reserve(self):
        path, value = self.read()
        if value['calls'] >= self.limit:
            raise DayLimitReached()
        value['calls'] += 1
        value['operations'][self.operation] = value['operations'].get(self.operation, 0) + 1
        value['lastReservedAt'] = datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
        write_json(path, value)


@contextmanager
def guarded_budget(sync, ledger, retry_failed=False):
    original = sync.Budget
    original_run = getattr(sync, 'run', None)

    class GuardedBudget(original):
        def take(self):
            if self.calls >= self.limit:
                raise sync.BudgetReached()
            try:
                ledger.reserve()
            except DayLimitReached:
                raise sync.BudgetReached() from None
            # Reservation remains counted if interrupted before the HTTP request.
            super().take()

    sync.Budget = GuardedBudget
    if retry_failed and original_run is not None:
        def retry_run(options):
            options.retry_failed = True
            return original_run(options)
        sync.run = retry_run
    try:
        yield
    finally:
        sync.Budget = original
        if original_run is not None:
            sync.run = original_run


def reconcile(daily, sync, start, end, meets):
    """Reuse complete overlapping tasks without resetting a job's historical call count."""
    path = sync.job_path(start, end, meets)
    known = daily.seed_known_tasks(start, end, meets)
    if not path.exists():
        sync.save(path, known)
        return
    state = json.loads(path.read_text())
    changed = False
    for key, saved in known['tasks'].items():
        current = state['tasks'][key]
        if (saved.get('site') in ('반영 완료', '자료 없음') and saved.get('training') == '수집 완료'
                and (current.get('site') not in ('반영 완료', '자료 없음')
                     or current.get('training') != '수집 완료')):
            state['tasks'][key] = saved
            changed = True
    if changed:
        sync.save(path, state)


def completion_status(tasks, prepare_only=False):
    complete = ('반영 완료', '자료 없음')
    if all(t.get('site') in complete and t.get('training') == '수집 완료' for t in tasks):
        return 'complete'
    if (tasks and all(t.get('site') in (*complete, '보류 있음') and t.get('training') == '수집 완료'
                      and not t.get('site_error') and not t.get('training_error') for t in tasks)):
        # Re-parsing unchanged archived data cannot repair provider omissions.
        return 'collected_with_holds'
    return 'prepared' if prepare_only else 'partial'


def run(args):
    import fcntl
    root = args.project_root.resolve()
    if not (root / 'scripts/kra_sync.py').is_file():
        raise ValueError('운영 저장소 경로를 확인하세요.')
    os.chdir(root)
    sys.path.insert(0, str(root / 'scripts'))
    import kra
    import kra_daily as daily
    import kra_sync as sync
    from backup import mysql
    os.environ.pop('KEIBA_DB', None)
    folder = root / '.runtime/kra/operations'
    now = datetime.now(ZoneInfo('Asia/Seoul'))
    status_path = folder / (args.mode + '-latest.json')
    status = {'mode': args.mode, 'startedAt': now.isoformat(), 'status': 'starting',
              'dailyCallCap': args.daily_cap, 'runCallCap': args.max_calls}
    write_json(status_path, status)
    sync.STATE.mkdir(parents=True, exist_ok=True)
    try:
        with (sync.STATE / 'sync.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise kra.KraError('다른 수집·백업 작업이 실행 중입니다.') from None
            # Fail before spending API quota when the database is unavailable.
            if mysql('SELECT 1;', 'keiba').strip() != '1':
                raise kra.KraError('운영 DB 준비 확인에 실패했습니다.')
            if args.mode == 'daily':
                start, end = now.date() - timedelta(days=7), now.date() - timedelta(days=1)
            else:
                start, end = args.start, args.end
                if start is None or end is None or start > end or end >= now.date() or (end-start).days > 400:
                    raise ValueError('보충 기간은 어제까지 400일 이내로 지정하세요.')
            meets = ['1', '2', '3']
            status.update({'from': start.isoformat(), 'to': end.isoformat()})
            ledger = CallLedger(folder, args.daily_cap, args.mode)
            _, before = ledger.read()
            status['callsBefore'] = before['calls']
            reconcile(daily, sync, start, end, meets)
            if args.prepare_only:
                result = 0
            else:
                with guarded_budget(sync, ledger, args.retry_failed):
                    if args.mode == 'daily':
                        result = daily.run(now.date(), 7, args.max_calls, apply=True)
                    else:
                        result = sync.run(SimpleNamespace(start=start, end=end, meets=meets,
                            max_calls=args.max_calls, apply=True, retry_failed=args.retry_failed,
                            status=False, dry_run=False, evaluate=False))
            state = json.loads(sync.job_path(start, end, meets).read_text())
            tasks = list(state['tasks'].values())
            site = sum(t.get('site') in ('반영 완료', '자료 없음') for t in tasks)
            training = sum(t.get('training') == '수집 완료' for t in tasks)
            held = sum(bool(t.get('site_error') or t.get('training_error')
                            or any(r.get('error') for r in t.get('races', {}).values())) for t in tasks)
            _, after = ledger.read()
            status.update({'status': completion_status(tasks, args.prepare_only),
                           'tasks': len(tasks), 'siteCompleted': site, 'trainingCompleted': training,
                           'heldTasks': held, 'callsAfter': after['calls'],
                           'callsThisRun': after['calls'] - before['calls'], 'exitCode': result})
            model_root = root / '.runtime/kra/model-weights'
            if not args.prepare_only and status['status'] == 'complete' and (model_root / 'real-model-policy.json').is_file():
                # Stdlib-only publication. No training, extra provider calls or weight writes.
                sys.path.insert(0, str(root / 'ml'))
                from history_store import publish
                files = sorted((root / 'ml/data').glob('*.csv')) + sorted((sync.STATE / 'training').glob('*.csv'))
                status['historyRefresh'] = publish(model_root, files, root / '.runtime/kra/model-history', now.date())
            print(json.dumps(status, ensure_ascii=False), flush=True)
            return result
    except Exception as exc:
        # Existing collectors redact provider keys; never print subprocess commands/SQL.
        status.update({'status': 'failed', 'exitCode': 1,
                       'error': str(exc) if isinstance(exc, (kra.KraError, ValueError))
                       else 'DB·Docker·경로·로컬 기록을 확인하세요.'})
        if isinstance(exc, kra.KraTransportError):
            status['requestFailure'] = exc.details
        if 'ledger' in locals() and 'before' in locals():
            try:
                _, after = ledger.read()
                status.update({'callsAfter': after['calls'], 'callsThisRun': after['calls']-before['calls']})
            except (OSError, ValueError):
                pass
        status['finishedAt'] = datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
        # The Windows launcher retries only this structured transient failure,
        # never arbitrary stderr, authentication errors or local corruption.
        print(json.dumps(status, ensure_ascii=False), flush=True)
        print(status['error'], file=sys.stderr, flush=True)
        return 1
    finally:
        status['finishedAt'] = datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
        write_json(status_path, status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--daily-cap', type=int, default=500)
    parser.add_argument('mode', choices=['daily', 'backfill'])
    parser.add_argument('--max-calls', type=int, default=25)
    parser.add_argument('--from', dest='start', type=date.fromisoformat)
    parser.add_argument('--to', dest='end', type=date.fromisoformat)
    parser.add_argument('--retry-failed', action='store_true', help='Retry a recorded failure once, without an in-run retry loop')
    parser.add_argument('--prepare-only', action='store_true', help='Prepare/reconcile the plan without provider requests')
    args = parser.parse_args()
    if not 1 <= args.daily_cap <= 1000 or not 1 <= args.max_calls <= 1000:
        parser.error('호출 상한은 1~1000입니다.')
    return run(args)


if __name__ == '__main__':
    sys.exit(main())
