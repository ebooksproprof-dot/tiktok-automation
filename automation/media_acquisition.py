"""Bounded official-API discovery. Inbox is NOT an editorial approval or publish queue."""
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

from visual_library import fingerprint, check_sources, history, preflight

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 250 * 1024 * 1024
# Source clips may be combined; the completed MP4 still requires 15–28 seconds.
MIN_SCENE_SECONDS = 5.0
MAX_SCENE_SECONDS = 300.0
TOPICS = [
    ('gavetas', 'organizing drawers', ['drawer']),
    ('cozinha', 'washing dishes sponge', ['sponge']),
    ('livros', 'arranging books shelves', ['books']),
    ('banheiro', 'organizing bathroom storage', ['bathroom']),
    ('roupas', 'folding clothes laundry', ['clothes']),
    ('utensilios', 'kitchen utensils drawer', ['kitchen', 'utensils']),
    ('sapatos', 'organizing shoes rack', ['shoes']),
    ('mesa', 'cleaning table cloth', ['table', 'cleaning']),
    ('toalhas', 'folding towels bathroom', ['towels']),
    ('potes', 'food storage containers kitchen', ['containers']),
    ('vassoura', 'sweeping floor broom', ['broom']),
    ('escrivaninha', 'organizing desk stationery', ['desk']),
    ('cabides', 'clothes hangers wardrobe', ['hangers']),
    ('louca', 'washing dishes kitchen sink', ['dishes']),
    ('estante', 'books shelf organizing', ['books', 'shelf']),
    ('panos', 'microfiber cloth cleaning', ['cloth', 'cleaning']),
    ('cama', 'making bed bedroom', ['bed']),
    ('cestos', 'laundry basket clothes', ['basket', 'laundry']),
    ('talheres', 'cutlery kitchen drawer', ['cutlery']),
    ('plantas', 'indoor plant pot tray', ['plant', 'pot']),
    ('pia', 'kitchen sink faucet', ['kitchen', 'faucet']),
    ('lixeira', 'kitchen trash bin', ['trash']),
    ('prateleira', 'organizing storage shelf', ['storage', 'shelf']),
    ('janelas', 'window cleaning cloth', ['window', 'cleaning']),
]
QUERIES_PER_PROVIDER = 4
# Narrow action queries for the authorized CPU review pipeline. The legacy
# manual discovery bank stays available; tags still never grant approval.
HOUSEHOLD_TOPICS = [
    ('ferro', 'ironing', ['ironing']),
    ('louca', 'washing dishes', ['washing', 'dishes']),
    ('cabides', 'clothes hangers', ['hangers']),
    ('janelas', 'cleaning window', ['cleaning', 'window']),
    ('livros', 'books shelf', ['books', 'shelf']),
    ('maos', 'handwashing', ['handwashing']),
    ('panos', 'wiping', ['wiping']),
    ('roupas', 'folding clothes', ['folding', 'clothes']),
    ('tarefas', 'housework', ['housework']),
    ('limpeza', 'cleaning', ['cleaning']),
    ('armario', 'wardrobe', ['wardrobe']),
    ('vassoura2', 'sweeping floor', ['sweeping', 'floor']),
    ('estante', 'bookshelf', ['bookshelf']),
    ('maos2', 'washing hands soap', ['hands', 'soap']),
    ('mesa', 'cleaning table', ['cleaning', 'table']),
    ('roupas2', 'laundry folding', ['laundry', 'folding']),
    ('ferro3', 'ironing clothes', ['ironing', 'clothes']),
    ('louca3', 'dishwashing', ['dishwashing']),
    ('armario2', 'closet clothes', ['closet', 'clothes']),
    ('cozinha', 'cleaning kitchen', ['cleaning', 'kitchen']),
    ('livros2', 'library books', ['library', 'books']),
    ('maos3', 'hand washing', ['hand', 'washing']),
    ('panos3', 'microfiber', ['microfiber']),
    ('roupas3', 'clothes folding', ['clothes', 'folding']),
]


