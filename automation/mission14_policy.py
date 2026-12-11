"""Current output contract; legacy history stays readable, new writes fail closed."""
import datetime as dt
from pathlib import Path
import json

# Cadence (owner, 2026-12-11): at most 1 publication per Sao Paulo calendar day, never two
# on the same day, and at least 18 h between one publication and the next. Replaces the old
# "<=3 per 7 rolling days, >=48 h, <=2 per day". One per day is the goal and the ceiling, never
# a promise: without an approved episode the day passes with no publication.
MAX_PER_DAY = 1
MIN_SPACING = dt.timedelta(hours=18)
CADENCE_ERROR = 'CADENCE_ONE_PER_DAY_AND_18H_SPACING_REQUIRED'

# Publication windows (owner, 2026-12-10): 19h and 21h America/Sao_Paulo, the highest
# engagement window in Brazil. Never in the morning. Replaces 10h/18h everywhere: slot
# choice, Buffer-error reschedule, missed-slot recovery and every window validation.
PUBLICATION_TZ = 'America/Sao_Paulo'
PUBLICATION_HOURS = (19, 21)
# Only to read history (posts reserved before 2026-12-10); never used to choose or accept a slot.
LEGACY_PUBLICATION_HOURS = (10, 18)


def _local(when):
    from zoneinfo import ZoneInfo
    if when.tzinfo is None:
        raise ValueError('PUBLICATION_TIME_NEEDS_TIMEZONE')
    return when.astimezone(ZoneInfo(PUBLICATION_TZ))


def is_publication_slot(when):
    """True only at exactly 19:00:00 or 21:00:00 Sao Paulo time."""
    local = _local(when)
    return local.hour in PUBLICATION_HOURS and (local.minute, local.second, local.microsecond) == (0, 0, 0)


def slot_number(when):
    """1 for the first daily window (19h), 2 for the second (21h)."""
    if not is_publication_slot(when):
        raise ValueError('NOT_A_PUBLICATION_SLOT')
    return PUBLICATION_HOURS.index(_local(when).hour) + 1


def publication_day(when):
    """Calendar day in Sao Paulo: what "one per day" counts."""
    return _local(when).date()


def allowed_slot(when, reservations):
    """>=18 h from every counted reservation and none on the same Sao Paulo day."""
    day = publication_day(when)
    return all(abs(when-other) >= MIN_SPACING and publication_day(other) != day for other in reservations)


# A reservation that may still air holds its whole Sao Paulo day ("never two on the same day"),
# even when it does not count for cadence: an uncertain send (SUBMISSION_UNKNOWN/RETRY_UNKNOWN)
# might be live. Only errors and verified cancellations free their day.
def holds_its_day(entry):
    status = str(entry.get('status') or '')
    if status in ('BUFFER_ERROR', 'FAILED') or status.startswith('BLOCKED_BUFFER'):
        return False
    if status == 'CANCELLED_EDITORIAL' and entry.get('buffer_status') == 'deleted':
        return False
    return entry.get('buffer_status') not in ('error', 'deleted')


FLOW_ORIGIN = 'google_flow_veo'
FLOW_MISSION = 'flow-1'
FLOW_VOICE = 'google-flow-veo'


def require_flow_output(quality):
    """Google Flow episodes: Veo narration approved by the owner (2026-12-01)."""
    from chatterbox_v3 import IDENTITY
    identity = json.loads(IDENTITY.read_text())
    source = (identity.get('approved_sources') or {}).get(FLOW_ORIGIN) or {}
    if source.get('status') != 'APPROVED' or not source.get('origin'):
        raise ValueError('FLOW_VEO_VOICE_NOT_APPROVED')
    from photoreal_policy import require_photoreal, POLICY
    policy = json.loads(POLICY.read_text()).get('google_flow') or {}
    if policy.get('enabled') is not True:
        raise ValueError('FLOW_SOURCE_NOT_ENABLED')
    rights = quality.get('flow_rights') or {}
    if rights.get('status') != 'VERIFIED' or not rights.get('evidence_sha256'):
        raise ValueError('HELD_FLOW_RIGHTS_UNVERIFIED')
    native = quality.get('flow_native_min') or [0, 0]
    if (native[0] < 1080 or native[1] < 1920) and policy.get('flow_upscale_allowed') is not True:
        raise ValueError('HELD_UPSCALE_DECISION')
    require_photoreal(quality)
    import flow_review
    flow_review.validate(quality)  # Automated editorial receipt; explicit rejections prevail.
    if (quality.get('mission') != FLOW_MISSION or quality.get('voice') != FLOW_VOICE
            or quality.get('audio_content_verified') is not True
            or quality.get('full_frame_reviewed') is not True
            or quality.get('captions_reviewed') is not True
            or quality.get('technical_pass') is not True
            or abs(quality.get('duration', 0)-30) > .15):
        raise ValueError('FLOW_30S_SPEECH_FRAMING_CAPTIONS_REVIEW_REQUIRED')


