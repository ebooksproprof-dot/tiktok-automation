"""Google Flow ingestion regressions (owner decisions of 2026-12-01).

Synthetic media and mocked transcripts only: never rights, approval or publication evidence.
"""
import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow_assemble
import flow_episode
import flow_ingest
import flow_rights
import flow_validate

ROOT = Path(__file__).resolve().parents[1]
LINES = ['Sua esponja fica molhada o dia todo?', 'Torça bem depois do uso, sem pressa.',
         'Deixe num suporte que escorra a água.', 'Assim ela seca mais rápido e dura mais.']
TEXT = """status: completo
tema: Esponja seca mais rápido
Modelo: Veo 3.1 Fast
Data: 2026-12-02
## Cena 1 (0–8 s)
Prompt: close fotorrealista de uma esponja
Fala: Sua esponja fica molhada
o dia todo?
## Cena 2
Fala: Torça bem depois do uso, sem pressa.
cena3_fala: Deixe num suporte que escorra a água.
Cena 4 — Final
Narração: Assim ela seca mais rápido e dura mais.
Legenda TikTok: Esponja seca é esponja cuidada!
Hashtags: #CasaSemEsforco #Limpeza #Cozinha
"""


def words(line, start=0.6, step=0.45):
    return [{'word': w, 'start': start + k*step, 'end': start + k*step + 0.35, 'probability': 0.9}
            for k, w in enumerate(line.split())]


class EpisodeFile(unittest.TestCase):
    def test_tolerant_layouts_produce_four_scripted_scenes(self):
        episode = flow_episode.require(flow_episode.parse(TEXT), 'casasem-2026-12-02-esponja')
        self.assertEqual(episode['script_lines'], LINES)
        self.assertEqual(episode['hashtags'], ['#CasaSemEsforco', '#Limpeza', '#Cozinha'])
        self.assertTrue(episode['title'].startswith('Esponja seca é esponja cuidada!'))
        self.assertEqual(episode['cenas'][0]['prompt'], 'close fotorrealista de uma esponja')

    def test_missing_fields_and_incomplete_status_are_named(self):
        broken = TEXT.replace('cena3_fala: Deixe num suporte que escorra a água.\n', '').replace('Hashtags:', 'Outro:')
        with self.assertRaisesRegex(ValueError, 'EPISODIO_TXT_INCOMPLETO:hashtags,cena3_fala'):
            flow_episode.require(flow_episode.parse(broken))
        with self.assertRaisesRegex(ValueError, 'EPISODIO_NAO_COMPLETO'):
            flow_episode.require(flow_episode.parse(TEXT.replace('status: completo', 'status: gerando')))
        with self.assertRaisesRegex(ValueError, 'PASTA_FORA_DO_PADRAO'):
            flow_episode.require(flow_episode.parse(TEXT), 'Episodio Novo')


class Assembly(unittest.TestCase):
    def test_only_non_speech_is_trimmed_to_thirty_seconds(self):
        scenes = [{'duration': 8.0, 'speech_start': 0.6, 'speech_end': 7.2}] * 4
        cuts = flow_assemble.plan(scenes)
        self.assertAlmostEqual(sum(b - a for a, b in cuts), 30.0, places=2)
        for (a, b), s in zip(cuts, scenes):
            self.assertLessEqual(a, s['speech_start'] - flow_assemble.HEAD_MARGIN + 1e-6)
            self.assertGreaterEqual(b, s['speech_end'] + flow_assemble.TAIL_MARGIN - 1e-6)

    def test_never_cuts_words_or_loops_to_fit(self):
        with self.assertRaisesRegex(ValueError, 'FLOW_NAO_CABE_EM_30S_SEM_CORTAR_FALA'):
            flow_assemble.plan([{'duration': 8.0, 'speech_start': 0.1, 'speech_end': 7.8}] * 4)
        with self.assertRaisesRegex(ValueError, 'FLOW_CURTO_DEMAIS_SEM_REPETIR_CENAS'):
            flow_assemble.plan([{'duration': 7.0, 'speech_start': 0.5, 'speech_end': 6.0}] * 4)

    def test_captions_follow_observed_words_without_overlap(self):
        timings = flow_assemble.caption_timings(LINES[0], words(LINES[0]), (0.2, 7.6))
        self.assertEqual([t[2] for t in timings], ['Sua esponja fica molhada', 'o dia todo?'])
        self.assertTrue(all(a < b for a, b, _ in timings))
        self.assertLessEqual(timings[0][1], timings[1][0])
        self.assertAlmostEqual(timings[0][0], 0.6, places=3)


