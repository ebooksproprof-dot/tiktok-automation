"""Official Pixabay and Commons adapters. All outputs require visual review."""
import html
import json
import re
import time
from urllib.parse import urlencode, urlsplit

from media_acquisition import AcquisitionError, request, safe_url, MIN_SCENE_SECONDS, MAX_SCENE_SECONDS
from media_rights import COMMONS_LICENSES


def plain(value):
    return ' '.join(html.unescape(re.sub('<[^>]*>', ' ', str(value))).split())[:2000]


def contextual(text, words):
    tokens = set(re.findall(r'[a-z]+', plain(text).lower()))
    return set(words).issubset(tokens)


def vertical(width, height):
    return width >= 1080 and height >= 1920 and .5 <= width / height <= .6


def crop_capable(width, height):
    # Final 9:16 crop must contain at least 1080x1920 native pixels.
    # Landscape sources require explicit visual framing review, never approval here.
    return width >= 1080 and height >= 1920 and .5 <= width / height <= 2.0


def native_full_frame(width, height):
    # Existing preserve_full compositor fits this into <=1080x720 without
    # enlarging the foreground. Never pass HD as a native 1080x1920 crop.
    return width >= 1920 and height >= 1080 and 1.5 <= width/height <= 2.0


class CachedProvider:
    def __init__(self, cache, now=None):
        self.cache = cache
        self.now = time.time() if now is None else now
        self.requests = 0
        self.last_response_source = None

    def json(self, cache_key, url):
        key = self.name + ':' + cache_key
        cached = self.cache.get(key)
        if cached and 0 <= self.now - cached['at'] < 86400:
            self.last_response_source = 'cache'
            return cached['data']
        if self.requests >= 4:
            raise AcquisitionError('PROVIDER_REQUEST_BUDGET_REACHED')
        self.requests += 1
        with request(url) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise AcquisitionError('API_RESPONSE_TOO_LARGE')
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or 'error' in data:
                raise ValueError()
        except (ValueError, TypeError):
            raise AcquisitionError('API_RESPONSE_INVALID') from None
        # No request URL or key is persisted; only successful response data.
        self.last_response_source = 'live_api'
        self.cache[key] = dict(at=self.now, data=data)
        return data


class PixabayProvider(CachedProvider):
    name = 'pixabay'

    def __init__(self, key, cache, now=None):
        super().__init__(cache, now)
        if not key:
            raise AcquisitionError('PIXABAY_API_KEY_MISSING')
        self.key = key

    def search(self, category, query, words):
        full_frame = getattr(self, 'allow_full_frame', False)
        order=getattr(self,'order','popular')
        if order not in ('popular','latest'):raise AcquisitionError('PROVIDER_ORDER_NOT_SUPPORTED')
        base = query+('|native-full-v1' if full_frame else '')
        if order!='popular':base+='|order='+order
        # Advance only when the preceding small page has been reviewed/used.
        # At most one page per query/run, three pages total, same API budget.
        page = 1
        known = getattr(self, 'known_urls', None)
        if known is not None:
            from visual_library import source_identity
            known_ids = {source_identity(url) for url in known}
            # Walk cached exhausted pages, including pages with zero relevant
            # hits. Do not issue a crawl: only the selected next page uses HTTP.
            for number in range(1, 34):  # Pixabay exposes at most 500 hits.
                key = self.name+':'+base+('' if number == 1 else '|page='+str(number))
                prior = self.cache.get(key, {}).get('data', {})
                hits = prior.get('hits', [])
                if not hits or int(prior.get('totalHits', 0)) <= number*15:
                    break
                relevant = [h for h in hits if contextual(h.get('tags', ''), words)
                            and MIN_SCENE_SECONDS <= float(h.get('duration', 0)) <= MAX_SCENE_SECONDS
                            and any(crop_capable(f.get('width', 0), f.get('height', 0))
                                    or full_frame and native_full_frame(f.get('width', 0), f.get('height', 0))
                                    for f in h.get('videos', {}).values())]
                if full_frame:
                    from semantic_review import nominate
                    relevant = [h for h in relevant if nominate({'selection_reason': h.get('tags', '')})]
                else:
                    relevant = hits  # Preserve manual-discovery page semantics.
                if any(not any(source_identity(f.get('url', '')) in known_ids
                               for f in hit.get('videos', {}).values()) for hit in relevant):
                    break
                page = number+1
        params = dict(key=self.key, q=query[:100], video_type='film', safesearch='true',
                      min_width=1080, min_height=1080 if full_frame else 1920, per_page=15, page=page)
        if order!='popular':params['order']=order
        cache_key = base+('' if page == 1 else '|page='+str(page))
        data = self.json(cache_key, 'https://pixabay.com/api/videos/?' + urlencode(params))
        self.last_diagnostics = {'page': page, 'raw_hits': len(data.get('hits', [])),
                                 'total_hits': data.get('totalHits', 0),
                                 'context_rejected': 0, 'duration_rejected': 0, 'geometry_or_origin_rejected': 0,
                                 'incompatible_style_rejected': 0}
        result = []
        for hit in data.get('hits', [])[:15]:
            try:
                if re.search(r'\b(cartoon|animation|illustration|vector|slideshow|ai generated|3d render(?:ing)?)\b',plain(hit['tags']),re.I):
                    self.last_diagnostics['incompatible_style_rejected'] += 1
                    continue
                if not contextual(hit['tags'], words):
                    self.last_diagnostics['context_rejected'] += 1
                    continue
                if not MIN_SCENE_SECONDS <= float(hit['duration']) <= MAX_SCENE_SECONDS:
                    self.last_diagnostics['duration_rejected'] += 1
                    continue
                page = hit['pageURL']
                if not safe_url(page, 'pixabay.com') or not hit['user'].strip():
                    continue
                files = [f for f in hit['videos'].values()
                         if (crop_capable(f['width'], f['height'])
                             or full_frame and native_full_frame(f['width'], f['height']))
                         and safe_url(f['url'], 'cdn.pixabay.com')
                         and f['url'].endswith('.mp4') and 0 < f.get('size', 0) <= 250*1024*1024]
                if not files:
                    self.last_diagnostics['geometry_or_origin_rejected'] += 1
                    continue
                file = min(files, key=lambda f: (not crop_capable(f['width'], f['height']), f['width']*f['height']))
                result.append(dict(provider=self.name, provider_id=str(int(hit['id'])),
                    url=file['url'], source_page=page, author=plain(hit['user']),
                    license='Pixabay Content License', license_url='https://pixabay.com/service/license-summary/',
                    attribution=f"Video: {plain(hit['user'])} / Pixabay — {page}",
                    category=category, query=query, selection_reason='Provider tags: ' + plain(hit['tags']),
                    requires_crop_review=not vertical(file['width'], file['height']),
                    frame_mode='reviewed_portrait' if crop_capable(file['width'], file['height']) else 'preserve_full',
                    semantic_verified=False, editorial_approved=False, status='pending_visual_review'))
            except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError):
                continue
        return result


