"""Experimental 30-second composer. Never edits a production queue or publishes.

Inputs carry explicit provenance. Without usable AI this produces REFERENCE_ONLY,
not a purported hybrid. Repeated files/overlapping source intervals are forbidden.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import wave

AUTOMATION = Path(__file__).resolve().parents[1]
if str(AUTOMATION) not in sys.path:
    sys.path.insert(0, str(AUTOMATION))

PROFILES = {'AI_ONLY': (30, 0), 'A': (10, 20), 'B': (15, 15), 'C': (5, 25), 'REFERENCE_ONLY': (0, 30)}
SCRIPT = [
    'Sua casa vive desorganizada? Comece por uma pequena área.',
    'No armário, mantenha os potes que você usa ao alcance das mãos.',
    'Antes de guardar roupas, espere as peças secarem completamente.',
    'Dobre cada peça e organize sem apertar demais a caixa.',
    'Separe poucos minutos para devolver cada coisa ao seu lugar.',
    'Uma rotina simples ajuda a manter tudo organizado. Salve esta dica.'
]
DEMO_KEYS = ['pexels-8580892-full', 'pixabay-165820-full', 'pexels-8938252-full']


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def call(args, timeout=180):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError('Media process failed: ' + Path(args[0]).name)
    return result.stdout


def probe(path):
    return json.loads(call(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], 30))


def inspect_clips(clips):
    seen, result = set(), []
    for entry in clips:
        item = dict(entry)
        path = Path(item['path']).resolve()
        if not path.is_file() or path.stat().st_size > 250_000_000:
            raise ValueError('Source missing or over 250 MB')
        digest = sha(path)
        if item.get('sha256') != digest or digest in seen:
            raise ValueError('Source hash mismatch or duplicate file')
        seen.add(digest)
        if item.get('kind') not in ('ai', 'real', 'reference'):
            raise ValueError('Explicit media origin required')
        if item['kind'] == 'ai':
            if not item.get('model') or not item.get('generation_evidence') or item.get('visual_review_passed') is not True:
                raise ValueError('AI model, generation evidence and visual review required')
        if not item.get('source_url') or not item.get('license_url'):
            raise ValueError('Source and license provenance required')
        meta = probe(path)
        video = next((x for x in meta['streams'] if x['codec_type'] == 'video'), None)
        duration = float(meta['format']['duration'])
        if not video or not math.isfinite(duration) or duration <= 0:
            raise ValueError('Invalid video source')
        offset = item.get('source_offset', 0.0)
        if not isinstance(offset, (int,float)) or not math.isfinite(offset) or not 0 <= offset < duration:
            raise ValueError('Invalid source offset')
        item.update(path=str(path), duration=duration-offset, source_offset=offset, width=video['width'], height=video['height'])
        result.append(item)
    return result


def select_profile(clips, requested='auto'):
    totals = {'ai': 0.0, 'real': 0.0}
    for clip in clips:
        totals['ai' if clip['kind'] == 'ai' else 'real'] += clip['duration']
    options = ['AI_ONLY', 'A', 'B', 'C', 'REFERENCE_ONLY'] if requested == 'auto' else [requested]
    for name in options:
        if name not in PROFILES:
            raise ValueError('Unknown mix configuration')
        ai, real = PROFILES[name]
        if totals['ai'] + 1e-6 >= ai and totals['real'] + 1e-6 >= real:
            return name
    raise ValueError('Insufficient unique clip duration; no looping fallback')


def plan(clips, profile, target_seconds=30):
    ai_seconds, real_seconds = (target_seconds, 0) if profile == 'AI_ONLY' else PROFILES[profile]
    remaining = {'ai': float(ai_seconds), 'real': float(real_seconds)}
    used = [0.0] * len(clips)
    shots = []
    # Use bounded non-overlapping shots, rotate sources within a category.
    indices = {'ai': [i for i,c in enumerate(clips) if c['kind'] == 'ai'],
               'real': [i for i,c in enumerate(clips) if c['kind'] != 'ai']}
    turn = {'ai': 0, 'real': 0}
    while sum(remaining.values()) > 1e-6:
        category = 'ai' if remaining['ai'] > 1e-6 else 'real'
        choices = indices[category]
        if not choices:
            raise ValueError('No source in required category')
        selected = None
        for offset in range(len(choices)):
            position = (turn[category] + offset) % len(choices)
            index = choices[position]
            capacity = clips[index]['duration'] - used[index]
            if capacity > .05:
                selected = index
                turn[category] = (position + 1) % len(choices)
                break
        if selected is None:
            raise ValueError('Insufficient non-repeated footage')
        length = min(5.0, remaining[category], clips[selected]['duration'] - used[selected])
        shots.append({'source_index': selected, 'start': round(clips[selected].get('source_offset',0) + used[selected], 6), 'duration': round(length, 6)})
        used[selected] += length
        remaining[category] -= length
    if abs(sum(s['duration'] for s in shots) - target_seconds) > .001:
        raise ValueError('PLAN_DURATION_MISMATCH')
    return shots


def reviewed_plan(clips, shots, profile, target_seconds=30):
    """Explicit editorial cuts retain the same unique-footage budget as plan()."""
    if not isinstance(shots,list) or not shots or len(shots)>12:
        raise ValueError('REVIEWED_SHOT_PLAN_REQUIRED')
    used={};totals={'ai':0.,'real':0.}
    for shot in shots:
        index=shot.get('source_index')
        if type(index) is not int or not 0<=index<len(clips):raise ValueError('SHOT_SOURCE_INVALID')
        start,length=shot.get('start'),shot.get('duration')
        if (any(type(x) not in (int,float) or not math.isfinite(x) for x in (start,length))
                or length<=0 or start<clips[index].get('source_offset',0)
                or start+length>clips[index].get('source_offset',0)+clips[index]['duration']+1e-6):
            raise ValueError('SHOT_OUTSIDE_UNIQUE_SOURCE')
        if any(start<end-1e-6 and start+length>begin+1e-6 for begin,end in used.get(index,[])):
            raise ValueError('SHOT_SOURCE_INTERVAL_REPEATED')
        used.setdefault(index,[]).append((start,start+length))
        totals['ai' if clips[index]['kind']=='ai' else 'real']+=length
    expected={'ai':target_seconds if profile=='AI_ONLY' else PROFILES[profile][0],
              'real':0 if profile=='AI_ONLY' else PROFILES[profile][1]}
    if any(abs(totals[k]-expected[k])>.001 for k in expected):raise ValueError('SHOT_PROFILE_DURATION_MISMATCH')
    return shots


def synthesize(folder, lines=SCRIPT, target_seconds=30):
    """Current CPU voice, lossless utterances; no silent fallback or padding."""
    from narration import load_engine, synthesize as speak
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    engine = load_engine(Path(os.getenv('AI30_VOICE_CACHE', str(folder/'voice-cache'))), 'chatterbox-v3-pt-br')
    duration, timings = speak(engine, lines, folder, target_seconds=target_seconds)
    target = folder/'voice.wav'
    from voice_approval import profile_digest
    return {'voice_profile_sha256':profile_digest(engine.profile),'path':str(target.resolve()), 'sha256':sha(target), 'engine':engine.name,
            'language':'pt-BR', 'voice_reference_sha256':engine.voice_id,
            'audio_content_verified':False, 'timings':caption_timings(timings)}


def caption_timings(timings):
    """Fit two measured lines per caption within each measured utterance.

    Preserve every word and the sentence boundaries. Subsentence durations
    are proportional to character counts; this is not forced word alignment.
    """
    from caption_layout import chunks as measured_chunks
    result = []
    for start, end, text in timings:
        chunks = measured_chunks(text)
        if not chunks or end <= start:
            raise ValueError('INVALID_CAPTION_SEGMENT')
        total = sum(len(chunk) for chunk in chunks)
        cursor = start
        for index, chunk in enumerate(chunks):
            stop = end if index == len(chunks)-1 else cursor + (end-start)*len(chunk)/total
            result.append([cursor, stop, chunk])
            cursor = stop
    return result


def fetch_demo_sources(folder):
    from catalog_extension import PROVENANCE
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    result = []
    for key in DEMO_KEYS:
        origin = PROVENANCE[key]
        path = folder/(key+'.mp4')
        if not path.exists():
            temporary = path.with_suffix('.part')
            try:
                with urllib.request.urlopen(origin['url'],timeout=45) as response, temporary.open('wb') as out:
                    count = 0
                    while chunk := response.read(1024*1024):
                        count += len(chunk)
                        if count > 250_000_000:
                            raise ValueError('Source download size exceeded')
                        out.write(chunk)
                if sha(temporary) != origin['sha256']:
                    raise ValueError('Reviewed source hash changed')
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        result.append({'path': str(path.resolve()), 'kind': 'real', 'sha256': origin['sha256'],
                       'source_url': origin['source_page'], 'download_url': origin['url'],
                       'license_url': origin['license_url'], 'author': origin['author'], 'context': origin['context']})
    return result



def write_srt(path, timings):
    def timestamp(value):
        ms = round(value*1000)
        hours, ms = divmod(ms,3600000); minutes,ms=divmod(ms,60000);seconds,ms=divmod(ms,1000)
        return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'
    rows = [f'{i+1}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n' for i,(start,end,text) in enumerate(timings)]
    Path(path).write_text('\n'.join(rows),encoding='utf8')


def input_identity(manifest, profile):
    identity_manifest = json.loads(json.dumps(manifest))
    for source in identity_manifest['clips']:
        source.pop('path', None)
    identity_manifest['narration'].pop('path', None)
    return hashlib.sha256(json.dumps({'manifest':identity_manifest,'profile':profile,'renderer':2},sort_keys=True).encode()).hexdigest()

def compose(manifest, folder, requested='auto', target_seconds=30):
    import fcntl
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder/'.render.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _compose_locked(manifest, folder, requested, target_seconds)


def _compose_locked(manifest, folder, requested='auto', target_seconds=30):
    """Render one experimental output; reuse a verified matching output on rerun."""
    from experimental81.quality import validate
    from caption_layout import filters
    from framing import product_frame_filter
    if manifest.get('experimental_only') is not True:
        raise ValueError('Explicit experimental-only manifest required')
    folder = Path(folder).resolve(); folder.mkdir(parents=True, exist_ok=True)
    clips = inspect_clips(manifest['clips'])
    narration = manifest['narration']
    audio = Path(narration['path']).resolve()
    if narration.get('language') != 'pt-BR' or sha(audio) != narration['sha256']:
        raise ValueError('PT-BR narration and matching hash required')
    timings = narration['timings']
    if not timings or timings[0][0] > .2 or timings[-1][1] < target_seconds-1:
        raise ValueError('Narration captions must cover the full video')
    if requested == 'AI_ONLY' and target_seconds != 30:
        if not 15 <= target_seconds <= 30 or len(clips) < 3 or any(c['kind'] != 'ai' for c in clips):
            raise ValueError('INVALID_AI_SHORT_FALLBACK')
        if sum(c['duration'] for c in clips) + 1e-6 < target_seconds:
            raise ValueError('INSUFFICIENT_UNIQUE_AI_SECONDS')
        profile = 'AI_ONLY'
    else:
        if target_seconds != 30: raise ValueError('SHORT_ONLY_ALLOWED_FOR_AI')
        profile = select_profile(clips, requested)
    shots = (reviewed_plan(clips,manifest['shot_plan'],profile,target_seconds)
             if 'shot_plan' in manifest else plan(clips, profile, target_seconds))
    identity = hashlib.sha256((input_identity(manifest, profile)+':'+str(target_seconds)).encode()).hexdigest()
    output = folder/('experimental81-'+identity[:16]+'.mp4')
    record_path = output.with_suffix('.json')
    if output.exists() or record_path.exists():
        if not output.exists() or not record_path.exists():
            raise ValueError('Incomplete previous render; inspect before rerender')
        record = json.loads(record_path.read_text())
        if record.get('input_sha256') != identity or record['quality']['sha256'] != sha(output):
            raise ValueError('Existing render identity/hash mismatch')
        from experimental81.quality import Policy
        validate(output,policy=Policy(target_seconds=target_seconds))
        return record
    start = time.monotonic()
    inputs = []
    graph = []
    for number, shot in enumerate(shots):
        clip = clips[shot['source_index']]
        inputs.extend(['-ss',str(shot['start']),'-t',str(shot['duration']),'-i',clip['path']])
        from framing import full_frame_filter
        from photoreal_policy import approved_crop_id
        frame = full_frame_filter(clip['width'], clip['height'],source_sha256=approved_crop_id(clip.get('sha256')))
        graph.append(f'[{number}:v]'+frame+f',setpts=PTS-STARTPTS[v{number}]')
    graph.append(''.join(f'[v{i}]' for i in range(len(shots))) + f'concat=n={len(shots)}:v=1:a=0[sequence]')
    caption_filters = filters(folder, timings)
    # Disclosure prevents reference footage being mistaken for generated IA.
    label = folder/'origin-label.txt'
    presentation=manifest.get('presentation_label')
    if presentation is not None and (presentation!='CASASEMESFORÇO • FILMAGENS REAIS'
            or profile!='REFERENCE_ONLY' or any(c['kind']!='real' for c in clips)):
        raise ValueError('EXPLICIT_REAL_FOOTAGE_PRESENTATION_REQUIRED')
    label.write_text(presentation or ('CONTEÚDO GERADO POR IA' if profile == 'AI_ONLY' else
                     'ESTUDO • SEM PUBLICAÇÃO' if profile != 'REFERENCE_ONLY' else
                     'ESTUDO • FILMAGENS REAIS • 0 IA'))
    caption_filters.append(f'drawtext=textfile={label}:expansion=none:fontsize=25:fontcolor=white:box=1:boxcolor=black@0.6:x=132:y=260')
    temporary = output.with_name(output.stem+'.partial.mp4')
    try:
        # Concat uses a microsecond clock. Normalize again after concat and set
        # the encoder's CFR clock explicitly; 24000/1001 stock otherwise can
        # produce a nominal 30fps stream with a fractional average frame rate.
        graph.append('[sequence]fps=30,'+','.join(caption_filters)+'[final]')
        call(['ffmpeg','-v','error','-nostdin','-y','-filter_complex_threads','1',*inputs,'-i',str(audio),
              '-filter_complex',';'.join(graph),'-map','[final]','-map',f'{len(shots)}:a:0','-t',str(target_seconds),'-c:v','libx264',
              '-preset','veryfast','-crf','22','-maxrate','3M','-bufsize','6M','-threads','2','-pix_fmt','yuv420p',
              '-r','30','-fps_mode','cfr',
              '-c:a','aac','-b:a','128k','-ar','48000','-map_metadata','-1','-metadata:s:v:0','rotate=0','-movflags','+faststart',str(temporary)],240)
        from experimental81.quality import Policy
        quality = validate(temporary,policy=Policy(target_seconds=target_seconds))
        record = {'schema_version':1,'experimental_only':True,'publication_enabled':False,'approved':False,
            'input_sha256':identity,'profile':profile,'ai_seconds':target_seconds if profile == 'AI_ONLY' else PROFILES[profile][0],'real_seconds':PROFILES[profile][1],
            'video_path':str(output),'quality':quality,'sources':clips,'shots':shots,'narration':narration,
            'script':manifest.get('script'), 'render_seconds':round(time.monotonic()-start,3),
            'created_at':datetime.now(timezone.utc).isoformat(),
            'creative_quality':'UNREVIEWED; technical validation is not visual/editorial approval'}
        temporary.replace(output)
        write_srt(output.with_suffix('.srt'), timings)
        record_temp = record_path.with_suffix('.json.partial')
        record_temp.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
        record_temp.replace(record_path)
        return record
    finally:
        temporary.unlink(missing_ok=True)


def demo(folder):
    folder = Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=True)
    if (Path(__file__).parent/'fixtures/wan-C-631e17ed61f5a53a.mp4').exists():
        return reference_demo(folder)
    clips = fetch_demo_sources(folder/'sources')
    narration = synthesize(folder/'speech')
    manifest = {'experimental_only':True,'script':SCRIPT,'clips':clips,'narration':narration}
    (folder/'input-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    return compose(manifest,folder/'render')



def reference_demo(folder):
    """Honest contingency from three different existing licensed reference clips.

    Original renders are reused only as experimental inputs, never new stock.
    Crop removes this project's old text wrapper, not source watermarks.
    """
    folder = Path(folder).resolve(); folder.mkdir(parents=True, exist_ok=True)
    files = [('01_piso_opaco.mp4','9473227'),('02_pia_limpa.mp4','9472849'),('03_espelho_limpo.mp4','9462884')]
    clips = []
    for name, provider_id in files:
        source = AUTOMATION.parent/'public/rendered'/name
        target = folder/('reference-'+name)
        if not target.exists():
            call(['ffmpeg','-v','error','-y','-i',str(source),'-an','-vf','crop=630:1090:224:560',
                  '-c:v','libx264','-preset','veryfast','-crf','19','-threads','2','-pix_fmt','yuv420p',str(target)])
        clips.append({'path':str(target),'sha256':sha(target),'kind':'reference',
            'source_url':'https://www.pexels.com/video/'+provider_id+'/',
            'license_url':'https://www.pexels.com/license/',
            'origin_repository_file':str(source.relative_to(AUTOMATION.parent)),
            'origin_sha256':sha(source),'context':'Previously rendered licensed reference; not new footage or AI. Existing wrapper cropped.'})
    lines = [
        'Quer facilitar a faxina? Organize uma pequena tarefa por vez.',
        'Separe os materiais antes de começar a limpar cada ambiente.',
        'Use o produto indicado no rótulo para aquela superfície.',
        'Troque o lado do pano quando ele estiver sujo.',
        'Deixe o piso por último e guarde os materiais depois do uso.',
        'Faça uma área por vez, sem pressa. Salve para lembrar depois.'
    ]
    narration = synthesize(folder/'speech', lines)
    fixture = Path(__file__).parent/'fixtures/wan-C-631e17ed61f5a53a.mp4'
    profile = 'REFERENCE_ONLY'
    disclosure = 'REFERENCE_ONLY; reused licensed project footage; zero generated AI frames; not approved for publication'
    if fixture.exists():
        expected = '631e17ed61f5a53a2c07b248be01992ce9ff7704efdda2ecbf40498db0ee0239'
        if sha(fixture) != expected:
            raise ValueError('AI fixture hash mismatch')
        evidence_path = Path(__file__).parent/'evidence/wan-attempt-C.json'
        evidence = json.loads(evidence_path.read_text())
        if (evidence.get('visual_review') or {}).get('experimental_use_approved') is not True:
            raise ValueError('AI fixture lacks explicit experimental visual review')
        clips[1]['source_offset'] = 5
        clips.append({'path':str(fixture.resolve()),'sha256':expected,'kind':'ai',
            'model':'Wan-AI/Wan2.2-I2V-A14B-Diffusers + Lightx2v LoRA',
            'generation_evidence':'automation/experimental81/evidence/wan-attempt-C.json',
            'visual_review_passed':True,'professional_quality':False,
            'source_url':'https://huggingface.co/spaces/zerogpu-aoti/wan2-2-fp8da-aoti-faster',
            'license_url':'https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B-Diffusers',
            'license_status':'derivative_review_pending'})
        profile = 'C'
        disclosure = 'C:5seconds real AI+25seconds reused licensed reference footage; experimental only, derivative commercial clearance pending'
    manifest = {'experimental_only':True,'script':lines,'clips':clips,'narration':narration,'disclosure':disclosure}
    (folder/'input-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    return compose(manifest, folder/'render', profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--manifest',type=Path)
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--reference-demo',action='store_true')
    parser.add_argument('--profile',default='auto',choices=['auto',*PROFILES])
    args = parser.parse_args()
    if sum([bool(args.manifest), args.demo, args.reference_demo]) != 1:
        parser.error('Choose exactly one of --manifest, --demo or --reference-demo')
    result = reference_demo(args.output) if args.reference_demo else demo(args.output) if args.demo else compose(json.loads(args.manifest.read_text()),args.output,args.profile)
    print(json.dumps({key:result[key] for key in ('video_path','profile','ai_seconds','quality','render_seconds')},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
