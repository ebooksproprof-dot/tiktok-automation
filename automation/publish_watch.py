"""Wake the publication runner whenever queued work is due; never publishes by itself.

Why (2026-12-08): casasem-2026-12-08-2 was due at 18:00 BRT, but after the 16:06 BRT run no
runner started. tiktok-online-runner.yml depends on workflow_run events and on scheduled
runs, and GitHub delivered today's 17:07/18:17 BRT schedules hours late or not at all.
This watcher is cheap (stdlib only, no Buffer call, no secret but the workflow token) and
runs every 20 minutes; it dispatches the full runner only when there is due work:
  - SUBMIT_BEFORE_SLOT: an approved, publishable, never-sent entry whose slot is within the
    runner's submission window (5 min .. LOOKAHEAD_HOURS ahead). Buffer receives
    dueAt=scheduled_at, so publication happens exactly at the reserved 10h/18h slot.
  - MISSED_SLOT_RESLOT: the slot passed before any provider write; the runner's
    slot_recovery step moves it to the next valid cadence slot (it is never sent late).
  - VERIFY_AFTER_SLOT: a Buffer post whose time passed still lacks public verification.
It changes no file, schedule, approval or cadence rule; the runner keeps every gate.
"""
import datetime as dt
import json
import os
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent
REPO = 'ebooksproprof-dot/tiktok-automation'
RUNNER = 'tiktok-online-runner.yml'
MIN_LEAD = dt.timedelta(minutes=5)       # buffer_runner.prepare refuses anything closer.
MISSED_MARGIN = dt.timedelta(minutes=30)  # reviewed_episode_stage.MISSED_SLOT_MARGIN
VERIFY_FOR = dt.timedelta(hours=48)       # Stop waking for an old unverified post after this.
RECHECK = dt.timedelta(minutes=30)        # buffer_runner.pending_reconciliation throttle.
QUIET = dt.timedelta(minutes=25)          # Do not stack runner runs.


def _time(value):
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def due_work(queue, state, now):
    from buffer_runner import LOOKAHEAD_HOURS
    from flow_supersede import is_superseded
    from slot_recovery import _publishable
    work, posts = [], state.get('posts') or {}
    for post in queue.get('posts', []):
        if (post.get('publication_provider') != 'buffer' or not str(post.get('id', '')).startswith('casasem-')
                or post.get('id') in posts or is_superseded(post, state)
                or post.get('publishing_status') != 'READY_FOR_EXISTING_BUFFER_RUNNER' or not _publishable(post)):
            continue
        when = _time(post.get('scheduled_at'))
        if when is None:
            continue
        if when < now + MISSED_MARGIN:
            work.append({'reason': 'MISSED_SLOT_RESLOT', 'post_id': post['id'], 'scheduled_at': post['scheduled_at']})
        elif when <= now + dt.timedelta(hours=LOOKAHEAD_HOURS):
            work.append({'reason': 'SUBMIT_BEFORE_SLOT', 'post_id': post['id'], 'scheduled_at': post['scheduled_at']})
    for key, entry in posts.items():
        if (entry.get('provider') != 'buffer' or not entry.get('buffer_post_id') or entry.get('publicly_verified')
                or entry.get('status') in ('FAILED', 'CANCELLED_EDITORIAL')):
            continue
        due = _time(entry.get('scheduled_at'))
        checked = _time(entry.get('last_reconcile_attempt_at') or entry.get('last_checked_at'))
        if due and now - VERIFY_FOR <= due <= now and (checked is None or checked < due or now >= checked + RECHECK):
            work.append({'reason': 'VERIFY_AFTER_SLOT', 'post_id': key, 'scheduled_at': entry.get('scheduled_at')})
    return work


def runner_busy(runs, now):
    for run in runs:
        if run.get('status') in ('queued', 'in_progress', 'waiting', 'requested', 'pending'):
            return 'RUNNER_ALREADY_QUEUED_OR_RUNNING'
        created = _time(run.get('created_at'))
        if created and now - created < QUIET:
            return 'RUNNER_STARTED_RECENTLY'
    return None


def _api(token, method, path, body=None):
    request = urllib.request.Request(f'https://api.github.com/repos/{REPO}/{path}', method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                                              'User-Agent': 'casasemesforco-publication-watch'})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read()
        return json.loads(raw) if raw else {}


def main(now=None, api=_api):
    now = now or dt.datetime.now(dt.timezone.utc)
    queue = json.loads((ROOT/'queue.json').read_text())
    state = json.loads((ROOT/'state.json').read_text())
    work = due_work(queue, state, now)
    result = {'at': now.isoformat(), 'work': work, 'dispatched': False}
    if work:
        token = os.environ['GH_TOKEN']
        runs = api(token, 'GET', f'actions/workflows/{RUNNER}/runs?per_page=5').get('workflow_runs', [])
        busy = runner_busy(runs, now)
        if busy:
            result['skipped'] = busy
        else:
            api(token, 'POST', f'actions/workflows/{RUNNER}/dispatches', {'ref': 'main'})
            result['dispatched'] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    main()
