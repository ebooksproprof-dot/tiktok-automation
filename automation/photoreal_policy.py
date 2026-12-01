"""Independent visual-style gate. Technical validity never approves a style."""
import json
from pathlib import Path
import re

DECISIONS = Path(__file__).with_name('editorial_decisions.json')
REVIEWS = Path(__file__).with_name('photoreal_reviews.json')
CRITERIA=('photorealism','clarity','physical_coherence','motion','narrative','editing','variety','framing')
INCOMPATIBLE = {'authored_household_illustration', 'illustration', 'vector_animation',
                'procedural_animation', 'slideshow', 'static_image_pan_zoom'}


def reject_incompatible(quality):
    if (quality.get('video_origin') in INCOMPATIBLE or quality.get('visual_style') in INCOMPATIBLE
            or quality.get('visual_rejection_reason')=='VISUAL_STYLE_NOT_PHOTOREALISTIC'):
        raise ValueError('VISUAL_STYLE_NOT_PHOTOREALISTIC')
    decisions = json.loads(DECISIONS.read_text())
    if any((quality.get('sha256') in item.get('media_sha256', [])
            or item.get('episode_id') in (quality.get('episode_id'),quality.get('origin_draft_id')))
           for item in decisions['decisions'] if item['status'] == 'REJECTED'):
        raise ValueError('VISUAL_STYLE_NOT_PHOTOREALISTIC')


def definition(width,height,crop,upscale_review=None):
    """Native pixels in the actual portrait crop, never export dimensions.

    720x1280 is the default minimum. 576x1024 needs a recorded, source-bound
    before/after review of conventional resampling; below that is rejected.
    No generator or sharpening filter can assert that it created real detail.
    """
    if (any(type(x) is not int or x<=0 for x in (width,height)) or not isinstance(crop,(tuple,list)) or len(crop)!=4
            or any(type(x) is not int for x in crop)):
        raise ValueError('SOURCE_NATIVE_GEOMETRY_REQUIRED')
    x,y,w,h=crop
    if min(x,y)<0 or min(w,h)<=0 or x+w>width or y+h>height or abs(w/h-9/16)>.003:
        raise ValueError('SOURCE_PORTRAIT_CROP_INVALID')
    factor=max(1080/w,1920/h)
    if w<576 or h<1024:raise ValueError('SOURCE_NATIVE_DEFINITION_INSUFFICIENT')
    if w<720 or h<1280:
        review=upscale_review or {}
        if (factor>1.875+1e-6 or review.get('approved') is not True
                or not review.get('comparison_artifact') or not review.get('reviewer')
                or review.get('method') not in ('lanczos','bicubic')
                or review.get('invented_detail') is not False):
            raise ValueError('SOURCE_UPSCALE_COMPARISON_REVIEW_REQUIRED')
    return {'native_crop_width':w,'native_crop_height':h,'upscale_factor':factor,
            'native_full_hd':w>=1080 and h>=1920}


def require_source(source_sha256,registry=None,automated=None):
    registry=registry if registry is not None else json.loads(REVIEWS.read_text())
    decided=registry.get('sources',{}).get(source_sha256,{}).get('status') in ('APPROVED','REJECTED')
    if automated is None and not decided:
        automated=_SESSION_SOURCES.get(source_sha256)
    if automated is not None and not decided:
        return validate_automated_source(automated,source_sha256)
    receipt=registry.get('sources',{}).get(source_sha256,{})
    if (receipt.get('source_sha256')!=source_sha256 or receipt.get('status')!='APPROVED'
            or receipt.get('style')!='photorealistic' or receipt.get('commercial_rights_verified') is not True
            or not receipt.get('reviewer') or type(receipt.get('human_review')) is not bool
            or not receipt.get('sequence_artifact') or not receipt.get('native_probe_artifact')
            or any(receipt.get('criteria',{}).get(k) is not True for k in ('photorealism','clarity','physical_coherence','motion'))):
        raise ValueError('PHOTOREAL_SOURCE_REVIEW_REQUIRED')
    definition(*receipt['native_dimensions'],receipt['portrait_crop'],receipt.get('upscale_review'))
    return receipt


def approved_crop_id(source_sha256):
    """Only an existing approved source may opt into its reviewed portrait crop."""
    if not source_sha256:return None
    data=json.loads(REVIEWS.read_text())
    status=data.get('sources',{}).get(source_sha256,{}).get('status')
    if status=='APPROVED' or (status!='REJECTED' and source_sha256 in _SESSION_SOURCES):
        return source_sha256
    return None


