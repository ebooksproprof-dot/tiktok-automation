"""Buffer error handling for posts the provider already holds (owner request, 2026-12-09).

casasem-2026-12-08-2 reached Buffer, which ended it with status "error" ("The media for
this post hit some delays while processing. Please retry the post ..."). state.json still
said SCHEDULED because nobody read Buffer after the slot, and the owner had to reschedule
the post by hand. Rules implemented here:

1. An "error" read from Buffer is recorded as BUFFER_ERROR with the provider message.
2. A BUFFER_ERROR post is rescheduled in place (same Buffer post ID, never createPost) to
   the next valid 10h/18h BRT slot from autonomous_production.choose_slot, so
   mission14_policy.allowed_slot (<=3 per 7 rolling days, >=48 h) is unchanged. At most
   MAX_RETRIES reschedules; then BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED, never a blind resend.
   A durable RETRY_UNKNOWN intent is checkpointed before the edit, like SUBMISSION_UNKNOWN.
3. A schedule changed in Buffer outside the automation (e.g. the owner's manual retry) is
   adopted only if it is a preferred slot that passes the same cadence check; otherwise
   the post stays BLOCKED_SCHEDULE_MISMATCH for the owner.
Reschedule mutation (owner, 2026-12-09, from the official Buffer GraphQL reference):
"MUTATION editPost ( input : EditPostInput ! ) : PostActionPayload !". There is no updatePost,
updatePostSchedule, UpdatePostInput or PostUpdateInput (this replaces the earlier updatePost
note). The input carries {id, mode: "customScheduled", dueAt: ISO 8601 with offset}.
It goes through the existing authenticated buffer_runner.Client (same
https://api.buffer.com GraphQL endpoint as createPost). Only `__typename` is selected from
the result, and success is decided by reading the post back (status scheduled at the new
dueAt), never by the mutation response alone. If Buffer rejects the document at validation,
nothing executed: the post becomes BLOCKED_BUFFER_RESCHEDULE_REJECTED; nothing is resent.
"""
import datetime as dt
from zoneinfo import ZoneInfo

BRT = ZoneInfo('America/Sao_Paulo')
PREFERRED_HOURS = (10, 18)
MAX_RETRIES = 2            # Reschedules after the first failure: three attempts in total.
RETRY_LEAD = dt.timedelta(hours=2)
ERROR_QUERY = 'query($input: PostInput!) { post(input: $input) { id status error { message } } }'
RESCHEDULE_MUTATION = 'editPost'
RESCHEDULE_QUERY = """mutation($input: EditPostInput!) {
  editPost(input: $input) { __typename }
}"""
READ_QUERY = ('query($input: PostInput!) { post(input: $input) { '
              'id channelId status schedulingType dueAt sentAt externalLink } }')


def reschedule_input(buffer_post_id, target):
    """EditPostInput with only the schedule fields; nothing else on the post is changed."""
    return {'input': {'id': buffer_post_id, 'mode': 'customScheduled', 'dueAt': target}}
SAFE_REJECTIONS = ('GRAPHQL_VALIDATION_FAILED', 'BAD_USER_INPUT')


def retryable(state):
    return [e for e in state.get('posts', {}).values()
            if e.get('provider') == 'buffer' and e.get('status') == 'BUFFER_ERROR' and e.get('buffer_post_id')]


def existing_buffer_post(post, state):
    """ID of a state entry that already holds this episode at Buffer (same media or script)."""
    sha, script = (post.get('quality') or {}).get('sha256'), post.get('script_sha256')
    for key, entry in state.get('posts', {}).items():
        if key == post.get('id') or entry.get('provider') != 'buffer':
            continue
        if entry.get('status') == 'CANCELLED_EDITORIAL' and entry.get('buffer_status') == 'deleted':
            continue
        if (sha and entry.get('sha256') == sha) or (script and entry.get('script_sha256') == script):
            return key
    return None


