"""Reproducible review render from pinned real footage and preserved candidate WAV.

Does not approve a voice, sources, final visuals, or publication. All source
receipts must already exist; a separate final sequence review is still required.
"""
import argparse
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parent.parent


def prepare(pack,sources,audio_folder):
    from chatterbox_v3 import digest
    from photoreal_policy import require_source,reject_incompatible
    from source_license import verify
    from visual_library import fingerprint,check_sources,history
    from editorial_policy import require as require_editorial
    from audio_review import compare
    from caption_alignment import align
    from experimental81.render import compose
    from media_quality import validate
    from semantic_review import motion
    pack=Path(pack);pack.mkdir(parents=True,exist_ok=True)
    receipt=pack/'video-review.json'
    if receipt.exists() and json.loads(receipt.read_text()).get('visual_editorial_approved') is True:
        raise ValueError('FINAL_VISUAL_DECISION_EXISTS_PRESERVE_BEFORE_NEW_RENDER')
    descriptor=json.loads((pack/'episode.json').read_text())
    reject_incompatible({'episode_id':descriptor['episode_id']})
    manifest=json.loads((audio_folder/'audio-manifest.json').read_text())
    audio=json.loads((audio_folder/'asr.json').read_text())
    if (audio.get('audio_sha256')!=digest(audio_folder/'voice.wav')
            or manifest.get('wav_sha256')!=audio['audio_sha256']
            or audio.get('audio_content_verified') is not True
            or not compare(' '.join(manifest['lines']),audio['transcript'])['audio_content_verified']):
        raise ValueError('OBSERVED_AUDIO_CONTENT_EVIDENCE_REQUIRED')
    queue=json.loads((ROOT/'automation/queue.json').read_text())
    state=json.loads((ROOT/'automation/state.json').read_text())
    editorial=require_editorial({'concept':descriptor['concept'],'script_lines':manifest['lines']},queue,state)
    previous=history(queue,state)+[json.loads((ROOT/'automation/visual_history.json').read_text())]
    clips=[];records=[];rights=[]
    for source in descriptor['sources']:
        path=sources/(source['provider_id']+'.mp4')
        if digest(path)!=source['sha256']:raise ValueError('PINNED_FOOTAGE_HASH_MISMATCH')
        require_source(source['sha256'])
        rights.append(verify(source))
        records.append(fingerprint(path,source['url']))
        clips.append({'path':str(path.resolve()),'sha256':source['sha256'],'kind':'real',
                      'source_url':source['url'],'license_url':source['license_url']})
    originality=check_sources(records,previous)
    timings=align(manifest['lines'],audio,manifest['timings'])
    render_manifest={'experimental_only':True,'script':manifest['lines'],'clips':clips,
        'shot_plan':descriptor['shot_plan'],'presentation_label':'CASASEMESFORÇO • FILMAGENS REAIS',
        'narration':{'path':str((audio_folder/'voice.wav').resolve()),'sha256':audio['audio_sha256'],
                     'language':'pt-BR','timings':timings,'engine':manifest['engine'],
                     'voice_reference_sha256':manifest['reference_sha256']}}
    result=compose(render_manifest,audio_folder/'render','REFERENCE_ONLY')
    video=ROOT/descriptor['video_path'];video.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(result['video_path'],video)
    actual=validate(video,ai_only30=True);movement=motion(video)
    quality={**actual,**movement,**originality,'mission':'16.0','episode_id':descriptor['episode_id'],
        'video_origin':'licensed_real_footage','visual_style':'photorealistic','voice':manifest['engine'],
        'voice_reference_sha256':manifest['reference_sha256'],'audio_content_verified':True,
        'captions_reviewed':True,'caption_review_method':'exact observed ASR word alignment and measured safe-zone glyph bounds',
        'full_frame_reviewed':True,'visual_editorial_approved':False,'publication_approved':False,
        'editorial_approved':False,'voice_perceptual_review_approved':False,
        'source_urls':[s['url'] for s in descriptor['sources']],'licensed_sources':rights,
        'editorial':editorial,'approval_status':'FINAL_VISUAL_AND_OWNER_VOICE_REVIEW_PENDING',
        'human_review':False,'caption_timings':timings,'review_only':True}
    for name in ('voice.wav','audio-manifest.json','asr.json','script.json','narration.json','pause-edits.json','cpu-measurement.json'):
        source=audio_folder/name
        if source.exists() and source.resolve()!=(pack/name).resolve():shutil.copyfile(source,pack/name)
    # Rendering may replace an unreviewed technical receipt, never erase a
    # separately recorded perceptual decision for an existing final hash.
    receipt.write_text(json.dumps(quality,ensure_ascii=False,indent=2)+'\n')
    (pack/'originality.json').write_text(json.dumps({'editorial':editorial,**originality},ensure_ascii=False,indent=2)+'\n')
    (pack/'renderer-receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return {'status':quality['approval_status'],'video':str(video),'sha256':actual['sha256'],'publication_approved':False}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--pack',type=Path,required=True)
    p.add_argument('--sources',type=Path,required=True);p.add_argument('--audio',type=Path,required=True)
    a=p.parse_args();print(json.dumps(prepare(a.pack,a.sources,a.audio),ensure_ascii=False,indent=2))
