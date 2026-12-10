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
        # One block = the whole sentence, shown on two lines (owner caption standard, 2026-12-10).
        self.assertEqual([t[2] for t in timings], ['Sua esponja fica molhada o dia todo?'])
        self.assertAlmostEqual(timings[0][0], 0.6, places=3)
        line = 'Misturar produtos de limpeza não limpa melhor e ainda pode liberar gases perigosos.'
        timings = flow_assemble.caption_timings(line, words(line), (0.2, 7.6))
        self.assertEqual(len(timings), 2)  # Two whole clauses.
        self.assertTrue(all(a < b for a, b, _ in timings))
        self.assertLessEqual(timings[0][1], timings[1][0])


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

    def test_owner_enabled_upscale_and_commercial_use_with_date_and_origin(self):
        policy = json.loads((ROOT/'owner_review_policy.json').read_text())['google_flow']
        self.assertIs(policy['flow_upscale_allowed'], True)
        self.assertIs(policy['commercial_use_confirmed_by_owner'], True)
        for decision in ('flow_upscale_decision', 'commercial_use_decision'):
            self.assertEqual(policy[decision]['decided_at'], '2026-12-02')
            self.assertIn('decisão escrita do dono no chat, 02/12/2026', policy[decision]['origin'])
        evidence = {'retrieved_at': '2026-12-04T00:00:00+00:00', 'pages': {'help': {'url': 'u', 'status': 'FETCHED',
                    'excerpts': {'ownership': "Google won't claim ownership"}}}}
        now = dt.datetime(2026, 12, 4, 12, tzinfo=dt.timezone.utc)
        result = flow_rights.evaluate(evidence, now=now)  # Reads the real policy file.
        self.assertEqual((result['status'], result['commercial_basis']), ('VERIFIED', 'owner_confirmation'))

    def test_flow_output_contract_holds_until_rights_and_resolution_allow(self):
        from mission14_policy import require_output
        import photoreal_policy
        base = {'video_origin': 'google_flow_veo', 'sha256': 'a' * 64}
        with self.assertRaisesRegex(ValueError, 'HELD_FLOW_RIGHTS_UNVERIFIED'):
            require_output(dict(base, flow_rights={'status': 'UNVERIFIED'}))
        with tempfile.TemporaryDirectory() as folder:
            pinned = Path(folder)/'policy.json'
            data = json.loads((ROOT/'owner_review_policy.json').read_text())
            data['google_flow']['flow_upscale_allowed'] = False
            pinned.write_text(json.dumps(data))
            with patch.object(photoreal_policy, 'POLICY', pinned), self.assertRaisesRegex(ValueError, 'HELD_UPSCALE_DECISION'):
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

    def test_approved_episode_gets_a_bound_automated_editorial_receipt_the_runner_accepts(self):
        quality = self.run_process('cena', self.rights)['quality']
        receipt = quality['flow_editorial_review']
        self.assertIs(quality['editorial_approved'], True)
        self.assertIs(receipt['human_review'], False)
        self.assertEqual(receipt['video_sha256'], quality['sha256'])
        self.assertEqual(receipt['scene_sha256'], [v['sha256'] for v in quality['visual_sources']])
        # The exact Buffer runner gate that failed for casasem-2026-12-08-1.
        self.assertTrue(quality['technical_pass'] is True and quality['editorial_approved'] is True)
        import flow_review
        self.assertEqual(flow_review.validate(quality)['status'], 'APPROVED')
        unreceipted = dict(quality, editorial_approved=False)
        unreceipted.pop('flow_editorial_review')
        with self.assertRaisesRegex(ValueError, 'FLOW_EDITORIAL_REVIEW_REQUIRED'):
            flow_review.validate(unreceipted)  # Like the entry queued before this fix.

    def test_explicit_rejections_prevail_over_the_automated_receipt(self):
        import photoreal_policy
        import flow_review
        quality = self.run_process('cena', self.rights)['quality']
        scene = quality['visual_sources'][1]['sha256']
        with tempfile.TemporaryDirectory() as folder:
            reviews, decisions = Path(folder)/'reviews.json', Path(folder)/'decisions.json'
            data = json.loads((ROOT/'photoreal_reviews.json').read_text())
            data['sources'][scene] = {'status': 'REJECTED', 'reason': 'FIXTURE'}
            reviews.write_text(json.dumps(data))
            decisions.write_text((ROOT/'editorial_decisions.json').read_text())
            with patch.object(photoreal_policy, 'REVIEWS', reviews), patch.object(photoreal_policy, 'DECISIONS', decisions):
                with self.assertRaisesRegex(ValueError, 'FLOW_EXPLICIT_REJECTION_PREVAILS'):
                    flow_review.validate(quality)  # A later rejection blocks the stored receipt.
                with self.assertRaises(ValueError):
                    self.run_process('cena', self.rights)  # No receipt is issued at ingestion.
            reviews.write_text((ROOT/'photoreal_reviews.json').read_text())
            book = json.loads((ROOT/'editorial_decisions.json').read_text())
            book['decisions'].append({'status': 'REJECTED', 'episode_id': 'casasem-2026-12-02-fixture'})
            decisions.write_text(json.dumps(book))
            with patch.object(photoreal_policy, 'REVIEWS', reviews), patch.object(photoreal_policy, 'DECISIONS', decisions), \
                    self.assertRaisesRegex(ValueError, 'VISUAL_STYLE_NOT_PHOTOREALISTIC'):
                flow_review.validate(quality)

    def test_low_resolution_is_held_when_upscale_is_off(self):
        off = dict(flow_ingest.policy(), flow_upscale_allowed=False)
        with patch.object(flow_ingest, 'policy', return_value=off), self.assertRaises(flow_ingest.FlowOutcome) as caught:
            self.run_process('low', self.rights)
        self.assertEqual((caught.exception.status, caught.exception.reason),
                         ('HELD_UPSCALE_DECISION', 'resolucao_nativa=720x1280'))

    def test_owner_allowed_720p_is_upscaled_to_full_hd_and_passes_the_contract(self):
        prepared = self.run_process('low', self.rights)
        quality = prepared['quality']
        self.assertEqual((quality['width'], quality['height'], quality['flow_native_min']), (1080, 1920, [720, 1280]))
        from mission14_policy import require_output
        require_output(quality)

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