def require_output(quality):
    from photoreal_policy import reject_incompatible
    reject_incompatible(quality)
    if quality.get('video_origin') == FLOW_ORIGIN:
        return require_flow_output(quality)
    from chatterbox_v3 import NAME, IDENTITY
    identity = json.loads(IDENTITY.read_text())
    if identity.get('status') != 'APPROVED' or identity.get('perceptual_review_approved') is not True or identity.get('commercial_synthesis_authorized') is not True or not identity.get('rights_evidence') or not identity.get('holder'):
        raise ValueError('MISSION14_VOICE_IDENTITY_PENDING_NO_NEW_PUBLICATION')
    if identity.get('reference_source',{}).get('kind')=='kyutai_donation':
        from voice_approval import profile_digest
        receipt=identity.get('review_receipt',{})
        profile_hash=profile_digest(identity.get('inference',{}))
        if receipt.get('engine_name')!=NAME or receipt.get('inference_sha256')!=profile_hash or quality.get('voice_profile_sha256')!=profile_hash:
            raise ValueError('APPROVED_VOICE_MODEL_OR_PARAMETERS_CHANGED')
    from photoreal_policy import require_photoreal
    require_photoreal(quality)
    if (quality.get('mission') not in ('14.0','15.0','16.0') or quality.get('voice') != NAME
            or quality.get('voice_reference_sha256') != identity.get('reference_sha256')
            or quality.get('audio_content_verified') is not True
            or quality.get('full_frame_reviewed') is not True
            or quality.get('captions_reviewed') is not True
            or quality.get('technical_pass') is not True
            or abs(quality.get('duration', 0)-30) > .15):
        raise ValueError('MISSION14_30S_VOICE_FRAMING_CAPTIONS_REVIEW_REQUIRED')


# Uncertain or failed attempts never hold cadence (owner, 2026-12-09 and 2026-12-10).
NOT_COUNTED = ('SUBMISSION_UNKNOWN', 'RETRY_UNKNOWN', 'BUFFER_ERROR', 'FAILED', 'CANCELLED_EDITORIAL')
LIVE_BUFFER_STATUSES = ('scheduled', 'sending', 'sent')


def _instant(p):
    from daily_coverage import stamp
    value = p.get('buffer_sent_at') or p.get('sent_at') or p.get('scheduled_at')
    return stamp(value) if value else None


def live_in_buffer(p):
    """A post Buffer holds as scheduled/sending/sent under its ID: it will air (or did)."""
    status = str(p.get('status') or '')
    if not p.get('buffer_post_id') or status in NOT_COUNTED or status.startswith('BLOCKED_BUFFER'):
        return False
    if p.get('buffer_status') in ('error', 'deleted'):
        return False
    return p.get('buffer_status') in LIVE_BUFFER_STATUSES or status in ('SCHEDULED', 'SENDING')


def effective_publications(queue, state, exclude=None):
    """Publications confirmed public (publicly_verified=true)."""
    merged={p.get('id'):p for p in queue.get('posts',[])}
    merged.update({key:dict(value,id=key) for key,value in state.get('posts',{}).items()})
    return [t for key,p in merged.items()
            if key!=exclude and p.get('publicly_verified') is True and (t:=_instant(p))]


def cadence_reservations(queue, state, exclude=None):
    """What the 18 h spacing and the one-per-day rule count (owner, 2026-12-10/11):
    confirmed publications plus posts already scheduled in Buffer. Attempts, Buffer errors
    and uncertain submissions/retries (NOT_COUNTED) never count."""
    out=effective_publications(queue,state,exclude)
    for key,p in state.get('posts',{}).items():
        if key==exclude or p.get('publicly_verified') is True or not live_in_buffer(p):continue
        t=_instant(p)
        if t:out.append(t)
    return out


def require_schedule(post, queue, state):
    from daily_coverage import stamp
    reservations=cadence_reservations(queue,state,exclude=post.get('id'))
    when=stamp(post['scheduled_at'])
    if not is_publication_slot(when):
        raise ValueError('PUBLICATION_SLOT_MUST_BE_19H_OR_21H_SAO_PAULO')
    if not allowed_slot(when,reservations):
        raise ValueError(CADENCE_ERROR)
