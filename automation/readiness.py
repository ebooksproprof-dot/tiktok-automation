"""Offline, secret-safe operational inventory; never treats diagnostics as publication."""
import json
import os
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]


def used_concepts(queue, state):
    """Concepts already taken, except those an archive entry explicitly released."""
    from archive import released_ids
    freed = released_ids()
    used = {p.get('concept') for p in queue.get('posts', []) if p.get('id') not in freed}
    used.update(p.get('concept') for key, p in state.get('posts', {}).items() if key not in freed)
    return used


def inspect(queue, state, concepts, media_bytes, environ):
    used = used_concepts(queue, state)
    remaining = len(set(concepts) - used)
    blockers = []
    provider = environ.get('PUBLISHING_PROVIDER', '').strip()
    if not provider:
        blockers.append('PROVIDER_NOT_SELECTED: configure PUBLISHING_PROVIDER after a read-only connection test')
    if provider == 'buffer' or not provider:
        for name in ('BUFFER_API_KEY', 'BUFFER_CHANNEL_ID'):
            if not environ.get(name, '').strip():
                blockers.append(name + '_MISSING')
    if remaining < 2:
        blockers.append('CATALOG_EXHAUSTED: fewer than two unused concepts; do not recycle old scripts')
    from flow_supersede import is_superseded
    pending = [p for p in queue.get('posts', []) if p.get('id') not in state.get('posts', {})
               and not is_superseded(p, state)]
    import archive
    registry = archive.load()
    pending_states, archived, rejected = {}, [], []
    for p in pending:
        key = str(p.get('id'))
        entry = archive.record(p, registry)
        if entry:  # Out of the pending list; kept, with its reason, for traceability.
            pending_states[key] = 'ARCHIVED'
            archived.append({'id': key, 'reason': entry.get('reason'),
                             'concept_released': entry.get('release_concept') is True})
            continue
        status = str(p.get('publishing_status') or '')
        if status.startswith('EDITORIALLY_REJECTED') or (p.get('approved') is False and p.get('editorial_rejection')):
            # Already decided: rejected is not "awaiting review" and blocks nothing.
            pending_states[key] = status or 'EDITORIALLY_REJECTED'
            rejected.append(key + ': ' + pending_states[key])
            continue
        reasons = []
        if not p.get('quality', {}).get('editorial_approved'):
            reasons.append('EDITORIAL_REVIEW_REQUIRED')
        if not p.get('publication_provider'):
            reasons.append('POST_ROUTE_NOT_ASSIGNED')
        pending_states[key] = 'AWAITING_' + '_AND_'.join(reasons) if reasons else 'READY'
        if reasons:
            blockers.append(key + ': ' + ', '.join(reasons))
    if environ.get('MEDIA_STORAGE') != 'release' and media_bytes + 40_000_000 > 200_000_000:
        blockers.append('MEDIA_BUDGET_LOW: next pair may exceed existing source-repository storage cap')
    return dict(checked_at=datetime.now(timezone.utc).isoformat(),
                status='BLOCKED' if blockers else 'LOCAL_CHECKS_ONLY',
                unused_concepts=remaining, media_bytes=media_bytes, blockers=blockers,
                pending_states=pending_states, rejected=rejected, archived=archived,
                note='No authentication, public publication, alert delivery or unlimited capacity is inferred.')


def main():
    from render_daily import IDEAS, SOURCE
    from content_catalog import rotate
    import visual_library as visual
    queue = json.loads((ROOT/'automation/queue.json').read_text())
    state = json.loads((ROOT/'automation/state.json').read_text())
    size = sum(p.stat().st_size for p in (ROOT/'public/rendered').rglob('*.mp4'))
    result = inspect(queue, state, [i[0] for i in IDEAS], size, os.environ)
    previous = visual.history(queue, state)
    legacy = ROOT/'automation/visual_history.json'
    if legacy.exists():
        previous.append(json.loads(legacy.read_text()))
    used = used_concepts(queue, state)
    eligible = [i for i in rotate(IDEAS, queue, state) if i[0] not in used and
                visual.preflight([SOURCE[k] for k in i[1]], previous)]
    source_count = len({SOURCE[k] for i in eligible for k in i[1]})
    result.update(visually_eligible_scripts=len(eligible), unused_visual_sources=source_count,
                  distinct_video_upper_bound=min(len(eligible), source_count),
                  monthly_60_original_videos_proven=False)
    if min(len(eligible), source_count) < 2:
        result['blockers'].append('VISUAL_CATALOG_LOW: fewer than two possible original videos; add reviewed sources')
        result['status'] = 'BLOCKED'
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
            out.write('## Operational readiness: ' + result['status'] + '\n\n')
            out.write('\n'.join('- ' + reason for reason in result['blockers']) + '\n\n')
            out.write(result['note'] + '\n')
    # This diagnostic is informational; the real publishing step retains its failure status.


if __name__ == '__main__':
    main()
