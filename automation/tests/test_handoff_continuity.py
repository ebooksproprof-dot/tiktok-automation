"""Reviewed-episode handoff timing and monitoring regressions.

Fixtures are synthetic; they are never media, approvals or publication evidence.
"""
import copy
import datetime as dt
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reviewed_episode_stage

BRT = ZoneInfo('America/Sao_Paulo')
SHA = 'b' * 64


def fixed_clock(moment):
    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)
    return Fixed


class Stores:
    def __init__(self, queue, state):
        self.data = {'automation/queue.json': queue, 'automation/state.json': state}
        self.saves = []

    def factory(self, token, branch='main', path='automation/video_stock.json', validate=True):
        store = Mock()
        store.load.return_value = (copy.deepcopy(self.data[path]), 'rev')
        store.save.side_effect = lambda data, rev: self.saves.append((path, copy.deepcopy(data)))
        return store


def pack():
    descriptor = {'episode_id': 'fixture-photoreal-episode', 'concept': 'fixture-concept',
                  'caption': 'Fixture caption #CasaSemEsforco'}
    manifest = {'lines': ['Linha de teste um.', 'Linha de teste dois.']}
    quality = {'sha256': SHA, 'technical_pass': True}
    return descriptor, manifest, quality, Path('/nonexistent/fixture.mp4')


class ReviewedHandoffTiming(unittest.TestCase):
    def run_stage(self, now, queue, state):
        stores = Stores(queue, state)
        with patch.object(reviewed_episode_stage, 'validate_pack', return_value=pack()), \
             patch.object(reviewed_episode_stage.dt, 'datetime', fixed_clock(now)), \
             patch('video_stock.GitHubStore', side_effect=stores.factory), \
             patch('editorial_policy.require', return_value={}), \
             patch('visual_library.require_evidence'), patch('visual_library.history', return_value=[]), \
             patch('release_media.publish', return_value='https://example.invalid/fixture.mp4') as publish, \
             patch('mission15_stage.register_output') as register, \
             patch.dict('os.environ', {'GH_TOKEN': 'fixture-token'}):
            result = reviewed_episode_stage.stage('unused')
        return result, stores, publish, register

    def test_new_handoff_never_reserves_a_slot_the_runner_cannot_reach(self):
        now = dt.datetime(2030, 1, 7, 9, 30, tzinfo=BRT).astimezone(dt.timezone.utc)
        result, stores, publish, _ = self.run_stage(now, {'posts': []}, {'posts': {}})
        when = dt.datetime.fromisoformat(result['scheduled_at'])
        # 10:00 is only 30 minutes away; the next preferred hour is used instead.
        self.assertEqual(when.astimezone(BRT).hour, 18)
        self.assertGreaterEqual(when - now, reviewed_episode_stage.HANDOFF_LEAD)
        self.assertEqual(result['status'], 'QUEUED')
        self.assertFalse(result['publication_confirmed'])
        publish.assert_called_once()

    def existing(self, scheduled_at):
        return {'id': 'casasem-2030-01-07-1', 'origin_draft_id': 'fixture-photoreal-episode',
                'scheduled_at': scheduled_at, 'approved': True, 'quality': {'sha256': SHA},
                'video_url': 'https://example.invalid/kept.mp4',
                'publishing_status': 'READY_FOR_EXISTING_BUFFER_RUNNER'}

    def test_unsubmitted_missed_slot_moves_only_its_schedule(self):
        now = dt.datetime(2030, 1, 7, 10, 20, tzinfo=BRT).astimezone(dt.timezone.utc)
        missed = '2030-01-07T10:00:00-03:00'
        result, stores, publish, register = self.run_stage(now, {'posts': [self.existing(missed)]}, {'posts': {}})
        self.assertEqual(result['status'], 'RESCHEDULED_BEFORE_SUBMISSION')
        self.assertEqual(result['post_id'], 'casasem-2030-01-07-1')
        publish.assert_not_called()  # Same reviewed media and Release URL.
        saved = [data for path, data in stores.saves if path == 'automation/queue.json']
        self.assertEqual(len(saved), 1)
        post = saved[0]['posts'][0]
        self.assertEqual(post['video_url'], 'https://example.invalid/kept.mp4')
        self.assertEqual(post['original_scheduled_at'], missed)
        self.assertEqual(post['schedule_recovery'], 'MISSED_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE')
        self.assertGreaterEqual(dt.datetime.fromisoformat(post['scheduled_at']) - now,
                                reviewed_episode_stage.HANDOFF_LEAD)
        register.assert_called_once()

    def test_any_provider_receipt_blocks_rescheduling(self):
        now = dt.datetime(2030, 1, 7, 10, 20, tzinfo=BRT).astimezone(dt.timezone.utc)
        post = self.existing('2030-01-07T10:00:00-03:00')
        for status in ('SUBMISSION_UNKNOWN', 'SCHEDULED', 'PUBLISH_COMPLETE'):
            with self.subTest(status=status):
                state = {'posts': {post['id']: {'provider': 'buffer', 'status': status}}}
                result, stores, publish, _ = self.run_stage(now, {'posts': [copy.deepcopy(post)]}, state)
                self.assertEqual(result['status'], 'ALREADY_QUEUED_DO_NOT_REPEAT')
                self.assertEqual(stores.saves, [])
                publish.assert_not_called()

    def test_future_reachable_slot_is_kept(self):
        now = dt.datetime(2030, 1, 7, 8, 0, tzinfo=BRT).astimezone(dt.timezone.utc)
        post = self.existing('2030-01-07T10:00:00-03:00')
        result, stores, _, _ = self.run_stage(now, {'posts': [post]}, {'posts': {}})
        self.assertEqual(result['status'], 'ALREADY_QUEUED_DO_NOT_REPEAT')
        self.assertEqual(stores.saves, [])

    def test_changed_media_is_still_refused(self):
        now = dt.datetime(2030, 1, 7, 10, 20, tzinfo=BRT).astimezone(dt.timezone.utc)
        post = self.existing('2030-01-07T10:00:00-03:00')
        post['quality']['sha256'] = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'EXISTING_DRAFT_MEDIA_CHANGED'):
            self.run_stage(now, {'posts': [post]}, {'posts': {}})


