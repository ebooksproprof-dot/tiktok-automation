"""Owner decision 2026-12-10: publish only at 19h and 21h America/Sao_Paulo, never in the morning.

Covers slot choice, the Buffer-error reschedule, missed-slot recovery (slot_recovery) and every
validation that checks a valid window. Cadence: one per day, >=18 h (test_daily_cadence).
"""
import datetime as dt
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mission14_policy as policy

BRT = ZoneInfo('America/Sao_Paulo')
ROOT = Path(__file__).resolve().parents[2]
START = dt.datetime(2027, 3, 1, 0, 0, tzinfo=BRT)  # Synthetic future week: no real queue/state entry.


def at(day, hour, minute=0):
    return dt.datetime(2027, 3, day, hour, minute, tzinfo=BRT)


def every_half_hour(days=7):
    return [START + dt.timedelta(minutes=30 * n) for n in range(days * 48)]


class OnlyTheTwoEveningWindows(unittest.TestCase):
    def test_policy_constants(self):
        self.assertEqual(policy.PUBLICATION_HOURS, (19, 21))
        self.assertEqual(policy.PUBLICATION_TZ, 'America/Sao_Paulo')
        # Cadence (owner, 2026-12-11): one per day, >= 18 h; see test_daily_cadence.
        self.assertEqual(policy.MAX_PER_DAY, 1)
        self.assertEqual(policy.MIN_SPACING, dt.timedelta(hours=18))

    def test_19h_and_21h_are_the_only_valid_windows(self):
        valid = {when.hour for when in every_half_hour(1) if policy.is_publication_slot(when)}
        self.assertEqual(valid, {19, 21})
        for hour in range(24):
            with self.subTest(hour=hour):
                self.assertEqual(policy.is_publication_slot(at(2, hour)), hour in (19, 21))
        for old in (10, 18):  # The previous windows are no longer valid.
            self.assertFalse(policy.is_publication_slot(at(2, old)))
        self.assertFalse(policy.is_publication_slot(at(2, 19, 30)))
        self.assertTrue(policy.is_publication_slot(at(2, 19).astimezone(dt.timezone.utc)))  # Same instant in UTC.
        with self.assertRaises(ValueError):
            policy.is_publication_slot(dt.datetime(2027, 3, 2, 19))  # Naive time is refused.
        self.assertEqual((policy.slot_number(at(2, 19)), policy.slot_number(at(2, 21))), (1, 2))

    def test_choose_slot_never_returns_a_morning_or_other_hour(self):
        from autonomous_production import choose_slot
        for soon in (False, True):
            for now in every_half_hour():
                with self.subTest(now=now.isoformat(), soon=soon):
                    _, when = choose_slot({'posts': []}, {'posts': {}}, now.astimezone(dt.timezone.utc), soon)
                    local = when.astimezone(BRT)
                    self.assertGreaterEqual(local.hour, 12)  # Never in the morning.
                    self.assertTrue(policy.is_publication_slot(local))

    def test_choose_slot_with_cadence_reservations_stays_in_the_windows(self):
        from autonomous_production import choose_slot
        state = {'posts': {'casasem-2099-01-01-9': {
            'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'r', 'buffer_status': 'scheduled',
            'scheduled_at': at(2, 21).isoformat()}}}
        _, when = choose_slot({'posts': []}, state, at(2, 8).astimezone(dt.timezone.utc))
        self.assertEqual(when, at(3, 19))  # Day 2 is taken; next day 19h, 22 h later.

    def test_buffer_error_reschedule_uses_only_the_windows(self):
        import buffer_retry
        self.assertEqual(tuple(buffer_retry.PREFERRED_HOURS), (19, 21))
        for hour in range(24):
            self.assertEqual(buffer_retry.preferred(at(3, hour)), hour in (19, 21))
        for now in every_half_hour(2):
            with self.subTest(now=now.isoformat()):
                when = buffer_retry.next_slot({'posts': []}, {'posts': {}}, 'casasem-2099-01-01-9',
                                              now.astimezone(dt.timezone.utc))
                self.assertTrue(policy.is_publication_slot(when))
        entry = {}
        adopted = buffer_retry.adopt_remote_schedule(entry, 'casasem-2099-01-01-9', at(3, 10), {'posts': []},
                                                     {'posts': {}}, at(2, 8).astimezone(dt.timezone.utc))
        self.assertFalse(adopted)  # A Buffer-side move to 10h is never adopted.
        self.assertEqual(entry['schedule_mismatch_reason'], 'REMOTE_SCHEDULE_NOT_A_FUTURE_PREFERRED_SLOT')

    def test_submission_gates_refuse_any_other_time(self):
        import buffer_runner
        from test_buffer import BufferSafetyTests
        case = BufferSafetyTests('test_wrong_account_and_reminders_block')
        case.setUp()
        try:
            now = buffer_runner.common.utc_now()
            for hour in (7, 10, 11, 18, 20):
                local = (now.astimezone(BRT) + dt.timedelta(days=1)).replace(hour=hour, minute=0, second=0,
                                                                              microsecond=0)
                post = dict(case.post, scheduled_at=local.isoformat())
                with self.subTest(hour=hour), self.assertRaisesRegex(ValueError, '19H_OR_21H'):
                    buffer_runner.prepare(post, {'posts': {}}, 'channel')
        finally:
            case.doCleanups()
        with self.assertRaisesRegex(ValueError, '19H_OR_21H'):
            policy.require_schedule({'id': 'x', 'scheduled_at': at(5, 10).isoformat()}, {'posts': []}, {'posts': {}})
        policy.require_schedule({'id': 'x', 'scheduled_at': at(5, 19).isoformat()}, {'posts': []}, {'posts': {}})

    def test_other_planners_and_validators_use_the_windows(self):
        import render_daily
        import review_batch44
        import video_stock
        self.assertEqual({hour for _, _, hour in render_daily.planned_reserve_slots(dt.date(2027, 3, 1), 3)},
                         {19})  # One reservation per day, in the first window.
        self.assertEqual(render_daily.future_slot(at(1, 10), {'posts': []}, {'posts': {}}, 'new',
                                                  at(1, 8).astimezone(dt.timezone.utc)), at(1, 19))
        now = at(1, 8).astimezone(dt.timezone.utc)
        self.assertTrue(review_batch44.slot_valid(at(2, 21), now))
        self.assertFalse(review_batch44.slot_valid(at(2, 10), now))
        state = video_stock.empty()
        state['items'] = [{'status': 'READY', 'commercial_content': False, 'history': []} for _ in range(4)]
        with patch.object(video_stock, 'event'):
            video_stock.schedule(state, now)
        hours = [dt.datetime.fromisoformat(i['scheduled_at'].replace('Z', '+00:00')).astimezone(BRT).hour
                 for i in state['items']]
        self.assertEqual(hours, [19, 19, 19, 19])  # One per day.


