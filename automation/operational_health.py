"""Persist actionable, deduplicated incidents and separate production states."""
import datetime as dt
import json
from pathlib import Path
from collections import Counter
from autonomous_production import stock_status
from editorial_policy import reason, date

ROOT = Path(__file__).resolve().parent


def missing_reservations(queue,state,now):
    """Audit actual reservations; the preferred hours are not a daily obligation."""
    merged={p['id']:dict(p) for p in queue.get('posts',[])}
    for key,receipt in state.get('posts',{}).items():
        merged[key]={**merged.get(key,{}),**receipt}
    missing=set()
    for entry in merged.values():
        when=date(entry)
        if not when or not now-dt.timedelta(days=2)<=when<=now-dt.timedelta(hours=2):continue
        status=entry.get('status')
        if status=='CANCELLED_EDITORIAL' and entry.get('buffer_status')=='deleted':continue
        reserved=(entry.get('approved') is True or bool(entry.get('buffer_post_id'))
            or status in ('SCHEDULED','SENDING','PUBLISH_COMPLETE','PUBLICATION_OVERDUE',
                          'AWAITING_PUBLIC_EVIDENCE','SUBMISSION_UNKNOWN'))
        verified=status=='PUBLISH_COMPLETE' and entry.get('publicly_verified') is True
        if reserved and not verified:missing.add(when.isoformat())
    return sorted(missing)


PRIVATE_TEST_PRIVACY = {'SELF_ONLY'}


def private_test(entry):
    """A private integration test can never become a public publication."""
    return entry.get('privacy_level') in PRIVATE_TEST_PRIVACY and not entry.get('provider')


def owner_voice_decision(voice, reviews, queue, state):
    """Complete reviewed videos held only by the owner's listening decision."""
    if voice.get('status') == 'APPROVED' and voice.get('perceptual_review_approved') is True:
        return None
    handed_off = ({p.get('quality', {}).get('sha256') for p in queue.get('posts', [])}
                  | {e.get('sha256') for e in state.get('posts', {}).values()})
    waiting = sorted(r.get('id') or sha for sha, r in reviews.get('videos', {}).items()
                     if r.get('status') == 'APPROVED' and sha not in handed_off)
    return {'voice_status': voice.get('status'), 'candidate': voice.get('selected_candidate_id'),
            'complete_videos_waiting': waiting,
            'action': 'Owner listening decision only; never recorded automatically'}


def wan16_lifecycle(wan16, reviews, now):
    counts = Counter()
    for clip in wan16.get('clips', []):
        status = reviews.get('sources', {}).get(clip.get('sha256'), {}).get('status')
        counts['wan16_scenes_approved' if status == 'APPROVED' else
               'wan16_scenes_rejected' if status == 'REJECTED' else 'wan16_scenes_pending_review'] += 1
    counts['wan16_scenes_generated'] = len(wan16.get('clips', []))
    until = (wan16.get('last_wait') or {}).get('not_before')
    waiting = bool(until) and dt.datetime.fromisoformat(until) > now
    return dict(counts), ({'not_before': until} if waiting else None)


