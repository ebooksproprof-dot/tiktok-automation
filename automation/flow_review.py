"""Automated editorial receipt for Google Flow episodes (owner-authorized, human_review=false).

The Buffer runner requires quality.editorial_approved (buffer_runner.prepare; readiness.py
reports EDITORIAL_REVIEW_REQUIRED). Other routes set it only after their own checks
(mission15_stage, autonomous_production). For Flow this receipt is issued by the ingestion
from measured evidence and revalidated by mission14_policy.require_flow_output at every send.
Explicit REJECTED decisions in photoreal_reviews.json / editorial_decisions.json always win.
"""
import datetime as dt
import json
from pathlib import Path

METHOD = 'automated_flow_editorial_checks'
POLICY = Path(__file__).with_name('owner_review_policy.json')


def _authorized():
    flow = json.loads(POLICY.read_text()).get('google_flow') or {}
    if flow.get('enabled') is not True or not (flow.get('automatic_publication') or {}).get('authorized_at'):
        raise ValueError('FLOW_AUTOMATIC_PUBLICATION_NOT_AUTHORIZED')
    from photoreal_policy import automated_policy
    automated_policy()
    return flow


def _rejections(quality, episode_id):
    from photoreal_policy import reject_incompatible, rejected_by_owner_decision
    reject_incompatible({'episode_id': episode_id, 'sha256': quality.get('sha256')})
    scenes = [s.get('sha256') for s in quality.get('visual_sources', [])]
    if any(rejected_by_owner_decision(sha) for sha in [quality.get('sha256'), *scenes] if sha):
        raise ValueError('FLOW_EXPLICIT_REJECTION_PREVAILS')
    return scenes


def checks(quality):
    photoreal = quality.get('automated_photoreal_review') or {}
    speech = (quality.get('audio_review') or {}).get('scenes') or []
    return {
        'photoreal_receipt': (photoreal.get('status') == 'APPROVED' and photoreal.get('human_review') is False
                              and photoreal.get('video_sha256') == quality.get('sha256')),
        'rights_verified': (quality.get('flow_rights') or {}).get('status') == 'VERIFIED',
        'speech_matches_script': len(speech) == 4 and all(s.get('reasons') == [] for s in speech),
        'captions_and_framing': quality.get('captions_reviewed') is True and quality.get('full_frame_reviewed') is True,
        'technical': quality.get('technical_pass') is True,
    }


def issue(quality, episode_id, now=None):
    """Quality fields that mark a Flow episode editorially approved by automated checks."""
    _authorized()
    scenes = _rejections(quality, episode_id)
    result = checks(quality)
    failed = sorted(k for k, ok in result.items() if ok is not True)
    if failed:
        raise ValueError('FLOW_EDITORIAL_CHECK_FAILED_' + failed[0].upper())
    receipt = {'method': METHOD, 'human_review': False, 'status': 'APPROVED', 'episode_id': episode_id,
               'video_sha256': quality['sha256'], 'scene_sha256': scenes, 'checks': result,
               'originality': 'editorial_policy.reason passed at ingestion; re-checked by the Buffer runner',
               'reviewed_at': (now or dt.datetime.now(dt.timezone.utc)).isoformat(),
               'authorized_by': 'owner_review_policy.json > google_flow.automatic_publication'}
    return {'flow_editorial_review': receipt, 'editorial_approved': True,
            'editorial_review_status': 'AUTOMATED_CHECKS_PASSED', 'human_perceptual_review': False}


def validate(quality):
    """Revalidate at send time; a receipt never survives a later explicit rejection."""
    _authorized()
    receipt = quality.get('flow_editorial_review') or {}
    scenes = _rejections(quality, receipt.get('episode_id'))
    if (quality.get('editorial_approved') is not True or receipt.get('method') != METHOD
            or receipt.get('human_review') is not False or receipt.get('status') != 'APPROVED'
            or receipt.get('video_sha256') != quality.get('sha256') or receipt.get('scene_sha256') != scenes
            or receipt.get('checks') != checks(quality) or not all(receipt['checks'].values())):
        raise ValueError('FLOW_EDITORIAL_REVIEW_REQUIRED')
    return receipt
