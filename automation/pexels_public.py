"""Bounded intake from an explicitly chosen public Pexels video page.

Reads the metadata served with the free-download page; never calls a private
API, supplies credentials, bypasses a denial, or treats platform moderation as
this project's editorial approval. Recommendations on a page are not its asset.
"""
import datetime as dt
import hashlib
import html
import json
import re
from urllib.parse import urlsplit


def medium(page,source_page):
    url=urlsplit(source_page)
    ident=re.search(r'(\d+)/$',url.path)
    if url.scheme!='https' or url.netloc!='www.pexels.com' or not url.path.startswith('/video/') or url.query or url.fragment or not ident:
        raise ValueError('PEXELS_PUBLIC_VIDEO_PAGE_REQUIRED')
    match=re.search(rb'<script[^>]*id=[\"\']__NEXT_DATA__[\"\'][^>]*>(.*?)</script>',page,re.S)
    if not match:raise ValueError('PEXELS_PUBLIC_METADATA_SCHEMA_CHANGED')
    item=json.loads(match.group(1))['props']['pageProps']['medium']
    data=item['attributes']
    if (str(item.get('id'))!=ident.group(1) or item.get('type')!='video'
            or str(data.get('id'))!=ident.group(1) or data.get('license')!='Pexels'
            or data.get('published') is not True or data.get('status')!='approved'
            or data.get('video',{}).get('video_provider')!='self_hosted'):
        raise ValueError('PEXELS_PUBLIC_ASSET_ID_OR_LICENSE_MISMATCH')
    return data


def author(data):
    user=data.get('user',{})
    result=' '.join((str(user.get('first_name',''))+' '+str(user.get('last_name',''))).split())
    if not result:raise ValueError('PEXELS_PUBLIC_AUTHOR_REQUIRED')
    return result


def record(page,source_page):
    data=medium(page,source_page)
    files=[]
    for item in data['video']['video_files']:
        u=urlsplit(item.get('link',''))
        if (u.scheme=='https' and u.netloc=='videos.pexels.com' and not u.query and not u.fragment
                and u.path.endswith('.mp4') and item.get('file_type')=='video/mp4'
                and item.get('width',0)>=1080 and item.get('height',0)>=1920
                and .5<=item['width']/item['height']<=.6):files.append(item)
    if not files:raise ValueError('PEXELS_NO_NATIVE_REVIEWABLE_FILE')
    selected=max(files,key=lambda x:x['width']*x['height'])
    return {'provider':'pexels','provider_id':str(data['id']),'url':selected['link'],
        'source_page':source_page,'author':author(data),'title':data['title'],
        'license_url':'https://www.pexels.com/license/','license':'Pexels License',
        'declared_width':selected['width'],'declared_height':selected['height'],
        'selection_reason':'Public video page: '+data.get('description',data['title']),
        'acquisition_mode':'explicit_public_download_review','frame_mode':'reviewed_portrait',
        'requires_crop_review':True,'source_page_sha256':hashlib.sha256(page).hexdigest(),
        'editorial_approved':False,'semantic_verified':False,'status':'pending_visual_review'}


def verify(record,fetcher):
    page=fetcher(record['source_page']);data=medium(page,record['source_page'])
    if (str(data['id'])!=record['provider_id'] or author(data)!=record['author']
            or record['url'] not in [x.get('link') for x in data['video']['video_files']]):
        raise ValueError('PEXELS_PUBLIC_FILE_OR_AUTHOR_MISMATCH')
    license_body=fetcher('https://www.pexels.com/license/')
    text=' '.join(html.unescape(re.sub('<[^>]+>',' ',license_body.decode(errors='replace'))).split())
    if ('All photos and videos on Pexels are free to use' not in text or 'You can modify' not in text
            or 'endorsement' not in text):raise ValueError('CURRENT_PEXELS_LICENSE_NOT_CONFIRMED')
    return {'source_sha256':record['sha256'],'source_url':record['url'],'source_page':record['source_page'],
        'author':record['author'],'license_url':record['license_url'],
        'page_sha256':hashlib.sha256(page).hexdigest(),'terms_sha256':hashlib.sha256(license_body).hexdigest(),
        'binding_terms':'https://www.pexels.com/license/','commercial_use':True,
        'reviewed_at':dt.datetime.now(dt.timezone.utc).isoformat(),
        'verification_method':'official_public_video_page_exact_asset_and_current_Pexels_license',
        'use_scope':'edited educational video with narration; no endorsement or standalone stock redistribution'}
