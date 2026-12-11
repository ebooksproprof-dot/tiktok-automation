"""Owner request of 2026-12-08, second part: casasem-2026-12-08-2 missed 18:00 BRT.

1. Cadence: require_schedule counted the superseded casasem-2026-12-08-1 (same 18:00 slot),
   so the replacement failed the cadence check (then MISSION14_48H_..., run #1158).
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
                             'publicly_verified': True, 'scheduled_at': '2026-12-01T19:00:00-03:00'},
    'casasem-2026-12-03-1': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE', 'buffer_post_id': 'r3',
                             'publicly_verified': True, 'scheduled_at': '2026-12-03T19:00:00-03:00'}}


def december_queue(supersede=True):
    old = flow_post('casasem-2026-12-08-1', when='2026-12-08T21:00:00-03:00', sha='0' * 64)
    new = flow_post('casasem-2026-12-08-2', when='2026-12-08T21:00:00-03:00', sha='1' * 64)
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
        state['posts']['casasem-2026-12-08-0'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True,
                                                  'scheduled_at': '2026-12-08T19:00:00-03:00'}
        with self.assertRaisesRegex(ValueError, 'CADENCE_ONE_PER_DAY'):
            require_schedule(new, queue, state)  # Same Sao Paulo day as a verified publication.
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-09-0'] = {'provider': 'buffer', 'status': 'SCHEDULED',
                                                  'buffer_post_id': 'r9', 'buffer_status': 'scheduled',
                                                  'scheduled_at': '2026-12-09T10:00:00-03:00'}
        with self.assertRaisesRegex(ValueError, 'CADENCE_ONE_PER_DAY'):
            require_schedule(new, queue, state)  # Next day, but only 13 h apart (old 10h record).
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-07-1'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True,
                                                  'scheduled_at': '2026-12-07T19:00:00-03:00'}
        require_schedule(new, queue, state)  # One per day on consecutive days is allowed (26 h).

    def test_a_superseded_id_the_provider_has_keeps_its_slot_but_not_cadence(self):
        queue, state, new = december_queue()
        state['posts']['casasem-2026-12-08-1'] = {'provider': 'buffer', 'status': 'SUBMISSION_UNKNOWN',
                                                  'scheduled_at': '2026-12-08T21:00:00-03:00'}
        require_schedule(new, queue, state)  # An attempt is not an effective publication.
        from autonomous_production import choose_slot
        _, when = choose_slot(queue, state, dt.datetime(2026, 12, 8, 12, tzinfo=dt.timezone.utc))
        self.assertNotEqual(when.isoformat(), '2026-12-08T21:00:00-03:00')  # Slot still occupied.


class CadenceCountsPublicationsAndBufferSchedules(unittest.TestCase):
    """Owner rule (2026-12-10/11): 18 h and one-per-day count confirmed publications AND posts
    already scheduled in Buffer; never attempts, Buffer errors or uncertain submissions/retries."""
    NEW = {'id': 'casasem-2026-12-11-1', 'scheduled_at': '2026-12-11T19:00:00-03:00'}

    def state_with(self, when='2026-12-11T21:00:00-03:00', **entry):  # Same day as NEW.
        base = {'provider': 'buffer', 'scheduled_at': when, 'buffer_post_id': 'x'}
        return {'posts': {'casasem-2026-12-10-1': dict(base, **entry)}}

    def test_attempts_errors_and_uncertain_never_count(self):
        for entry in ({'status': 'SUBMISSION_UNKNOWN'},
                      {'status': 'SUBMISSION_UNKNOWN', 'buffer_post_id': None},
                      {'status': 'BUFFER_ERROR', 'publicly_verified': False, 'buffer_status': 'error'},
                      {'status': 'RETRY_UNKNOWN', 'buffer_status': 'scheduled'},
                      {'status': 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED', 'buffer_status': 'error'},
                      {'status': 'BLOCKED_BUFFER_RESCHEDULE_REJECTED'},
                      {'status': 'FAILED'},
                      {'status': 'CANCELLED_EDITORIAL', 'buffer_status': 'deleted'},
                      {'status': 'SCHEDULED', 'buffer_status': 'error'},
                      {'status': 'SCHEDULED', 'buffer_post_id': None}):  # Never reached Buffer.
            with self.subTest(entry=entry):
                require_schedule(dict(self.NEW), {'posts': []}, self.state_with(**entry))

    def test_buffer_schedules_and_publications_count(self):
        for entry in ({'status': 'SCHEDULED', 'buffer_status': 'scheduled', 'publicly_verified': False},
                      {'status': 'SENDING', 'buffer_status': 'sending'},
                      {'status': 'PUBLISH_COMPLETE', 'buffer_status': 'sent', 'publicly_verified': False},
                      {'status': 'PUBLISH_COMPLETE', 'publicly_verified': True, 'buffer_post_id': None}):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, 'CADENCE_ONE_PER_DAY'):
                require_schedule(dict(self.NEW), {'posts': []}, self.state_with(**entry))

    def test_queue_only_entries_do_not_count_at_submission(self):
        queue = {'posts': [{'id': 'casasem-2026-12-10-1', 'scheduled_at': '2026-12-11T21:00:00-03:00',
                            'approved': True}]}
        require_schedule(dict(self.NEW), queue, {'posts': {}})  # Not in Buffer yet.

    def test_choose_slot_skips_errors_but_spaces_from_buffer_schedules(self):
        from autonomous_production import choose_slot
        now = dt.datetime(2026, 12, 9, 15, tzinfo=dt.timezone.utc)  # 12:00 BRT
        tonight = '2026-12-09T21:00:00-03:00'
        errored = self.state_with(tonight, status='BUFFER_ERROR', publicly_verified=False, buffer_status='error')
        _, when = choose_slot({'posts': []}, errored, now)
        self.assertEqual(when.isoformat(), '2026-12-09T19:00:00-03:00')  # The error holds no cadence.
        scheduled = self.state_with(tonight, status='SCHEDULED', buffer_status='scheduled', publicly_verified=False)
        _, when = choose_slot({'posts': []}, scheduled, now)
        self.assertEqual(when.isoformat(), '2026-12-10T19:00:00-03:00')  # Next day, 22 h after the Buffer slot.

    def test_three_episodes_ready_at_once_never_break_cadence_after_airing(self):
        """Three Flow episodes arrive together; each is queued through choose_slot (as
        flow_ingest.queue_episode does), submitted to Buffer, then all of them air."""
        from autonomous_production import choose_slot
        now = dt.datetime(2026, 12, 10, 12, tzinfo=dt.timezone.utc)
        state = {'posts': copy.deepcopy(PUBLISHED)}  # Real: 12-01 and 12-03 10:00 published.
        state['posts']['casasem-2026-12-08-2'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                                  'publicly_verified': True, 'buffer_post_id': 'r8',
                                                  'scheduled_at': '2026-12-09T21:00:00-03:00'}
        queue = {'posts': []}
        for n in range(3):
            post_id, when = choose_slot(queue, state, now)
            queue['posts'].append(flow_post(post_id, when=when.isoformat(), sha=str(n) * 64))
        for post in queue['posts']:  # The runner submits each one; Buffer holds them all.
            require_schedule(post, queue, state)
            state['posts'][post['id']] = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': post['id'],
                                          'buffer_status': 'scheduled', 'publicly_verified': False,
                                          'scheduled_at': post['scheduled_at']}
        for entry in state['posts'].values():  # Every one of them airs.
            entry.update(status='PUBLISH_COMPLETE', publicly_verified=True)
        aired = sorted(dt.datetime.fromisoformat(e['scheduled_at']) for e in state['posts'].values())
        days = [t.astimezone(BRT).date() for t in aired]
        self.assertEqual(len(days), len(set(days)))  # Never two on the same Sao Paulo day.
        for i, t in enumerate(aired):
            if i:
                self.assertGreaterEqual(t - aired[i - 1], dt.timedelta(hours=18))
        new_days = sorted(dt.datetime.fromisoformat(p['scheduled_at']).astimezone(BRT).date() for p in queue['posts'])
        self.assertEqual(new_days, [dt.date(2026, 12, 10), dt.date(2026, 12, 11), dt.date(2026, 12, 12)])
        self.assertTrue(all(dt.datetime.fromisoformat(p['scheduled_at']).astimezone(BRT).hour in (19, 21)
                            for p in queue['posts']))

    def test_three_ready_at_once_are_blocked_at_submission_if_planned_too_close(self):
        """Even if a slot were planned too close (old queue data), the Buffer-scheduled first
        episode blocks the second at submission instead of letting both air."""
        state = {'posts': {}}
        a = {'id': 'casasem-2026-12-11-1', 'scheduled_at': '2026-12-11T19:00:00-03:00'}
        b = {'id': 'casasem-2026-12-11-2', 'scheduled_at': '2026-12-11T21:00:00-03:00'}
        queue = {'posts': [a, b]}
        require_schedule(a, queue, state)
        state['posts'][a['id']] = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'ra',
                                   'buffer_status': 'scheduled', 'scheduled_at': a['scheduled_at']}
        with self.assertRaisesRegex(ValueError, 'CADENCE_ONE_PER_DAY'):
            require_schedule(b, queue, state)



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
        late = dt.datetime(2026, 12, 9, 0, 40, tzinfo=dt.timezone.utc)  # 21:40 BRT, after the 21h slot
        self.assertEqual([w['reason'] for w in publish_watch.due_work(queue, state, late)], ['MISSED_SLOT_RESLOT'])
        new['scheduled_at'] = '2026-12-12T19:00:00-03:00'  # Beyond the 52 h submission window.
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
        verify = publish_watch.due_work(queue, state, dt.datetime(2026, 12, 9, 0, 10, tzinfo=dt.timezone.utc))  # 21:10 BRT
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
        october = {'id': 'casasem-2026-10-17-1', 'scheduled_at': '2026-10-17T19:00:00-03:00',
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
