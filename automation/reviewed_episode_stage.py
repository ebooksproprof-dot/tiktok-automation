"""Hand off a preserved, independently reviewed photorealistic episode.

No synthesis, editorial approval or Buffer mutation here. Voice listening must
already be explicitly approved. Exact source/final receipts and actual media
are rechecked before the existing CAS queue and immutable release handoff.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
# The Buffer runner starts after this job, installs validators, runs the full
# suite and may wait for the shared lease; it refuses slots under 5 minutes
# away. Reserve only slots far enough ahead that the handoff cannot expire.
HANDOFF_LEAD=dt.timedelta(hours=2)
# A queued episode never written to a provider (absent from state.json) whose
# slot is closer than this is moved; its ID, media and Release URL are kept.
MISSED_SLOT_MARGIN=dt.timedelta(minutes=30)


def audit_pack(pack):
    from photoreal_policy import reject_incompatible
    from chatterbox_v3 import IDENTITY,digest
    from audio_review import compare
    from media_quality import validate
    from semantic_review import motion
    from photoreal_policy import require_photoreal
    from caption_alignment import align
    from source_license import known_evidence
    descriptor=json.loads((pack/'episode.json').read_text())
    reject_incompatible({'episode_id':descriptor['episode_id']})
    quality=json.loads((pack/'video-review.json').read_text())
    reject_incompatible(quality)
    video=(ROOT/descriptor['video_path']).resolve()
    if ROOT not in video.parents:raise ValueError('REVIEWED_EPISODE_PATH_INVALID')
    manifest=json.loads((pack/'audio-manifest.json').read_text())
    audio=json.loads((pack/'asr.json').read_text())
    if not compare(' '.join(manifest['lines']),audio['transcript'])['audio_content_verified']:
        raise ValueError('OBSERVED_TRANSCRIPT_DOES_NOT_MATCH_EPISODE')
    if quality.get('independent_asr_required') is True:
        confirmation=json.loads((pack/'asr-confirmation.json').read_text())
        if any(observed.get('audio_sha256')!=audio.get('audio_sha256')
               or observed.get('audio_content_verified') is not True
               or not compare(' '.join(manifest['lines']),observed['transcript'])['audio_content_verified']
               for observed in (confirmation['primary'],confirmation['secondary'])):
            raise ValueError('INDEPENDENT_ASR_CONFLICT_REQUIRES_REVIEW')
    if (quality.get('episode_id')!=descriptor['episode_id']
            or quality.get('voice_reference_sha256')!=manifest.get('reference_sha256')
            or descriptor.get('publication_approved') is True):
        raise ValueError('REVIEW_PACK_IDENTITY_OR_APPROVAL_INVALID')
    actual=validate(video,ai_only30=True);motion(video)
    wav_sha=digest(pack/'voice.wav')
    if (actual['sha256']!=quality.get('sha256') or wav_sha!=manifest.get('wav_sha256')
            or wav_sha!=audio.get('audio_sha256') or audio.get('audio_content_verified') is not True
            or quality.get('caption_timings')!=align(manifest['lines'],audio,manifest['timings'])
            or quality.get('full_frame_reviewed') is not True or quality.get('captions_reviewed') is not True):
        raise ValueError('REVIEWED_EPISODE_MEDIA_OR_ALIGNMENT_CHANGED')
    if any(not known_evidence(source) for source in descriptor['sources']):
        raise ValueError('PINNED_EPISODE_SOURCE_RIGHTS_EVIDENCE_REQUIRED')
    require_photoreal(quality)
    return descriptor,manifest,quality,video


def validate_pack(pack):
    from photoreal_policy import reject_incompatible
    from chatterbox_v3 import IDENTITY,digest
    from mission15_stage import finalized_quality
    descriptor=json.loads((pack/'episode.json').read_text())
    reject_incompatible({'episode_id':descriptor['episode_id']})
    voice=json.loads(IDENTITY.read_text())
    # An audit is read-only; staging fails before decoding if listening is pending.
    if voice.get('status')!='APPROVED' or voice.get('perceptual_review_approved') is not True:
        raise ValueError('VOICE_LISTENING_APPROVAL_PENDING')
    descriptor,manifest,quality,video=audit_pack(pack)
    audio=json.loads((pack/'asr.json').read_text())
    video_sha=digest(video)
    result=finalized_quality(voice,quality,audio,manifest,video_sha,digest(pack/'voice.wav'))
    result.update(review_only=False,voice_perceptual_review_approved=True,approval_status='ALL_GATES_VERIFIED')
    return descriptor,manifest,result,video


def missed_before_submission(post,state,now):
    """True only for an approved queue entry no provider has ever received."""
    if post.get('id') in state.get('posts',{}) or post.get('publishing_status')!='READY_FOR_EXISTING_BUFFER_RUNNER':
        return False
    when=dt.datetime.fromisoformat(post['scheduled_at'].replace('Z','+00:00'))
    return when<now+MISSED_SLOT_MARGIN


def stage(pack):
    from video_stock import GitHubStore
    from autonomous_production import choose_slot
    from editorial_policy import require as require_editorial
    from visual_library import require_evidence,history
    from release_media import publish
    from content_catalog import fingerprint
    from mission15_stage import register_output
    descriptor,manifest,quality,video=validate_pack(Path(pack))
    token=os.environ['GH_TOKEN']
    queue_store=GitHubStore(token,path='automation/queue.json',validate=False)
    queue,revision=queue_store.load()
    state,_=GitHubStore(token,path='automation/state.json',validate=False).load()
    existing=next((p for p in queue['posts'] if p.get('origin_draft_id')==descriptor['episode_id']),None)
    now=dt.datetime.now(dt.timezone.utc)
    if existing:
        if existing['quality']['sha256']!=quality['sha256']:raise ValueError('EXISTING_DRAFT_MEDIA_CHANGED')
        if missed_before_submission(existing,state,now):
            # Never sent: the runner writes SUBMISSION_UNKNOWN to state before
            # any Buffer mutation. Only the reservation time moves.
            others=dict(queue,posts=[p for p in queue['posts'] if p is not existing])
            _,when=choose_slot(others,state,now+HANDOFF_LEAD)
            existing.setdefault('original_scheduled_at',existing['scheduled_at'])
            existing.update(scheduled_at=when.isoformat(),
                            schedule_recovery='MISSED_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE')
            queue_store.save(queue,revision)
            register_output(existing,token)
            return {'status':'RESCHEDULED_BEFORE_SUBMISSION','post_id':existing['id'],
                    'scheduled_at':existing['scheduled_at'],'publication_confirmed':False}
        register_output(existing,token)
        return {'status':'ALREADY_QUEUED_DO_NOT_REPEAT','post_id':existing['id'],'publication_confirmed':False}
    post_id,when=choose_slot(queue,state,now+HANDOFF_LEAD)
    post={'id':post_id,'origin_draft_id':descriptor['episode_id'],'concept':descriptor['concept'],
        'owner_mission':'16.0','video_origin':'licensed_real_footage','publication_provider':'buffer',
        'render_version':16,'title':descriptor['caption'],'scheduled_at':when.isoformat(),
        'approved':True,'consented_at':now.isoformat(),
        'approval_scope':'owner_authorized_automated_editorial_checks_after_explicit_voice_approval',
        'script_lines':manifest['lines'],'script_sha256':fingerprint(manifest['lines']),
        'quality':quality,'media_storage':'release','publishing_status':'READY_FOR_EXISTING_BUFFER_RUNNER'}
    post['editorial']=require_editorial(post,queue,state)
    previous=history(queue,state)+[json.loads((ROOT/'automation/visual_history.json').read_text())]
    require_evidence(post,previous)
    post['video_url']=publish(video,post_id,quality)
    queue['posts'].append(post);queue_store.save(queue,revision)
    register_output(post,token)
    return {'status':'QUEUED','post_id':post_id,'scheduled_at':when.isoformat(),'publication_confirmed':False}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--pack',type=Path,required=True)
    p.add_argument('--audit-only',action='store_true');a=p.parse_args()
    if a.audit_only:
        descriptor,manifest,quality,video=audit_pack(a.pack)
        print(json.dumps({'status':'AUDIO_VISUAL_AUDIT_PASSED_NOT_PUBLICATION_APPROVAL',
                         'episode_id':descriptor['episode_id'],'sha256':quality['sha256'],
                         'duration':quality['duration'],'publication_confirmed':False},indent=2))
    else:print(json.dumps(stage(a.pack),ensure_ascii=False,indent=2))