# Explicit allowlist; ShareAlike/NC/ND/custom/unknown terms need a separate workflow.
def commons_record(page, category, query, words, allow_full_frame=False):
    try:
        info = page['imageinfo'][0]
        meta = info['extmetadata']
        value = lambda key: plain(meta.get(key, {}).get('value', ''))
        license_url = value('LicenseUrl')
        if license_url.startswith('http://creativecommons.org/'):
            license_url = 'https://' + license_url[len('http://'):]
        license_url = license_url.rstrip('/') + '/'
        author = value('Artist')
        if license_url not in COMMONS_LICENSES or not author or value('Restrictions'):
            return None
        context = page['title'] + ' ' + value('ImageDescription')
        if not contextual(context, words) or not (vertical(info['width'], info['height'])
                or allow_full_frame and native_full_frame(info['width'], info['height'])):
            return None
        if info['mime'] not in ('video/webm', 'video/ogg', 'video/mp4'):
            return None
        if not 0 < info['size'] <= 250*1024*1024:
            return None
        if not safe_url(info['url'], 'upload.wikimedia.org'):
            return None
        source = info['descriptionurl']
        if not safe_url(source, 'commons.wikimedia.org'):
            return None
        license_name = COMMONS_LICENSES[license_url]
        return dict(provider='wikimedia', provider_id=str(int(page['pageid'])),
            url=info['url'], source_page=source, author=author,
            title=plain(page['title']), license=license_name, license_url=license_url,
            attribution=f"{plain(page['title'])} — {author}; {license_name} ({license_url}); {source}",
            attribution_required=license_name != 'CC0 1.0',
            frame_mode='reviewed_portrait' if vertical(info['width'], info['height']) else 'preserve_full',
            changes_notice='Adapted: vertical framing, cuts, narration and captions.',
            category=category, query=query, selection_reason='Title/description: ' + plain(context),
            semantic_verified=False, editorial_approved=False, status='pending_visual_review')
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError):
        return None


class WikimediaProvider(CachedProvider):
    name = 'wikimedia'

    def search(self, category, query, words):
        params = dict(action='query', format='json', generator='search',
            gsrsearch=' '.join(words) + ' filetype:video', gsrnamespace=6, gsrlimit=5,
            prop='imageinfo', iiprop='url|size|mime|extmetadata',
            iiextmetadatalanguage='en', maxlag=5)
        data = self.json('keywords:' + ','.join(words), 'https://commons.wikimedia.org/w/api.php?' + urlencode(params))
        records = [commons_record(p, category, query, words, getattr(self, 'allow_full_frame', False))
                   for p in data.get('query', {}).get('pages', {}).values()]
        return [record for record in records if record]


def credits(records):
    """Required credit text travels with every review artifact and future promotion."""
    return '\n\n'.join(r['attribution'] + '\n' + r['license_url'] + '\n' +
                       r.get('changes_notice', 'Adapted: framing, cuts, narration and captions.')
                       for r in records) + '\n'