REAL_LIKE = """status: completo
tema: Panela queimada com bicarbonato
modelo: Veo 3.1 - Lite
data: 2026-12-02
legenda_tiktok: Panela queimada não precisa ir pro lixo! Você já tentou esse truque?
hashtags: #CasaSemEsforco #DicasDeCasa #Limpeza #Cozinha

## Cena 1
prompt: Vertical 9:16 photorealistic video.
fala: Panela queimada assim? Não joga fora: isso aqui resolve sem esfregar até cansar.
arquivo_id: 1AAAAAAAAAAAAAAAAAAAAA

## Cena 2
fala: Cubra o fundo com água, coloque duas colheres de bicarbonato e leve ao fogo.
arquivo id: 1BBBBBBBBBBBBBBBBBBBBB

## Cena 3
fala: Deixe ferver cinco minutos, espere amornar e a crosta sai fácil com esponja.
file_id: 1CCCCCCCCCCCCCCCCCCCCC

## Cena 4
fala: Olha o fundo brilhando de novo! Salva pra não esquecer e segue pra mais dicas.
arquivo_id: 1DDDDDDDDDDDDDDDDDDDDD

## Registro
creditos_inicio: 50 (sessão 02/12)
observacoes: Cenas conferidas na imagem.
"""
IDS = ['1AAAAAAAAAAAAAAAAAAAAA', '1BBBBBBBBBBBBBBBBBBBBB', '1CCCCCCCCCCCCCCCCCCCCC', '1DDDDDDDDDDDDDDDDDDDDD']