class DurableLedgerReslot(unittest.TestCase):
    def register(self, old):
        from mission15_stage import register_output
        store = Mock()
        store.load.return_value = ({'outputs': {'p': old}}, 'v1')
        post = {'id': 'p', 'origin_draft_id': 'fixture', 'scheduled_at': '2030-01-08T21:00:00+00:00',
                'schedule_recovery': 'MISSED_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE', 'quality': {'sha256': SHA}}
        with patch('video_stock.GitHubStore', return_value=store):
            register_output(post, 'fixture-token')
        return store

    def test_queued_entry_mirrors_reslot(self):
        store = self.register({'status': 'QUEUED', 'sha256': SHA, 'scheduled_at': '2030-01-07T13:00:00+00:00',
                               'publicly_verified': False})
        saved = store.save.call_args.args[0]['outputs']['p']
        self.assertEqual(saved['scheduled_at'], '2030-01-08T21:00:00+00:00')
        self.assertEqual(saved['original_scheduled_at'], '2030-01-07T13:00:00+00:00')

    def test_reconciled_receipt_is_never_rewritten(self):
        store = self.register({'status': 'PUBLISH_COMPLETE', 'sha256': SHA,
                               'scheduled_at': '2030-01-07T13:00:00+00:00', 'publicly_verified': True})
        store.save.assert_not_called()


