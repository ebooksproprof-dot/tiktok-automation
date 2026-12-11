import datetime as dt
import json
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autonomous_production as production
import semantic_review as semantic
import source_license
import public_visibility
import confirm_near_due
import autonomous_stock


class PolicyTests(unittest.TestCase):
    def test_recovery_acquires_fresh_material_after_a_real_empty_production_result(self):
        self.assertEqual(autonomous_stock.recovery_workflow({'last_run': {'status': 'NO_VALID_OUTPUT'}}), 'acquire-media.yml')
        self.assertEqual(autonomous_stock.recovery_workflow({'last_run': {'status': 'QUEUED'}}), 'casasemesforco-daily.yml')
        response = Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False);response.status=204
        with patch.object(autonomous_stock.urllib.request, 'urlopen', return_value=response) as send:
            autonomous_stock.dispatch('test-placeholder', 'acquire-media.yml')
            request = send.call_args.args[0]
            self.assertTrue(request.full_url.endswith('/acquire-media.yml/dispatches'))
            self.assertEqual(json.loads(request.data), {'ref': 'main'})

    def test_proven_category_repair_cannot_reopen_duplicates_unknown_rights_or_frozen_sources(self):
        record = {'selection_reason': 'laundry, washing machine, iron, hairdryer'}
        prior = {'error': 'PORTRAIT_VISUAL_CONTEXT_REJECTED', 'license': {'source_sha256': 'a'*64},
                 'visual_review': {'family': 'clothes', 'accepted': False, 'source_sha256': 'a'*64,
                  'revision': semantic.REVISION, 'decoder_pass': True, 'freeze_intervals_over_1s': 0,
                  'captions': ['A washing machine with clothing inside.']*3}}
        self.assertTrue(production.repaired_context(prior, record))
        for reason in ('VISUAL_NEAR_DUPLICATE', 'UNVERIFIED_SOURCE_RIGHTS', 'SOURCE_FROZEN_OR_UNDECODABLE'):
            self.assertFalse(production.repaired_context(dict(prior, error=reason), record))

    def test_low_stock_recovers_without_new_consumption_but_never_blind_repeats_dispatch(self):
        now = dt.datetime(2026, 11, 7, 6, 30, tzinfo=dt.timezone.utc)
        ledger = {'outputs': {}, 'refill_events': {}}
        store = Mock(); store.load.return_value = (ledger, 'v0')
        store.save.side_effect = ['v1', 'v2']
        def sender():
            self.assertEqual(store.save.call_count, 1)
            self.assertEqual(next(iter(ledger['maintenance_refills'].values()))['status'], 'INTENT_RECORDED_NO_BLIND_RETRY')
        send = Mock(side_effect=sender)
        result = autonomous_stock.request_refill(store, {'posts': {}}, now, send, maintenance=True)
        self.assertEqual(result['trigger'], 'LOW_STOCK_MAINTENANCE')
        self.assertEqual(result['publication_ids'], [])
        autonomous_stock.request_refill(store, {'posts': {}}, now, send, maintenance=True)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(store.save.call_count, 2)
        ledger['maintenance_refills'].clear()
        store.save.reset_mock(side_effect=True);store.save.side_effect=['v1','v2']
        send.reset_mock();send.side_effect=TimeoutError('lost acknowledgment')
        with self.assertRaises(TimeoutError):
            autonomous_stock.request_refill(store, {'posts': {}}, now, send, maintenance=True)
        result = autonomous_stock.request_refill(store, {'posts': {}}, now+dt.timedelta(minutes=10), send, maintenance=True)
        self.assertEqual(result['status'], 'HOLD_UNCERTAIN_WORKFLOW_DISPATCH')
        self.assertEqual(send.call_count, 1)

    def test_completed_extra_proof_holds_its_day_without_freeing_unknown_attempt(self):
        now = dt.datetime(2026, 11, 7, 6, tzinfo=dt.timezone.utc)
        proof = {'id': 'casasem-2026-11-07-1', 'scheduled_at': '2026-11-07T02:03:51-03:00',
                 'approval_scope': 'mission102_owner_authorized_automated_quality_and_license_checks',
                 'quality': {'sha256': 'a'*64}}
        regular = {'id': 'casasem-2026-11-07-2', 'scheduled_at': '2026-11-07T19:00:00-03:00'}
        queue = {'posts': [proof, regular]}
        entry = {'status': 'PUBLISH_COMPLETE', 'publicly_verified': True, 'sha256': 'a'*64,
                 'buffer_post_id': 'known', 'public_urls': ['https://www.tiktok.com/@.casasemesforo/video/123'],
                 'scheduled_at': proof['scheduled_at'],
                 'public_visibility_evidence': {'public_playback_verified': True}}
        state = {'posts': {proof['id']: entry}}
        post_id, when = production.choose_slot(queue, state, now)
        # One per Sao Paulo day and >=18 h: day 7 is taken, 11-08 19h is 24 h after the 19h slot.
        self.assertEqual(post_id, 'casasem-2026-11-08-1')
        self.assertEqual((when.day, when.hour), (8, 19))
        entry['status'] = 'SUBMISSION_UNKNOWN'
        self.assertNotEqual(production.choose_slot(queue, state, now)[1].day, 7)

    def test_other_household_objects_need_visual_confirmation_without_relabeling_street_tools(self):
        self.assertEqual(semantic.nominate({'selection_reason': 'washbasin, drain, sink, water, cleaning'}), 'drain')
        self.assertEqual(semantic.nominate({'selection_reason': 'laundry, washing machine, iron, hairdryer'}), 'laundry')
        self.assertEqual(semantic.nominate({'selection_reason': 'disinfectant, sprayer, household'}), 'products')
        self.assertTrue(semantic.assess('drain', ['Water is flowing into the drain of a white sink.']*3))
        self.assertFalse(semantic.assess('drain', ['Water is flowing rapidly.']*3))
        self.assertTrue(semantic.assess('products', ['A hand is holding a spray bottle.']*3))
        self.assertFalse(semantic.assess('products', ['A child is holding a spray bottle.']*3))

    def test_short_laundry_cycle_keeps_washing_before_drying_without_machine_claim_on_line_only(self):
        self.assertEqual(semantic.nominate({'selection_reason': 'laundry, clothesline, drying, clothes'}), 'laundry')
        def item(key, text, caption):
            return {'record': {'id': key, 'sha256': key*64, 'selection_reason': text},
                    'visual_review': {'family': 'laundry', 'captions': [caption]*3}}
        washer = item('a', 'washer, laundry', 'A washing machine is washing clothes.')
        line = item('b', 'clothesline, laundry', 'Clothes hanging on a clothesline.')
        choices = production.scripts([washer, line], {'posts': []}, {'posts': {}})
        self.assertTrue(choices)
        self.assertTrue(any(idea[0].startswith('tip12-varal-') for idea in choices))
        only_line = production.scripts([line], {'posts': []}, {'posts': {}})
        self.assertTrue(only_line)
        self.assertTrue(all(idea[0].startswith('tip12-varal-') for idea in only_line))
        self.assertTrue(all('máquina' not in ' '.join(idea[2]) for idea in only_line))

    def test_pixabay_resolution_change_does_not_create_a_new_original_source(self):
        import visual_library as library
        first = 'https://cdn.pixabay.com/video/2020/04/01/34772-405202917_large.mp4'
        other = 'https://cdn.pixabay.com/video/2020/04/01/34772-405202917_medium.mp4'
        self.assertFalse(library.preflight([other], [{'source_urls': [first]}]))
        self.assertTrue(library.preflight(['https://cdn.pixabay.com/video/34091-123_large.mp4'], [{'source_urls': [first]}]))

    def test_license_budget_is_bounded_and_exhaustion_does_not_call_provider(self):
        transport = Mock()
        with patch.object(source_license, 'API_CHECKS', 6):
            with self.assertRaises(source_license.SourceLicenseBudgetExceeded):
                source_license.verify_api({}, 'never-log', transport=transport)
        transport.assert_not_called()
        self.assertEqual(semantic.nominate({'selection_reason': 'laundry, clothes, washer, detergent'}), 'laundry')
        self.assertEqual(semantic.nominate({'selection_reason': 'laundry, folding, clothes'}), 'clothes')

    def test_surface_review_needs_visible_cleaning_and_matching_household_object(self):
        self.assertEqual(semantic.nominate({'selection_reason': 'window, cleaning, housework'}), 'surfaces')
        self.assertIsNone(semantic.nominate({'selection_reason': 'car, window, cleaning'}))
        self.assertTrue(semantic.assess('surfaces', ['A person is cleaning a window with a cloth.']*3))
        self.assertFalse(semantic.assess('surfaces', ['A clean window overlooks a beautiful garden.']*3))
        self.assertFalse(semantic.assess('surfaces', ['A person is cleaning a car window.']*3))

    def test_failed_refill_is_not_success_just_because_old_stock_exists(self):
        self.assertEqual(production.exit_status({'status': 'NO_VALID_OUTPUT', 'created': 0, 'ready_after': 3}), 2)
        self.assertEqual(production.exit_status({'status': 'STOCK_TARGET_MET', 'created': 0}), 0)
        self.assertEqual(production.exit_status({'status': 'QUEUED', 'created': 1}), 0)

    def test_ironing_ski_lift_is_not_a_clothes_candidate(self):
        self.assertIsNone(semantic.nominate({'selection_reason': 'ironing lift, ski, tractor, winter sports'}))
        self.assertIsNone(semantic.nominate({'selection_reason': 'iron bridge, architecture'}))
        self.assertEqual(semantic.nominate({'selection_reason': 'books, shelves, library, closet'}), 'books')
        self.assertIsNone(semantic.nominate({'selection_reason': 'plate, pizza, meal, restaurant, tree'}))
        self.assertIsNone(semantic.nominate({'selection_reason': 'pressure washer, street, road, cleaning'}))
        self.assertIsNone(semantic.nominate({'selection_reason': 'washer, nut, bolt, hardware'}))

    def test_api_evidence_binds_same_id_author_file_and_keeps_credentials_private(self):
        record = {'provider_id': '1', 'url': 'https://cdn.pixabay.com/video/a.mp4',
                  'source_page': 'https://pixabay.com/videos/id-1/', 'author': 'Author',
                  'sha256': 'a'*64, 'license_url': 'https://pixabay.com/service/license-summary/'}
        data = {'hits': [{'id': 1, 'pageURL': record['source_page'], 'user': 'Author',
                         'videos': {'large': {'url': record['url']}}}]}
        policy = {'terms_url': 'https://pixabay.com/service/terms/', 'terms_sha256': 'b'*64}
        with patch.object(source_license, 'API_CHECKS', 0):
            evidence = source_license.verify_api(record, 'not-a-real-secret',
                transport=lambda u: json.dumps(data).encode(), policy=policy)
            self.assertTrue(evidence['commercial_use'])
            self.assertNotIn('not-a-real-secret', json.dumps(evidence))
            data['hits'][0]['user'] = 'Different author'
            with self.assertRaisesRegex(ValueError, 'IDENTITY_AND_FILE'):
                source_license.verify_api(record, 'not-a-real-secret',
                    transport=lambda u: json.dumps(data).encode(), policy=policy)

    def test_refill_intent_is_durable_before_dispatch_and_never_repeated_after_timeout(self):
        class Memory:
            def __init__(self):
                self.value = {'outputs': {'post': {'sha256': 'a'*64}}}
            def load(self):
                import copy
                return copy.deepcopy(self.value), 'revision'
            def save(self, value, revision):
                import copy
                self.value = copy.deepcopy(value)
                return 'revision'
        store = Memory()
        state = {'posts': {'post': {'sha256': 'a'*64, 'status': 'PUBLISH_COMPLETE',
                 'publicly_verified': True, 'public_visibility_evidence': {'public_playback_verified': True}}}}
        now = dt.datetime.now(dt.timezone.utc)
        def sender():
            self.assertIn('post', store.value['refill_events'])
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            autonomous_stock.request_refill(store, state, now, sender)
        self.assertEqual(store.value['refill_events']['post']['status'], 'UNKNOWN_WORKFLOW_DISPATCH')
        self.assertEqual(autonomous_stock.newly_published(store.value, state), [])
        # A provider's sent flag without public playback never triggers refill.
        state['posts']['post']['public_visibility_evidence'] = {'public_playback_verified': False}
        self.assertEqual(autonomous_stock.newly_published({'outputs': {'post': {'sha256': 'a'*64}}}, state), [])
    def test_near_due_confirmation_never_waits_for_unsubmitted_or_regular_slots(self):
        now = dt.datetime(2026, 11, 7, 4, tzinfo=dt.timezone.utc)
        post = {'id': 'p', 'approval_scope': 'mission102_owner_authorized_automated_quality_and_license_checks',
                'first_test_outside_recurring_slots': True}
        self.assertIsNone(confirm_near_due.candidate({'posts': [post]}, {'posts': {}}, now))
        entry = {'provider': 'buffer', 'buffer_post_id': 'known', 'status': 'SCHEDULED',
                 'submitted_at': now.isoformat(), 'scheduled_at': (now+dt.timedelta(minutes=20)).isoformat()}
        self.assertEqual(confirm_near_due.candidate({'posts': [post]}, {'posts': {'p': entry}}, now)[0], 'p')
        entry['status'] = 'SUBMISSION_UNKNOWN'
        self.assertIsNone(confirm_near_due.candidate({'posts': [post]}, {'posts': {'p': entry}}, now))
    def test_provider_sent_without_public_playback_stays_unverified_and_reserved(self):
        entry = dict(status='PUBLISH_COMPLETE', publicly_verified=True, buffer_post_id='existing-id',
                     public_urls=['https://www.tiktok.com/@.casasemesforo/video/123'],
                     publicly_available_post_id=['123'], verification_source='Buffer sent')
        public_visibility.require(entry, verifier=lambda p: {'public_playback_verified': False})
        self.assertFalse(entry['publicly_verified'])
        self.assertEqual(entry['status'], 'AWAITING_PUBLIC_VERIFICATION')
        self.assertEqual(entry['buffer_post_id'], 'existing-id')
        self.assertNotIn('publicly_available_post_id', entry)

    def test_real_public_playback_is_a_distinct_required_evidence(self):
        entry = dict(status='PUBLISH_COMPLETE', publicly_verified=True, verification_source='Buffer sent')
        public_visibility.require(entry, verifier=lambda p: {'public_playback_verified': True})
        self.assertTrue(entry['publicly_verified'])
        self.assertIn('public_visibility_evidence', entry)
    def test_stream_bed_and_botanical_broom_never_become_housekeeping(self):
        for text in ('mountain stream bed river watercourse', 'broom rain blossoms',
                     'ai generated clothes laundry', 'woman portrait cigarette'):
            self.assertIsNone(semantic.nominate({'selection_reason': text}))

    def test_tags_alone_cannot_approve_a_source(self):
        self.assertFalse(semantic.assess('clothes', ['A lake and mountain.']*3))
        self.assertFalse(semantic.assess('sweeping', ['Pink flowers in sunlight.']*3))
        self.assertFalse(semantic.assess('dishes', ['A person holding a phone.']*3))

    def test_unsafe_sample_overrides_two_positive_samples(self):
        self.assertFalse(semantic.assess('clothes', ['An iron over a shirt.',
            'Clothes on a rack.', 'A gun beside clothing.']))
        self.assertTrue(semantic.assess('clothes', ['An iron over a shirt.',
            'Clothes on a rack.', 'A folded shirt.']))

    def test_unknown_reservations_and_two_identical_timestamps_still_consume_daily_cap(self):
        now = dt.datetime(2026, 11, 7, 8, tzinfo=dt.timezone.utc)
        state = {'posts': {str(i): {'scheduled_at': '2026-11-07T19:00:00-03:00',
                                    'status': 'SUBMISSION_UNKNOWN'} for i in (1, 2)}}
        _, chosen = production.choose_slot({'posts': []}, state, now)
        # The day is full (two reservations); unverified attempts hold no 48 h cadence
        # (owner, 2026-12-09), so the next free slot is the following day's 19h window.
        self.assertEqual(chosen.date(), dt.date(2026, 11, 8))
        self.assertEqual(chosen.hour, 19)

    def test_a_scheduled_video_counts_as_stock_until_actual_publication(self):
        now = dt.datetime(2026, 11, 7, 8, tzinfo=dt.timezone.utc)
        post = {'id': 'p', 'approved': True, 'consented_at': now.isoformat(),
                'scheduled_at': (now+dt.timedelta(hours=1)).isoformat(),
                'quality': {'technical_pass': True}}
        state = {'posts': {'p': {'status': 'SCHEDULED'}}}
        self.assertEqual(len(production.ready({'posts': [post]}, state, now)), 1)
        state['posts']['p']['status'] = 'PUBLISH_COMPLETE'
        self.assertEqual(production.ready({'posts': [post]}, state, now), [])

    def test_license_must_bind_exact_file_author_and_commercial_terms(self):
        record = {'provider': 'pixabay', 'url': 'https://cdn.pixabay.com/video/a.mp4',
                  'source_page': 'https://pixabay.com/videos/id-1/', 'author': 'Creator',
                  'license_url': 'https://pixabay.com/service/license-summary/', 'sha256': 'a'*64}
        def page(author='Creator', url=record['url']):
            return ('<script type="application/ld+json">'+json.dumps({
                '@type': 'VideoObject', 'contentUrl': url, 'license': record['license_url'],
                'author': {'name': author}})+'</script>').encode()
        terms = b'royalty-free use for commercial or non-commercial purposes'
        def fetch(url):
            return terms if url.endswith('/terms/') else page()
        proof = source_license.verify(record, fetch)
        self.assertEqual(proof['source_sha256'], record['sha256'])
        for invalid in (page('Other author'), page(url='https://cdn.pixabay.com/video/b.mp4')):
            with self.assertRaisesRegex(ValueError, 'DOES_NOT_CONFIRM'):
                source_license.verify(record, lambda url: terms if url.endswith('/terms/') else invalid)
        with self.assertRaisesRegex(ValueError, 'COMMERCIAL_LICENSE'):
            source_license.verify(record, lambda url: b'Non-commercial use only' if url.endswith('/terms/') else page())

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg integration requires installed validator')
    def test_real_freeze_detector_rejects_still_and_accepts_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, source, accepted in (('still', 'color=c=blue:s=96x160:r=15', False),
                                           ('motion', 'testsrc2=s=96x160:r=15', True)):
                path = Path(folder)/(name+'.mp4')
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', source,
                                '-t', '2', '-c:v', 'libx264', '-threads', '1', '-y', str(path)], check=True)
                if accepted:
                    self.assertEqual(semantic.motion(path)['freeze_intervals_over_1s'], 0)
                else:
                    with self.assertRaisesRegex(ValueError, 'FROZEN'):
                        semantic.motion(path)

    def test_primary_voice_is_chatterbox_v3_and_media_error_does_not_switch_voice(self):
        engine = Mock(name='kokoro')
        engine.name = 'kokoro-pf_dora'
        with patch('narration.load_engine', return_value=engine) as load, \
             patch.object(production.render, 'render', side_effect=RuntimeError('media download failed')):
            with self.assertRaisesRegex(RuntimeError, 'media download'):
                production.render_with_voice_fallback(('idea', [], []), 'post')
            self.assertEqual(load.call_count, 1)
            self.assertEqual(load.call_args.args[1], 'chatterbox-v3-pt-br')

    def test_real_primary_synthesis_failure_holds_instead_of_changing_requested_voice(self):
        primary, fallback = Mock(), Mock()
        primary.name, fallback.name = 'kokoro-pf_dora', 'piper-faber'
        primary.speak.side_effect = RuntimeError('CPU runtime failed')
        def render(idea, voice, post_id):
            voice.speak('Uma frase.', 'unused.wav')
            return 'video.mp4', {'voice': voice.name}
        with patch('narration.load_engine', side_effect=[primary, fallback]) as load, \
             patch.object(production.render, 'render', side_effect=render) as renderer:
            with self.assertRaisesRegex(ValueError, 'CHATTERBOX_V3_UNAVAILABLE'):
                production.render_with_voice_fallback(('idea', [], []), 'post')
            self.assertEqual(renderer.call_count, 1)
            self.assertEqual(load.call_count, 1)



if __name__ == '__main__':
    unittest.main()
