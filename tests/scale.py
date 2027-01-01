"""Run sustained reads on an isolated 10k-horse / 1k-race / 20k-entry copy.
Creates only a random schema and temporary backend container; never alters live fixtures.
"""
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from backup import mysql


def command(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def wait_ready(base, container):
    # A successful response means Flyway and Hibernate validation finished.
    for _ in range(150):
        try:
            with urlopen(base + '/horses', timeout=2) as response:
                if json.load(response)['totalElements'] == 40:
                    return
        except Exception:
            pass
        state = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', container],
                               capture_output=True, text=True)
        if state.stdout.strip() != 'true':
            break
        time.sleep(1)
    subprocess.run(['docker', 'logs', '--tail', '80', container])
    raise RuntimeError('Scale backend did not become ready after Flyway migration')


def seed_scale(schema):
    for start in range(1000, 11000, 500):
        values = [f"({i},'Scale horse {i}','M','2020-01-01','bay','Synthetic trainer',1,2)"
                  for i in range(start, start + 500)]
        mysql('INSERT INTO horse(id,name,sex,birth_date,color,trainer,sire_id,dam_id) VALUES '
              + ','.join(values) + ';', schema)
    for start in range(1000, 2000, 100):
        values = [f"({i},'Scale race {i}','2024-01-01','Synthetic venue',1600,'TURF','OFFICIAL')"
                  for i in range(start, start + 100)]
        mysql('INSERT INTO race(id,name,race_date,venue,distance,surface,status) VALUES '
              + ','.join(values) + ';', schema)
        values = [f"({r},{1000 + ((r - 1000) * 20 + h) % 10000},{h + 1},'Synthetic jockey',{h + 1},100.0,'FINISHED')"
                  for r in range(start, start + 100) for h in range(20)]
        mysql('INSERT INTO entry(race_id,horse_id,number,jockey,finish_position,time_seconds,status) VALUES '
              + ','.join(values) + ';', schema)


def main():
    os.chdir(ROOT)
    os.environ.setdefault('DOCKER_CONFIG', str(ROOT / '.runtime/docker'))
    schema = 'scale_check_' + uuid.uuid4().hex
    container = 'keiba-scale-' + uuid.uuid4().hex[:12]
    try:
        mysql('CREATE DATABASE ' + schema + ' CHARACTER SET utf8mb4; GRANT ALL ON '
              + schema + ".* TO 'keiba'@'%';")
        networks = json.loads(subprocess.check_output(['docker', 'inspect', 'keiba-db-1']))[0]['NetworkSettings']['Networks']
        # Flyway applies V1..latest in version order to the empty schema.
        # Filename sorting applies V10 before V1 and must not be used here.
        command(['docker', 'run', '-d', '--name', container, '--network', next(iter(networks)),
                 '--env-file', '.env', '-e', 'DB_URL=jdbc:mysql://db:3306/' + schema + '?connectionTimeZone=UTC',
                 '-e', 'DB_USER=keiba', '-e', 'ML_URL=http://ml:8000',
                 '-p', '127.0.0.1::8080', 'keiba-backend'], stdout=subprocess.DEVNULL)
        info = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]
        port = info['NetworkSettings']['Ports']['8080/tcp'][0]['HostPort']
        base = 'http://127.0.0.1:' + port + '/api'
        wait_ready(base, container)
        seed_scale(schema)
        expected = {'horse': 10040, 'race': 1008, 'entry': 20096}
        counts = {table: int(mysql('SELECT COUNT(*) FROM ' + table + ';', schema)) for table in expected}
        if counts != expected:
            raise RuntimeError(f'Unexpected scale fixture counts: {counts}')
        with urlopen(base + '/horses', timeout=5) as response:
            if json.load(response)['totalElements'] != expected['horse']:
                raise RuntimeError('Scale API does not match the seeded database')
        output = ROOT / '.runtime/performance-scale.json'
        command([sys.executable, 'tests/performance.py', '--seconds', '30', '--workers', '50',
                 '--output', str(output)], env={**os.environ, 'TEST_BASE_URL': base})
        report = json.loads(output.read_text())
        report['fixtureCounts'] = counts
        output.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(counts))
    except subprocess.CalledProcessError as exc:
        # mysql() captures stderr; expose the SQL failure rather than only its exit code.
        if exc.stderr:
            print(exc.stderr.decode(errors='replace') if isinstance(exc.stderr, bytes) else exc.stderr,
                  file=sys.stderr)
        raise
    finally:
        failed = sys.exc_info()[0] is not None
        cleanup_errors = []
        subprocess.run(['docker', 'rm', '-f', container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for sql in ('DROP DATABASE IF EXISTS ' + schema + ';',
                    "REVOKE ALL PRIVILEGES ON " + schema + ".* FROM 'keiba'@'%';"):
            try:
                mysql(sql)
            except subprocess.CalledProcessError as exc:
                cleanup_errors.append(exc)
                print(f'Scale cleanup failed: {type(exc).__name__}', file=sys.stderr)
        if cleanup_errors and not failed:
            raise RuntimeError('Scale database cleanup failed') from cleanup_errors[0]


if __name__ == '__main__':
    main()