def preferred(when):
    local = when.astimezone(BRT)
    return local.hour in PREFERRED_HOURS and (local.minute, local.second, local.microsecond) == (0, 0, 0)


def record_error(entry, message, now):
    """Count one provider error occurrence (call only on a transition into 'error')."""
    entry['buffer_error_count'] = int(entry.get('buffer_error_count') or 0) + 1
    entry['buffer_error'] = message
    entry.setdefault('buffer_error_history', []).append(
        {'observed_at': now.isoformat(), 'message': message, 'scheduled_at': entry.get('scheduled_at')})
    entry.update(status='BUFFER_ERROR', publicly_verified=False)


UNAVAILABLE = ('BUFFER_ERROR_MESSAGE_EMPTY', 'BUFFER_ERROR_MESSAGE_UNAVAILABLE')


def error_message(client, buffer_post_id, state):
    """Provider message; never raises. If the API rejects the field at validation, remember
    it so later runs skip the query (a failed call starts a short quota cooldown)."""
    capabilities = state.setdefault('buffer_api_capabilities', {})
    if capabilities.get('post_error_message') is False:
        return 'BUFFER_ERROR_MESSAGE_UNAVAILABLE'
    try:
        remote = client.call(ERROR_QUERY, {'input': {'id': buffer_post_id}})['post'] or {}
        capabilities['post_error_message'] = True
        return str(((remote.get('error') or {}).get('message')) or 'BUFFER_ERROR_MESSAGE_EMPTY')[:500]
    except RuntimeError as exc:
        if 'GRAPHQL_VALIDATION_FAILED' in str(exc):
            capabilities['post_error_message'] = False
        return 'BUFFER_ERROR_MESSAGE_UNAVAILABLE'
    except (KeyError, TypeError, AttributeError):
        return 'BUFFER_ERROR_MESSAGE_UNAVAILABLE'


def note_external_retry(entry, message, now):
    """A Buffer error that was retried outside the automation (e.g. the owner rescheduled
    the same post by hand): it counts as one failure and one reschedule."""
    if any(h.get('message') == message and h.get('observed_status') == 'scheduled'
           for h in entry.get('buffer_error_history', [])):
        return False
    entry['buffer_error_count'] = int(entry.get('buffer_error_count') or 0) + 1
    entry['buffer_retry_count'] = int(entry.get('buffer_retry_count') or 0) + 1
    entry['buffer_error'] = message
    entry.setdefault('buffer_error_history', []).append(
        {'observed_at': now.isoformat(), 'message': message, 'observed_status': 'scheduled',
         'note': 'Error retried in Buffer outside the automation; same Buffer post kept'})
    return True


def next_slot(queue, state, post_id, now):
    """Next valid preferred slot, ignoring only this post's own old reservation."""
    from autonomous_production import choose_slot
    from mission14_policy import require_schedule
    others_queue = dict(queue, posts=[p for p in queue.get('posts', []) if p.get('id') != post_id])
    others_state = dict(state, posts={k: v for k, v in state.get('posts', {}).items() if k != post_id})
    _, when = choose_slot(others_queue, others_state, now + RETRY_LEAD)
    if not preferred(when):
        raise ValueError('RETRY_SLOT_NOT_PREFERRED')
    require_schedule({'id': post_id, 'scheduled_at': when.isoformat()}, queue, state)
    return when


def adopt_remote_schedule(entry, post_id, remote_due, queue, state, now):
    """Accept a Buffer-side reschedule only when it is a valid preferred slot."""
    from mission14_policy import require_schedule
    local = remote_due.astimezone(BRT)
    try:
        if not preferred(local) or local < now + dt.timedelta(minutes=5):
            raise ValueError('REMOTE_SCHEDULE_NOT_A_FUTURE_PREFERRED_SLOT')
        require_schedule({'id': post_id, 'scheduled_at': local.isoformat()}, queue, state)
    except ValueError as exc:
        entry['schedule_mismatch_reason'] = str(exc)
        return False
    entry.setdefault('original_scheduled_at', entry.get('scheduled_at'))
    entry.setdefault('schedule_history', []).append(
        {'from': entry.get('scheduled_at'), 'to': local.isoformat(), 'source': 'buffer_remote_reconciled',
         'observed_at': now.isoformat()})
    entry.update(scheduled_at=local.isoformat(), status='SCHEDULED', schedule_source='buffer_remote_reconciled')
    entry.pop('schedule_mismatch_reason', None)
    return True


