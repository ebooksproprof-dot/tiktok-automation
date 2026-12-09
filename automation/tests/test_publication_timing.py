"""Owner request of 2026-12-08, second part: casasem-2026-12-08-2 missed 18:00 BRT.

1. Cadence: require_schedule counted the superseded casasem-2026-12-08-1 (same 18:00 slot),
   so the replacement failed MISSION14_48H_SPACING_AND_WEEKLY_LIMIT_REQUIRED (run #1158).
2. Trigger: no runner started between 16:06 BRT and the slot; a cheap watcher now wakes the
   runner whenever work is due, without changing schedules or gates.
3. The Flow editorial receipt keeps the December entry out of EDITORIAL_REVIEW_REQUIRED.
Synthetic fixtures only: never approval, rights or publication evidence.
"""
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_supersede
import publish_watch
import readiness
import slot_recovery
from mission14_policy import require_schedule
from test_supersede_and_slots import flow_post

ROOT = Path(__file__).resolve().parents[2]
BRT = dt.timezone(dt.timedelta(hours=-3))
PUBLISHED = {  # Real shape of the last two Buffer publications before 2026-12-08.
    'casasem-2026-12-01-1': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE', 'buffer_post_id': 'r1',
                             'publicly_verified': True, 'scheduled_at': '2026-12-01T10:00:00-03:00'},
    'casasem-2026-12-03-1': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE', 'buffer_post_id': 'r3',
                             'publicly_verified': True, 'scheduled_at': '2026-12-03T10:00:00-03:00'}}


def december_queue(supersede=True):
    old = flow_post('casasem-2026-12-08-1', when='2026-12-08T18:00:00-03:00', sha='0' * 64)
    new = flow_post('casasem-2026-12-08-2', when='2026-12-08T18:00:00-03:00', sha='1' * 64)
    queue, state = {'posts': [old, new]}, {'posts': copy.deepcopy(PUBLISHED)}
    if supersede:
        flow_supersede.supersede(queue, state, {'episodes': {}}, old['id'], 'reprocess',
                                 now=dt.datetime(2026, 12, 8, 17, 31, tzinfo=dt.timezone.utc))
    return queue, state, new


class CadenceIgnoresSupersededEntries(unittest.TestCase):
    def test_replacement_passes_when_the_superseded_entry_shares_its_slot(self):
        queue, state, new = december_queue()
        require_schedule(new, queue, state)  # Run #1158 raised here.

    def test_the_cadence_rule_itself_still_blocks_real_conflicts(self):
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-07-1'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True,
                                                  'scheduled_at': '2026-12-07T10:00:00-03:00'}
        with self.assertRaisesRegex(ValueError, 'MISSION14_48H'):
            require_schedule(new, queue, state)  # 32 h after a verified publication.
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-05-1'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True,
                                                  'scheduled_at': '2026-12-05T10:00:00-03:00'}
        new['scheduled_at'] = '2026-12-07T10:00:00-03:00'  # Would be the 4th in 7 days.
        state['posts']['casasem-2026-12-01-0'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True,
                                                  'scheduled_at': '2026-11-30T18:00:00-03:00'}
        with self.assertRaisesRegex(ValueError, 'MISSION14_48H'):
            require_schedule(new, queue, state)

    def test_a_superseded_id_the_provider_has_keeps_its_slot_but_not_cadence(self):
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-08-1'] = {'provider': 'buffer', 'status': 'SUBMISSION_UNKNOWN',
                                                  'scheduled_at': '2026-12-08T18:00:00-03:00'}
        require_schedule(new, queue, state)  # An attempt is not an effective publication.
        from autonomous_production import choose_slot
        _, when = choose_slot(queue, state, dt.datetime(2026, 12, 8, 12, tzinfo=dt.timezone.utc))
        self.assertNotEqual(when.isoformat(), '2026-12-08T18:00:00-03:00')  # Slot still occupied.