def require_photoreal(quality,registry=None):
    reject_incompatible(quality)
    registry=registry if registry is not None else json.loads(REVIEWS.read_text())
    digest=quality.get('sha256')
    decided=registry.get('videos',{}).get(digest,{}).get('status') in ('APPROVED','REJECTED')
    if quality.get('automated_photoreal_review') is not None and not decided:
        # An explicit registry decision (approved or rejected) always wins.
        return validate_automated_video(quality,registry)
    receipt=registry.get('videos',{}).get(digest,{})
    if (not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest)
            or receipt.get('video_sha256')!=digest or receipt.get('status')!='APPROVED'
            or receipt.get('policy_version')!=16 or receipt.get('id')!=quality.get('photorealistic_review_id')
            or quality.get('visual_editorial_approved') is not True or not receipt.get('reviewer')
            or type(receipt.get('human_review')) is not bool or not receipt.get('sequence_artifact')
            or receipt.get('method') not in ('human_audiovisual_review','assistant_sequence_review_with_decoded_motion')
            or any(receipt.get('criteria',{}).get(k) is not True for k in CRITERIA)):
        raise ValueError('PHOTOREAL_FINAL_VISUAL_REVIEW_REQUIRED')
    hashes={s.get('sha256') for s in quality.get('visual_sources',[])}
    if not hashes or hashes!=set(receipt.get('source_sha256',[])):
        raise ValueError('PHOTOREAL_REVIEW_SOURCE_BINDING_MISMATCH')
    for sha in hashes:require_source(sha,registry)
    return receipt


# Automated source receipts validated in this process only (never persisted
# here); the publishing gate re-validates the copies embedded in each video.
_SESSION_SOURCES = {}


# Owner-authorized automated review (2026-12-01). Recorded as automated, never
# as a human review; explicit REJECTED decisions are never overridden.
POLICY = Path(__file__).with_name('owner_review_policy.json')
AUTOMATED_METHOD = 'automated_cpu_policy_review'
REAL_PROVIDERS = {'pexels', 'pixabay', 'wikimedia'}
WAN_PROVIDERS = {'wan104_generated', 'wan16_generated'}
FLOW_PROVIDERS = {'google_flow_veo'}
SOURCE_CRITERIA = ('photorealism', 'clarity', 'physical_coherence', 'motion')


def automated_policy(policy=None):
    policy = policy if policy is not None else (json.loads(POLICY.read_text()) if POLICY.exists() else {})
    section = policy.get('automated_photoreal_review') or {}
    if section.get('enabled') is not True or section.get('method') != AUTOMATED_METHOD:
        raise ValueError('AUTOMATED_PHOTOREAL_REVIEW_NOT_AUTHORIZED')
    return section


def source_scope(record):
    provider = record.get('provider')
    if provider in REAL_PROVIDERS: return 'licensed_real_footage'
    if provider in WAN_PROVIDERS: return 'wan_generated'
    if provider in FLOW_PROVIDERS: return 'flow_generated'
    raise ValueError('AUTOMATED_REVIEW_SOURCE_ORIGIN_UNSUPPORTED')


def center_portrait_crop(width, height):
    """The centred 9:16 region the generic full-frame filter keeps."""
    if width*16 >= height*9:
        w = int(round(height*9/16)); x = (width-w)//2
        return [x, 0, w, height]
    h = int(round(width*16/9)); y = (height-h)//2
    return [0, y, width, h]


def rejected_by_owner_decision(sha256):
    registry = json.loads(REVIEWS.read_text())
    if registry.get('sources', {}).get(sha256, {}).get('status') == 'REJECTED' or \
            registry.get('videos', {}).get(sha256, {}).get('status') == 'REJECTED':
        return True
    decisions = json.loads(DECISIONS.read_text())
    return any(item.get('status') == 'REJECTED' and sha256 in item.get('media_sha256', [])
               for item in decisions['decisions'])