# Compose noun/action variations within supported household contexts. Tags only
# nominate footage: exact rights, source fingerprints and visual review still gate it.
DISCOVERY_CONTEXTS = {
    'limpeza': ('cleaning wiping', ('cloth', 'sponge', 'countertop', 'table', 'floor', 'window', 'mirror')),
    'armario': ('organizing storage', ('closet', 'wardrobe', 'hangers', 'clothes', 'drawers')),
    'cozinha': ('washing cleaning', ('dishes', 'plates', 'cutlery', 'sink', 'utensils')),
    'lavanderia': ('washing drying', ('laundry', 'washing machine', 'clothesline', 'clothes')),
    'banheiro': ('cleaning washing', ('bathroom', 'washbasin', 'soap', 'hands')),
    'utensilios': ('washing organizing', ('spoons', 'utensils', 'dishwasher', 'plates')),
    'manutencao': ('cleaning wiping', ('drain', 'faucet', 'filter', 'shelf')),
    'organizacao': ('organizing arranging', ('books', 'shelves', 'towels', 'basket')),
}


def discovery_bank():
    result = list(HOUSEHOLD_TOPICS)
    seen = {query for _, query, _ in result}
    groups = []
    for category, (actions, objects) in DISCOVERY_CONTEXTS.items():
        group = []
        for obj in objects:
            for query in (obj, *(action+' '+obj for action in actions.split())):
                if query not in seen:
                    seen.add(query)
                    group.append((category, query, obj.split()))
        groups.append(group)
    # Round-robin themes so unexplored terms cannot spend days in one category.
    from itertools import zip_longest
    for row in zip_longest(*groups):
        result.extend(topic for topic in row if topic is not None)
    return result