class Speech(unittest.TestCase):
    def check(self, transcript, language='pt', timed=None, duration=8.0):
        return flow_validate.speech_check(LINES[0], {'transcript': transcript, 'language': language,
            'language_probability': 0.97, 'words': timed if timed is not None else words(transcript)}, duration)

    def test_matching_ptbr_speech_passes(self):
        self.assertEqual(self.check(LINES[0])['reasons'], [])

    def test_language_divergence_cut_and_silence_are_rejected(self):
        self.assertIn('IDIOMA_NAO_PTBR', self.check(LINES[0], language='es')['reasons'])
        self.assertIn('FALA_DIVERGE_DO_ROTEIRO', self.check('Seu pano fica sujo na pia hoje')['reasons'])
        cut = 'Sua esponja fica molhada o dia'
        late = words(cut, start=5.0)
        self.assertIn('FALA_CORTADA_NO_FIM', self.check(cut, timed=late, duration=late[-1]['end'] + 0.05)['reasons'])
        self.assertIn('FALA_AUSENTE', self.check('', timed=[])['reasons'])


class Rights(unittest.TestCase):
    now = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc)

    def evidence(self, ownership=True, commercial=None):
        excerpts = {}
        if ownership:
            excerpts['ownership'] = "Google won't claim ownership over that content"
        if commercial is not None:
            excerpts['commercial_affirmative'] = commercial
        return {'retrieved_at': self.now.isoformat(),
                'pages': {'flow_help_get_started': {'url': 'https://x', 'status': 'FETCHED', 'excerpts': excerpts}}}

    def test_ownership_alone_is_not_commercial_clearance(self):
        result = flow_rights.evaluate(self.evidence(), policy={}, now=self.now)
        self.assertEqual((result['status'], result['missing']), ('UNVERIFIED', ['commercial_use_basis']))

    def test_official_statement_or_owner_confirmation_verifies(self):
        self.assertEqual(flow_rights.evaluate(self.evidence(commercial=True), policy={}, now=self.now)['commercial_basis'],
                         'official_statement')
        owner = flow_rights.evaluate(self.evidence(), policy={'commercial_use_confirmed_by_owner': True}, now=self.now)
        self.assertEqual((owner['status'], owner['commercial_basis']), ('VERIFIED', 'owner_confirmation'))

    def test_stale_or_ownerless_evidence_holds(self):
        stale = flow_rights.evaluate(self.evidence(commercial=True), policy={}, now=self.now + dt.timedelta(days=31))
        self.assertIn('fresh_evidence', stale['missing'])
        self.assertIn('ownership_statement', flow_rights.evaluate(self.evidence(ownership=False, commercial=True),
                                                                   policy={}, now=self.now)['missing'])

    def test_excerpts_capture_the_commercial_answer(self):
        page = ('Can I use outputs of these tools for commercial purposes? Yes, subject to the Terms. '
                "Google won't claim ownership over that content.")
        found = flow_rights.excerpts(page)
        self.assertTrue(found['commercial_affirmative'])
        self.assertIn('claim ownership', found['ownership'])