class RealEpisodeFile(unittest.TestCase):
    def test_registro_section_never_leaks_into_the_last_scene(self):
        episode = flow_episode.parse(REAL_LIKE)
        self.assertEqual(episode['cenas'][3]['fala'],
                         'Olha o fundo brilhando de novo! Salva pra não esquecer e segue pra mais dicas.')
        self.assertEqual([c['arquivo_id'] for c in episode['cenas']], IDS)
        self.assertEqual(sorted(episode['extras']), ['creditos_inicio', 'observacoes'])

    def test_a_capitalized_word_with_colon_stays_in_the_fala(self):
        episode = flow_episode.parse('## Cena 1\nfala: Separe a panela.\nAtenção: não use palha de aço.\n')
        self.assertEqual(episode['cenas'][0]['fala'], 'Separe a panela. Atenção: não use palha de aço.')


class FakeDrive:
    """In-memory Drive: root > entrada/processados/reprovados/baixados. No deletes exist."""
    within = __import__('flow_drive').Drive.within

    def __init__(self, folder_files, baixados_ids=(), outside_ids=(), refuse_moves=False, text=REAL_LIKE):
        self.items = {'root': {'id': 'root', 'parents': []}, 'ent': {'id': 'ent', 'parents': ['root']},
                      'proc': {'id': 'proc', 'parents': ['root']}, 'rep': {'id': 'rep', 'parents': ['root']},
                      'baix': {'id': 'baix', 'parents': ['root']}, 'other': {'id': 'other', 'parents': []},
                      'ep': {'id': 'ep', 'name': 'casasem-2026-12-02-panela-queimada', 'parents': ['ent'],
                             'mimeType': 'application/vnd.google-apps.folder'},
                      'txt': {'id': 'txt', 'name': 'episodio.txt', 'parents': ['ep'], 'mimeType': 'text/plain'}}
        for name in folder_files:
            self.items['f-' + name] = {'id': 'f-' + name, 'name': name, 'parents': ['ep'], 'mimeType': 'video/mp4'}
        for file_id in baixados_ids:
            self.items[file_id] = {'id': file_id, 'name': 'Hand turning pot.mp4', 'parents': ['baix'], 'mimeType': 'video/mp4'}
        for file_id in outside_ids:
            self.items[file_id] = {'id': file_id, 'name': 'x.mp4', 'parents': ['other'], 'mimeType': 'video/mp4'}
        self.text, self.refuse, self.file_moves, self.folder_moves, self.downloads = text, refuse_moves, [], [], []

    def find_root(self, folder_id=None):
        return 'root'

    def layout(self, root):
        return {'entrada': 'ent', 'processados': 'proc', 'reprovados': 'rep'}

    def children(self, folder_id, folders=None):
        found = [i for i in self.items.values() if folder_id in i.get('parents', []) and 'name' in i]
        is_folder = lambda i: i.get('mimeType') == 'application/vnd.google-apps.folder'
        return [i for i in found if folders is None or is_folder(i) == folders]

    def metadata(self, file_id):
        return self.items.get(file_id)

    def download(self, file_id, target, limit=None):
        self.downloads.append(file_id)
        Path(target).write_bytes(self.text.encode() if file_id == 'txt' else b'video-' + file_id.encode())
        return target

    def move_file(self, file_id, to_id):
        self.file_moves.append((file_id, to_id))
        return {'moved': False, 'http_status': 403} if self.refuse else {'moved': True}

    def move(self, item_id, from_id, to_id, note):
        self.folder_moves.append((item_id, to_id, note))
        return {'moved': False, 'http_status': 403, 'noted': True} if self.refuse else {'moved': True}