def discovery_topics(now, cache, editorial_ids=None):
    bank = discovery_bank()
    if editorial_ids is not None:
        from editorial_topics import BY_ID
        desired = {w for key in editorial_ids for w in BY_ID[key]['visual_terms']}
        # Do not spend bounded API calls on exhausted editorial families.
        relevant = [topic for topic in bank if set(topic[1].split()) & desired
                    and not set(topic[1].split()) & {'handwashing','hands','hand'}]
        bank = relevant or bank
    rotation = (int(now//43200)*QUERIES_PER_PROVIDER) % len(bank)
    rotated = bank[rotation:]+bank[:rotation]
    def last_search(topic):
        query = topic[1]
        return max((entry.get('at', 0) for key, entry in cache.items()
                    if key == query or key.startswith('pixabay:'+query+'|')
                    or key == 'pixabay:'+query), default=0)
    # Unexplored variations precede exhausted searches. Successful API cache is
    # retained; repeated runs reuse responses for 24h instead of resetting budget.
    return sorted(rotated, key=last_search)[:QUERIES_PER_PROVIDER]


def daily_topics(now):
    """Four stable queries per UTC day; retries do not expand API exploration.

    Rotate across the whole finite bank instead of merely reordering the same
    four searches. No pagination crawl, cache eviction or counter reset.
    """
    bank = HOUSEHOLD_TOPICS if os.getenv('AUTONOMOUS_HOUSEHOLD_DISCOVERY') == 'true' else TOPICS
    period = 43200 if bank is HOUSEHOLD_TOPICS else 86400
    offset = (int(now // period) * QUERIES_PER_PROVIDER) % len(bank)
    return [bank[(offset + i) % len(bank)]
            for i in range(min(QUERIES_PER_PROVIDER, len(bank)))]


class AcquisitionError(Exception):
    """Only fixed, credential-free error codes cross the network boundary."""
    def __init__(self, code, http_status=None):
        super().__init__(code)
        self.http_status=http_status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AcquisitionError('REDIRECT_REJECTED')


def safe_url(url, host):
    p = urllib.parse.urlsplit(url)
    return (p.scheme == 'https' and p.netloc == host and not p.query
            and not p.fragment and not p.username)


def request(url, key=None):
    headers = {'User-Agent': 'CasaSemEsforco/3.1 (https://github.com/ebooksproprof-dot/tiktok-automation)'}
    if key:
        headers['Authorization'] = key
    try:
        return urllib.request.build_opener(NoRedirect()).open(
            urllib.request.Request(url, headers=headers), timeout=45)
    except urllib.error.HTTPError as error:
        code = ('PROVIDER_AUTH_REJECTED' if error.code in (401, 403) else
                'PROVIDER_RATE_LIMITED' if error.code == 429 else
                'PROVIDER_SERVER_ERROR' if error.code >= 500 else 'PROVIDER_REQUEST_FAILED')
        raise AcquisitionError(code,http_status=error.code) from None
    except AcquisitionError:
        raise
    except Exception:
        raise AcquisitionError('PROVIDER_REQUEST_FAILED') from None


class PexelsProvider:
    name = 'pexels'

    def __init__(self, key, cache, now=None):
        if not key:
            raise AcquisitionError('PEXELS_API_KEY_MISSING')
        self.key, self.cache = key, cache
        self.now = time.time() if now is None else now
        self.requests = 0
        self.last_response_source = None

    def search(self, query):
        cached = self.cache.get(query)
        if cached and 0 <= self.now - cached['at'] < 86400:
            self.last_response_source = 'cache'
            return cached['videos']
        if self.requests >= QUERIES_PER_PROVIDER:
            raise AcquisitionError('PROVIDER_REQUEST_BUDGET_REACHED')
        self.requests += 1
        url = 'https://api.pexels.com/v1/videos/search?' + urllib.parse.urlencode(
            dict(query=query, orientation='portrait', per_page=15, page=1))
        with request(url, self.key) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise AcquisitionError('API_RESPONSE_TOO_LARGE')
        try:
            videos = json.loads(raw)['videos']
            # Persist only fields used by the selector; never request headers/key.
            videos = [{k: v.get(k) for k in ('id', 'url', 'user', 'duration', 'video_files')}
                      for v in videos[:15]]
        except (ValueError, KeyError, TypeError):
            raise AcquisitionError('API_RESPONSE_INVALID') from None
        self.cache[query] = dict(at=self.now, videos=videos)
        self.last_response_source = 'live_api'
        return videos


def candidates(videos, category, query, required_words):
    result = []
    for video in videos:
        try:
            page = video['url']
            words = set(re.findall(r'[a-z]+', urllib.parse.urlsplit(page).path.lower()))
            if not safe_url(page, 'www.pexels.com') or not page.startswith('https://www.pexels.com/video/'):
                continue
            if (not set(required_words).issubset(words) or
                not MIN_SCENE_SECONDS <= float(video['duration']) <= MAX_SCENE_SECONDS):
                continue
            author = video['user']['name']
            if not isinstance(author, str) or not author.strip():
                continue
            files = [f for f in video['video_files']
                     if f['file_type'] == 'video/mp4' and f['width'] >= 1080
                     and f['height'] >= 1920 and .5 <= f['width']/f['height'] <= .6
                     and safe_url(f['link'], 'videos.pexels.com')
                     and f['link'].endswith('.mp4')]
            if not files:
                continue
            selected = min(files, key=lambda f: f['width'] * f['height'])
            result.append(dict(provider='pexels', provider_id=str(int(video['id'])),
                url=selected['link'], source_page=page, author=author,
                license_url='https://www.pexels.com/license/',
                attribution=f'Video: {author} / Pexels — {page}',
                category=category, query=query,
                # The whole public page slug gives semantic nomination real context.
                selection_reason='Source-page keywords: ' + ', '.join(
                    re.findall(r'[a-z]+', urllib.parse.urlsplit(page).path.lower().replace('/video/', ' '))),
                semantic_verified=False, editorial_approved=False,
                status='pending_visual_review'))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    return result


MEDIA_HOSTS = {'pexels': 'videos.pexels.com', 'pixabay': 'cdn.pixabay.com',
               'wikimedia': 'upload.wikimedia.org'}


def media_allowed(record):
    host = MEDIA_HOSTS.get(record.get('provider'))
    return bool(host and safe_url(record['url'], host))


def media_name(record):
    suffix = Path(urllib.parse.urlsplit(record['url']).path).suffix.lower()
    if suffix not in ('.mp4', '.webm', '.ogv', '.ogg'):
        raise AcquisitionError('MEDIA_EXTENSION_REJECTED')
    return record['provider'] + '-' + str(int(record['provider_id'])) + suffix


def prepare_review_artifact(record, source, destination):
    """Bound artifact storage; original bytes remain recoverable by URL + SHA."""
    destination.mkdir(parents=True, exist_ok=True)
    if source.stat().st_size <= 8 * 1024 * 1024:
        shutil.copyfile(source, destination/source.name)
    else:
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-t', '10',
                        '-vf', 'fps=0.6,scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2:color=0x202020,tile=3x2', '-frames:v', '1',
                        str(destination/(source.stem + '-first-10s.jpg'))], check=True, timeout=90)
    save_json(destination/(source.stem + '.json'), record)


def download_and_measure(record, folder, previous):
    if not media_allowed(record):
        raise AcquisitionError('MEDIA_ORIGIN_REJECTED')
    destination = folder / media_name(record)
    temporary = destination.with_suffix('.part')
    try:
        with request(record['url']) as response, temporary.open('wb') as output:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise AcquisitionError('MEDIA_TOO_LARGE')
                output.write(chunk)
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error',
            '-show_streams', '-show_format', '-of', 'json', str(temporary)], timeout=30))
        stream = next(s for s in probe['streams'] if s['codec_type'] == 'video')
        w, h = int(stream['width']), int(stream['height'])
        duration = float(probe['format']['duration'])
        max_ratio = 2.0 if record.get('provider') == 'pixabay' else .6
        full_frame = record.get('provider') in ('pixabay', 'wikimedia') and record.get('frame_mode') == 'preserve_full'
        if full_frame:
            from media_providers import native_full_frame
            geometry_ok = native_full_frame(w, h)
        else:
            geometry_ok = w >= 1080 and h >= 1920 and .5 <= w/h <= max_ratio
        if not geometry_ok or not MIN_SCENE_SECONDS <= duration <= MAX_SCENE_SECONDS:
            raise AcquisitionError('MEDIA_TECHNICAL_REJECTED')
        evidence = fingerprint(temporary, record['url'])
        check_sources([evidence], previous)
        temporary.replace(destination)
        return dict(record, **evidence, width=w, height=h, duration=duration,
                    bytes=total, acquired_at=int(time.time()))
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def recover(provider_id):
    """Re-download an inbox asset for review, requiring its original byte digest."""
    inbox = read_json(ROOT/'media_inbox.json', {'items': []})
    provider, provider_id = provider_id.split(':', 1) if ':' in provider_id else ('pexels', provider_id)
    matches = [r for r in inbox['items'] if r['provider'] == provider
               and r['provider_id'] == provider_id]
    if len(matches) != 1:
        raise AcquisitionError('INBOX_ID_NOT_UNIQUE')
    record = matches[0]
    if not media_allowed(record):
        raise AcquisitionError('MEDIA_ORIGIN_REJECTED')
    folder = ROOT.parent/'tmp'/'media-inbox'
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder/media_name(record)
    temporary = destination.with_suffix('.part')
    digest, total = hashlib.sha256(), 0
    try:
        with request(record['url']) as response, temporary.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise AcquisitionError('MEDIA_TOO_LARGE')
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != record['sha256']:
            raise AcquisitionError('RECOVERY_SHA_MISMATCH')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    from media_providers import credits
    # Recover attribution together with the exact media bytes after artifact expiry.
    if record.get('attribution') and record.get('license_url'):
        destination.with_suffix('.credits.txt').write_text(credits([record]))
    print('RECOVERED_FOR_REVIEW; EDITORIAL_APPROVED=0')