class OwnerDecisions(unittest.TestCase):
    def test_veo_voice_is_approved_only_for_flow_and_lara_is_unchanged(self):
        identity = json.loads((ROOT/'voice_identity.json').read_text())
        flow = identity['approved_sources']['google_flow_veo']
        self.assertEqual((flow['status'], flow['decided_at']), ('APPROVED', '2026-12-01'))
        self.assertIn('decisão escrita do dono no chat, 01/12/2026', flow['origin'])
        self.assertEqual(identity['selected_candidate_id'], 'unmute-lara')
        self.assertEqual(list(identity['approved_sources']), ['google_flow_veo'])

    def test_upscale_and_commercial_confirmation_default_off(self):
        policy = json.loads((ROOT/'owner_review_policy.json').read_text())['google_flow']
        self.assertIs(policy['flow_upscale_allowed'], False)
        self.assertIs(policy['commercial_use_confirmed_by_owner'], False)

    def test_flow_output_contract_holds_until_rights_and_resolution_allow(self):
        from mission14_policy import require_output
        base = {'video_origin': 'google_flow_veo', 'sha256': 'a' * 64}
        with self.assertRaisesRegex(ValueError, 'HELD_FLOW_RIGHTS_UNVERIFIED'):
            require_output(dict(base, flow_rights={'status': 'UNVERIFIED'}))
        with self.assertRaisesRegex(ValueError, 'HELD_UPSCALE_DECISION'):
            require_output(dict(base, flow_rights={'status': 'VERIFIED', 'evidence_sha256': 'e' * 64},
                                flow_native_min=[720, 1280]))

    def test_drive_client_cannot_delete_or_trash(self):
        source = (ROOT/'flow_drive.py').read_text()
        self.assertNotIn('.delete(', source)
        self.assertNotIn("'trashed': True", source)
        self.assertNotIn('"trashed": true', source)


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        sources = ['testsrc2=s={s}:r=24', 'mandelbrot=s={s}:r=24', 'cellauto=s={s}:r=24:rule=110',
                   'gradients=s={s}:r=24:speed=0.05']
        for index, source in enumerate(sources, 1):
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', source.format(s='1080x1920'),
                            '-f', 'lavfi', '-i', f'sine=frequency={300+index*100}:d=8', '-t', '8',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                            str(root/f'cena{index}.mp4')], check=True, timeout=120)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', source.format(s='720x1280'),
                            '-f', 'lavfi', '-i', 'sine=d=8', '-t', '8', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(root/f'low{index}.mp4')],
                           check=True, timeout=120)
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def episode(self):
        return flow_episode.parse(TEXT.replace('tema: Esponja seca mais rápido', 'tema: Fixture esponja sintetica'))

    def run_process(self, prefix, rights):
        def transcriber(path):
            line = LINES[int(Path(path).stem[-1]) - 1]
            return {'transcript': line, 'language': 'pt', 'language_probability': 0.98, 'words': words(line)}
        validator = lambda p, l: flow_validate.scene(p, l, transcriber=transcriber,
                                                     ocr_reader=lambda *a: {'status': 'CHECKED', 'words': [], 'watermark': []})
        queue, state = {'posts': []}, {'posts': {}}
        paths = [self.root/f'{prefix}{i}.mp4' for i in range(1, 5)]
        return flow_ingest.process('casasem-2026-12-02-fixture', self.episode(), paths, self.root/('work-'+prefix),
                                   queue, state, rights, [], validator=validator)

    rights = {'status': 'VERIFIED', 'evidence_sha256': 'e' * 64, 'retrieved_at': '2026-12-01T00:00:00+00:00',
              'commercial_basis': 'owner_confirmation', 'missing': [],
              'pages': {'generative_ai_additional_terms': {'url': 'https://policies.google.com/terms/generative-ai'}}}

    def test_verified_full_hd_episode_reaches_the_output_contract(self):
        prepared = self.run_process('cena', self.rights)
        quality = prepared['quality']
        self.assertAlmostEqual(quality['duration'], 30.0, delta=0.15)
        self.assertEqual((quality['video_origin'], quality['mission']), ('google_flow_veo', 'flow-1'))
        self.assertIs(quality['automated_photoreal_review']['human_review'], False)
        self.assertEqual(quality['flow_rights']['scene_sha256'], [s['sha256'] for s in prepared['result']['scenes']])
        from mission14_policy import require_output
        require_output(quality)

    def test_low_resolution_is_held_for_the_owner_decision(self):
        with self.assertRaises(flow_ingest.FlowOutcome) as caught:
            self.run_process('low', self.rights)
        self.assertEqual((caught.exception.status, caught.exception.reason),
                         ('HELD_UPSCALE_DECISION', 'resolucao_nativa=720x1280'))

    def test_unverified_rights_hold_before_assembly(self):
        with patch.object(flow_assemble, 'render') as render, self.assertRaises(flow_ingest.FlowOutcome) as caught:
            self.run_process('cena', dict(self.rights, status='UNVERIFIED', missing=['commercial_use_basis']))
        self.assertEqual(caught.exception.status, 'HELD_FLOW_RIGHTS_UNVERIFIED')
        render.assert_not_called()


class IngestWithoutCredentials(unittest.TestCase):
    def test_missing_secret_is_reported_without_touching_drive(self):
        from unittest.mock import Mock
        store = Mock(); store.load.return_value = (flow_ingest.empty_inventory(), 'rev')
        evidence = {'status': 'UNVERIFIED', 'missing': ['commercial_use_basis'], 'evidence_sha256': 'e' * 64}
        with patch('video_stock.GitHubStore', return_value=store), patch.object(flow_rights, 'current', return_value=evidence), \
                patch.dict('os.environ', {'GH_TOKEN': 'fixture'}, clear=True):
            summary = flow_ingest.run()
        self.assertEqual(summary['status'], 'FLOW_DRIVE_CREDENTIAL_MISSING')
        self.assertEqual(summary['rights_status'], 'UNVERIFIED')
        store.save.assert_called_once()


if __name__ == '__main__':
    unittest.main()
