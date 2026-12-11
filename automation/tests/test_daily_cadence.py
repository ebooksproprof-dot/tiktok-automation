"""Cadence decided by the owner on 2026-12-11: at most one publication per Sao Paulo day,
at least 18 h between publications, only 19h/21h. It replaces 3-in-7-days / 48 h.

Counted: confirmed publications (publicly_verified) and posts live in Buffer. Not counted:
attempts, Buffer errors and uncertain sends. An uncertain send still holds its own day
(it may still air), so a second post is never placed on that day. Fixtures are synthetic."""
import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autonomous_production as production
import buffer_retry
import buffer_runner
import mission14_policy as policy
import slot_recovery

BRT = ZoneInfo('America/Sao_Paulo')


def at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=BRT)


def live(when, **extra):
    entry = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'remote-' + when.isoformat(),
             'buffer_status': 'scheduled', 'publicly_verified': False, 'scheduled_at': when.isoformat()}
    entry.update(extra)
    return entry


def verified(when):
    return {'provider': 'buffer', 'status': 'PUBLISH_COMPLETE', 'publicly_verified': True,
            'scheduled_at': when.isoformat()}


class Rule(unittest.TestCase):
    def test_constants_replace_three_in_seven_and_48h(self):
        self.assertEqual(policy.MAX_PER_DAY, 1)
        self.assertEqual(policy.MIN_SPACING, dt.timedelta(hours=18))
        self.assertEqual(policy.PUBLICATION_HOURS, (19, 21))
        self.assertFalse(hasattr(policy, 'MAX_WEEKLY'))

    def test_one_per_day_on_consecutive_days_is_allowed(self):
        self.assertTrue(policy.allowed_slot(at(12, 19), [at(11, 19)]))  # 24 h
        self.assertTrue(policy.allowed_slot(at(12, 19), [at(11, 21)]))  # 22 h
        self.assertTrue(policy.allowed_slot(at(12, 21), [at(11, 19)]))  # 26 h
        # A whole week of daily posts is fine: there is no weekly cap anymore.
        week = [at(day, 19) for day in range(4, 11)]
        self.assertTrue(policy.allowed_slot(at(11, 19), week))

    def test_never_two_on_the_same_sao_paulo_day(self):
        self.assertFalse(policy.allowed_slot(at(11, 21), [at(11, 19)]))
        # Legacy off-window records still hold their day.
        self.assertFalse(policy.allowed_slot(at(11, 19), [at(11, 8)]))
        self.assertFalse(policy.allowed_slot(at(11, 21), [at(11, 0, 30)]))
        # The day is the Sao Paulo date, not the UTC date (19h BRT = 22h UTC, 21h BRT = 00h UTC next day).
        utc_next_day = dt.datetime(2026, 12, 12, 0, 30, tzinfo=dt.timezone.utc)  # 11/12 21h30 in BRT
        self.assertFalse(policy.allowed_slot(at(11, 19), [utc_next_day]))

    def test_never_less_than_18h_even_across_midnight(self):
        self.assertFalse(policy.allowed_slot(at(12, 19), [at(12, 1)]))  # Same day and 18 h exactly.
        self.assertFalse(policy.allowed_slot(at(12, 19), [at(12, 2)]))
        self.assertFalse(policy.allowed_slot(at(11, 21), [at(12, 10)]))  # Next day but 13 h.
        self.assertTrue(policy.allowed_slot(at(11, 19), [at(12, 13)]))   # 18 h, different days.

    def test_require_schedule_counts_buffer_and_verified_but_not_errors_or_unknown(self):
        post = {'id': 'new', 'scheduled_at': at(11, 21).isoformat()}
        for name, entry in (('verified', verified(at(11, 19))), ('buffer', live(at(11, 19)))):
            with self.subTest(name), self.assertRaisesRegex(ValueError, policy.CADENCE_ERROR):
                policy.require_schedule(post, {'posts': []}, {'posts': {'other': entry}})
        for name, entry in (('error', live(at(11, 19), status='BUFFER_ERROR', buffer_status='error')),
                            ('unknown', {'status': 'SUBMISSION_UNKNOWN', 'scheduled_at': at(11, 19).isoformat()}),
                            ('attempt', {'status': 'FAILED', 'scheduled_at': at(11, 19).isoformat()})):
            with self.subTest(name):
                policy.require_schedule(post, {'posts': []}, {'posts': {'other': entry}})

    def test_which_entries_hold_their_day(self):
        self.assertTrue(policy.holds_its_day(live(at(11, 19))))
        self.assertTrue(policy.holds_its_day({'status': 'SUBMISSION_UNKNOWN'}))
        self.assertTrue(policy.holds_its_day({'status': 'RETRY_UNKNOWN'}))
        self.assertTrue(policy.holds_its_day({'status': 'CANCELLED_EDITORIAL'}))  # Not yet verified deleted.
        self.assertFalse(policy.holds_its_day({'status': 'BUFFER_ERROR'}))
        self.assertFalse(policy.holds_its_day({'status': 'FAILED'}))
        self.assertFalse(policy.holds_its_day({'status': 'BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED'}))
        self.assertFalse(policy.holds_its_day({'status': 'SCHEDULED', 'buffer_status': 'error'}))
        self.assertFalse(policy.holds_its_day({'status': 'CANCELLED_EDITORIAL', 'buffer_status': 'deleted'}))


