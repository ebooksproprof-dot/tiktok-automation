"""Archived October episodes and honest readiness labels (owner, 2026-12-10)."""
import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

AUTOMATION = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AUTOMATION))
import archive
import readiness

SIX = ['casasem-2026-10-17-1', 'casasem-2026-10-18-1', 'casasem-2026-10-18-2',
       'casasem-2026-10-23-2', 'casasem-2026-10-25-2', 'casasem-2026-10-26-1']
ENV = {'PUBLISHING_PROVIDER': 'buffer', 'BUFFER_API_KEY': 'x', 'BUFFER_CHANNEL_ID': 'y', 'MEDIA_STORAGE': 'release'}


def real():
    return (json.loads((AUTOMATION / 'queue.json').read_text()),
            json.loads((AUTOMATION / 'state.json').read_text()))


def post(post_id, **extra):
    return dict({'id': post_id, 'quality': {'sha256': post_id[-1] * 64, 'technical_pass': True}}, **extra)


class ReadinessShowsRealState(unittest.TestCase):
    def inspect(self, queue, registry):
        with patch('archive.load', return_value=registry):
            return readiness.inspect(queue, {'posts': {}}, ['a', 'b', 'c'], 0, ENV)

    def test_rejected_is_not_awaiting_review(self):
        queue = {'posts': [
            post('rej-1', approved=False, publishing_status='EDITORIALLY_REJECTED_REPETITIVE_FOOTAGE',
                 editorial_rejection='Repeated footage.'),
            post('wait-2', approved=False, publishing_status='AWAITING_EDITORIAL_REVIEW_AND_VALID_PUBLISHING_ROUTE'),
            post('arch-3', approved=False, publishing_status='EDITORIALLY_REJECTED_X')]}
        registry = {'episodes': {'arch-3': {'sha256': '3' * 64, 'reason': 'Archived because X.'}}}
        result = self.inspect(queue, registry)
        self.assertEqual(result['pending_states'], {
            'rej-1': 'EDITORIALLY_REJECTED_REPETITIVE_FOOTAGE',
            'wait-2': 'AWAITING_EDITORIAL_REVIEW_REQUIRED_AND_POST_ROUTE_NOT_ASSIGNED',
            'arch-3': 'ARCHIVED'})
        self.assertEqual(result['rejected'], ['rej-1: EDITORIALLY_REJECTED_REPETITIVE_FOOTAGE'])
        self.assertIn('wait-2: EDITORIAL_REVIEW_REQUIRED, POST_ROUTE_NOT_ASSIGNED', result['blockers'])
        self.assertFalse(any(b.startswith(('rej-1', 'arch-3')) for b in result['blockers']))
        self.assertEqual(result['archived'], [{'id': 'arch-3', 'reason': 'Archived because X.',
                                               'concept_released': False}])

    def test_rejected_without_status_prefix_still_rejected(self):
        queue = {'posts': [post('rej-1', approved=False, editorial_rejection='Mismatch.')]}
        result = self.inspect(queue, {'episodes': {}})
        self.assertEqual(result['pending_states']['rej-1'], 'EDITORIALLY_REJECTED')
        self.assertFalse(any(b.startswith('rej-1') for b in result['blockers']))

    def test_real_october_episodes_leave_the_pending_list(self):
        queue, state = real()
        result = readiness.inspect(queue, state, [], 0, ENV)
        for key in SIX:
            self.assertEqual(result['pending_states'][key], 'ARCHIVED')
            self.assertFalse(any(b.startswith(key) for b in result['blockers']))
        self.assertEqual(sorted(a['id'] for a in result['archived']), SIX)


