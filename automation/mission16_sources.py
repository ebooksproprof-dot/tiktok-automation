"""Bounded official footage intake using the existing acquisition and rights code.

Only metadata and annotated review sheets leave the runner. API credentials are
never persisted. A 401/403/429 stops that source; no alternate identity or proxy.
"""
import json
import os
import re
from pathlib import Path
import subprocess
import time
from media_acquisition import download_and_measure,AcquisitionError,save_json
from media_providers import PixabayProvider,WikimediaProvider
from visual_library import history,source_identity

QUERIES=[('copos','washing glass',['glass','kitchen']),('copos','dish drying rack',['dish','rack']),
         ('copos','kitchen glasses cabinet',['glasses','kitchen']),('copos','washing dishes',['dishes','washing'])]
TOPIC_QUERIES={'cups':QUERIES,'cloths':[
    ('panos','cleaning kitchen counter',['kitchen','cleaning']),
    ('panos','microfiber cloth',['cloth']),
    ('panos','wiping table',['table']),
    ('toalhas','folding towels',['towels'])]}


def run(folder,topic='cups',order='popular'):
    if topic not in TOPIC_QUERIES or order not in ('popular','latest'):raise ValueError('BOUNDED_REVIEW_TOPIC_REQUIRED')
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    cache_path=Path('automation/media_search_cache.json')
    cache=json.loads(cache_path.read_text()) if cache_path.exists() else {}
    manifest={'status':'SOURCE_INTAKE_PENDING','topic':topic,'order':order,'providers':{},'candidates':[],
        'downloaded':[],'failures':[],'publication_approved':False}
    previous=history(json.loads(Path('automation/queue.json').read_text()),json.loads(Path('automation/state.json').read_text()))
    previous.append(json.loads(Path('automation/visual_history.json').read_text()))
    providers=[]
    if os.getenv('PIXABAY_API_KEY'):providers.append(PixabayProvider(os.environ['PIXABAY_API_KEY'],cache))
    else:manifest['providers']['pixabay']={'status':'API_KEY_UNAVAILABLE'}
    providers.append(WikimediaProvider(cache))
    for provider in providers:
        if provider.name=='pixabay':provider.order=order
        provider.allow_full_frame=True
        provider.known_urls={r['source_id'] for p in previous for r in p.get('visual_sources',[])}
        count=0
        for category,query,words in TOPIC_QUERIES[topic][:4 if provider.name=='pixabay' else 2]:
            try:
                records=provider.search(category,query,words);count+=1
                manifest['candidates'].extend(records)
            except AcquisitionError as exc:
                manifest['failures'].append({'provider':provider.name,'stage':'official_api','code':str(exc),'http_status':exc.http_status})
                if exc.http_status in (401,403,429):break
        manifest['providers'][provider.name]={'official_queries_completed':count,'http_requests':provider.requests}
    # Save before downloads; partial progress remains reviewable after any failure.
    save_json(folder/'manifest.json',manifest)
    seen=set()
    for record in manifest['candidates']:
        if len(seen)>=8:break
        key=source_identity(record['url'])
        if key in seen:continue
        seen.add(key)
        try:
            measured=download_and_measure(record,folder,previous)
            from media_acquisition import media_name
            path=folder/media_name(measured)
            measured['rights_status']='PENDING_VERIFICATION'
            manifest['downloaded'].append(measured)
            # Preserve exact source rights using the existing license validator.
            from source_license import verify
            try:
                measured['rights_evidence']=verify(measured)
                measured['rights_status']='COMMERCIAL_RIGHTS_VERIFIED'
            except Exception as exc:
                manifest['failures'].append({'provider':record['provider'],'provider_id':record['provider_id'],
                    'stage':'rights_verification','error_type':type(exc).__name__,'code':'COMMERCIAL_RIGHTS_NOT_VERIFIED'})
            from PIL import Image,ImageDraw,ImageFont
            sheet=Image.new('RGB',(1200,760),'#162527');draw=ImageDraw.Draw(sheet)
            font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',18)
            draw.text((12,8),record['provider']+':'+record['provider_id']+' | '+record['selection_reason'][:105],font=font,fill='white')
            draw.text((12,34),str(measured['width'])+'x'+str(measured['height'])+' native | crop REVIEW ONLY | '+record['author'][:65],font=font,fill='white')
            for i,fraction in enumerate((.12,.37,.62,.87)):
                image=folder/(media_name(record)+f'-{i}.jpg')
                subprocess.run(['ffmpeg','-v','error','-y','-ss',str(measured['duration']*fraction),'-i',str(path),'-frames:v','1',
                    '-vf','scale=300:534:force_original_aspect_ratio=increase,crop=300:534',str(image)],check=True,timeout=45)
                sheet.paste(Image.open(image),(300*i,78))
            draw.text((12,640),record['license_url'],font=font,fill='white')
            draw.text((12,668),record['source_page'],font=font,fill='white')
            draw.text((12,696),'PENDING NARRATIVE / PHYSICAL / CROP REVIEW. NO PUBLICATION APPROVAL.',font=font,fill='white')
            sheet.save(folder/(record['provider']+'-'+record['provider_id']+'-review.jpg'),quality=92)
        except Exception as exc:
            code=str(exc).split(':',1)[0]
            if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',code):code='REVIEW_NOT_COMPLETED'
            manifest['failures'].append({'provider':record['provider'],'provider_id':record['provider_id'],'stage':'download_or_rights_review',
                'error_type':type(exc).__name__,'code':code,
                'http_status':getattr(exc,'http_status',getattr(exc,'code',None))})
        save_json(folder/'manifest.json',manifest)
    manifest['status']='GENERATION_COMPLETED_AWAITING_REVIEW' if manifest['downloaded'] else 'NO_REVIEWABLE_FOOTAGE_OBTAINED'
    save_json(folder/'manifest.json',manifest)
    print(json.dumps({'status':manifest['status'],'candidates':len(manifest['candidates']),'downloaded':len(manifest['downloaded']),'failures':len(manifest['failures'])}))


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--topic',choices=list(TOPIC_QUERIES),default='cups')
    p.add_argument('--order',choices=['popular','latest'],default='popular');a=p.parse_args()
    run('tmp/mission16/sources',topic=a.topic,order=a.order)