def run():
    from media_providers import PixabayProvider, WikimediaProvider, credits
    cache_path, inbox_path = ROOT/'media_search_cache.json', ROOT/'media_inbox.json'
    cache = read_json(cache_path, {})
    inbox = read_json(inbox_path, {'items': []})
    now = int(time.time())
    rejected = {key: until for key, until in inbox.get('rejected_until', {}).items()
                if until > now}
    inbox['rejected_until'] = rejected
    automatic = os.getenv('AUTONOMOUS_HOUSEHOLD_DISCOVERY') == 'true'
    if automatic:
        from autonomous_production import stock_status
        import datetime as dt
        status = stock_status(read_json(ROOT/'queue.json', {'posts': []}),
                              read_json(ROOT/'state.json', {'posts': {}}), dt.datetime.now(dt.timezone.utc))
        if not status['refill_needed']:
            print('STOCK_TARGET_RESERVED; ACQUISITION_NOT_NEEDED')
            return
        ledger = read_json(ROOT/'production_state.json', {'candidates': {}})
        for item in inbox['items']:
            reviewed = ledger.get('candidates', {}).get(item['url'], {})
            if reviewed.get('status') in ('REJECTED', 'QUEUED'):
                item['automatic_review_status'] = reviewed['status']
    def pending_count():
        return sum(x.get('automatic_review_status') not in ('REJECTED', 'QUEUED') for x in inbox['items'])
    # Limit the active review backlog, preserving consumed/rejected metadata.
    if pending_count() >= 120:
        raise AcquisitionError('INBOX_REVIEW_CAPACITY_REACHED')
    providers = {}
    # Pexels first: its portrait filter returns native vertical 1080x1920+ files.
    for name in os.environ.get('MEDIA_PROVIDER_ORDER', 'pexels,pixabay,wikimedia').split(','):
        name = name.strip()
        if name in providers:
            continue
        if name == 'wikimedia':
            providers[name] = WikimediaProvider(cache)
        elif name in ('pexels', 'pixabay'):
            key = os.environ.get(name.upper() + '_API_KEY')
            print(name.upper() + '_API_KEY_PRESENT=' + str(bool(key)))
            if key:
                providers[name] = (PexelsProvider if name == 'pexels' else PixabayProvider)(key, cache)
        else:
            raise AcquisitionError('UNKNOWN_PROVIDER')
    if not providers:
        raise AcquisitionError('NO_AUTHORIZED_PROVIDER')
    previous = history(read_json(ROOT/'queue.json', {}), read_json(ROOT/'state.json', {}))
    previous += [read_json(ROOT/'visual_history.json', {}), {'visual_sources': inbox['items']}]
    folder = ROOT.parent/'tmp'/'media-inbox'
    folder.mkdir(parents=True, exist_ok=True)
    acquired, attempts = 0, 0
    skipped_known, skipped_cooldown, skipped_semantic = 0, 0, 0
    known = {x['provider'] + ':' + x['provider_id'] for x in inbox['items']}
    if automatic and 'wikimedia' in providers:
        providers['wikimedia'].allow_full_frame = True
    if automatic and 'pixabay' in providers:
        providers['pixabay'].allow_full_frame = True
        providers['pixabay'].known_urls = {x['url'] for x in inbox['items']}
        providers['pixabay'].known_urls.update(url for url, entry in ledger.get('candidates', {}).items()
                                              if entry.get('status') in ('REJECTED', 'QUEUED'))
        providers['pixabay'].known_urls.update(url for entry in previous for url in entry.get('source_urls', []))
        providers['pixabay'].known_urls.update(record['source_id'] for entry in previous
            for record in entry.get('visual_sources', []) if record.get('source_id'))
    # At most four queries/provider and four downloads total per run.
    if automatic:
        from editorial_topics import ideas
        editorial_ids = [idea[0][6:] for idea in ideas(read_json(ROOT/'queue.json', {}), read_json(ROOT/'state.json', {}))]
        if not editorial_ids:
            print('NO_NOVEL_EDITORIAL_IDEAS; NO_PROVIDER_QUOTA_SPENT')
            return
        selected_topics = discovery_topics(now, cache, editorial_ids)
    else:
        selected_topics = daily_topics(now)
    errors = []
    diagnostics = []
    try:
        disabled = set()
        for category, query, words in selected_topics:
            for name, provider in providers.items():
                if name in disabled:
                    continue
                try:
                    records = (candidates(provider.search(query), category, query, words)
                               if name == 'pexels' else provider.search(category, query, words))
                except (AcquisitionError, KeyError, TypeError, ValueError, AttributeError) as error:
                    print('PROVIDER_UNAVAILABLE=' + name)
                    diagnostics.append(dict(provider=name, status=str(error) if isinstance(error, AcquisitionError)
                                            else 'PROVIDER_RESPONSE_INVALID'))
                    disabled.add(name)  # no retry storm, especially after 429/maxlag
                    continue
                print('PROVIDER_SEARCH_OK=' + name + '; CANDIDATES=' + str(len(records)))
                diagnostics.append(dict(provider=name, category=category, status='search_ok',
                                        eligible_candidates=len(records),
                                        response_source=getattr(provider, 'last_response_source', 'not_recorded'),
                                        filters=vars(provider).get('last_diagnostics', {})))
                provider_attempts = 0
                for record in records:
                    if automatic and name == 'pixabay':
                        from semantic_review import nominate
                        if not nominate(record):
                            skipped_semantic += 1  # Visible: not a rights or download rejection.
                            continue
                    identity = name + ':' + record['provider_id']
                    if identity in known:
                        skipped_known += 1
                        continue
                    if automatic and name == 'pixabay' and record['url'] in provider.known_urls:
                        skipped_known += 1
                        continue
                    if automatic and not preflight([record['url']], previous):
                        skipped_known += 1
                        continue
                    if identity in rejected:
                        skipped_cooldown += 1
                        continue
                    if provider_attempts >= 2 or attempts >= 4 or acquired >= 2 or pending_count() >= 120:
                        break
                    attempts += 1
                    provider_attempts += 1
                    try:
                        measured = download_and_measure(record, folder, previous)
                    except (AcquisitionError, ValueError, subprocess.SubprocessError, StopIteration, KeyError) as error:
                        code = str(error) if isinstance(error, AcquisitionError) else 'CANDIDATE_VALIDATION_REJECTED'
                        errors.append(code)
                        diagnostics.append(dict(provider=name, provider_id=record['provider_id'], status=code))
                        transient = code in ('PROVIDER_RATE_LIMITED', 'PROVIDER_SERVER_ERROR', 'PROVIDER_REQUEST_FAILED')
                        rejected[identity] = now + (3600 if transient else 7 * 86400)
                        if transient or code == 'PROVIDER_AUTH_REJECTED':
                            disabled.add(name)
                            break  # Never spend fallback budget retrying a blocked provider.
                        continue
                    inbox['items'].append(measured)
                    previous.append({'visual_sources': [measured]})
                    known.add(identity)
                    acquired += 1
                    prepare_review_artifact(measured, folder/media_name(measured),
                                            folder.parent/'media-review')
                if attempts >= 4 or acquired >= 2:
                    break
            if attempts >= 4 or acquired >= 2:
                break
    finally:
        inbox['last_run'] = dict(at=now, acquired=acquired, rejected=len(errors),
                                download_attempts=attempts, skipped_known=skipped_known,
                                skipped_cooldown=skipped_cooldown,
                                skipped_semantic_nomination=skipped_semantic,
                                diagnostics=diagnostics, editorial_approved=0,
                                query_plan=[query for _, query, _ in selected_topics],
                                query_bank_size=len(discovery_bank() if automatic else TOPICS),
                                query_budget_per_provider=QUERIES_PER_PROVIDER,
                                unreviewed_media_count=sum(
                                    r.get('status') == 'pending_visual_review' for r in inbox['items']),
                                approved_reserve_days=None,
                                reserve_note='Pending media is not approved stock; rights, visual CPU review and final quality gates remain required.')
        save_json(cache_path, cache)
        save_json(inbox_path, inbox)
        (folder/'CREDITS.txt').write_text(credits(inbox['items']))
        review_folder = folder.parent/'media-review'
        review_folder.mkdir(parents=True, exist_ok=True)
        (review_folder/'CREDITS.txt').write_text(credits(inbox['items']))
    print(f'ACQUIRED={acquired}; REJECTED={len(errors)}; EDITORIAL_APPROVED=0')
    print(f'SKIPPED_KNOWN={skipped_known}; SKIPPED_COOLDOWN={skipped_cooldown}; '
          f'SKIPPED_SEMANTIC_NOMINATION={skipped_semantic}')
    from editorial_drafts import main as draft_from_media
    draft_from_media(ROOT)
    if not acquired:
        raise AcquisitionError('NO_NEW_REVIEWABLE_MEDIA')


if __name__ == '__main__':
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--recover':
            recover(sys.argv[2])
        elif len(sys.argv) == 1:
            run()
        else:
            raise AcquisitionError('INVALID_ARGUMENTS')
    except Exception as error:
        # Do not serialize exception text from HTTP/ffprobe/provider payloads.
        print('ACQUISITION_BLOCKED=' + (str(error) if isinstance(error, AcquisitionError)
                                      else 'LOCAL_VALIDATION_FAILED'))
        raise SystemExit(1)