def retry(client, entry, post, queue, state, channel_id, now, checkpoint, verify_hosted, record_remote):
    """Reschedule one BUFFER_ERROR post in place. Returns the resulting status."""
    from mission14_policy import require_output
    if int(entry.get('buffer_retry_count') or 0) >= MAX_RETRIES:
        entry.update(status='BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED',
                     blocked_reason=f"Buffer error after {entry.get('buffer_retry_count')} reschedules: "
                                    f"{entry.get('buffer_error')}; owner action required, never resent blindly")
        return entry['status']
    try:
        if post is None:
            raise ValueError('RETRY_QUEUE_ENTRY_MISSING')
        if post['quality'].get('sha256') != entry.get('sha256'):
            raise ValueError('RETRY_MEDIA_HASH_CHANGED')
        require_output(post['quality'])
        verify_hosted(post)  # The same reviewed MP4 must still be served.
        when = next_slot(queue, state, post['id'], now)
    except (ValueError, KeyError) as exc:
        entry.update(status='BLOCKED_BUFFER_RETRY_GUARD', blocked_reason=str(exc))
        return entry['status']
    target = when.isoformat()
    client.check_budget(required=2)  # Before any intent: a cooldown leaves BUFFER_ERROR untouched.
    entry['buffer_retry_count'] = int(entry.get('buffer_retry_count') or 0) + 1
    entry.setdefault('schedule_history', []).append(
        {'from': entry.get('scheduled_at'), 'to': target, 'source': 'automatic_retry_after_buffer_error',
         'error': entry.get('buffer_error'), 'attempt': entry['buffer_retry_count'], 'at': now.isoformat()})
    entry.update(status='RETRY_UNKNOWN', retry_target=target,
                 recovery='Reschedule of the existing Buffer post in flight; reconcile by ID before any action')
    checkpoint(state)  # Durable intent before the external write.
    try:
        result = client.call(RESCHEDULE_QUERY, reschedule_input(entry['buffer_post_id'], target)).get(RESCHEDULE_MUTATION)
    except RuntimeError as exc:
        if any(code in str(exc) for code in SAFE_REJECTIONS):
            entry.update(status='BLOCKED_BUFFER_RESCHEDULE_REJECTED', blocked_reason=str(exc))
            entry.pop('retry_target', None)
            return entry['status']
        raise  # Uncertain: RETRY_UNKNOWN stays for read-only reconciliation.
    entry['schedule_history'][-1]['buffer_response_type'] = str((result or {}).get('__typename'))[:80]
    # The read-back decides: scheduled at the target dueAt completes the retry; anything else
    # is recorded as read (e.g. still "error": BUFFER_ERROR again, bounded by MAX_RETRIES).
    fetched = client.call(READ_QUERY, {'input': {'id': entry['buffer_post_id']}})['post']
    finish(entry, fetched, channel_id, record_remote)
    checkpoint(state)
    return entry['status']


def finish(entry, remote, channel_id, record_remote):
    """Complete a RETRY_UNKNOWN intent from a read of the same Buffer post."""
    from tiktok_runner import parse_time
    target = entry.get('retry_target')
    if target and remote.get('status') == 'scheduled' and parse_time(remote.get('dueAt')) == parse_time(target):
        entry.setdefault('original_scheduled_at', entry.get('scheduled_at'))
        entry['scheduled_at'] = target
        entry.pop('retry_target', None)
        entry['recovery'] = 'Rescheduled in place after a Buffer error; same Buffer post, no new post'
    record_remote(entry, remote, channel_id)