class CadenceCountsOnlyEffectivePublications(unittest.TestCase):
    """Owner rule (2026-12-09): 48 h and 3-per-7 count only publicly_verified=true."""
    NEW = {'id': 'casasem-2026-12-11-1', 'scheduled_at': '2026-12-11T10:00:00-03:00'}

    def state_with(self, **entry):
        base = {'provider': 'buffer', 'scheduled_at': '2026-12-10T10:00:00-03:00', 'buffer_post_id': 'x'}
        return {'posts': {'casasem-2026-12-10-1': dict(base, **entry)}}

    def test_attempts_schedules_and_errors_never_count(self):
        for entry in ({'status': 'SCHEDULED', 'publicly_verified': False},
                      {'status': 'SUBMISSION_UNKNOWN'},
                      {'status': 'BUFFER_ERROR', 'publicly_verified': False, 'buffer_status': 'error'},
                      {'status': 'RETRY_UNKNOWN'},
                      {'status': 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED'},
                      {'status': 'FAILED'},
                      {'status': 'PUBLISH_COMPLETE', 'publicly_verified': False},  # Sent, not verified.
                      {'status': 'PUBLISH_COMPLETE', 'publicly_verified': 'true'}):  # Only the boolean.
            with self.subTest(entry=entry):
                require_schedule(dict(self.NEW), {'posts': []}, self.state_with(**entry))

    def test_a_verified_publication_counts(self):
        with self.assertRaisesRegex(ValueError, 'MISSION14_48H'):
            require_schedule(dict(self.NEW), {'posts': []},
                             self.state_with(status='PUBLISH_COMPLETE', publicly_verified=True))

    def test_queue_entries_without_verification_never_count(self):
        queue = {'posts': [{'id': 'casasem-2026-12-10-1', 'scheduled_at': '2026-12-10T10:00:00-03:00',
                            'approved': True}]}
        require_schedule(dict(self.NEW), queue, {'posts': {}})

    def test_choose_slot_spaces_from_verified_publications_only(self):
        from autonomous_production import choose_slot
        now = dt.datetime(2026, 12, 9, 15, tzinfo=dt.timezone.utc)  # 12:00 BRT
        errored = self.state_with(status='BUFFER_ERROR', publicly_verified=False)
        _, when = choose_slot({'posts': []}, errored, now)
        self.assertEqual(when.isoformat(), '2026-12-09T18:00:00-03:00')  # The error holds no cadence.
        verified = {'posts': {'casasem-2026-12-08-2': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                       'publicly_verified': True,
                                                       'scheduled_at': '2026-12-09T10:00:00-03:00'}}}
        _, when = choose_slot({'posts': []}, verified, now)
        self.assertEqual(when.isoformat(), '2026-12-11T10:00:00-03:00')  # 48 h after the real one.

    def test_missed_replacement_is_reslotted_to_the_next_preferred_slot(self):
        queue, state, new = december_queue()
        with patch('mission14_policy.require_output'):
            moved, _ = slot_recovery.recover(queue, state, dt.datetime(2026, 12, 8, 21, 40, tzinfo=dt.timezone.utc))
        self.assertEqual(moved, [{'post_id': 'casasem-2026-12-08-2', 'from': '2026-12-08T18:00:00-03:00',
                                  'to': '2026-12-09T10:00:00-03:00'}])
        require_schedule(new, queue, state)
        local = dt.datetime.fromisoformat(new['scheduled_at']).astimezone(BRT)
        self.assertEqual((local.hour, local.minute), (10, 0))


