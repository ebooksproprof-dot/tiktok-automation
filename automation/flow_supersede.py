"""Supersede a queued post that never reached a provider, so its episode can be reprocessed.

Owner request (2026-12-08): casasem-2026-12-08-1 was queued without the editorial receipt;
its Drive folder will return to entrada/ and be processed from scratch. This marks the old
queue entry with the existing cancellation convention (approved=False, consented_at=None,
EDITORIALLY_REJECTED_*), so the runner never sends it and choose_slot releases its slot,
and marks the inventory record SUPERSEDED so ingestion treats the folder as new.
It never approves anything, never touches a post a provider already has, and deletes nothing.
"""
import argparse
import datetime as dt
import json

SUPERSEDED = 'EDITORIALLY_REJECTED_SUPERSEDED'


def is_superseded(post, state):
    """A superseded entry that no provider ever received: nothing to send or reconcile."""
    return (str(post.get('publishing_status') or '').startswith(SUPERSEDED) and post.get('approved') is False
            and post.get('id') not in (state.get('posts') or {}))


def supersede(queue, state, inventory, post_id, reason, now=None):
    now = (now or dt.datetime.now(dt.timezone.utc)).isoformat()
    post = next((p for p in queue.get('posts', []) if p.get('id') == post_id), None)
    if post is None:
        raise ValueError('SUPERSEDE_POST_NOT_IN_QUEUE')
    if post_id in state.get('posts', {}):
        raise ValueError('SUPERSEDE_REFUSED_PROVIDER_ALREADY_HAS_POST_RECONCILE_FIRST')
    if not is_superseded(post, state):
        post.update(previous_publishing_status=post.get('publishing_status'), previous_approved=post.get('approved'),
                    previous_consented_at=post.get('consented_at'), approved=False, consented_at=None,
                    publishing_status=SUPERSEDED, superseded_at=now, superseded_reason=reason)
    matches = [(key, e) for key, e in inventory.get('episodes', {}).items() if e.get('post_id') == post_id]
    for key, entry in matches:
        if entry.get('status') != 'SUPERSEDED':
            previous = {k: v for k, v in entry.items() if k != 'superseded_history'}
            inventory['episodes'][key] = {
                'folder': entry.get('folder'), 'drive_folder_id': entry.get('drive_folder_id', key),
                'status': 'SUPERSEDED', 'superseded_post_id': post_id, 'superseded_at': now, 'reason': reason,
                'reprocess_when_in_entrada': True,
                'superseded_history': entry.get('superseded_history', []) + [previous]}
    return {'post_id': post_id, 'queue_status': post['publishing_status'], 'inventory_records': [k for k, _ in matches]}


if __name__ == '__main__':
    import os
    from video_stock import GitHubStore
    parser = argparse.ArgumentParser()
    parser.add_argument('--post-id', required=True)
    parser.add_argument('--reason', required=True)
    args = parser.parse_args()
    token = os.environ['GH_TOKEN']
    queue_store = GitHubStore(token, path='automation/queue.json', validate=False)
    inventory_store = GitHubStore(token, path='automation/flow_inventory.json', validate=False)
    queue, queue_rev = queue_store.load()
    state, _ = GitHubStore(token, path='automation/state.json', validate=False).load()
    inventory, inventory_rev = inventory_store.load()
    result = supersede(queue, state, inventory, args.post_id, args.reason)
    queue_store.save(queue, queue_rev)
    inventory_store.save(inventory, inventory_rev)
    print(json.dumps(result, ensure_ascii=False, indent=2))
