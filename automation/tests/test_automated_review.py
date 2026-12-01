"""Owner-authorized automated photoreal review (2026-12-01).

Fixtures are synthetic hashes and dictionaries: never media, rights or approval evidence.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import photoreal_policy as policy

SOURCE = 'a' * 64
VIDEO = 'f' * 64
ENABLED = {'automated_photoreal_review': {'enabled': True, 'method': policy.AUTOMATED_METHOD,
                                          'scopes': ['licensed_real_footage', 'wan_generated']}}


def measured(**extra):
    record = {'provider': 'pexels', 'provider_id': '1', 'sha256': SOURCE, 'width': 2160, 'height': 3840,
              'duration': 10.0}
    record.update(extra)
    return record


def review(**extra):
    result = {'source_sha256': SOURCE, 'accepted': True, 'decoder_pass': True, 'freeze_intervals_over_1s': 0,
              'human_review': False, 'frame_sha256': ['1' * 64, '2' * 64, '3' * 64], 'family': 'surfaces',
              'captions': ['A gloved hand wipes a stove.'], 'model': 'fixture', 'revision': 'fixture'}
    result.update(extra)
    return result


def rights(**extra):
    result = {'source_sha256': SOURCE, 'commercial_use': True, 'license_url': 'https://www.pexels.com/license/'}
    result.update(extra)
    return result


def video_quality(**extra):
    quality = {'sha256': VIDEO, 'width': 1080, 'height': 1920, 'decoder_pass': True, 'freeze_intervals_over_1s': 0,
               'audio_content_verified': True, 'technical_pass': True, 'black_intervals_over_300ms': 0,
               'silence_intervals_over_800ms': 0, 'scene_reuse_policy': 'sequential_no_loop',
               'visual_distinct': True, 'full_frame_reviewed': True, 'captions_reviewed': True,
               'embedded_border_check_pass': True, 'visual_sources': [{'sha256': SOURCE}],
               'video_origin': 'licensed_stock_cpu_review'}
    quality.update(extra)
    return quality


class AutomatedReview(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.reviews = root / 'reviews.json'
        self.decisions = root / 'decisions.json'
        self.policy_file = root / 'policy.json'
        self.write(sources={}, videos={}, decisions=[], owner=ENABLED)
        self.patches = [patch.object(policy, 'REVIEWS', self.reviews), patch.object(policy, 'DECISIONS', self.decisions),
                        patch.object(policy, 'POLICY', self.policy_file)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        policy._SESSION_SOURCES.clear()
        for item in self.patches:
            item.stop()
        self.folder.cleanup()

    def write(self, sources=None, videos=None, decisions=None, owner=None):
        if sources is not None or videos is not None:
            self.reviews.write_text(json.dumps({'sources': sources or {}, 'videos': videos or {}}))
        if decisions is not None:
            self.decisions.write_text(json.dumps({'decisions': decisions}))
        if owner is not None:
            self.policy_file.write_text(json.dumps(owner))

    def approved_quality(self, **extra):
        source = policy.automated_source_receipt(measured(), review(), rights())
        quality = video_quality(**extra)
        quality.update(policy.automated_video_receipt(quality, [source]))
        return quality

    def test_vertical_4k_licensed_footage_is_approved_and_labelled_automated(self):
        receipt = policy.automated_source_receipt(measured(), review(), rights())
        self.assertEqual(receipt['status'], 'APPROVED')
        self.assertIs(receipt['human_review'], False)
        self.assertEqual(receipt['method'], policy.AUTOMATED_METHOD)
        self.assertEqual(receipt['portrait_crop'], [0, 0, 2160, 3840])
        self.assertIs(policy.require_source(SOURCE, automated=receipt), receipt)

    def test_final_receipt_round_trips_through_the_publication_gate(self):
        quality = self.approved_quality()
        receipt = policy.require_photoreal(quality)
        self.assertIs(receipt['human_review'], False)
        self.assertEqual(quality['photorealistic_review_id'], 'auto-' + VIDEO[:16])
        self.assertTrue(all(receipt['criteria'][k] for k in policy.CRITERIA))

    def test_horizontal_hd_cannot_be_upscaled_by_automation(self):
        with self.assertRaisesRegex(ValueError, 'SOURCE_UPSCALE_COMPARISON_REVIEW_REQUIRED'):
            policy.automated_source_receipt(measured(width=1920, height=1080), review(), rights())
        with self.assertRaisesRegex(ValueError, 'SOURCE_UPSCALE_COMPARISON_REVIEW_REQUIRED'):
            policy.automated_source_receipt(measured(provider='wan16_generated', width=576, height=1024),
                                            review(), rights())

    def test_failed_semantics_motion_or_rights_fail_closed(self):
        for bad_review, bad_rights in ((review(accepted=False), rights()),
                                       (review(freeze_intervals_over_1s=1), rights()),
                                       (review(human_review=True), rights()),
                                       (review(source_sha256='b' * 64), rights()),
                                       (review(), rights(commercial_use=False)),
                                       (review(), rights(source_sha256='b' * 64))):
            with self.subTest(review=bad_review, rights=bad_rights), self.assertRaises(ValueError):
                policy.automated_source_receipt(measured(), bad_review, bad_rights)

    def test_unknown_or_illustrated_origin_is_never_automated(self):
        with self.assertRaisesRegex(ValueError, 'AUTOMATED_REVIEW_SOURCE_ORIGIN_UNSUPPORTED'):
            policy.automated_source_receipt(measured(provider='procedural'), review(), rights())
        with self.assertRaisesRegex(ValueError, 'VISUAL_STYLE_NOT_PHOTOREALISTIC'):
            policy.automated_source_receipt(measured(visual_style='illustration'), review(), rights())

    def test_explicit_rejections_always_win(self):
        self.write(sources={SOURCE: {'status': 'REJECTED'}})
        with self.assertRaisesRegex(ValueError, 'REJECTED_BY_EXPLICIT_DECISION'):
            policy.automated_source_receipt(measured(), review(), rights())
        self.write(sources={}, videos={})
        quality = self.approved_quality()
        self.write(videos={VIDEO: {'status': 'REJECTED'}})
        with self.assertRaises(ValueError):
            policy.require_photoreal(quality)
        self.write(sources={}, videos={}, decisions=[{'status': 'REJECTED', 'media_sha256': [VIDEO]}])
        with self.assertRaisesRegex(ValueError, 'VISUAL_STYLE_NOT_PHOTOREALISTIC'):
            policy.require_photoreal(quality)

    def test_pending_registry_entry_does_not_block_authorized_automation(self):
        self.write(sources={SOURCE: {'status': 'PENDING_FRAMING_AND_DEFINITION_REVIEW'}})
        self.assertEqual(policy.require_photoreal(self.approved_quality())['status'], 'APPROVED')

    def test_disabled_policy_blocks_new_and_existing_automated_receipts(self):
        quality = self.approved_quality()
        self.write(owner={'automated_photoreal_review': {'enabled': False}})
        with self.assertRaisesRegex(ValueError, 'AUTOMATED_PHOTOREAL_REVIEW_NOT_AUTHORIZED'):
            policy.require_photoreal(quality)
        with self.assertRaisesRegex(ValueError, 'AUTOMATED_PHOTOREAL_REVIEW_NOT_AUTHORIZED'):
            policy.automated_source_receipt(measured(), review(), rights())

    def test_changed_media_or_measurements_invalidate_the_receipt(self):
        quality = self.approved_quality()
        for field, value in (('sha256', 'e' * 64), ('freeze_intervals_over_1s', 2),
                             ('captions_reviewed', False), ('visual_sources', [{'sha256': 'b' * 64}])):
            changed = copy.deepcopy(quality)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                policy.require_photoreal(changed)
        forged = copy.deepcopy(quality)
        forged['automated_photoreal_review']['human_review'] = True
        with self.assertRaises(ValueError):
            policy.require_photoreal(forged)

    def test_failed_final_check_names_the_criterion(self):
        source = policy.automated_source_receipt(measured(), review(), rights())
        with self.assertRaisesRegex(ValueError, 'AUTOMATED_REVIEW_FAILED_MOTION'):
            policy.automated_video_receipt(video_quality(freeze_intervals_over_1s=1), [source])
        with self.assertRaisesRegex(ValueError, 'AUTOMATED_REVIEW_SOURCE_BINDING_MISMATCH'):
            policy.automated_video_receipt(video_quality(visual_sources=[{'sha256': 'b' * 64}]), [source])

    def test_registry_approved_human_receipts_keep_their_original_path(self):
        self.write(videos={VIDEO: {'status': 'APPROVED'}})
        quality = self.approved_quality()
        with self.assertRaisesRegex(ValueError, 'PHOTOREAL_FINAL_VISUAL_REVIEW_REQUIRED'):
            policy.require_photoreal(quality)  # An incomplete registry receipt is never bypassed.


    def test_wide_4k_uses_its_reviewed_centre_crop_only_after_an_automated_receipt(self):
        from framing import full_frame_filter
        with self.assertRaisesRegex(ValueError, 'FULL_SCREEN_CROP_REQUIRES_RECOMPOSITION_OR_NEW_SOURCE'):
            full_frame_filter(3840, 2160, source_sha256=policy.approved_crop_id(SOURCE))
        self.assertTrue(policy.automated_crop_candidate(3840, 2160))
        self.assertFalse(policy.automated_crop_candidate(1920, 1080))  # Would need enlargement.
        policy.register_automated_source(policy.automated_source_receipt(measured(width=3840, height=2160),
                                                                         review(), rights()))
        self.assertEqual(policy.approved_crop_id(SOURCE), SOURCE)
        self.assertTrue(full_frame_filter(3840, 2160, source_sha256=SOURCE).startswith('crop=1215:2160:1312:0,'))
        self.write(sources={SOURCE: {'status': 'REJECTED'}})
        self.assertIsNone(policy.approved_crop_id(SOURCE))

    def test_session_registration_revalidates_the_receipt(self):
        receipt = policy.automated_source_receipt(measured(), review(), rights())
        receipt['human_review'] = True
        with self.assertRaises(ValueError):
            policy.register_automated_source(receipt)
        self.assertNotIn(SOURCE, policy._SESSION_SOURCES)


class RepositoryPolicy(unittest.TestCase):
    def test_recorded_owner_policy_never_claims_human_review(self):
        data = json.loads(policy.POLICY.read_text())
        section = policy.automated_policy(data)
        self.assertEqual(section['method'], policy.AUTOMATED_METHOD)
        self.assertIn('human_review is always false', ' '.join(section['binding_limits']))

    def test_stove_episode_keeps_its_assistant_receipt(self):
        receipt = json.loads(policy.REVIEWS.read_text())['videos'][
            '9a0556b1e17c2795fe66a5fdaeb05d3fcd7c5bf003c624437a3b691622437711']
        self.assertEqual(receipt['method'], 'assistant_sequence_review_with_decoded_motion')


class LicenseTermsFreshness(unittest.TestCase):
    def setUp(self):
        import source_license
        self.module = source_license
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'policy.json'
        self.patch = patch.object(source_license, 'POLICY', self.path)
        self.patch.start()
        source_license._REFRESH_UNAVAILABLE = False

    def tearDown(self):
        self.patch.stop()
        self.module._REFRESH_UNAVAILABLE = False
        self.folder.cleanup()

    def write(self, days_old):
        import datetime as dt
        when = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_old)
        self.path.write_text(json.dumps({'retrieved_at': when.isoformat(), 'terms_url': 'https://pixabay.com/service/terms/',
            'terms_sha256': 'c' * 64, 'api_docs_url': 'https://pixabay.com/api/docs/',
            'commercial_grant_excerpt': 'for commercial or non-commercial purposes',
            'api_license_excerpt': 'released by Pixabay under the Content License'}))

    def test_fresh_terms_need_no_network(self):
        self.write(2)
        with patch.object(self.module, 'refresh_policy') as refresh:
            self.assertNotIn('terms_refresh', self.module.policy_evidence())
        refresh.assert_not_called()

    def test_unreachable_refresh_uses_recent_verified_terms_once_then_fails_fast(self):
        self.write(14)
        with patch.object(self.module, 'refresh_policy', side_effect=TimeoutError) as refresh:
            first = self.module.policy_evidence()
            second = self.module.policy_evidence()
        self.assertEqual(first['terms_refresh'], 'UNREACHABLE_FROM_RUNNER_LAST_VERIFIED_TERMS_USED')
        self.assertEqual(second['terms_refresh'], first['terms_refresh'])
        self.assertEqual(refresh.call_count, 1)

    def test_terms_older_than_the_limit_or_without_grant_still_fail_closed(self):
        self.write(40)
        with patch.object(self.module, 'refresh_policy', side_effect=TimeoutError), \
                self.assertRaisesRegex(ValueError, 'CURRENT_OFFICIAL_API_LICENSE_POLICY_REQUIRED'):
            self.module.policy_evidence()
        self.write(10)
        data = json.loads(self.path.read_text()); data['commercial_grant_excerpt'] = 'personal use only'
        self.path.write_text(json.dumps(data))
        self.module._REFRESH_UNAVAILABLE = False
        with patch.object(self.module, 'refresh_policy', side_effect=TimeoutError), \
                self.assertRaisesRegex(ValueError, 'CURRENT_OFFICIAL_API_LICENSE_POLICY_REQUIRED'):
            self.module.policy_evidence()


class CandidateGeometry(unittest.TestCase):
    def test_guaranteed_crop_failures_are_not_downloaded(self):
        from autonomous_production import geometry_viable
        self.assertFalse(geometry_viable({'width': 1920, 'height': 1080}))
        self.assertFalse(geometry_viable({'width': 1280, 'height': 720}))
        for size in ((1080, 1920), (2160, 3840), (3840, 2160), (720, 1280)):
            self.assertTrue(geometry_viable({'width': size[0], 'height': size[1]}))
        self.assertTrue(geometry_viable({}))  # Unknown dimensions are measured.


class ThirtySecondScripts(unittest.TestCase):
    def test_available_catalog_fits_the_measured_30s_voice_window(self):
        from autonomous_production import fits_30s
        from editorial_topics import TOPICS
        rewritten = [t for t in TOPICS if str(t.get('script_format', '')).startswith('30s-lara-v')]
        self.assertGreaterEqual(len(rewritten), 30)
        for tip in rewritten:
            with self.subTest(tip=tip['id']):
                self.assertTrue(fits_30s(tip['script_lines']))
                self.assertTrue(tip['script_lines'][0].endswith('?'))  # Hook first.
                text = ' '.join(tip['script_lines'])
                # Observed with Lara in runs 46675157557/46677040854: small heard
                # salve->solve, both heard lombada/segure wrong, medium elided "para a".
                for risky in ('Salve', ' para a ', 'lombada', 'segure'):
                    self.assertNotIn(risky, ' ' + text + ' ')
                self.assertTrue(tip['legacy_script_lines'])  # Original wording preserved.

    def test_out_of_window_scripts_are_not_synthesized(self):
        from autonomous_production import fits_30s
        self.assertFalse(fits_30s(['Pote fecha torto?', 'Observe a borda.', 'Salve esta inspeção.']))
        self.assertFalse(fits_30s(['palavra'] * 70))
        self.assertTrue(fits_30s(['palavra ' * 20, 'palavra ' * 20, 'palavra ' * 20]))


if __name__ == '__main__':
    unittest.main()
