"""An incident that comes back must not keep the resolved_at of an earlier episode (2026-12-09).

operational_health.json showed NO_APPROVED_PRODUCTION_OUTPUT with active=true and
resolved_at=2026-12-08T17:46:31Z: reconcile() set resolved_at when the code cleared, but
reopening only flipped active back to true.
"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from operational_health import reconcile

T0 = dt.datetime(2026, 12, 8, 17, 0, tzinfo=dt.timezone.utc)
CODE = 'NO_APPROVED_PRODUCTION_OUTPUT'


def snap(*codes):
    return {'active_incidents': {c: {'code': c, 'details': {}} for c in codes}}


class IncidentReopen(unittest.TestCase):
    def test_reopened_incident_has_no_stale_resolution(self):
        h = reconcile({}, snap(CODE), T0)
        h = reconcile(h, snap(), T0 + dt.timedelta(minutes=46))
        self.assertFalse(h['incidents'][CODE]['active'])
        self.assertIn('resolved_at', h['incidents'][CODE])
        h = reconcile(h, snap(CODE), T0 + dt.timedelta(hours=2))
        incident = h['incidents'][CODE]
        self.assertTrue(incident['active'])
        self.assertNotIn('resolved_at', incident)
        self.assertEqual(incident['reopened_at'], (T0 + dt.timedelta(hours=2)).isoformat())
        self.assertEqual(incident['resolution_history'],
                         [{'resolved_at': (T0 + dt.timedelta(minutes=46)).isoformat(),
                           'reopened_at': (T0 + dt.timedelta(hours=2)).isoformat()}])

    def test_legacy_file_with_active_and_resolved_is_repaired_on_next_run(self):
        old = {'incidents': {CODE: {'first_seen': T0.isoformat(), 'occurrences': 3, 'active': True,
                                    'resolved_at': T0.isoformat()}}}
        h = reconcile(old, snap(CODE), T0 + dt.timedelta(days=1))
        self.assertTrue(h['incidents'][CODE]['active'])
        self.assertNotIn('resolved_at', h['incidents'][CODE])

    def test_no_incident_is_ever_active_and_resolved(self):
        h = {}
        for step, codes in enumerate([(CODE,), (), (CODE,), (), (), (CODE, 'X'), ('X',)]):
            h = reconcile(h, snap(*codes), T0 + dt.timedelta(hours=step))
            for entry in h['incidents'].values():
                self.assertFalse(entry.get('active') and 'resolved_at' in entry)
                self.assertEqual(entry.get('active'), entry['code'] in codes if 'code' in entry else False)

    def test_other_incidents_untouched(self):
        h = reconcile({}, snap('STOCK_BELOW_TARGET', 'PRODUCTION_SOURCE_HOLDS'), T0)
        h = reconcile(h, snap('STOCK_BELOW_TARGET', 'PRODUCTION_SOURCE_HOLDS'), T0 + dt.timedelta(hours=1))
        for code in ('STOCK_BELOW_TARGET', 'PRODUCTION_SOURCE_HOLDS'):
            self.assertTrue(h['incidents'][code]['active'])
            self.assertEqual(h['incidents'][code]['occurrences'], 2)
            self.assertNotIn('reopened_at', h['incidents'][code])


if __name__ == '__main__':
    unittest.main()
