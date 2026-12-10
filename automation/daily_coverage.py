"""Read-only daily delivery gate. Run AFTER reconciliation and state persistence."""
import datetime as dt
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo('America/Sao_Paulo')


def stamp(value):
    if isinstance(value, dict):
        result = dt.datetime.fromisoformat(value['dateTime'].replace('Z', '+00:00'))
        return result if result.tzinfo else result.replace(tzinfo=ZoneInfo(value['timezone']))
    result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not result.tzinfo:
        raise ValueError('Timezone required')
    return result


def confirmed_live_tests(queue, state, day):
    """An owner-authorized, completed off-slot proof is extra to the regular routine.

    Unknown/scheduled outcomes still consume capacity. This never marks an
    ordinary missing slot as published or exempts it from the delivery gate.
    """
    confirmed = set()
    for post in queue.get('posts', []):
        entry = state.get('posts', {}).get(post.get('id'), {})
        from experimental81.wan104_policy import is_trial
        authorized = (post.get('approval_scope') == 'mission102_owner_authorized_automated_quality_and_license_checks'
                      or is_trial(post))
        if (not authorized
                or entry.get('status') != 'PUBLISH_COMPLETE' or entry.get('publicly_verified') is not True
                or entry.get('public_visibility_evidence', {}).get('public_playback_verified') is not True
                or not entry.get('buffer_post_id') or not entry.get('public_urls')
                or not entry.get('sha256') or entry['sha256'] != post.get('quality', {}).get('sha256')):
            continue
        try:
            when = stamp(post['scheduled_at']).astimezone(TZ)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        from mission14_policy import PUBLICATION_HOURS, LEGACY_PUBLICATION_HOURS
        ordinary = (when.hour in PUBLICATION_HOURS + LEGACY_PUBLICATION_HOURS
                    and when.minute == when.second == when.microsecond == 0)
        if when.date() == day and not ordinary:
            confirmed.add(post['id'])
    return confirmed


def inspect(queue, state, now):
    from flow_supersede import is_superseded
    day = now.astimezone(TZ).date()
    rows = []
    from mission14_policy import PUBLICATION_HOURS
    for hour in PUBLICATION_HOURS:
        due = dt.datetime.combine(day, dt.time(hour), TZ)
        submitted, drafts = [], []
        for source, entries in ((submitted, state.get('posts', {}).values()),
                                # A queue entry the provider already holds is covered by its state.json
                                # slot (it may have been rescheduled after a Buffer error), not a draft.
                                (drafts, [p for p in queue.get('posts', []) if not is_superseded(p, state)
                                          and p.get('id') not in state.get('posts', {})])):
            for entry in entries:
                try:
                    if stamp(entry.get('scheduled_at')) == due:
                        source.append(entry)
                except (ValueError, TypeError, AttributeError, KeyError):
                    continue
        verified = [p for p in submitted if p.get('status') == 'PUBLISH_COMPLETE'
                    and p.get('publicly_verified') is True and p.get('public_urls')]
        if len(submitted) > 1:
            status = 'MULTIPLE_RESERVATIONS_REVIEW_REQUIRED'
        elif verified:
            status = 'PUBLISHED_PROVIDER_CONFIRMED'
        elif submitted:
            status = submitted[0].get('status', 'UNKNOWN')
            if status in ('SCHEDULED', 'SENDING') and now > due + dt.timedelta(hours=2):
                status = 'PUBLICATION_OVERDUE'
        elif drafts:
            status = 'NOT_SUBMITTED_REVIEW_ROUTE_OR_CONSENT_REQUIRED'
        else:
            status = 'NO_VIDEO'
        covered = status in ('PUBLISHED_PROVIDER_CONFIRMED', 'SCHEDULED', 'SENDING')
        # Before the lead window, report the gap without paging for unrendered future work.
        blocking = not covered and now >= due - dt.timedelta(hours=1)
        rows.append(dict(scheduled_at=due.isoformat(), status=status, blocking=blocking))
    return dict(day=str(day), slots=rows, blocked=any(r['blocking'] for r in rows),
                note='Provider evidence only; this does not prove sustained autonomous production.')


def main():
    root = Path(__file__).resolve().parent
    result = inspect(json.loads((root/'queue.json').read_text()),
                     json.loads((root/'state.json').read_text()), dt.datetime.now(dt.timezone.utc))
    # Mission14: audit actual reservations, not an obligation to fill two daily slots.
    result['slots'] = [r for r in result['slots'] if r['status'] != 'NO_VIDEO']
    result['blocked'] = any(r['blocking'] for r in result['slots'])
    result['cadence'] = 'quality_first_max_3_per_rolling_week_min_48h_spacing'
    print(json.dumps(result, indent=2))
    summary = os.getenv('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a') as out:
            out.write('\n## Daily delivery coverage\n\n')
            for row in result['slots']:
                out.write('- ' + row['scheduled_at'] + ': ' + row['status'] + '\n')
    return 2 if result['blocked'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