class MissedSlotRecovery(unittest.TestCase):
    def setUp(self):
        contract = patch('mission14_policy.require_output')
        contract.start(); self.addCleanup(contract.stop)

    def test_missed_and_legacy_morning_entries_move_to_an_evening_window(self):
        import slot_recovery
        from test_supersede_and_slots import flow_post
        now = at(3, 12).astimezone(dt.timezone.utc)
        missed = flow_post('casasem-2099-01-01-8', when=at(2, 19).isoformat(), sha='8' * 64)
        legacy = flow_post('casasem-2099-01-01-9', when=at(10, 10).isoformat(), sha='9' * 64)  # Old 10h reservation.
        queue = {'posts': [missed, legacy]}
        moved, skipped = slot_recovery.recover(queue, {'posts': {}}, now)
        self.assertEqual(skipped, [])
        self.assertEqual({m['post_id']: m['reason'] for m in moved},
                         {missed['id']: slot_recovery.RECOVERY, legacy['id']: slot_recovery.OFF_WINDOW})
        for post in queue['posts']:
            when = dt.datetime.fromisoformat(post['scheduled_at'])
            self.assertTrue(policy.is_publication_slot(when), post['scheduled_at'])
            self.assertGreaterEqual(when.astimezone(BRT).hour, 19)
        self.assertGreaterEqual(abs(dt.datetime.fromisoformat(queue['posts'][0]['scheduled_at'])
                                    - dt.datetime.fromisoformat(queue['posts'][1]['scheduled_at'])),
                                policy.MIN_SPACING)

    def test_a_future_evening_slot_and_a_provider_held_post_are_left_alone(self):
        import slot_recovery
        from test_supersede_and_slots import flow_post
        now = at(3, 12).astimezone(dt.timezone.utc)
        good = flow_post('casasem-2099-01-01-8', when=at(5, 21).isoformat(), sha='8' * 64)
        held = flow_post('casasem-2099-01-01-9', when=at(10, 10).isoformat(), sha='9' * 64)
        state = {'posts': {held['id']: {'provider': 'buffer', 'status': 'SUBMISSION_UNKNOWN'}}}
        moved, _ = slot_recovery.recover({'posts': [good, held]}, state, now)
        self.assertEqual(moved, [])  # Uncertain sends are reconciled, never moved blindly.
        self.assertEqual((good['scheduled_at'], held['scheduled_at']), (at(5, 21).isoformat(), at(10, 10).isoformat()))


class WorkflowsFollowTheWindows(unittest.TestCase):
    def test_runner_prepares_before_and_verifies_after_the_evening_slots(self):
        text = (ROOT / '.github/workflows/tiktok-online-runner.yml').read_text()
        crons = re.findall(r'cron: "(\d+) ([\d,]+) \* \* \*"', text)
        hours = {minute: {(int(h) - 3) % 24 for h in hs.split(',')} for minute, hs in crons}  # UTC -> BRT
        self.assertEqual(hours, {'7': {18, 20}, '17': {19, 20, 21, 22}})
        self.assertNotIn('10h', text)