class MonitoringVisibility(unittest.TestCase):
    now = dt.datetime(2030, 1, 7, 12, tzinfo=dt.timezone.utc)
    pending_voice = {'status': 'PENDING_PERCEPTUAL_REVIEW', 'perceptual_review_approved': False,
                     'selected_candidate_id': 'fixture-voice'}
    reviews = {'videos': {SHA: {'id': 'fixture-review', 'status': 'APPROVED'},
                          'd' * 64: {'id': 'rejected-review', 'status': 'REJECTED'}},
               'sources': {'1' * 64: {'status': 'APPROVED'}, '2' * 64: {'status': 'REJECTED'},
                           '3' * 64: {'status': 'PENDING_FRAMING_AND_DEFINITION_REVIEW'}}}

    def inspect(self, state=None, queue=None, **extra):
        import operational_health as health
        with patch.object(health, 'stock_status', return_value={'refill_needed': 0}):
            return health.inspect(queue or {'posts': []}, state or {'posts': {}}, {}, {}, self.now, **extra)

    def test_pending_voice_names_the_complete_video_it_blocks(self):
        result = self.inspect(voice=self.pending_voice, reviews=self.reviews)
        incident = result['active_incidents']['OWNER_VOICE_APPROVAL_PENDING']['details']
        self.assertEqual(incident['complete_videos_waiting'], ['fixture-review'])
        self.assertEqual(result['lifecycle']['videos_waiting_owner_voice_approval'], 1)

    def test_approved_voice_or_handed_off_video_clears_the_owner_incident(self):
        approved = dict(self.pending_voice, status='APPROVED', perceptual_review_approved=True)
        self.assertNotIn('OWNER_VOICE_APPROVAL_PENDING',
                         self.inspect(voice=approved, reviews=self.reviews)['active_incidents'])
        queued = {'posts': [{'id': 'casasem-2030-01-08-1', 'quality': {'sha256': SHA}}]}
        result = self.inspect(queue=queued, voice=self.pending_voice, reviews=self.reviews)
        self.assertEqual(result['active_incidents']['OWNER_VOICE_APPROVAL_PENDING']['details']
                         ['complete_videos_waiting'], [])

    def test_mission16_scenes_are_counted_by_review_state_not_generation(self):
        wan16 = {'clips': [{'sha256': '1' * 64}, {'sha256': '2' * 64}, {'sha256': '3' * 64},
                           {'sha256': '4' * 64}],
                 'last_wait': {'not_before': '2030-01-07T20:00:00+00:00'}}
        result = self.inspect(reviews=self.reviews, wan16=wan16)
        self.assertEqual(result['lifecycle']['wan16_scenes_generated'], 4)
        self.assertEqual(result['lifecycle']['wan16_scenes_approved'], 1)
        self.assertEqual(result['lifecycle']['wan16_scenes_rejected'], 1)
        self.assertEqual(result['lifecycle']['wan16_scenes_pending_review'], 2)
        self.assertIn('WAN16_FREE_QUOTA_WAIT', result['active_incidents'])
        wan16['last_wait']['not_before'] = '2030-01-07T11:00:00+00:00'
        self.assertNotIn('WAN16_FREE_QUOTA_WAIT', self.inspect(reviews=self.reviews, wan16=wan16)['active_incidents'])

    def test_private_sandbox_is_reported_apart_from_public_reconciliation(self):
        state = {'posts': {'sandbox': {'status': 'PUBLISH_COMPLETE', 'privacy_level': 'SELF_ONLY'},
                           'buffer-private': {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE',
                                              'privacy_level': 'SELF_ONLY'},
                           'unverified': {'status': 'PUBLISH_COMPLETE', 'publicly_verified': False}}}
        result = self.inspect(state=state)
        self.assertEqual(result['private_integration_tests'], ['sandbox'])
        # Anything sent through a provider, or without the private marker, still
        # needs public reconciliation.
        self.assertEqual(sorted(result['active_incidents']['PUBLICATION_RECONCILIATION_REQUIRED']['details']['ids']),
                         ['buffer-private', 'unverified'])


class AcquisitionDiagnostics(unittest.TestCase):
    def test_semantic_nomination_skips_are_counted_not_silent(self):
        import tempfile
        import media_acquisition as m
        class Provider:
            allow_full_frame = False
            last_response_source = 'fixture'
            known_urls = set()
            def __init__(self, *args): pass
            def search(self, category, query, words):
                return [{'provider_id': str(i), 'url': 'https://example.invalid/' + str(i),
                         'selection_reason': 'blossoms, flowers'} for i in range(3)]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'automation'
            root.mkdir()
            with patch.object(m, 'ROOT', root), \
                 patch.dict(m.os.environ, {'AUTONOMOUS_HOUSEHOLD_DISCOVERY': 'true', 'PIXABAY_API_KEY': 'fixture',
                                           'MEDIA_PROVIDER_ORDER': 'pixabay'}), \
                 patch('media_providers.PixabayProvider', Provider), \
                 patch('autonomous_production.stock_status', return_value={'refill_needed': 1}), \
                 patch('editorial_topics.ideas', return_value=[('ideia-fixture', None)]), \
                 patch.object(m, 'discovery_topics', return_value=[('limpeza', 'fixture query', ['fixture'])]), \
                 patch('editorial_drafts.main'), patch('sys.stdout', new_callable=io.StringIO) as out:
                with self.assertRaisesRegex(m.AcquisitionError, 'NO_NEW_REVIEWABLE_MEDIA'):
                    m.run()
            inbox = json.loads((root / 'media_inbox.json').read_text())
        self.assertEqual(inbox['last_run']['skipped_semantic_nomination'], 3)
        self.assertEqual(inbox['last_run']['acquired'], 0)
        self.assertIn('SKIPPED_SEMANTIC_NOMINATION=3', out.getvalue())


if __name__ == '__main__':
    unittest.main()
