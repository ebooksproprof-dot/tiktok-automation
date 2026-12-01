"""Narration failures belong to the script, never to licensed footage.

Synthetic fixtures only: no audio, approval or publication evidence.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autonomous_production as ap


class FailureClassification(unittest.TestCase):
    def test_footage_rejections_stay_permanent(self):
        self.assertEqual(ap.failure_status('PORTRAIT_VISUAL_CONTEXT_REJECTED', True, False), ('REJECTED', 0))
        self.assertEqual(ap.failure_status('SOURCE_OR_RENDER_UNAVAILABLE', False, False), ('RETRYABLE', 6*3600))
        self.assertEqual(ap.failure_status('SOURCE_LICENSE_API_BUDGET_EXHAUSTED', False, True), ('RETRYABLE', 0))

    def test_tooling_failures_never_reject_footage(self):
        for code in ap.INFRA_CODES:
            with self.subTest(code=code):
                self.assertEqual(ap.failure_status(code, True, False), ('RETRYABLE', 3600))

    def test_script_failures_do_not_settle_a_source(self):
        self.assertTrue(ap.settled({'status': 'QUEUED'}, False))
        self.assertTrue(ap.settled({'status': 'REJECTED', 'error': 'SOURCE_FROZEN_OR_UNDECODABLE'}, False))
        self.assertFalse(ap.settled({'status': 'REJECTED', 'error': 'SOURCE_FROZEN_OR_UNDECODABLE'}, True))
        # Footage wrongly rejected by an old ASR script failure is examined again.
        self.assertFalse(ap.settled({'status': 'REJECTED', 'error': 'AUDIO_CONTENT_REQUIRES_AUDITORY_REVIEW'}, False))
        self.assertFalse(ap.settled({'status': 'ACCEPTED_AWAITING_NEW_EDITORIAL'}, False))


class ScriptHolds(unittest.TestCase):
    lines = ['palavra ' * 20, 'palavra ' * 20, 'outra ' * 20]

    def test_failed_script_is_held_with_its_evidence_and_skipped(self):
        ledger = {}
        error = ValueError('AUDIO_CONTENT_REQUIRES_AUDITORY_REVIEW')
        error.asr_mismatches = {'primary': [{'operation': 'replace', 'expected': ['salve'], 'recognized': ['salva']}]}
        ap.hold_script(ledger, ('tip12-fixture', ['src'], self.lines), error)
        held = ledger['script_holds'][ap.script_sha(self.lines)]
        self.assertEqual(held['concept'], 'tip12-fixture')
        self.assertEqual(held['asr_mismatches']['primary'][0]['recognized'], ['salva'])
        pool = [{'record': {'id': 'src'}, 'visual_review': {'family': 'books', 'captions': ['books on a shelf']}}]
        tip = {'id': 'fixture', 'family': 'books', 'visual_terms': ['book', 'books']}
        with patch('editorial_topics.ideas', return_value=[('tip12-fixture', [], self.lines)]), \
             patch.dict('editorial_topics.BY_ID', {'fixture': tip}), \
             patch('editorial_topics.matches_visual', return_value=True):
            self.assertEqual(ap.scripts(pool, {}, {}), [('tip12-fixture', ['src'], self.lines)])
            self.assertEqual(ap.scripts(pool, {}, {}, holds=ledger['script_holds']), [])

    def test_edited_script_gets_a_new_chance(self):
        ledger = {}
        ap.hold_script(ledger, ('tip12-fixture', [], self.lines), ValueError('AUDIO_CONTENT_REQUIRES_AUDITORY_REVIEW'))
        self.assertNotIn(ap.script_sha(self.lines[:2] + ['nova ' * 20]), ledger['script_holds'])


class AsrEvidence(unittest.TestCase):
    def test_mismatch_summary_is_printed_and_attached(self):
        import output_review

        def fake_run(args, **kwargs):
            output = Path(args[args.index('--output') + 1])
            if 'asr_confirmation.py' in args[1]:
                output.write_text(json.dumps({'secondary': {'mismatches': [{'expected': ['pe'], 'recognized': ['pe', 'e']}]},
                                              'decision': {'audio_content_verified': False}}))
            else:
                output.write_text(json.dumps({'audio_content_verified': False, 'transcript': 'Livros tombando',
                                              'mismatches': [{'expected': ['em', 'pe'], 'recognized': ['empe']}]}))
            return type('Done', (), {'returncode': 2})()

        with tempfile.TemporaryDirectory() as folder, patch.object(output_review.subprocess, 'run', side_effect=fake_run), \
                patch('builtins.print') as printed:
            with self.assertRaisesRegex(ValueError, 'AUDIO_CONTENT_REQUIRES_AUDITORY_REVIEW') as caught:
                output_review.review(folder, ['Livros tombando?'], [(0, 1, 'Livros tombando?')], 30)
        self.assertEqual(caught.exception.asr_mismatches['primary'][0]['recognized'], ['empe'])
        self.assertTrue(any('ASR_MISMATCHES=' in str(call) for call in printed.call_args_list))


class PublicCaptionHook(unittest.TestCase):
    def test_reviewed_episode_caption_is_matched_by_media_hash(self):
        import public_visibility as pv
        queue = {'posts': [{'quality': {'sha256': 'a' * 64},
                            'title': 'O fogão vai além da superfície: cuide da frente. #CasaSemEsforco'},
                           {'quality': {'sha256': 'b' * 64}, 'title': 'Outro vídeo qualquer aqui.'}]}
        entry = {'sha256': 'a' * 64, 'script_lines': ['Você limpa o fogão e esquece a parte da frente?']}
        self.assertEqual(pv.expected_hooks(entry, queue),
                         ['Você limpa o fogão e esquece a parte da frente?', 'O fogão vai além da superfície'])

    def test_legacy_caption_still_uses_the_first_line(self):
        import public_visibility as pv
        entry = {'sha256': 'c' * 64, 'script_lines': ['Roupas esperando para guardar?']}
        self.assertEqual(pv.expected_hooks(entry, {'posts': []}), ['Roupas esperando para guardar?'])

    def test_ambiguous_or_missing_media_binding_adds_no_caption(self):
        import public_visibility as pv
        same = {'quality': {'sha256': 'd' * 64}, 'title': 'Legenda repetida para dois posts.'}
        self.assertIsNone(pv.posted_title({'sha256': 'd' * 64}, {'posts': [same, dict(same)]}))
        self.assertIsNone(pv.posted_title({}, {'posts': [same]}))
        self.assertEqual(pv.caption_prefix('Curta. #tag'), 'Curta.')


class FinalReviewFailures(unittest.TestCase):
    def test_final_render_review_failures_never_reject_footage(self):
        self.assertEqual(ap.failure_status('AUTOMATED_REVIEW_FAILED_MOTION', True, False), ('RETRYABLE', 6*3600))
        # Sources wrongly rejected by the missing motion field (run 46679697960) are examined again.
        self.assertFalse(ap.settled({'status': 'REJECTED', 'error': 'AUTOMATED_REVIEW_FAILED_MOTION'}, False))

    def test_measured_motion_satisfies_the_automated_motion_criterion(self):
        import photoreal_policy
        validated = {'width': 1080, 'height': 1920, 'technical_pass': True, 'black_intervals_over_300ms': 0,
                     'silence_intervals_over_800ms': 0, 'embedded_border_check_pass': True}
        self.assertFalse(photoreal_policy.automated_video_checks(validated)['motion'])
        validated.update({'decoder_pass': True, 'freeze_intervals_over_1s': 0, 'freeze_threshold_db': -50})
        self.assertTrue(photoreal_policy.automated_video_checks(validated)['motion'])


class HookOverlayText(unittest.TestCase):
    def test_hook_lines_are_drawn_without_newline_glyphs(self):
        from composition_style import overlay
        with tempfile.TemporaryDirectory() as folder:
            filters = overlay(Path(folder), 'Você puxa o livro pela parte de cima?', 30)
            files = sorted(Path(folder).glob('hook-v4-*.txt'))
            self.assertEqual([f.read_text(encoding='utf8') for f in files], ['Você puxa o livro pela parte', 'de cima?'])
            self.assertFalse(any('\n' in f.read_text(encoding='utf8') for f in files))
            self.assertEqual(sum(f.startswith('drawtext=') for f in filters), 2)


if __name__ == '__main__':
    unittest.main()
