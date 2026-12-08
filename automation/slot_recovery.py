"""Move never-sent queue entries whose slot already passed to the next valid slot.

Permanent rule (owner, 2026-12-08): an approved episode that missed its time before any
provider received it is rescheduled, never dropped and never sent late. The new slot comes
from autonomous_production.choose_slot, so mission14_policy.allowed_slot (<=3 per 7 rolling
days, >=48 h apart) and the 10h/18h America/Sao_Paulo preference stay the only cadence rules.
Only the reservation time moves: approval, receipts, media and hashes are untouched. A post
the provider has (any state.json entry, incl. SUBMISSION_UNKNOWN) is never moved: reconcile.
A post that would still be blocked by the output contract is left where it is, so a broken
entry never takes a future slot from a publishable one.
"""
import datetime as dt
import json

RECOVERY = 'MISSED_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE'
HANDOFF_LEAD = dt.timedelta(hours=2)


def _publishable(post):
    quality = post.get('quality') or {}
    if post.get('approved') is not True or not post.get('consented_at'):
        return False
    if quality.get('editorial_approved') is not True or quality.get('technical_pass') is not True:
        return False
    try:
        from mission14_policy import require_output
        require_output(quality)
    except (ValueError, KeyError):
        return False
    return True


def missed(queue, state, now):
    from flow_supersede import is_superseded
    from reviewed_episode_stage import missed_before_submission
    return [p for p in queue.get('posts', [])
            if p.get('publication_provider') == 'buffer' and str(p.get('id', '')).startswith('casasem-')
            and not is_superseded(p, state) and missed_before_submission(p, state, now)]


def recover(queue, state, now=None):
    """Reschedule in place; returns [{post_id, from, to}] and the entries left blocked."""
    from autonomous_production import choose_slot
    now = now or dt.datetime.now(dt.timezone.utc)
    moved, skipped = [], []
    for post in sorted(missed(queue, state, now), key=lambda p: p['scheduled_at']):
        if not _publishable(post):
            skipped.append({'post_id': post['id'], 'scheduled_at': post['scheduled_at'],
                            'reason': 'NOT_PUBLISHABLE_LEFT_IN_PLACE'})
            continue
        others = dict(queue, posts=[p for p in queue['posts'] if p is not post])
        _, when = choose_slot(others, state, now + HANDOFF_LEAD)
        previous = post['scheduled_at']
        post.setdefault('original_scheduled_at', previous)
        post.update(scheduled_at=when.isoformat(), schedule_recovery=RECOVERY,
                    schedule_recovered_at=now.isoformat())
        moved.append({'post_id': post['id'], 'from': previous, 'to': post['scheduled_at']})
    return moved, skipped


def mirror_inventory(inventory, moved):
    """Keep flow_inventory.json in step with the queue for rescheduled Flow posts."""
    for item in moved:
        for entry in inventory.get('episodes', {}).values():
            if entry.get('post_id') == item['post_id'] and entry.get('status') == 'QUEUED':
                entry.setdefault('original_scheduled_at', entry.get('scheduled_at'))
                entry.update(scheduled_at=item['to'], schedule_recovery=RECOVERY)
    return inventory


def mirror_ledger(ledger, moved):
    """Same pre-submission reslot mirror as mission15_stage.register_output; never creates
    an output entry and never touches a reconciled or publicly verified receipt."""
    changed = False
    for item in moved:
        old = (ledger.get('outputs') or {}).get(item['post_id'])
        if old and old.get('status') == 'QUEUED' and old.get('publicly_verified') is not True:
            old.setdefault('original_scheduled_at', old.get('scheduled_at'))
            old.update(scheduled_at=item['to'], schedule_recovery=RECOVERY)
            changed = True
    return changed


if __name__ == '__main__':
    import argparse
    import os
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='Read local files and print the plan only')
    args = parser.parse_args()
    if args.dry_run:
        from pathlib import Path
        root = Path(__file__).parent
        queue = json.loads((root/'queue.json').read_text()); state = json.loads((root/'state.json').read_text())
        moved, skipped = recover(queue, state)
        print(json.dumps({'dry_run': True, 'moved': moved, 'skipped': skipped}, ensure_ascii=False, indent=2))
        raise SystemExit(0)
    from video_stock import GitHubStore
    token = os.environ['GH_TOKEN']
    queue_store = GitHubStore(token, path='automation/queue.json', validate=False)
    queue, revision = queue_store.load()
    state, _ = GitHubStore(token, path='automation/state.json', validate=False).load()
    moved, skipped = recover(queue, state)
    if moved:
        queue_store.save(queue, revision)
        ledger_store = GitHubStore(token, path='automation/production_state.json', validate=False)
        ledger, ledger_rev = ledger_store.load()
        if mirror_ledger(ledger, moved):
            ledger_store.save(ledger, ledger_rev)
        inventory_store = GitHubStore(token, path='automation/flow_inventory.json', validate=False)
        inventory, inventory_rev = inventory_store.load()
        if any(e.get('post_id') in {m['post_id'] for m in moved} for e in inventory.get('episodes', {}).values()):
            inventory_store.save(mirror_inventory(inventory, moved), inventory_rev)
    print(json.dumps({'moved': moved, 'skipped': skipped}, ensure_ascii=False, indent=2))
