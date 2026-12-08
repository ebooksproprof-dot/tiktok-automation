"""Conservative visual novelty gate. No paid API, no semantic-originality claims."""
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

POLICY_VERSION = 1


def source_identity(value):
    parsed = urlsplit(value)
    if parsed.scheme == 'https' and parsed.netloc == 'cdn.pixabay.com':
        match = re.match(r'(\d+)(?:[-_]|\.mp4$)', parsed.path.rsplit('/', 1)[-1])
        if match:
            return 'pixabay:'+match[1]
    return value


def fingerprint(path, source_id):
    path = Path(path)
    duration = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
        'format=duration', '-of', 'default=nw=1:nk=1', str(path)], text=True, timeout=30))
    variants = {}
    # Multiple inner crops survive modest zoom/crop and overlay captions.
    # Grayscale gradients are invariant to ordinary brightness/color changes.
    for name, crop in [('full', ''), ('inner90', 'crop=iw*.9:ih*.9,'),
                       ('inner80', 'crop=iw*.8:ih*.8,')]:
        frames = []
        for fraction in (.1, .3, .5, .7, .9):
            pixels = subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', str(duration*fraction),
                '-i', str(path), '-frames:v', '1', '-vf', crop+'scale=9:8,format=gray',
                '-f', 'rawvideo', '-threads', '1', '-'], timeout=30)
            if len(pixels) != 72:
                raise ValueError('VISUAL_FINGERPRINT_INCOMPLETE')
            bits = 0
            for row in range(8):
                for col in range(8):
                    bits = (bits << 1) | (pixels[row*9+col] > pixels[row*9+col+1])
            frames.append(f'{bits:016x}')
        variants[name] = frames
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    return dict(source_id=source_id, sha256=digest.hexdigest(), dhash=variants['full'],
                crop_dhash=variants, sampling_fractions=[.1,.3,.5,.7,.9],
                fingerprint_method='grayscale-gradient-multicrop-v2')


def similar(a, b):
    """Reject when >=60% of sampled frames have a close perceptual match."""
    left = [a.get('dhash', [])]+list(a.get('crop_dhash', {}).values())
    right = [b.get('dhash', [])]+list(b.get('crop_dhash', {}).values())
    for xs in left:
        for ys in right:
            if not xs or not ys: continue
            # A single coincident frame must not stand in for the whole clip.
            remaining = list(ys)
            matches = 0
            for x in xs:
                if not remaining: break
                y = min(remaining, key=lambda z: (int(x,16)^int(z,16)).bit_count())
                if (int(x,16)^int(y,16)).bit_count() <= 8:
                    matches += 1
                    remaining.remove(y)
            if matches / max(len(xs), len(ys)) >= .6: return True
    return False


def history(queue, state, exclude_id=None):
    from flow_supersede import is_superseded  # A replaced, never-sent entry never aired.
    entries = [(p.get('id'), p) for p in queue.get('posts', []) if not is_superseded(p, state)]
    entries += list(state.get('posts', {}).items())
    return [p.get('quality', p) for key, p in entries if key != exclude_id]


def check_sources(records, previous):
    if not records:
        raise ValueError('VISUAL_ASSETS_MISSING')
    checked = []
    for record in records:
        for old in list(previous) + [{'visual_sources': checked}]:
            if source_identity(record['source_id']) in {source_identity(u) for u in old.get('source_urls', [])}:
                raise ValueError('VISUAL_SOURCE_REUSED: ' + record['source_id'])
            for existing in old.get('visual_sources', []):
                if source_identity(record['source_id']) == source_identity(existing['source_id']) or record['sha256'] == existing['sha256']:
                    raise ValueError('VISUAL_DUPLICATE_SOURCE')
                if similar(record, existing):
                    raise ValueError('VISUAL_NEAR_DUPLICATE')
        checked.append(record)
    return dict(visual_policy_version=POLICY_VERSION, visual_distinct=True, visual_sources=records)


def preflight(source_ids, previous):
    used = {source_identity(url) for p in previous for url in p.get('source_urls', [])}
    used.update(source_identity(r['source_id']) for p in previous for r in p.get('visual_sources', []))
    return not {source_identity(url) for url in source_ids}.intersection(used)


def require_evidence(post, previous=None):
    quality = post.get('quality') or {}
    from photoreal_policy import reject_incompatible
    reject_incompatible(post)
    reject_incompatible(quality)
    for credit in quality.get('required_public_credits', []):
        if not credit or credit not in post.get('title', ''):
            raise ValueError('REQUIRED_PUBLIC_CREDIT_MISSING')
    if quality.get('visual_policy_version') != POLICY_VERSION or quality.get('visual_distinct') is not True:
        raise ValueError('VISUAL_REVIEW_REQUIRED: repeated or unmeasured scenes cannot be published')
    records = quality.get('visual_sources')
    if not isinstance(records, list) or not records:
        raise ValueError('VISUAL_FINGERPRINTS_REQUIRED')
    for record in records:
        if (not isinstance(record, dict) or not record.get('source_id')
            or not re.fullmatch(r'[0-9a-f]{64}', record.get('sha256', ''))
            or len(record.get('dhash', [])) != 5
            or any(not re.fullmatch(r'[0-9a-f]{16}', x) for x in record['dhash'])):
            raise ValueError('VISUAL_FINGERPRINTS_INVALID')
    if previous is not None:
        check_sources(records, previous)
    if quality.get('mission')=='16.0':
        from photoreal_policy import require_photoreal
        require_photoreal(quality)