def automated_source_receipt(measured, review, license_proof, policy=None, now=None):
    """Bind CPU frame semantics, decoded motion, native definition and rights to one source."""
    import datetime as dt
    section = automated_policy(policy)
    scope = source_scope(measured)
    if scope not in section.get('scopes', []):
        raise ValueError('AUTOMATED_REVIEW_SCOPE_NOT_AUTHORIZED')
    sha = measured.get('sha256')
    if not isinstance(sha, str) or not re.fullmatch('[a-f0-9]{64}', sha):
        raise ValueError('AUTOMATED_REVIEW_SOURCE_HASH_REQUIRED')
    reject_incompatible({'sha256': sha, 'video_origin': measured.get('video_origin'),
                         'visual_style': measured.get('visual_style')})
    if rejected_by_owner_decision(sha):
        raise ValueError('PHOTOREAL_SOURCE_REJECTED_BY_EXPLICIT_DECISION')
    if (review.get('source_sha256') != sha or review.get('accepted') is not True
            or review.get('decoder_pass') is not True or review.get('freeze_intervals_over_1s') != 0
            or review.get('human_review') is not False or not review.get('frame_sha256')):
        raise ValueError('AUTOMATED_REVIEW_SEMANTICS_OR_MOTION_FAILED')
    if (license_proof.get('source_sha256') != sha or license_proof.get('commercial_use') is not True
            or not license_proof.get('license_url')):
        raise ValueError('AUTOMATED_REVIEW_COMMERCIAL_RIGHTS_REQUIRED')
    width, height = measured.get('width'), measured.get('height')
    crop = center_portrait_crop(width, height) if all(type(x) is int and x > 0 for x in (width, height)) else None
    geometry = definition(width, height, crop)  # No automated upscale exemption.
    real = scope == 'licensed_real_footage'
    return {'source_sha256': sha, 'status': 'APPROVED', 'style': 'photorealistic',
            'method': AUTOMATED_METHOD, 'scope': scope, 'automated': True, 'human_review': False,
            'reviewer': 'automated CPU policy review authorized by the owner on 2026-12-01',
            'reviewed_at': (now or dt.datetime.now(dt.timezone.utc)).isoformat(),
            'commercial_rights_verified': True, 'license_url': license_proof['license_url'],
            'native_dimensions': [width, height], 'portrait_crop': crop, 'definition': geometry,
            'sequence_artifact': {'kind': 'semantic_review_frames', 'frame_sha256': list(review['frame_sha256']),
                                  'model': review.get('model'), 'revision': review.get('revision')},
            'native_probe_artifact': {'width': width, 'height': height, 'duration': measured.get('duration'),
                                      'sha256': sha},
            'criteria': {k: True for k in SOURCE_CRITERIA},
            'criteria_basis': {
                'photorealism': ('camera footage from a licensed stock provider; no illustrated metadata'
                                 if real else 'photorealistic generation profile; owner accepted automated risk'),
                'clarity': 'native portrait crop at least 720x1280, no upscale exemption',
                'physical_coherence': ('camera-captured footage' if real else
                                       'not machine-verifiable; owner accepted automated risk on 2026-12-01'),
                'motion': 'full decode, no freeze over 1s at -50dB'},
            'semantic_family': review.get('family'), 'semantic_captions': list(review.get('captions', []))}


def validate_automated_source(receipt, sha256, policy=None):
    section = automated_policy(policy)
    if (not isinstance(receipt, dict) or receipt.get('source_sha256') != sha256 or receipt.get('status') != 'APPROVED'
            or receipt.get('method') != AUTOMATED_METHOD or receipt.get('automated') is not True
            or receipt.get('human_review') is not False or receipt.get('scope') not in section.get('scopes', [])
            or receipt.get('style') != 'photorealistic' or receipt.get('commercial_rights_verified') is not True
            or not receipt.get('sequence_artifact') or not receipt.get('native_probe_artifact')
            or any(receipt.get('criteria', {}).get(k) is not True for k in SOURCE_CRITERIA)):
        raise ValueError('PHOTOREAL_SOURCE_REVIEW_REQUIRED')
    if rejected_by_owner_decision(sha256):
        raise ValueError('PHOTOREAL_SOURCE_REJECTED_BY_EXPLICIT_DECISION')
    definition(*receipt['native_dimensions'], receipt['portrait_crop'])
    return receipt


