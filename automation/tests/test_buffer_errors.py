"""Owner request of 2026-12-09: Buffer ended casasem-2026-12-08-2 with status "error".

1. Follow the Buffer post to a terminal state and record "error" with its message.
2. Reschedule the same Buffer post to the next valid 10h/18h BRT slot (cadence unchanged),
   with a retry limit; then block with the reason, never resend blindly.
3. Never create a second Buffer post for an episode that already has one.
4. Reconcile a reschedule made in Buffer (the owner's 18:00 retry) into state.json.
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
import buffer_retry
import buffer_runner as b
import publish_watch
from mission14_policy import require_schedule

ROOT = Path(__file__).resolve().parents[2]
BRT = buffer_retry.BRT
MSG = ('The media for this post hit some delays while processing. Please retry the post or reach out '
       'to support at hello@buffer.com so we can help.')
POST_ID, REMOTE_ID, SHA = 'casasem-2026-12-08-2', '6b1879b9d03b47c28315427d', '9b' * 32


def utc(value):
    return value.astimezone(dt.timezone.utc)


def slot(days, hour):
    now = dt.datetime.now(BRT)
    return (now + dt.timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def fixture(due=None, **entry):
    """One episode already at Buffer whose slot passed, plus two old publications."""
    due = due or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3))
    state = {'posts': {
        'casasem-old-1': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE', 'publicly_verified': True,
                          'scheduled_at': slot(-8, 19).isoformat(), 'sha256': '01' * 32},
        POST_ID: dict({'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': REMOTE_ID, 'sha256': SHA,
                       'script_sha256': 'c' * 64, 'scheduled_at': due.isoformat(), 'buffer_status': 'scheduled',
                       'publicly_verified': False,
                       'last_checked_at': (due - dt.timedelta(hours=1)).isoformat()}, **entry)}}
    queue = {'posts': [{'id': POST_ID, 'publication_provider': 'buffer', 'approved': True,
                        'scheduled_at': due.isoformat(), 'script_sha256': 'c' * 64,
                        'quality': {'sha256': SHA, 'technical_pass': True, 'editorial_approved': True}}]}
    return queue, state


class FakeBuffer:
    """Answers by document shape; records every call. createPost fails the test."""

    def __init__(self, status='error', due=None, edit_error=None, ignore_update=False):
        self.status, self.due, self.edit_error, self.calls = status, due, edit_error, []
        self.ignore_update, self.updates = ignore_update, []

    def remote(self):
        return {'id': REMOTE_ID, 'channelId': 'channel', 'status': self.status, 'schedulingType': 'automatic',
                'dueAt': self.due, 'sentAt': None, 'externalLink': None}

    def check_budget(self, required=1):
        pass

    def call(self, query, variables):
        self.calls.append(query)
        if 'createPost' in query:
            raise AssertionError('createPost must never be called for an episode already at Buffer')
        if 'editPost' in query:
            self.updates.append(variables)
            if self.edit_error:
                raise RuntimeError(self.edit_error)
            if self.ignore_update:
                return {'editPost': {'__typename': 'NotFoundError'}}
            self.status, self.due = 'scheduled', variables['input']['dueAt']
            return {'editPost': {'__typename': 'PostActionSuccess'}}
        if 'error { message }' in query:
            return {'post': {'id': REMOTE_ID, 'status': self.status, 'error': {'message': MSG}}}
        if 'p0:' in query:
            return {'p0': self.remote()}
        return {'post': self.remote()}


def run_main(queue, state, fake):
    with patch.object(b, 'Client', return_value=fake), patch.dict(b.os.environ, {'BUFFER_CHANNEL_ID': 'channel'}), \
            patch.object(b.common, 'load_json', side_effect=[state, queue]), patch.object(b.common, 'save_json'), \
            patch.object(b.common, 'summary'), patch.object(b.common, 'checkpoint'), \
            patch.object(b, 'verify_hosted'), patch('mission14_policy.require_output'):
        return b.main()


class RecordsBufferErrors(unittest.TestCase):
    """Point 1."""

    def test_error_after_the_slot_is_recorded_with_the_message_not_left_scheduled(self):
        queue, state = fixture()
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'])
        with patch.object(buffer_retry, 'retry', return_value='SKIPPED_IN_THIS_TEST'):
            run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        self.assertEqual((entry['status'], entry['buffer_status'], entry['buffer_error']), ('BUFFER_ERROR', 'error', MSG))
        self.assertEqual((entry['buffer_error_count'], entry['publicly_verified']), (1, False))
        self.assertEqual(entry['buffer_error_history'][0]['message'], MSG)

    def test_the_same_error_read_twice_counts_once(self):
        entry = {'buffer_status': 'error', 'status': 'BUFFER_ERROR', 'buffer_error_count': 1}
        queue, state = fixture(**entry)
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'])
        with patch.object(buffer_retry, 'retry', return_value='SKIPPED_IN_THIS_TEST'):
            run_main(queue, state, fake)
        self.assertEqual(state['posts'][POST_ID]['buffer_error_count'], 1)
        self.assertNotIn('error { message }', ''.join(fake.calls))

    def test_unknown_error_field_is_remembered_and_never_blocks_recording(self):
        state = {'posts': {}}

        class Rejecting(FakeBuffer):
            def call(self, query, variables):
                self.calls.append(query)
                raise RuntimeError('Buffer GraphQL request failed; safe_codes=GRAPHQL_VALIDATION_FAILED')
        client = Rejecting()
        self.assertEqual(buffer_retry.error_message(client, REMOTE_ID, state), 'BUFFER_ERROR_MESSAGE_UNAVAILABLE')
        self.assertEqual(buffer_retry.error_message(client, REMOTE_ID, state), 'BUFFER_ERROR_MESSAGE_UNAVAILABLE')
        self.assertEqual(len(client.calls), 1)  # Second time skipped: no further quota cooldown.

    def test_watcher_follows_up_after_the_slot_and_on_errors(self):
        now = dt.datetime.now(dt.timezone.utc)
        queue, state = fixture(due=now + dt.timedelta(hours=1))
        self.assertEqual(publish_watch.due_work(queue, state, now), [])
        self.assertEqual(publish_watch.next_wake(queue, state, now), now + dt.timedelta(hours=1) + publish_watch.AFTER_SLOT)
        state['posts'][POST_ID]['status'] = 'BUFFER_ERROR'
        self.assertEqual([w['reason'] for w in publish_watch.due_work(queue, state, now)], ['RETRY_AFTER_BUFFER_ERROR'])
        state['posts'][POST_ID]['status'] = 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED'
        self.assertEqual((publish_watch.due_work(queue, state, now), publish_watch.next_wake(queue, state, now)), ([], None))

    def test_watcher_waits_in_job_then_redispatches_itself(self):
        now = dt.datetime.now(dt.timezone.utc)
        posts, waits = [], []
        wake = now + dt.timedelta(hours=2)
        with patch.object(publish_watch, 'due_work', return_value=[]), \
                patch.object(publish_watch, 'next_wake', return_value=wake), patch.dict('os.environ', {'GH_TOKEN': 'x'}):
            publish_watch.main(now, api=lambda token, method, path, body=None: posts.append((method, path)) or {},
                               sleep=waits.append)
        self.assertEqual(waits, [7200.0])
        self.assertEqual(posts, [('POST', 'actions/workflows/publish-watch.yml/dispatches')])
        with patch.object(publish_watch, 'due_work', return_value=[]), \
                patch.object(publish_watch, 'next_wake', return_value=now + dt.timedelta(hours=30)), \
                patch.dict('os.environ', {'GH_TOKEN': 'x'}):
            waits.clear()
            publish_watch.main(now, api=lambda *a, **k: {}, sleep=waits.append)
        self.assertEqual(waits, [publish_watch.MAX_WAIT.total_seconds()])  # Capped below the job limit.

    def test_runner_hands_follow_up_to_the_watcher(self):
        text = (ROOT/'.github/workflows/tiktok-online-runner.yml').read_text()
        self.assertIn('actions/workflows/publish-watch.yml/dispatches', text)
        self.assertIn('actions: write', text)
        watch = (ROOT/'.github/workflows/publish-watch.yml').read_text()
        self.assertIn('timeout-minutes: 320', watch)


class ReschedulesInPlace(unittest.TestCase):
    """Point 2."""

    def test_error_reschedules_the_same_post_to_the_next_valid_preferred_slot(self):
        queue, state = fixture()
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'])
        run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        when = dt.datetime.fromisoformat(entry['scheduled_at'])
        self.assertEqual(entry['status'], 'SCHEDULED')
        self.assertEqual((entry['buffer_post_id'], entry['buffer_retry_count']), (REMOTE_ID, 1))
        self.assertTrue(buffer_retry.preferred(when))
        self.assertGreater(when, dt.datetime.now(dt.timezone.utc) + buffer_retry.RETRY_LEAD - dt.timedelta(minutes=1))
        require_schedule({'id': POST_ID, 'scheduled_at': entry['scheduled_at']}, queue, state)
        self.assertEqual(entry['schedule_history'][-1]['source'], 'automatic_retry_after_buffer_error')
        self.assertEqual(entry['schedule_history'][-1]['error'], MSG)
        self.assertEqual(sum('editPost' in c for c in fake.calls), 1)

    def test_reschedule_mutation_is_edit_post_with_edit_post_input(self):
        import buffer_retry
        doc = ' '.join(buffer_retry.RESCHEDULE_QUERY.split())
        self.assertIn('mutation($input: EditPostInput!)', doc)
        self.assertIn('editPost(input: $input)', doc)
        for wrong in ('updatePost', 'updatePostSchedule', 'UpdatePostInput', 'PostUpdateInput'):
            self.assertNotIn(wrong, doc)

    def test_reschedule_uses_edit_post_with_the_schedule_arguments(self):
        queue, state = fixture()
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'])
        run_main(queue, state, fake)
        [document] = [c for c in fake.calls if 'editPost' in c]
        self.assertIn('editPost(input: $input) { __typename }', ' '.join(document.split()))
        [variables] = fake.updates
        self.assertEqual(set(variables['input']), {'id', 'mode', 'dueAt'})  # Nothing else changes.
        self.assertEqual((variables['input']['id'], variables['input']['mode']), (REMOTE_ID, 'customScheduled'))
        due = dt.datetime.fromisoformat(variables['input']['dueAt'])
        self.assertIsNotNone(due.utcoffset())  # ISO 8601 with offset, e.g. 2026-12-09T21:00:00-03:00.
        self.assertEqual(due.utcoffset(), dt.timedelta(hours=-3))
        self.assertTrue(buffer_retry.preferred(due))

    def test_reschedule_goes_through_the_existing_authenticated_client(self):
        import inspect
        import ast
        tree = ast.parse(inspect.getsource(buffer_retry))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in node.names} | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertFalse({'urllib', 'urllib.request', 'requests', 'http.client'} & imported)
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertFalse([v for v in strings[1:] if 'https://' in v])  # Only buffer_runner.Client.call is used.

    def test_success_is_decided_by_the_read_back_not_the_mutation_reply(self):
        queue, state = fixture()
        old = state['posts'][POST_ID]['scheduled_at']
        fake = FakeBuffer(status='error', due=old, ignore_update=True)  # Reply arrives, post unchanged.
        run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        self.assertEqual((entry['status'], entry['scheduled_at'], entry['buffer_retry_count']), ('BUFFER_ERROR', old, 1))
        self.assertEqual(entry['buffer_error_count'], 1)  # Same error, not a new occurrence.
        self.assertEqual(entry['schedule_history'][-1]['buffer_response_type'], 'NotFoundError')
        run_main(queue, state, fake)  # Next run: one more bounded attempt, then blocked.
        run_main(queue, state, fake)
        self.assertEqual(state['posts'][POST_ID]['status'], 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED')
        self.assertEqual(len(fake.updates), buffer_retry.MAX_RETRIES)

    def test_retry_slot_respects_one_per_day_and_18h(self):
        now = dt.datetime.now(dt.timezone.utc)
        queue, state = fixture()
        published = slot(-1, 21)  # An effective publication yesterday evening.
        state['posts']['casasem-live'] = {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                          'publicly_verified': True, 'scheduled_at': published.isoformat()}
        when = buffer_retry.next_slot(queue, state, POST_ID, now)
        self.assertGreaterEqual(when - published, dt.timedelta(hours=18))
        self.assertNotEqual(when.astimezone(BRT).date(), published.date())
        self.assertTrue(buffer_retry.preferred(when))

    def test_retry_slot_counts_buffer_schedules_but_not_errors(self):
        now = utc(slot(1, 8))  # Fixed clock: tomorrow 08:00 BRT.
        queue, state = fixture()
        first = buffer_retry.next_slot(queue, state, POST_ID, now)
        self.assertEqual(first, slot(1, 19))
        state['posts']['casasem-near'] = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'rn',
                                          'buffer_status': 'scheduled', 'publicly_verified': False,
                                          'scheduled_at': first.isoformat()}
        when = buffer_retry.next_slot(queue, state, POST_ID, now)
        self.assertEqual(when, slot(2, 19))  # Scheduled in Buffer: its whole day is taken.
        state['posts']['casasem-near'].update(status='BUFFER_ERROR', buffer_status='error')
        when = buffer_retry.next_slot(queue, state, POST_ID, now)
        self.assertEqual(when, slot(1, 21))  # An error holds no day or cadence...
        self.assertNotEqual(when, first)  # ...though its own slot stays taken (one post per slot).

    def test_retry_limit_blocks_with_reason_and_never_resends(self):
        queue, state = fixture(buffer_retry_count=buffer_retry.MAX_RETRIES)
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'])
        run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        self.assertEqual(entry['status'], 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED')
        self.assertIn(MSG, entry['blocked_reason'])
        self.assertFalse(any('editPost' in c or 'createPost' in c for c in fake.calls))
        self.assertEqual(publish_watch.due_work(queue, state, dt.datetime.now(dt.timezone.utc)), [])

    def test_rejected_reschedule_document_blocks_without_creating(self):
        queue, state = fixture()
        fake = FakeBuffer(status='error', due=state['posts'][POST_ID]['scheduled_at'],
                          edit_error='Buffer GraphQL request failed; safe_codes=GRAPHQL_VALIDATION_FAILED')
        run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        self.assertEqual(entry['status'], 'BLOCKED_BUFFER_RESCHEDULE_REJECTED')
        self.assertNotIn('retry_target', entry)

    def test_uncertain_reschedule_is_reconciled_by_id_not_repeated(self):
        target = slot(3, 21).isoformat()
        entry = {'status': 'RETRY_UNKNOWN', 'retry_target': target, 'buffer_status': 'error', 'buffer_retry_count': 1,
                 'buffer_post_id': REMOTE_ID, 'scheduled_at': slot(-1, 19).isoformat()}
        for remote_status, remote_due, expected in (('scheduled', target, 'SCHEDULED'), ('error', None, 'BUFFER_ERROR')):
            with self.subTest(remote_status=remote_status):
                current = copy.deepcopy(entry)
                fake = FakeBuffer(status=remote_status, due=remote_due)
                buffer_retry.finish(current, fake.remote(), 'channel', b.record_remote)
                self.assertEqual(current['status'], expected)
                if expected == 'SCHEDULED':
                    self.assertEqual((current['scheduled_at'], current.get('retry_target')), (target, None))

    def test_media_change_or_missing_queue_entry_blocks_the_retry(self):
        for change in ('hash', 'missing'):
            with self.subTest(change=change):
                queue, state = fixture(status='BUFFER_ERROR', buffer_status='error')
                post = None if change == 'missing' else dict(queue['posts'][0], quality={'sha256': 'ff' * 32})
                outcome = buffer_retry.retry(FakeBuffer(), state['posts'][POST_ID], post, queue, state, 'channel',
                                             dt.datetime.now(dt.timezone.utc), lambda s: None, lambda p: None,
                                             b.record_remote)
                self.assertEqual(outcome, 'BLOCKED_BUFFER_RETRY_GUARD')


class NeverDuplicates(unittest.TestCase):
    """Point 3."""

    def test_an_episode_already_at_buffer_is_never_submitted_again(self):
        queue, state = fixture()
        twin = dict(queue['posts'][0], id='casasem-2026-12-10-1', quality={'sha256': 'ee' * 32})
        self.assertEqual(buffer_retry.existing_buffer_post(twin, state), POST_ID)  # Same script, re-rendered.
        same_media = dict(queue['posts'][0], id='casasem-2026-12-10-2', script_sha256='d' * 64)
        self.assertEqual(buffer_retry.existing_buffer_post(same_media, state), POST_ID)
        state['posts'][POST_ID].update(status='CANCELLED_EDITORIAL', buffer_status='deleted')
        self.assertIsNone(buffer_retry.existing_buffer_post(twin, state))  # Only a verified deletion frees it.

    def test_prepare_refuses_a_second_buffer_post_for_the_episode(self):
        from test_buffer import BufferSafetyTests
        case = BufferSafetyTests('test_wrong_account_and_reminders_block')
        case.setUp()
        try:
            state = {'posts': {POST_ID: {'provider': 'buffer', 'status': 'BUFFER_ERROR', 'buffer_post_id': REMOTE_ID,
                                         'sha256': '9c' * 32, 'script_sha256': 'c' * 64,
                                         'scheduled_at': slot(-3, 19).isoformat()}}}
            post = dict(case.post, script_sha256='c' * 64)
            with self.assertRaisesRegex(ValueError, 'BUFFER_POST_ALREADY_EXISTS_FOR_EPISODE:' + POST_ID):
                b.prepare(post, state, 'channel')
        finally:
            case.doCleanups()


class ReconcilesBufferSideReschedule(unittest.TestCase):
    """Point 4: the owner moved the errored post to another valid slot in Buffer."""

    def test_daily_coverage_follows_the_reconciled_slot_not_the_stale_queue_time(self):
        import daily_coverage
        day = dt.datetime(2026, 12, 9, 23, 0, tzinfo=dt.timezone.utc)  # After 19:00, before 21:00 BRT.
        queue, state = fixture(due=dt.datetime(2026, 12, 9, 22, 0, tzinfo=dt.timezone.utc))
        state['posts'][POST_ID].update(status='SCHEDULED', scheduled_at='2026-12-09T21:00:00-03:00')
        result = daily_coverage.inspect(queue, state, day)  # Run #1168 failed here on the stale queue time.
        self.assertEqual([(r['scheduled_at'][11:16], r['status'], r['blocking']) for r in result['slots']],
                         [('19:00', 'NO_VIDEO', True), ('21:00', 'SCHEDULED', False)])
        rows = [r for r in result['slots'] if r['status'] != 'NO_VIDEO']  # As daily_coverage.main filters.
        self.assertFalse(any(r['blocking'] for r in rows))
        state['posts'].pop(POST_ID)  # A genuinely unsubmitted entry is still reported.
        self.assertEqual(daily_coverage.inspect(queue, state, day)['slots'][0]['status'],
                         'NOT_SUBMITTED_REVIEW_ROUTE_OR_CONSENT_REQUIRED')

    def test_owner_reschedule_to_a_valid_slot_is_adopted_with_the_error_history(self):
        old_due = slot(0, 19) if dt.datetime.now(BRT).hour >= 20 else slot(-1, 21)
        new_due = slot(1, 21)
        queue, state = fixture(due=utc(old_due))
        fake = FakeBuffer(status='scheduled', due=utc(new_due).isoformat().replace('+00:00', '.000Z'))
        run_main(queue, state, fake)
        entry = state['posts'][POST_ID]
        self.assertEqual((entry['status'], entry['scheduled_at']), ('SCHEDULED', new_due.isoformat()))
        self.assertEqual(entry['original_scheduled_at'], utc(old_due).isoformat())
        self.assertEqual(entry['schedule_source'], 'buffer_remote_reconciled')
        self.assertEqual((entry['buffer_error'], entry['buffer_error_count'], entry['buffer_retry_count']), (MSG, 1, 1))
        self.assertFalse(any('editPost' in c for c in fake.calls))  # Reconciled, not rescheduled again.
        before = copy.deepcopy(entry)
        buffer_retry.note_external_retry(entry, MSG, dt.datetime.now(dt.timezone.utc))
        self.assertEqual(entry, before)  # Counted once.

    def test_remote_schedule_off_hours_or_breaking_cadence_stays_blocked(self):
        for remote_due, reason in ((slot(1, 15), 'REMOTE_SCHEDULE_NOT_A_FUTURE_PREFERRED_SLOT'),
                                   (slot(1, 21), 'CADENCE_ONE_PER_DAY_AND_18H_SPACING_REQUIRED')):
            with self.subTest(reason=reason):
                queue, state = fixture()
                if 'CADENCE' in reason:  # Another post already scheduled in Buffer that same day.
                    state['posts']['casasem-live'] = {'provider': 'buffer', 'status': 'SCHEDULED',
                                                      'buffer_post_id': 'rl', 'buffer_status': 'scheduled',
                                                      'scheduled_at': slot(1, 19).isoformat()}
                entry = state['posts'][POST_ID]
                adopted = buffer_retry.adopt_remote_schedule(entry, POST_ID, remote_due, queue, state,
                                                             dt.datetime.now(dt.timezone.utc))
                self.assertFalse(adopted)
                self.assertEqual(entry['schedule_mismatch_reason'], reason)
                self.assertNotEqual(entry['scheduled_at'], remote_due.isoformat())


if __name__ == '__main__':
    unittest.main()
