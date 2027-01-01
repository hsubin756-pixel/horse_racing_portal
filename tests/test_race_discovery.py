"""Real MySQL/API checks for combined race filters and home section boundaries."""
from datetime import date, timedelta
from pathlib import Path
import sys
import unittest
from urllib.parse import urlencode
import uuid

from test_catalog import request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from backup import mysql


class RaceDiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tag = 'Discovery-' + uuid.uuid4().hex
        cls.venue = cls.tag + '-Seoul'
        cls.today = date.fromisoformat(request('/races/home')[1]['asOfDate'])
        cls.yesterday = cls.today - timedelta(days=1)
        cls.tomorrow = cls.today + timedelta(days=1)
        rows = []

        def add(name, day, status, source, venue=None, time='10:00:00'):
            rows.append(f"('{cls.tag}-{name}','{day}','{venue or cls.venue}',1600,'더트','{time}','{status}','{source}')")

        for i in range(22):
            add('match-%02d' % i, cls.yesterday if i % 2 == 0 else cls.today,
                'OFFICIAL', 'KRA_API214_1' if i % 2 == 0 else 'KRA_API72_2')
        add('today', cls.today, 'SCHEDULED', 'KRA_API72_2', time='11:00:00')
        add('near', cls.tomorrow, 'SCHEDULED', 'KRA_API72_2')
        add('near-late', cls.tomorrow, 'SCHEDULED', 'KRA_API72_2', time='12:00:00')
        add('far', cls.today + timedelta(days=2), 'SCHEDULED', 'KRA_API72_2')
        add('expired', cls.yesterday, 'SCHEDULED', 'KRA_API72_2')
        add('future-result', cls.tomorrow, 'OFFICIAL', 'KRA_API214_1')
        for state in ('RUNNING', 'CANCELLED', 'VOID'):
            add(state, cls.today, state, 'KRA_API214_1')
        add('other', cls.today, 'OFFICIAL', 'KRAxAPI214_1')
        add('sample', cls.today, 'OFFICIAL', 'synthetic_fixture')
        add('other-venue', cls.today, 'OFFICIAL', 'KRA_API214_1', cls.tag + '-Jeju')
        add('special_%', cls.today, 'OFFICIAL', 'synthetic_fixture')
        try:
            mysql('INSERT INTO race(name,race_date,venue,distance,surface,start_time,status,source) VALUES '
                  + ','.join(rows) + ';', 'keiba')
            cls.ids = {name: int(identifier) for identifier, name in
                       (row.split('\t') for row in mysql(
                           f"SELECT id,SUBSTRING(name,{len(cls.tag) + 2}) FROM race WHERE name LIKE '{cls.tag}-%';", 'keiba').splitlines())}
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        mysql(f"DELETE FROM race WHERE name LIKE '{cls.tag}-%';", 'keiba')

    def search(self, **filters):
        return request('/races?' + urlencode(filters))

    def test_combined_filters_include_both_date_boundaries_and_keep_pagination(self):
        filters = dict(q=self.tag, venue=self.venue, source='KRA', status='OFFICIAL',
                       **{'from': self.yesterday, 'to': self.today})
        status, first = self.search(**filters)
        self.assertEqual(status, 200)
        self.assertEqual(first['totalElements'], 22)
        self.assertEqual(len(first['content']), 20)
        _, second = self.search(**filters, page=1)
        self.assertEqual(len(second['content']), 2)
        ids = [r['id'] for r in first['content'] + second['content']]
        self.assertEqual(len(set(ids)), 22)
        self.assertEqual(set(ids), {value for key, value in self.ids.items() if key.startswith('match-')})
        self.assertEqual({r['raceDate'] for r in first['content'] + second['content']},
                         {str(self.yesterday), str(self.today)})
        _, exact = self.search(**filters, date=self.today)
        self.assertEqual(exact['totalElements'], 11)

    def test_source_groups_do_not_treat_kra_prefix_underscore_as_a_wildcard(self):
        for source, expected in [('OTHER', {'other'}), ('SYNTHETIC', {'sample', 'special_%'})]:
            status, result = self.search(q=self.tag, venue=self.venue, source=source)
            self.assertEqual(status, 200)
            self.assertEqual({r['id'] for r in result['content']}, {self.ids[name] for name in expected})

    def test_literal_search_open_ended_ranges_and_order(self):
        _, result = self.search(q=self.tag + '-special_%')
        self.assertEqual([r['id'] for r in result['content']], [self.ids['special_%']])
        _, result = self.search(q=self.tag, venue=self.venue, status='SCHEDULED',
                                direction='asc', **{'from': self.today})
        self.assertEqual([r['id'] for r in result['content']],
                         [self.ids[n] for n in ('today', 'near', 'near-late', 'far')])
        _, result = self.search(q=self.tag, **{'to': self.yesterday})
        self.assertTrue(all(r['raceDate'] <= str(self.yesterday) for r in result['content']))

    def test_invalid_filters_are_bad_requests_and_unknown_venue_is_empty(self):
        invalid = [dict(source='unknown'), dict(status='FINISHED'), dict(direction='sideways'),
                   dict(page=-1), dict(page=100001), dict(venue='x' * 101), dict(q='x' * 151),
                   {'from': self.tomorrow, 'to': self.today}, {'from': 'bad-date'}]
        for filters in invalid:
            with self.subTest(filters=filters):
                self.assertEqual(self.search(**filters)[0], 400)
        _, result = self.search(venue=self.tag + '-missing')
        self.assertEqual(result['totalElements'], 0)

    def test_venues_reflect_database_values(self):
        status, venues = request('/races/venues')
        self.assertEqual(status, 200)
        self.assertIn(self.venue, venues)
        self.assertIn(self.tag + '-Jeju', venues)
        self.assertEqual(len(venues), len(set(venues)))

    def test_home_excludes_expired_schedules_future_results_and_nonofficial_states(self):
        status, home = request('/races/home')
        self.assertEqual(status, 200)
        self.assertEqual(home['asOfDate'], str(self.today))
        self.assertEqual(home['timeZone'], 'Asia/Seoul')
        self.assertEqual([r['id'] for r in home['upcoming']],
                         [self.ids[n] for n in ('today', 'near', 'near-late')])
        self.assertEqual(len(home['recentResults']), 3)
        forbidden = {self.ids[n] for n in ('future-result', 'RUNNING', 'CANCELLED', 'VOID', 'expired')}
        for r in home['recentResults']:
            self.assertEqual(r['status'], 'OFFICIAL')
            self.assertLessEqual(r['raceDate'], str(self.today))
            self.assertNotIn(r['id'], forbidden)
        self.assertGreaterEqual(home['totalRaces'], len(self.ids))