def automated_video_checks(quality):
    return {
        'photorealism': quality.get('video_origin') not in INCOMPATIBLE and quality.get('visual_style') not in INCOMPATIBLE,
        'clarity': quality.get('width') == 1080 and quality.get('height') == 1920,
        'physical_coherence': True,  # Carried by every bound source receipt below.
        'motion': quality.get('decoder_pass') is True and quality.get('freeze_intervals_over_1s') == 0,
        'narrative': quality.get('audio_content_verified') is True,
        'editing': (quality.get('technical_pass') is True and quality.get('black_intervals_over_300ms') == 0
                    and quality.get('silence_intervals_over_800ms') == 0
                    and quality.get('scene_reuse_policy') == 'sequential_no_loop'),
        'variety': quality.get('visual_distinct') is True,
        'framing': (quality.get('full_frame_reviewed') is True and quality.get('captions_reviewed') is True
                    and quality.get('embedded_border_check_pass') is True)}


def automated_video_receipt(quality, source_receipts, policy=None, now=None):
    """Return quality fields that bind an automated final review to the exact MP4."""
    import datetime as dt
    automated_policy(policy)
    reject_incompatible(quality)
    digest = quality.get('sha256')
    if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('AUTOMATED_REVIEW_VIDEO_HASH_REQUIRED')
    if rejected_by_owner_decision(digest):
        raise ValueError('VISUAL_STYLE_NOT_PHOTOREALISTIC')
    hashes = {s.get('sha256') for s in quality.get('visual_sources', [])}
    receipts = {r.get('source_sha256'): r for r in source_receipts}
    if not hashes or hashes != set(receipts):
        raise ValueError('AUTOMATED_REVIEW_SOURCE_BINDING_MISMATCH')
    for sha in hashes:
        require_source(sha, automated=receipts[sha])
    checks = automated_video_checks(quality)
    failed = sorted(k for k, ok in checks.items() if ok is not True)
    if failed:
        raise ValueError('AUTOMATED_REVIEW_FAILED_' + failed[0].upper())
    review_id = 'auto-' + digest[:16]
    receipt = {'id': review_id, 'video_sha256': digest, 'status': 'APPROVED', 'policy_version': 16,
               'method': AUTOMATED_METHOD, 'automated': True, 'human_review': False,
               'reviewer': 'automated CPU policy review authorized by the owner on 2026-12-01',
               'reviewed_at': (now or dt.datetime.now(dt.timezone.utc)).isoformat(),
               'criteria': checks, 'source_sha256': sorted(hashes),
               'source_receipts': [receipts[sha] for sha in sorted(hashes)]}
    return {'automated_photoreal_review': receipt, 'photorealistic_review_id': review_id,
            'visual_editorial_approved': True, 'visual_style': 'photorealistic'}


def validate_automated_video(quality, registry=None, policy=None):
    automated_policy(policy)
    digest = quality.get('sha256')
    receipt = quality.get('automated_photoreal_review') or {}
    if rejected_by_owner_decision(digest or ''):
        raise ValueError('VISUAL_STYLE_NOT_PHOTOREALISTIC')
    if (not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest)
            or receipt.get('video_sha256') != digest or receipt.get('status') != 'APPROVED'
            or receipt.get('policy_version') != 16 or receipt.get('method') != AUTOMATED_METHOD
            or receipt.get('automated') is not True or receipt.get('human_review') is not False
            or receipt.get('id') != quality.get('photorealistic_review_id')
            or quality.get('visual_editorial_approved') is not True
            or any(receipt.get('criteria', {}).get(k) is not True for k in CRITERIA)
            or receipt.get('criteria') != automated_video_checks(quality)):
        raise ValueError('PHOTOREAL_FINAL_VISUAL_REVIEW_REQUIRED')
    hashes = {s.get('sha256') for s in quality.get('visual_sources', [])}
    if not hashes or hashes != set(receipt.get('source_sha256', [])):
        raise ValueError('PHOTOREAL_REVIEW_SOURCE_BINDING_MISMATCH')
    registry = registry if registry is not None else json.loads(REVIEWS.read_text())
    embedded = {r.get('source_sha256'): r for r in receipt.get('source_receipts', [])}
    for sha in hashes:
        require_source(sha, registry, automated=embedded.get(sha))
    return receipt


def automated_crop_candidate(width, height, policy=None):
    """A wide native source whose centred 9:16 crop needs no enlargement."""
    try:
        automated_policy(policy)
        definition(width, height, center_portrait_crop(width, height))
    except (ValueError, TypeError):
        return False
    return True


def register_automated_source(receipt):
    validate_automated_source(receipt, receipt.get('source_sha256'))
    _SESSION_SOURCES[receipt['source_sha256']] = receipt
    return receipt