class PublicationWatch(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 8, 19, 30, tzinfo=dt.timezone.utc)  # 16:30 BRT

    def setUp(self):
        contract = patch('mission14_policy.require_output')
        contract.start(); self.addCleanup(contract.stop)

    def test_due_slot_wakes_the_runner_without_touching_queue_or_state(self):
        queue, state, new = december_queue()
        before = copy.deepcopy((queue, state))
        self.assertEqual(publish_watch.due_work(queue, state, self.NOW),
                         [{'reason': 'SUBMIT_BEFORE_SLOT', 'post_id': new['id'], 'scheduled_at': new['scheduled_at']}])
        self.assertEqual((queue, state), before)

    def test_missed_slot_far_slot_and_ineligible_entries(self):
        queue, state, new = december_queue()
        late = dt.datetime(2026, 12, 8, 21, 40, tzinfo=dt.timezone.utc)
        self.assertEqual([w['reason'] for w in publish_watch.due_work(queue, state, late)], ['MISSED_SLOT_RESLOT'])
        new['scheduled_at'] = '2026-12-12T10:00:00-03:00'  # Beyond the 52 h submission window.
        self.assertEqual(publish_watch.due_work(queue, state, self.NOW), [])
        for change in ({'approved': False}, {'publication_provider': 'tiktok'},
                       {'quality': dict(new['quality'], editorial_approved=False)}):
            with self.subTest(change=change):
                queue, state, new = december_queue()
                new.update(change)
                self.assertEqual(publish_watch.due_work(queue, state, self.NOW), [])
        queue, state, new = december_queue()
        state['posts'][new['id']] = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'r8',
                                     'scheduled_at': new['scheduled_at'], 'last_checked_at': '2026-12-08T19:00:00+00:00'}
        self.assertEqual(publish_watch.due_work(queue, state, self.NOW), [])  # Already with Buffer, not due.
        verify = publish_watch.due_work(queue, state, dt.datetime(2026, 12, 8, 21, 10, tzinfo=dt.timezone.utc))
        self.assertEqual([w['reason'] for w in verify], ['VERIFY_AFTER_SLOT'])

    def test_dispatches_once_and_never_stacks_runs(self):
        queue, state, _ = december_queue()
        calls = []

        def api(token, method, path, body=None, runs=()):
            calls.append((method, path, body))
            return {'workflow_runs': list(runs)} if method == 'GET' else {}
        with patch.object(publish_watch, 'due_work', return_value=[{'reason': 'SUBMIT_BEFORE_SLOT'}]), \
                patch.dict('os.environ', {'GH_TOKEN': 'fixture'}):
            self.assertTrue(publish_watch.main(self.NOW, api=api, sleep=self.fail)['dispatched'])
            self.assertEqual(calls[-1], ('POST', 'actions/workflows/tiktok-online-runner.yml/dispatches', {'ref': 'main'}))
            for runs, reason in (([{'status': 'in_progress', 'created_at': '2026-12-08T18:00:00Z'}], 'RUNNER_ALREADY_QUEUED_OR_RUNNING'),
                                 ([{'status': 'completed', 'created_at': '2026-12-08T19:20:00Z'}], 'RUNNER_STARTED_RECENTLY')):
                calls.clear()
                waits = []
                result = publish_watch.main(self.NOW, api=lambda *a, runs=runs, **k: api(*a, runs=runs, **k),
                                            sleep=waits.append)
                self.assertEqual((result['dispatched'], result['skipped']), (False, reason))
                self.assertEqual(waits, [publish_watch.QUIET.total_seconds()])  # Looks again later.
                self.assertEqual([c[1] for c in calls if c[0] == 'POST'],
                                 ['actions/workflows/publish-watch.yml/dispatches'])  # Never the runner.
        calls.clear()
        with patch.object(publish_watch, 'due_work', return_value=[]), \
                patch.object(publish_watch, 'next_wake', return_value=None):
            self.assertFalse(publish_watch.main(self.NOW, api=api, sleep=self.fail)['dispatched'])
        self.assertEqual(calls, [])  # Nothing due or pending: not even an API read, and no wait.

    def test_watch_workflow_is_frequent_cheap_and_has_no_publishing_secret(self):
        text = (ROOT/'.github/workflows/publish-watch.yml').read_text()
        self.assertIn("cron: '3,23,43 * * * *'", text)
        self.assertIn('actions: write', text)
        self.assertIn('python publish_watch.py', text)
        for secret in ('BUFFER_API_KEY', 'TIKTOK', 'secrets.'):
            self.assertNotIn(secret, text)
        runner = (ROOT/'.github/workflows/tiktok-online-runner.yml').read_text()
        self.assertIn('workflow_dispatch:', runner)  # The watcher's only entry point.


class FlowReceiptStillHolds(unittest.TestCase):
    def test_december_entry_left_the_editorial_review_list(self):
        queue, state, new = december_queue()
        october = {'id': 'casasem-2026-10-17-1', 'scheduled_at': '2026-10-17T10:00:00-03:00',
                   'quality': {'editorial_approved': False}}
        old_unreceipted = queue['posts'][0]
        old_unreceipted['quality'] = dict(old_unreceipted['quality'], editorial_approved=False)  # As queued pre-#28.
        queue['posts'].append(october)
        result = readiness.inspect(queue, state, ['a', 'b', 'c'], 0,
                                   {'PUBLISHING_PROVIDER': 'buffer', 'BUFFER_API_KEY': 'x', 'BUFFER_CHANNEL_ID': 'y',
                                    'MEDIA_STORAGE': 'release'})
        review = [b for b in result['blockers'] if 'EDITORIAL_REVIEW_REQUIRED' in b]
        self.assertEqual(review, ['casasem-2026-10-17-1: EDITORIAL_REVIEW_REQUIRED, POST_ROUTE_NOT_ASSIGNED'])


if __name__ == '__main__':
    unittest.main()