class ArchiveRegistry(unittest.TestCase):
    def test_six_archived_with_reason_and_bound_to_their_mp4(self):
        queue, _ = real()
        by_id = {p['id']: p for p in queue['posts']}
        registry = archive.load()
        self.assertEqual(sorted(registry['episodes']), SIX)
        for key in SIX:
            entry = registry['episodes'][key]
            self.assertIn(key, by_id)  # Kept, not deleted.
            self.assertEqual(entry['sha256'], by_id[key]['quality']['sha256'])
            self.assertGreater(len(entry['reason']), 40)
            self.assertIs(entry['recoverable_under_current_rules'], False)
            self.assertTrue(archive.is_archived(by_id[key], registry))

    def test_archive_does_not_cover_a_different_file_under_the_same_id(self):
        queue, _ = real()
        p = copy.deepcopy(next(p for p in queue['posts'] if p['id'] == SIX[0]))
        p['quality']['sha256'] = 'f' * 64
        self.assertFalse(archive.is_archived(p))

    def test_queue_entries_untouched(self):
        queue, _ = real()
        by_id = {p['id']: p for p in queue['posts']}
        for key in SIX:
            self.assertIs(by_id[key]['approved'], False)
            self.assertNotIn('archived', by_id[key])  # The registry is the record; queue unchanged.

    def test_archived_episode_is_never_sent(self):
        import buffer_runner
        queue, state = real()
        p = copy.deepcopy(next(p for p in queue['posts'] if p['id'] == SIX[0]))
        p.update(publication_provider='buffer', approved=True)  # Even if someone flipped the flags.
        with self.assertRaisesRegex(ValueError, 'ARCHIVED_EPISODE_NEVER_PUBLISHED'):
            buffer_runner.prepare(p, {'posts': {}}, 'channel')

    def test_archived_episodes_never_get_a_slot_or_count_as_planned(self):
        from autonomous_production import choose_slot
        queue = {'posts': [dict(post('casasem-2026-10-17-1'), approved=True, consented_at='2026-12-10T00:00:00Z',
                                scheduled_at='2026-12-11T19:00:00-03:00')]}
        registry = {'episodes': {'casasem-2026-10-17-1': {'sha256': '1' * 64, 'reason': 'r'}}}
        with patch('archive.load', return_value=registry):
            _, when = choose_slot(queue, {'posts': {}}, dt.datetime(2026, 12, 10, 15, tzinfo=dt.timezone.utc))
        self.assertEqual(when.isoformat(), '2026-12-10T19:00:00-03:00')  # Not spaced from the archived one.


class ReleasedTheme(unittest.TestCase):
    def test_only_the_safety_tip_theme_is_released(self):
        self.assertEqual(archive.released_ids(), {'casasem-2026-10-17-1'})
        self.assertEqual(archive.released_concepts(), {'sem-misturas'})

    def test_released_concept_is_free_again_others_stay_used(self):
        queue, state = real()
        used = readiness.used_concepts(queue, state)
        self.assertNotIn('sem-misturas', used)
        self.assertIn('piso-rota-saida', used)  # Archived but not released.
        from render_daily import IDEAS
        import content_catalog
        with patch.object(content_catalog, 'novel_scripts', side_effect=lambda items, q, s: items):
            concepts = [i[0] for i in content_catalog.rotate(IDEAS, queue, state)]
        self.assertIn('sem-misturas', concepts)
        self.assertNotIn('piso-rota-saida', concepts)

    def test_archived_safety_tip_no_longer_blocks_its_theme(self):
        from editorial_policy import reason
        from render_daily import IDEAS
        lines = next(i[2] for i in IDEAS if i[0] == 'sem-misturas')
        queue, state = real()
        archived = copy.deepcopy(next(p for p in queue['posts'] if p['id'] == 'casasem-2026-10-17-1'))
        archived['script_lines'] = list(lines)  # Even if the archived entry carried its script.
        candidate = {'concept': 'flow-nao-misture-produtos', 'script_lines': list(lines),
                     'scheduled_at': '2026-12-12T19:00:00-03:00'}
        only = {'posts': [archived]}
        self.assertIsNone(reason(candidate, only, {'posts': {}}))
        with patch('archive.released_ids', return_value=set()):  # Without the release it would block.
            self.assertEqual(reason(candidate, only, {'posts': {}}), 'EDITORIAL_REPEATED_INSTRUCTIONS')

    def test_flow_redo_still_passes_the_editorial_gate_on_real_history(self):
        from editorial_policy import reason
        from render_daily import IDEAS
        queue, state = real()
        new = ['Misturar produtos de limpeza não limpa melhor.', 'Alguns produtos juntos liberam gases perigosos.',
               'Use um produto de cada vez, conforme o rótulo.', 'Enxágue e ventile bem entre um e outro.',
               'Siga para mais dicas seguras.']
        self.assertIsNone(reason({'concept': 'flow-nao-misture-produtos', 'script_lines': new}, queue, state))
        # The gate is unchanged: copying the old script verbatim repeats "guarde na embalagem
        # original", already covered by the published casasem-2026-11-08-1.
        old = next(i[2] for i in IDEAS if i[0] == 'sem-misturas')
        self.assertEqual(reason({'concept': 'flow-x', 'script_lines': list(old)}, queue, state,
                                now=dt.datetime(2026, 11, 10, tzinfo=dt.timezone.utc)),
                         'EDITORIAL_SOLUTION_ALREADY_COVERED')


if __name__ == '__main__':
    unittest.main()
