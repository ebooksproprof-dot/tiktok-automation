"""Current source intake regressions; fake API responses are not rights evidence."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from media_providers import PixabayProvider
from media_acquisition import AcquisitionError
import pexels_public


class RecentFootage(unittest.TestCase):
    def test_latest_search_does_not_reuse_popular_cache_and_retry_reuses_latest_response(self):
        old={'at':1000,'data':{'hits':[]}}
        cache={'pixabay:cloth':old}
        p=PixabayProvider('fixture-only',cache,now=1001);p.order='latest'
        with patch('media_providers.request',return_value=io.BytesIO(b'{"hits": []}')) as request:
            p.search('cloth','cloth',['cloth'])
        self.assertEqual(request.call_count,1)
        self.assertIn('order=latest',request.call_args.args[0])
        p.search('cloth','cloth',['cloth'])
        self.assertEqual(p.requests,1)
        self.assertIs(cache['pixabay:cloth'],old)
        self.assertIn('pixabay:cloth|order=latest',cache)

    def test_unknown_sort_never_expands_official_api_requests(self):
        p=PixabayProvider('fixture-only',{});p.order='unreviewed'
        with patch('media_providers.request') as request,self.assertRaises(AcquisitionError):
            p.search('cloth','cloth',['cloth'])
        request.assert_not_called()


class PublicPexels(unittest.TestCase):
    def page(self,identifier=42):
        d={'props':{'pageProps':{'medium':{'id':str(identifier),'type':'video','attributes':{
            'id':identifier,'license':'Pexels','published':True,'status':'approved','title':'Synthetic fixture',
            'user':{'first_name':'Test','last_name':'Fixture'},'video':{'video_provider':'self_hosted',
                'video_files':[{'link':'https://videos.pexels.com/video-files/42/42.mp4','file_type':'video/mp4','width':2160,'height':3840}]}}}}}}
        return ('<script id="__NEXT_DATA__">'+json.dumps(d)+'</script>').encode()

    def test_official_asset_is_separate_from_recommendations_and_editorial_approval(self):
        data=pexels_public.record(self.page(),'https://www.pexels.com/video/fixture-42/')
        self.assertEqual(data['provider_id'],'42');self.assertFalse(data['editorial_approved'])
        with self.assertRaises(ValueError):pexels_public.record(self.page(43),'https://www.pexels.com/video/fixture-42/')

    def test_page_file_and_license_must_all_bind_to_the_download(self):
        url='https://www.pexels.com/video/fixture-42/';data=pexels_public.record(self.page(),url);data['sha256']='a'*64
        license_text=b'All photos and videos on Pexels are free to use. You can modify. Do not imply endorsement.'
        fetch=lambda u:self.page() if u==url else license_text
        self.assertTrue(pexels_public.verify(data,fetch)['commercial_use'])
        data['url']='https://videos.pexels.com/video-files/999/999.mp4'
        with self.assertRaises(ValueError):pexels_public.verify(data,fetch)

    def test_unknown_schema_or_missing_license_never_grants_commercial_rights(self):
        with self.assertRaises(ValueError):pexels_public.record(b'<html>Sign in</html>','https://www.pexels.com/video/fixture-42/')
        data=pexels_public.record(self.page(),'https://www.pexels.com/video/fixture-42/');data['sha256']='a'*64
        with self.assertRaises(ValueError):pexels_public.verify(data,lambda u:self.page() if '/video/' in u else b'not a license')


class ReviewedCuts(unittest.TestCase):
    def clips(self):return [{'duration':10.,'kind':'real'} for _ in range(4)]
    def test_four_distinct_actions_fit_without_looping_or_reusing_files(self):
        from experimental81.render import reviewed_plan
        shots=[{'source_index':i,'start':0.,'duration':d} for i,d in enumerate([5,9,7,9])]
        self.assertEqual(reviewed_plan(self.clips(),shots,'REFERENCE_ONLY'),shots)

    def test_overlaps_out_of_bounds_non_finite_and_wrong_profile_fail_closed(self):
        from experimental81.render import reviewed_plan
        examples=[
            [{'source_index':0,'start':0.,'duration':10.}]*3,
            [{'source_index':0,'start':0.,'duration':30.}],
            [{'source_index':0,'start':float('nan'),'duration':30.}],
            [{'source_index':0,'start':0.,'duration':5.}],
        ]
        for shots in examples:
            with self.subTest(shots=shots),self.assertRaises(ValueError):reviewed_plan(self.clips(),shots,'REFERENCE_ONLY')


class ReviewedHandoff(unittest.TestCase):
    def test_unapproved_voice_never_reaches_a_queue_or_release_write(self):
        import tempfile
        from reviewed_episode_stage import stage
        import chatterbox_v3
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'episode.json').write_text(json.dumps({'episode_id':'new-photoreal-fixture'}))
            (root/'video-review.json').write_text('{}')
            identity=root/'voice.json';identity.write_text(json.dumps({'status':'PENDING_PERCEPTUAL_REVIEW'}))
            with patch.object(chatterbox_v3,'IDENTITY',identity),patch('video_stock.GitHubStore') as store,patch('release_media.publish') as publish:
                with self.assertRaisesRegex(ValueError,'VOICE_LISTENING_APPROVAL_PENDING'):stage(root)
            store.assert_not_called();publish.assert_not_called()

    def test_illustrated_pack_stays_rejected_before_voice_or_media_checks(self):
        import tempfile
        from reviewed_episode_stage import validate_pack
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'episode.json').write_text(json.dumps({'episode_id':'mission15-copos-secos'}))
            with self.assertRaisesRegex(ValueError,'VISUAL_STYLE_NOT_PHOTOREALISTIC'):validate_pack(root)

    def test_new_episode_keeps_its_own_identity_in_durable_output_history(self):
        from unittest.mock import Mock
        from mission15_stage import register_output
        store=Mock();store.load.return_value=({'outputs':{}},'v1')
        post={'id':'p','origin_draft_id':'new-photoreal-fixture','scheduled_at':'2030-01-01T13:00:00Z','quality':{'sha256':'a'*64}}
        with patch('video_stock.GitHubStore',return_value=store):register_output(post,'fixture-token')
        self.assertEqual(store.save.call_args.args[0]['outputs']['p']['origin_draft_id'],'new-photoreal-fixture')

    def test_new_render_never_overwrites_an_existing_final_visual_decision(self):
        import tempfile
        from prepare_photoreal_review import prepare
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);receipt=root/'video-review.json';receipt.write_text(json.dumps({'visual_editorial_approved':True,'sha256':'a'*64}))
            before=receipt.read_bytes()
            with patch('experimental81.render.compose') as compose,self.assertRaisesRegex(ValueError,'FINAL_VISUAL_DECISION_EXISTS'):
                prepare(root,root,root)
            compose.assert_not_called();self.assertEqual(before,receipt.read_bytes())


class PrivateApprovedReferenceRecovery(unittest.TestCase):
    def test_listening_pending_never_downloads_a_reference(self):
        import tempfile,os
        import chatterbox_v3
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'voice.json';p.write_text(json.dumps({'status':'PENDING_PERCEPTUAL_REVIEW'}))
            with patch.dict(os.environ,{'GITHUB_ACTIONS':'true','RUNNER_TEMP':folder}),patch('voice_candidate_review.reference') as restore:
                with self.assertRaisesRegex(ValueError,'REVIEW_PENDING'):chatterbox_v3.identity(p)
            restore.assert_not_called()

    def test_approved_exact_reference_recovers_on_private_runner_disk_and_worker_inherits_it(self):
        import tempfile,os,wave,hashlib
        import chatterbox_v3
        import voice_candidate_review
        from voice_approval import profile_digest
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);private=root/'casasem-private-voice';private.mkdir(mode=0o700)
            wav=private/'donor.wav'
            with wave.open(str(wav),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(bytes(24000*2*8))
            wav.chmod(0o600);sha=hashlib.sha256(wav.read_bytes()).hexdigest();profile={'seed':15,'temperature':.65,'cfg_weight':.5,'exaggeration':.5}
            cfg=root/'candidates.json';cfg.write_text(json.dumps({'candidates':[{'id':'fixture','sha256':sha}]}))
            data={'status':'APPROVED','locale':'pt-BR','gender':'female','commercial_synthesis_authorized':True,'rights_evidence':['fixture-only'],
                  'holder':'synthetic fixture','perceptual_review_approved':True,'reference_sha256':sha,'selected_candidate_id':'fixture',
                  'reference_source':{'kind':'kyutai_donation','candidate_id':'fixture'},'inference':profile,
                  'review_receipt':{'engine_name':chatterbox_v3.NAME,'inference_sha256':profile_digest(profile)}}
            identity=root/'voice.json';identity.write_text(json.dumps(data))
            with patch.dict(os.environ,{'GITHUB_ACTIONS':'true','RUNNER_TEMP':folder}),patch.object(voice_candidate_review,'CANDIDATES',cfg),patch('voice_candidate_review.reference',return_value=({}, {}, wav)) as restore:
                os.environ.pop('CHATTERBOX_REFERENCE_PATH',None)
                self.assertEqual(chatterbox_v3.identity(identity)[1],wav)
                self.assertEqual(os.environ['CHATTERBOX_REFERENCE_PATH'],str(wav))
                restore.assert_called_once_with('fixture',private)
                data['reference_source']['candidate_id']='different-voice';identity.write_text(json.dumps(data));os.environ.pop('CHATTERBOX_REFERENCE_PATH',None)
                with self.assertRaisesRegex(ValueError,'RECOVERY_IDENTITY_MISMATCH'):chatterbox_v3.identity(identity)
                self.assertEqual(restore.call_count,1)


class FractionalStockClock(unittest.TestCase):
    def test_23976_sources_and_unequal_cuts_export_exact_30fps_cfr(self):
        """Real FFmpeg integration on synthetic fixtures, never publication media."""
        import tempfile,subprocess,hashlib,shutil
        from fractions import Fraction
        if not shutil.which('ffmpeg'):self.skipTest('FFmpeg unavailable')
        from experimental81.render import compose,caption_timings
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);clips=[]
            for i in range(4):
                path=root/f'fixture-{i}.mp4'
                subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=720x1280:rate=24000/1001',
                    '-t','10.01','-vf',f'hue=h={i*40}','-an','-c:v','libx264','-preset','ultrafast','-crf','32','-threads','2',str(path)],check=True,timeout=60)
                clips.append({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'kind':'reference',
                    'source_url':f'fixture-only:{i}','license_url':'fixture-only:synthetic-not-stock'})
            audio=root/'synthetic-tone.wav'
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=30',
                '-ac','1','-ar','48000','-c:a','pcm_s16le',str(audio)],check=True,timeout=30)
            manifest={'experimental_only':True,'clips':clips,
                'shot_plan':[{'source_index':i,'start':0.,'duration':d} for i,d in enumerate([5.,9.,7.,9.])],
                'narration':{'path':str(audio),'sha256':hashlib.sha256(audio.read_bytes()).hexdigest(),'language':'pt-BR',
                             'timings':caption_timings([(0.,30.,'Teste técnico de regressão. Material sintético, não publicável.')])}}
            result=compose(manifest,root/'render','REFERENCE_ONLY')
            probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',result['video_path']]))
            video=next(x for x in probe['streams'] if x['codec_type']=='video')
            self.assertEqual(Fraction(video['avg_frame_rate']),30);self.assertEqual(Fraction(video['r_frame_rate']),30)
            self.assertEqual(int(video['nb_frames']),900);self.assertEqual(float(video['duration']),30.)
            self.assertFalse(result['publication_enabled']);self.assertFalse(result['approved'])


class QuietJoinEditing(unittest.TestCase):
    def test_only_middle_of_proven_quiet_boundary_is_removed(self):
        import array,math
        from narration import bounded_utterance_pauses
        rate=24000
        tone=array.array('h',(int(10000*math.sin(2*math.pi*440*i/rate)) for i in range(rate//2))).tobytes()
        left=tone+bytes(int(rate*.55)*2);right=bytes(int(rate*.4)*2)+tone
        edited,cuts=bounded_utterance_pauses([left,right],rate)
        self.assertEqual(len(cuts),1)
        self.assertAlmostEqual(sum(b-a for a,b in cuts),.4)
        self.assertTrue(edited[0].startswith(tone));self.assertTrue(edited[1].endswith(tone))
        removed=(left+right)[round(cuts[0][0]*rate)*2:round(cuts[0][1]*rate)*2]
        self.assertEqual(removed,bytes(len(removed)))
        self.assertGreaterEqual(len(edited[0])-len(tone),int(rate*.15)*2)
        self.assertGreaterEqual(len(edited[1])-len(tone),int(rate*.15)*2)

    def test_short_natural_pause_is_preserved_byte_for_byte(self):
        import array
        from narration import bounded_utterance_pauses
        tone=array.array('h',[8000,-8000]*2400).tobytes();parts=[tone+bytes(24000),bytes(4800)+tone]
        edited,cuts=bounded_utterance_pauses(parts,24000)
        self.assertEqual(edited,parts);self.assertEqual(cuts,[])


class CaptionNegation(unittest.TestCase):
    def test_do_not_soak_controls_never_becomes_an_on_screen_soak_instruction(self):
        from caption_layout import chunks
        from experimental81.render import caption_timings
        text='Passe pela superfície, pela borda e pelo painel, sem encharcar os comandos.'
        result=chunks(text)
        self.assertEqual(' '.join(result),text)
        self.assertTrue(result[-1].startswith('sem encharcar'))
        timed=caption_timings([[0,6,text]])
        self.assertTrue(timed[-1][2].startswith('sem encharcar'))