class ArquivoIdDelivery(unittest.TestCase):
    def run_with(self, drive):
        from unittest.mock import Mock
        store = Mock(); store.load.return_value = (flow_ingest.empty_inventory(), 'rev')
        rights = {'status': 'VERIFIED', 'missing': [], 'evidence_sha256': 'e' * 64}
        prepared = {'quality': {'sha256': 'f' * 64}, 'result': {'scenes': [], 'rights': {}, 'native_min': [720, 1280], 'cuts': []}}
        cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as folder:
            import os
            os.chdir(folder)
            try:
                with patch('video_stock.GitHubStore', return_value=store), \
                     patch.object(flow_rights, 'current', return_value=rights), \
                     patch('flow_drive.session_from_env', return_value=(None, 'sa@example.invalid')), \
                     patch('flow_drive.Drive', return_value=drive), \
                     patch.object(flow_ingest, 'process', return_value=prepared) as process, \
                     patch.object(flow_ingest, 'queue_episode', return_value=('casasem-2026-12-05-1', '2026-12-05T10:00:00-03:00')), \
                     patch.dict('os.environ', {'GH_TOKEN': 'fixture'}):
                    summary = flow_ingest.run()
                    scene_paths = process.call_args.args[2] if process.called else None
            finally:
                os.chdir(cwd)
        saved = store.save.call_args.args[0]
        return summary, saved['episodes'].get('ep', {}), scene_paths, process

    def test_scenes_only_by_arquivo_id_are_downloaded_and_moved_into_the_episode(self):
        drive = FakeDrive([], baixados_ids=IDS)
        summary, entry, paths, _ = self.run_with(drive)
        self.assertEqual(entry['status'], 'QUEUED')
        self.assertEqual([s['source'] for s in entry['scene_sources']], ['arquivo_id'] * 4)
        self.assertEqual([Path(p).name for p in paths], ['cena1.mp4', 'cena2.mp4', 'cena3.mp4', 'cena4.mp4'])
        self.assertEqual(drive.file_moves, [(i, 'ep') for i in IDS])
        self.assertEqual(drive.folder_moves[0][:2], ('ep', 'proc'))

    def test_scenes_only_as_files_need_no_arquivo_id_moves(self):
        drive = FakeDrive(['cena1.mp4', 'cena2.mp4', 'cena3.mp4', 'cena4.mp4'],
                          text=REAL_LIKE.replace('arquivo_id: ', 'x: ').replace('arquivo id: ', 'x: ').replace('file_id: ', 'x: '))
        summary, entry, paths, _ = self.run_with(drive)
        self.assertEqual(entry['status'], 'QUEUED')
        self.assertEqual([s['source'] for s in entry['scene_sources']], ['folder'] * 4)
        self.assertEqual(drive.file_moves, [])

    def test_mixed_delivery_uses_folder_files_first(self):
        drive = FakeDrive(['cena1.mp4', 'cena2.mp4'], baixados_ids=IDS[2:])
        summary, entry, paths, _ = self.run_with(drive)
        self.assertEqual([s['source'] for s in entry['scene_sources']], ['folder', 'folder', 'arquivo_id', 'arquivo_id'])
        self.assertEqual(drive.file_moves, [(IDS[2], 'ep'), (IDS[3], 'ep')])

    def test_missing_or_outside_arquivo_id_waits_without_processing(self):
        for drive, reason in ((FakeDrive([], baixados_ids=IDS[:3]), 'cena4: arquivo_id inexistente ou sem acesso'),
                              (FakeDrive([], baixados_ids=IDS[:3], outside_ids=IDS[3:]), 'cena4: arquivo_id fora de casasemesforco-flow')):
            with self.subTest(reason=reason):
                summary, entry, paths, process = self.run_with(drive)
                self.assertEqual(entry['status'], 'AWAITING_FILES')
                self.assertEqual(entry['missing'], [reason])
                process.assert_not_called()
                self.assertEqual((drive.file_moves, drive.folder_moves), ([], []))
                self.assertNotIn(IDS[0], drive.downloads)  # No scene download before all four resolve.

    def test_incomplete_status_replaces_stale_missing_reasons(self):
        drive = FakeDrive([], baixados_ids=IDS, text=REAL_LIKE.replace('status: completo', 'status: incompleto'))
        summary, entry, paths, process = self.run_with(drive)
        self.assertEqual((entry['status'], entry['missing']),
                         ('AWAITING_COMPLETE', ['episodio.txt: status ainda nao e completo']))
        process.assert_not_called()

    def test_refused_moves_are_recorded_and_never_delete(self):
        drive = FakeDrive([], baixados_ids=IDS, refuse_moves=True)
        summary, entry, paths, _ = self.run_with(drive)
        self.assertEqual(entry['status'], 'QUEUED')
        self.assertEqual(set(m['moved'] for m in entry['scene_file_moves'].values()), {False})
        self.assertIs(entry['drive_moved'], False)
        self.assertFalse(hasattr(drive, 'delete'))


if __name__ == '__main__':
    unittest.main()