def inspect(queue, state, producer, wan, now, voice=None, reviews=None, wan16=None):
    stock = stock_status(queue, state, now)
    issues = {}
    def add(code, details): issues[code] = {'code': code, 'details': details}
    if stock['refill_needed']: add('STOCK_BELOW_TARGET', {k:stock[k] for k in ('ready','refill_needed','held_uncertain')})
    repeated = []
    previous = {'posts': []}
    for p in sorted(queue.get('posts', []), key=lambda p: date(p) or now):
        why = reason(p, previous, {'posts': {}}, now=date(p) or now)
        if why: repeated.append({'id': p['id'], 'reason': why})
        previous['posts'].append(p)
    future_repeated = [p for p in repeated if any(q['id']==p['id'] and date(q) and date(q)>now and (q.get('approved') is True or state.get('posts', {}).get(q['id'], {}).get('status') in ('SCHEDULED','SENDING')) for q in queue['posts'])]
    if future_repeated: add('SIMILAR_FUTURE_CONTENT', future_repeated)
    from editorial_topics import ideas
    available_ideas = len(ideas(queue, state))
    if available_ideas < 4: add('EDITORIAL_CATALOG_LOW', {'eligible_tips':available_ideas, 'not_approved_videos':True})
    failures = Counter(c.get('error') for c in producer.get('candidates', {}).values() if c.get('error'))
    if failures: add('PRODUCTION_SOURCE_HOLDS', dict(failures))
    if producer.get('last_run', {}).get('status') == 'NO_VALID_OUTPUT':
        add('NO_APPROVED_PRODUCTION_OUTPUT', producer['last_run'])
    if wan.get('last_wait', {}).get('not_before'):
        until = dt.datetime.fromisoformat(wan['last_wait']['not_before'])
        if until > now: add('WAN_FREE_QUOTA_WAIT', {'not_before':until.isoformat()})
    unknown = [k for k,v in wan.get('requests', {}).items() if v.get('status') in ('UNKNOWN_NO_RETRY','INTENT_RECORDED_NO_RETRY')]
    if unknown: add('WAN_REQUEST_RESULT_UNKNOWN', {'count':len(unknown)})
    if any('LICENSE' in str(k) or 'RIGHTS' in str(k) for k in failures): add('SOURCE_LICENSE_HOLD', {'review_required':True})
    private = sorted(k for k,e in state.get('posts', {}).items() if private_test(e))
    bad = [k for k,e in state.get('posts', {}).items() if k not in private and (e.get('status') in
           ('FAILED','PUBLICATION_OVERDUE','SUBMISSION_UNKNOWN','AWAITING_PUBLIC_EVIDENCE','BLOCKED_SCHEDULE_MISMATCH',
            'BUFFER_ERROR','RETRY_UNKNOWN','BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED','BLOCKED_BUFFER_RESCHEDULE_REJECTED',
            'BLOCKED_BUFFER_RETRY_GUARD')
           or (e.get('status')=='PUBLISH_COMPLETE' and e.get('publicly_verified') is not True))]
    if bad: add('PUBLICATION_RECONCILIATION_REQUIRED', {'ids':bad})
    missing=missing_reservations(queue,state,now)
    if missing: add('EXPECTED_PUBLICATION_NOT_VERIFIED', {'slots':missing})
    lifecycle = Counter()
    for c in wan.get('clips', []):
        review=wan.get('source_reviews', {}).get(c['sha256'], {})
        lifecycle['scenes_approved' if review.get('accepted') else 'scenes_generated']+=1
    lifecycle['scenes_preserved_unused']=len([c for c in wan.get('scene_bank', []) if not c.get('consumed_by')])
    lifecycle['scenes_rejected']=len(wan.get('rejected_clips', []))
    import archive
    registry=archive.load()
    for p in queue.get('posts', []):
        entry=state.get('posts', {}).get(p['id'], {})
        if p['id'] in private: lifecycle['private_integration_tests']+=1
        elif p['id'] not in state.get('posts', {}) and archive.is_archived(p, registry): lifecycle['videos_archived']+=1
        elif entry.get('status')=='PUBLISH_COMPLETE':
            lifecycle['published_verified' if entry.get('publicly_verified') else 'sent_unverified']+=1
        elif entry.get('status') in ('SCHEDULED','SENDING'): lifecycle['scheduled' if entry['status']=='SCHEDULED' else 'sending']+=1
        elif p.get('approved') is False: lifecycle['videos_rejected']+=1
        elif p.get('quality', {}).get('technical_pass'): lifecycle['videos_approved' if p.get('approved') else 'videos_assembled']+=1
    reviews = reviews or {}
    if voice is not None:
        decision = owner_voice_decision(voice, reviews, queue, state)
        if decision:
            add('OWNER_VOICE_APPROVAL_PENDING', decision)
            lifecycle['videos_waiting_owner_voice_approval'] = len(decision['complete_videos_waiting'])
    if wan16 is not None:
        counts, wait = wan16_lifecycle(wan16, reviews, now)
        lifecycle.update(counts)
        if wait: add('WAN16_FREE_QUOTA_WAIT', wait)
    return {'stock':stock, 'lifecycle':dict(lifecycle), 'active_incidents':issues,
            'historical_similar_scripts':len(repeated), 'public_confirmation_is_separate':True,
            'private_integration_tests':private}


def reconcile(old, snapshot, now):
    incidents=old.get('incidents', {})
    for code,entry in snapshot['active_incidents'].items():
        incident=incidents.setdefault(code, {'first_seen':now.isoformat(), 'occurrences':0})
        if 'resolved_at' in incident:
            # A code that comes back is reopened: an active incident never carries the
            # resolution of an earlier episode (it stayed behind before 2026-12-09).
            incident.setdefault('resolution_history', []).append(
                {'resolved_at': incident.pop('resolved_at'), 'reopened_at': now.isoformat()})
            incident['reopened_at'] = now.isoformat()
        incident.update(entry, active=True, last_seen=now.isoformat(), occurrences=incident['occurrences']+1)
    for code,entry in incidents.items():
        if code not in snapshot['active_incidents'] and entry.get('active'):
            entry.update(active=False,resolved_at=now.isoformat())
    return {'version':13,'at':now.isoformat(),**snapshot,'incidents':incidents}


def main():
    read=lambda name: json.loads((ROOT/name).read_text())
    path=ROOT/'operational_health.json'
    old=json.loads(path.read_text()) if path.exists() else {}
    result=reconcile(old,inspect(read('queue.json'),read('state.json'),read('production_state.json'),
                      read('experimental81/wan104_inventory.json'),dt.datetime.now(dt.timezone.utc),
                      voice=read('voice_identity.json'),reviews=read('photoreal_reviews.json'),
                      wan16=read('experimental81/wan16_inventory.json')),dt.datetime.now(dt.timezone.utc))
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'stock':result['stock'],'active_incidents':list(result['active_incidents']),'lifecycle':result['lifecycle']}))

if __name__=='__main__': main()