class Planner(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 11, 12, tzinfo=dt.timezone.utc)  # 09h BRT on 11/12.

    def choose(self, entries):
        return production.choose_slot({'posts': []}, {'posts': entries}, self.NOW)[1]

    def test_choose_slot_takes_one_slot_per_day(self):
        self.assertEqual(self.choose({}), at(11, 19))
        self.assertEqual(self.choose({'today': live(at(11, 19))}), at(12, 19))
        self.assertEqual(self.choose({'today': live(at(11, 21))}), at(12, 19))  # 22 h later.
        self.assertEqual(self.choose({'today': live(at(11, 19)), 'tomorrow': live(at(12, 21))}), at(13, 19))

    def test_choose_slot_frees_errors_but_not_uncertain_sends(self):
        error = live(at(11, 21), status='BUFFER_ERROR', buffer_status='error')
        self.assertEqual(self.choose({'error': error}), at(11, 19))
        unknown = {'status': 'SUBMISSION_UNKNOWN', 'scheduled_at': at(11, 21).isoformat()}
        self.assertEqual(self.choose({'unknown': unknown}), at(12, 19))  # Its day is held, not its spacing.

    def test_three_ready_episodes_get_three_distinct_days(self):
        queue, state = {'posts': []}, {'posts': {}}
        for _ in range(3):
            post_id, when = production.choose_slot(queue, state, self.NOW)
            queue['posts'].append({'id': post_id, 'scheduled_at': when.isoformat(), 'approved': True,
                                   'consented_at': self.NOW.isoformat()})
        times = [dt.datetime.fromisoformat(p['scheduled_at']) for p in queue['posts']]
        self.assertEqual(times, [at(11, 19), at(12, 19), at(13, 19)])

    def test_buffer_retry_moves_to_a_free_day(self):
        post_id = 'casasem-2026-12-11-9'
        state = {'posts': {post_id: live(at(11, 9), status='BUFFER_ERROR', buffer_status='error'),
                           'live': live(at(11, 19))}}
        queue = {'posts': [{'id': post_id, 'scheduled_at': at(11, 9).isoformat(), 'approved': True}]}
        self.assertEqual(buffer_retry.next_slot(queue, state, post_id, self.NOW), at(12, 19))

    def test_slot_recovery_moves_a_missed_post_to_a_free_day(self):
        post = {'id': 'casasem-2026-12-10-1', 'publication_provider': 'buffer', 'approved': True,
                'consented_at': '2026-12-09T09:00:00+00:00', 'scheduled_at': at(10, 19).isoformat(),
                'publishing_status': 'READY_FOR_EXISTING_BUFFER_RUNNER',
                'video_url': 'https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/x/x.mp4',
                'quality': {'sha256': 'd' * 64, 'technical_pass': True, 'editorial_approved': True}}
        queue, state = {'posts': [post]}, {'posts': {'live': live(at(11, 21))}}
        with patch('mission14_policy.require_output'):
            moved, _ = slot_recovery.recover(queue, state, self.NOW)
        self.assertEqual(len(moved), 1)
        self.assertEqual(post['scheduled_at'], at(12, 19).isoformat())


class RunnerPrepare(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 11, 12, tzinfo=dt.timezone.utc)

    def setUp(self):
        for target in ('mission14_policy.require_output', 'mission14_policy.require_schedule'):
            patcher = patch(target); patcher.start(); self.addCleanup(patcher.stop)
        clock = patch.object(buffer_runner.common, 'utc_now', return_value=self.NOW)
        clock.start(); self.addCleanup(clock.stop)
        self.post = dict(id='casasem-2099-01-01-9', publication_provider='buffer', approved=True,
                         consented_at='2026-12-11T09:00:00Z', title='Uma dica segura.',
                         scheduled_at=at(11, 21).isoformat(),
                         video_url='https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/media-2026-10/proof.mp4',
                         quality=dict(technical_pass=True, editorial_approved=True, sha256='a' * 64,
                                      visual_policy_version=1, visual_distinct=True,
                                      visual_sources=[dict(source_id='s', sha256='b' * 64, dhash=['0' * 16] * 5)]))

    def test_prepare_refuses_a_second_post_on_the_same_day(self):
        for name, entry in (('live', live(at(11, 19))), ('unknown', {'status': 'SUBMISSION_UNKNOWN',
                                                                      'scheduled_at': at(11, 19).isoformat()})):
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'DAILY_MAXIMUM_ONE_PUBLICATION_PER_DAY'):
                buffer_runner.prepare(self.post, {'posts': {'other': entry}}, 'channel')

    def test_prepare_frees_the_day_of_a_buffer_error(self):
        error = live(at(11, 19), status='BUFFER_ERROR', buffer_status='error')
        self.assertEqual(buffer_runner.prepare(self.post, {'posts': {'error': error}}, 'channel')['channelId'],
                         'channel')


if __name__ == '__main__':
    unittest.main()
