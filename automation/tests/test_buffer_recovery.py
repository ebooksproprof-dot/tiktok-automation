"""Independent recovery regressions. All provider traffic is mocked."""
import datetime as dt
import contextlib
import io
import json
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import buffer_runner as b

NOW = dt.datetime(2026, 10, 21, 12, tzinfo=dt.timezone.utc)
FIXTURE_ID = 'casasem-2099-01-01-9'  # Synthetic: never a real queue/state entry.


class BufferRecoveryTests(unittest.TestCase):
    def test_reserve_can_be_scheduled_two_days_ahead_with_bounded_horizon(self):
        self.post['scheduled_at'] = (NOW+dt.timedelta(hours=36)).isoformat()  # Next day 21h BRT.
        self.assertEqual(b.prepare(self.post, self.state, 'channel')['channelId'], 'channel')
        self.post['scheduled_at'] = (NOW+dt.timedelta(hours=53)).isoformat()
        with self.assertRaisesRegex(ValueError, '52 hours'):
            b.prepare(self.post, self.state, 'channel')

    def test_owner_proof_counts_toward_one_publication_per_day(self):
        scope = 'mission102_owner_authorized_automated_quality_and_license_checks'
        proof = dict(id='proof', approval_scope=scope, scheduled_at='2026-10-20T21:00:00-03:00', quality={'sha256': 'c'*64})
        entry = dict(status='PUBLISH_COMPLETE', publicly_verified=True, sha256='c'*64, buffer_post_id='known',
                     public_urls=['https://www.tiktok.com/@.casasemesforo/video/123'], scheduled_at=proof['scheduled_at'],
                     public_visibility_evidence={'public_playback_verified': True})
        self.state['posts'] = {'proof': entry}
        self.post['approval_scope'] = scope
        with patch.object(b.common, 'load_json', return_value={'posts': [proof]}):
            # A proof on the previous day leaves this day free...
            self.assertEqual(b.prepare(self.post, self.state, 'channel')['channelId'], 'channel')
            # ...but a proof on the same Sao Paulo day is no exemption anymore, confirmed or uncertain.
            entry['scheduled_at'] = proof['scheduled_at'] = '2026-10-21T02:00:00-03:00'
            for status in ('PUBLISH_COMPLETE', 'SUBMISSION_UNKNOWN'):
                entry['status'] = status
                with self.subTest(status=status), self.assertRaisesRegex(ValueError, 'DAILY_MAXIMUM_ONE'):
                    b.prepare(self.post, self.state, 'channel')
    def setUp(self):
        contract = patch("mission14_policy.require_output")
        contract.start(); self.addCleanup(contract.stop)
        cadence = patch("mission14_policy.require_schedule")
        cadence.start(); self.addCleanup(cadence.stop)
        self.clock = patch.object(b.common, 'utc_now', return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.state = {'posts': {}}
        self.post = dict(id=FIXTURE_ID, publication_provider='buffer',
                         approved=True, consented_at='2026-10-20T12:00:00Z',
                         title='Uma dica segura.', scheduled_at=(NOW + dt.timedelta(hours=10)).isoformat(),  # 19h BRT
                         video_url='https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/media-2026-10/proof.mp4',
                         quality=dict(technical_pass=True, editorial_approved=True, sha256='a'*64,
                                      visual_policy_version=1, visual_distinct=True,
                                      visual_sources=[dict(source_id='source-new', sha256='b'*64,
                                                           dhash=['0'*16]*5)]))

    def entry(self, **overrides):
        value = dict(provider='buffer', buffer_post_id='remote', status='SCHEDULED',
                     scheduled_at=(NOW + dt.timedelta(hours=1)).isoformat(), publicly_verified=False)
        value.update(overrides)
        return value

    def main_no_network(self, expected):
        with patch.dict(b.os.environ, {'BUFFER_API_KEY': '', 'BUFFER_CHANNEL_ID': 'channel'}), \
                patch.object(b.common, 'load_json', side_effect=[self.state, {'posts': []}]), \
                patch.object(b.common, 'save_json'), patch.object(b.common, 'summary'), \
                patch.object(b.urllib.request, 'urlopen') as network:
            self.assertEqual(b.main(), expected)
        network.assert_not_called()

    def test_empty_work_is_noop_without_secret(self):
        self.main_no_network(0)

    def test_future_scheduled_is_noop_without_secret(self):
        self.state['posts']['existing'] = self.entry()
        self.main_no_network(0)

    def test_expired_unsent_queue_alerts_without_network(self):
        self.post['scheduled_at'] = (NOW-dt.timedelta(hours=1)).isoformat()
        with patch.dict(b.os.environ, {'BUFFER_API_KEY': '', 'BUFFER_CHANNEL_ID': 'channel'}), \
                patch.object(b.common, 'load_json', side_effect=[self.state, {'posts': [self.post]}]), \
                patch.object(b.common, 'save_json'), patch.object(b.common, 'summary'), \
                patch.object(b.urllib.request, 'urlopen') as network:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(b.main(), 2)
        network.assert_not_called()
        # The alert is asserted here, not printed: a bare ::warning:: from the suite became a
        # GitHub annotation on every runner run and was read as a production failure.
        self.assertIn(f'::warning::{FIXTURE_ID}: Schedule must be 5 minutes to 52 hours in the future',
                      out.getvalue())

    def test_fixture_never_names_a_real_post(self):
        real = json.loads((Path(__file__).resolve().parents[1] / 'state.json').read_text())['posts']
        queue = json.loads((Path(__file__).resolve().parents[1] / 'queue.json').read_text())['posts']
        self.assertNotIn(FIXTURE_ID, real)
        self.assertNotIn(FIXTURE_ID, {p.get('id') for p in queue})

    def test_unknown_without_remote_id_is_blocked_without_network(self):
        self.state['posts']['unknown'] = self.entry(status='SUBMISSION_UNKNOWN', buffer_post_id=None)
        self.assertEqual(b.pending_reconciliation(self.state), [])
        self.main_no_network(2)

    def test_unknown_with_remote_id_is_reconciled_before_due(self):
        entry = self.entry(status='SUBMISSION_UNKNOWN')
        self.state['posts']['unknown'] = entry
        self.assertEqual(b.pending_reconciliation(self.state), [entry])

    def test_due_reconciliation_obeys_thirty_minute_boundary(self):
        entry = self.entry(scheduled_at=(NOW-dt.timedelta(hours=1)).isoformat(),
                           last_checked_at=(NOW-dt.timedelta(minutes=29, seconds=59)).isoformat())
        self.state['posts']['existing'] = entry
        self.assertEqual(b.pending_reconciliation(self.state), [])
        entry['last_checked_at'] = (NOW-dt.timedelta(minutes=30)).isoformat()
        self.assertEqual(b.pending_reconciliation(self.state), [entry])

    def test_recent_failed_reconciliation_attempt_is_throttled(self):
        entry = self.entry(status='SUBMISSION_UNKNOWN',
                           last_reconcile_attempt_at=(NOW-dt.timedelta(minutes=5)).isoformat())
        self.state['posts']['existing'] = entry
        self.assertEqual(b.pending_reconciliation(self.state), [])

    def test_first_due_check_is_not_delayed_by_recent_acceptance(self):
        entry = self.entry(scheduled_at=(NOW-dt.timedelta(seconds=1)).isoformat(),
                           last_checked_at=(NOW-dt.timedelta(minutes=10)).isoformat())
        self.state['posts']['existing'] = entry
        self.assertEqual(b.pending_reconciliation(self.state), [entry])
        # An attempted check after dueAt restores normal throttling, including
        # after a timeout. No createPost or repeated rapid queries are allowed.
        entry['last_reconcile_attempt_at'] = NOW.isoformat()
        self.assertEqual(b.pending_reconciliation(self.state), [])

    def test_explicit_confirmation_queries_only_existing_id_and_requires_public_link(self):
        entry = self.entry()
        self.state['posts']['existing'] = entry
        remote = dict(id='remote', channelId='channel', status='scheduled',
                      schedulingType='automatic', dueAt=entry['scheduled_at'])
        with patch('sys.stdout', new_callable=io.StringIO), \
             patch.object(b.common, 'load_json', return_value=self.state), \
             patch.object(b.common, 'save_json'), \
             patch.dict(b.os.environ, {'BUFFER_CHANNEL_ID': 'channel'}), \
             patch.object(b, 'Client') as client:
            client.return_value.call.return_value = {'post': remote}
            self.assertEqual(b.confirm_post('existing'), 2)
            query, variables = client.return_value.call.call_args.args
            self.assertTrue(query.startswith('query('))
            self.assertEqual(variables['input']['id'], 'remote')
            remote.update(status='sent', sentAt=NOW.isoformat(),
                          externalLink='https://www.tiktok.com/@.casasemesforo/video/123')
            self.assertEqual(b.confirm_post('existing'), 0)
            self.assertEqual(entry['public_urls'], ['https://www.tiktok.com/@.casasemesforo/video/123'])
            client.return_value.call.reset_mock()
            self.assertEqual(b.confirm_post('existing'), 0)
            client.return_value.call.assert_called_once()

    def test_explicit_confirmation_without_reservation_never_calls_network(self):
        with patch.object(b.common, 'load_json', return_value=self.state), \
             patch.object(b.common, 'save_json'), \
             patch.dict(b.os.environ, {'BUFFER_CHANNEL_ID': 'channel'}), \
             patch.object(b, 'Client') as client:
            with self.assertRaisesRegex(ValueError, 'Existing Buffer reservation'):
                b.confirm_post('not-in-state')
            client.assert_not_called()

    def test_any_other_reservation_blocks_the_same_local_day(self):
        for key, entry in (('confirmed', dict(status='PUBLISH_COMPLETE', scheduled_at='2026-10-21T08:00:00-03:00')),
                           ('ambiguous', dict(status='SUBMISSION_UNKNOWN', scheduled_at='2026-10-21T21:00:00-03:00'))):
            self.state['posts'] = {key: entry}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'DAILY_MAXIMUM_ONE'):
                b.prepare(self.post, self.state, 'channel')
        # A Buffer error or a verified deletion frees its day.
        self.state['posts'] = {'error': dict(status='BUFFER_ERROR', buffer_status='error', scheduled_at='2026-10-21T21:00:00-03:00'),
                               'deleted': dict(status='CANCELLED_EDITORIAL', buffer_status='deleted', scheduled_at='2026-10-21T08:00:00-03:00')}
        self.assertEqual(b.prepare(self.post, self.state, 'channel')['channelId'], 'channel')

    def test_same_slot_blocks_even_foreign_provider(self):
        self.state['posts']['metricool'] = dict(provider='metricool',
            scheduled_at={'dateTime': '2026-10-21T19:00:00', 'timezone': 'America/Fortaleza'})
        with self.assertRaisesRegex(ValueError, 'slot already reserved'):
            b.prepare(self.post, self.state, 'channel')

    def test_utc_day_does_not_replace_fortaleza_day(self):
        # 2026-10-21T01:00Z shares the UTC date but is 22h on 10-20 in Sao Paulo.
        self.state['posts'] = {'previous-night': dict(scheduled_at='2026-10-21T01:00:00Z')}
        self.assertEqual(b.prepare(self.post, self.state, 'channel')['channelId'], 'channel')
        # 2026-10-22T02:30Z is another UTC date but the same Sao Paulo day (10-21 23:30).
        self.state['posts'] = {'late-night': dict(scheduled_at='2026-10-22T02:30:00Z')}
        with self.assertRaisesRegex(ValueError, 'DAILY_MAXIMUM_ONE'):
            b.prepare(self.post, self.state, 'channel')

    def test_timeout_after_acceptance_keeps_remote_id_and_never_recreates(self):
        client = Mock()
        client.call.side_effect = [
            {'createPost': {'__typename': 'PostActionSuccess', 'post': {'id': 'accepted-id'}}},
            TimeoutError('readback failed')]
        with patch.object(b, 'verify_hosted'), patch.object(b.common, 'checkpoint') as checkpoint:
            with self.assertRaises(TimeoutError):
                b.submit(client, self.post, self.state, 'channel')
            stored = self.state['posts'][self.post['id']]
            self.assertEqual(stored['buffer_post_id'], 'accepted-id')
            self.assertEqual(stored['status'], 'SUBMISSION_UNKNOWN')
            self.assertFalse(stored['publicly_verified'])
            self.assertEqual(checkpoint.call_count, 2)
            with self.assertRaises(ValueError):
                b.submit(client, self.post, self.state, 'channel')
        self.assertEqual(client.call.call_count, 2)

    def test_malformed_response_never_looks_like_success(self):
        for payload in ([], {'data': []}, {'errors': [{'message': 'PRIVATE_PROVIDER_TEXT'}]}, None):
            with self.subTest(payload=payload):
                response = io.BytesIO(json.dumps(payload).encode())
                response.headers = {}
                with patch.dict(b.os.environ, {'BUFFER_API_KEY': 'mock-only'}), \
                        patch.object(b.common, 'save_json'), \
                        patch.object(b.urllib.request, 'urlopen', return_value=response), \
                        patch.object(b.buffer_quota, 'check'), \
                        patch.object(b.buffer_quota, 'record_attempt'), \
                        patch.object(b.buffer_quota, 'record_headers'), \
                        patch.object(b.buffer_quota, 'record_error') as failure, \
                        patch.object(b.buffer_quota, 'record_success') as success:
                    with self.assertRaises(RuntimeError) as error:
                        b.Client(self.state).call('query { account { id } }', {})
                self.assertNotIn('PRIVATE_PROVIDER_TEXT', str(error.exception))
                failure.assert_called_once()
                success.assert_not_called()
