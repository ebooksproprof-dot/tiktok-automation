"""Owner request of 2026-12-08 (panela-queimada-v2): one regression per point.

1. Flow ingestion issues the bound automated editorial receipt; explicit rejections win.
2. A never-sent queue entry can be superseded; the runner never sends it, and the
   reprocessed episode (same media) gets one new post that is submitted once.
3. The superseded folder is reprocessed from scratch when it is back in entrada/.
4. A never-sent episode whose slot passed moves to the next valid cadence slot.
Synthetic fixtures only: never approval, rights or publication evidence.
"""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import buffer_runner as b
import flow_ingest
import flow_rights
import flow_supersede
import slot_recovery
from test_flow import FakeDrive, IDS

FOLDER = 'casasem-2026-12-02-panela-queimada'  # FakeDrive's folder name
OLD_ID = 'casasem-2026-12-08-1'
SHA = '0804ab67' + 'a' * 56
NOW = dt.datetime(2026, 12, 8, 17, 17, tzinfo=dt.timezone.utc)


def flow_post(post_id=OLD_ID, when='2026-12-08T21:00:00-03:00', sha=SHA, **extra):
    post = {'id': post_id, 'origin_draft_id': FOLDER, 'video_origin': 'google_flow_veo',
            'publication_provider': 'buffer', 'scheduled_at': when, 'approved': True,
            'consented_at': '2026-12-08T09:00:00+00:00', 'title': 'Panela queimada #CasaSemEsforco',
            'publishing_status': 'READY_FOR_EXISTING_BUFFER_RUNNER',
            'video_url': 'https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/x/x.mp4',
            'quality': {'sha256': sha, 'technical_pass': True, 'editorial_approved': True}}
    post.update(extra)
    return post


def inventory_with_queued():
    return {'version': 1, 'episodes': {'ep': {
        'folder': FOLDER, 'drive_folder_id': 'ep', 'status': 'QUEUED', 'post_id': OLD_ID,
        'scheduled_at': '2026-12-08T21:00:00-03:00', 'video_sha256': SHA, 'drive_moved': True}}}


class FlowEditorialReceipt(unittest.TestCase):
    """Point 1: the end-to-end receipt tests live in test_flow.EndToEnd; this pins the wiring."""

    def test_finalize_issues_the_receipt_before_the_output_contract(self):
        import inspect
        source = inspect.getsource(flow_ingest.finalize)
        self.assertLess(source.index('flow_review.issue('), source.index('require_output('))
        import mission14_policy
        self.assertIn('flow_review.validate(', inspect.getsource(mission14_policy.require_flow_output))


class Supersede(unittest.TestCase):
    """Point 2."""

    def test_never_sent_entry_is_superseded_with_history_and_idempotently(self):
        queue, state, inventory = {'posts': [flow_post()]}, {'posts': {}}, inventory_with_queued()
        result = flow_supersede.supersede(queue, state, inventory, OLD_ID, 'reprocess with receipt', now=NOW)
        post = queue['posts'][0]
        self.assertEqual((post['approved'], post['consented_at'], post['publishing_status']),
                         (False, None, 'EDITORIALLY_REJECTED_SUPERSEDED'))
        self.assertEqual((post['previous_approved'], post['previous_publishing_status']),
                         (True, 'READY_FOR_EXISTING_BUFFER_RUNNER'))
        self.assertEqual(post['quality']['sha256'], SHA)  # Media and hashes untouched.
        record = inventory['episodes']['ep']
        self.assertEqual((record['status'], record['superseded_post_id'], record['reprocess_when_in_entrada']),
                         ('SUPERSEDED', OLD_ID, True))
        self.assertEqual(record['superseded_history'][0]['status'], 'QUEUED')
        self.assertEqual(result['inventory_records'], ['ep'])
        again = copy.deepcopy((queue, inventory))
        flow_supersede.supersede(queue, state, inventory, OLD_ID, 'again', now=NOW + dt.timedelta(hours=1))
        self.assertEqual((queue, inventory), again)

    def test_refuses_posts_a_provider_has_and_unknown_ids(self):
        queue = {'posts': [flow_post()]}
        for state in ({'posts': {OLD_ID: {'status': 'SUBMISSION_UNKNOWN'}}},
                      {'posts': {OLD_ID: {'status': 'SCHEDULED', 'buffer_post_id': 'remote'}}}):
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, 'RECONCILE_FIRST'):
                flow_supersede.supersede(queue, state, inventory_with_queued(), OLD_ID, 'x', now=NOW)
        self.assertIs(queue['posts'][0]['approved'], True)
        with self.assertRaisesRegex(ValueError, 'SUPERSEDE_POST_NOT_IN_QUEUE'):
            flow_supersede.supersede(queue, {'posts': {}}, inventory_with_queued(), 'casasem-x', 'x', now=NOW)

    def run_buffer(self, queue, state):
        channel = {'id': 'channel', 'name': '.casasemesforo', 'service': 'tiktok', 'organizationId': 'org',
                   'isDisconnected': False, 'isLocked': False, 'isQueuePaused': False,
                   'metadata': {'defaultToReminders': False}}
        client = Mock()
        client.call.side_effect = lambda q, v: ({'channel': channel} if 'channel(' in q else
                                                {'posts': {'edges': [], 'pageInfo': {'hasNextPage': False}}})

        def submit(_client, post, st, _channel):
            st['posts'][post['id']] = {'provider': 'buffer', 'status': 'SCHEDULED', 'buffer_post_id': 'r-' + post['id'],
                                       'scheduled_at': post['scheduled_at'], 'sha256': post['quality']['sha256'],
                                       'last_checked_at': b.common.iso_now()}
        with patch.object(b, 'Client', return_value=client), patch.dict(b.os.environ, {'BUFFER_CHANNEL_ID': 'channel'}), \
             patch.object(b.common, 'load_json', side_effect=[state, queue]), patch.object(b.common, 'save_json'), \
             patch.object(b.common, 'summary'), patch('mission14_policy.require_output'), \
             patch.object(b, 'prepare'), patch.object(b, 'submit', side_effect=submit) as sent:
            b.main()
        return [c.args[1]['id'] for c in sent.call_args_list], client

    def test_runner_never_sends_the_superseded_entry_and_sends_the_replacement_once(self):
        soon = (b.common.utc_now() + dt.timedelta(hours=1)).isoformat()
        queue, state = {'posts': [flow_post(when=soon)]}, {'posts': {}}
        flow_supersede.supersede(queue, state, inventory_with_queued(), OLD_ID, 'reprocess', now=NOW)
        sent, client = self.run_buffer(queue, state)
        self.assertEqual((sent, client.call.call_count), ([], 0))  # 0 API calls for a superseded entry.
        # The reprocessed episode, same media hash, under a new ID.
        queue['posts'].append(flow_post('casasem-2026-12-08-2', when=soon))
        first, _ = self.run_buffer(queue, state)
        second, _ = self.run_buffer(queue, state)
        self.assertEqual((first, second), (['casasem-2026-12-08-2'], []))
        self.assertNotIn(OLD_ID, state['posts'])

    def queue_again(self, queue, state, sha=SHA):
        stores = {'automation/queue.json': Mock(), 'automation/state.json': Mock()}
        stores['automation/queue.json'].load.return_value = (queue, 'rev')
        stores['automation/state.json'].load.return_value = (state, 'rev')
        prepared = {'concept': 'panela', 'title': 'Panela #CasaSemEsforco', 'script_lines': ['a'],
                    'script_sha256': 'c' * 64, 'quality': {'sha256': sha}}
        with patch('video_stock.GitHubStore', side_effect=lambda token, path, validate: stores[path]), \
             patch('editorial_policy.require', return_value={}), patch('visual_library.require_evidence'), \
             patch('visual_library.history', return_value=[]), \
             patch('release_media.publish', return_value='https://example.invalid/v.mp4'), \
             patch('mission15_stage.register_output'):
            return flow_ingest.queue_episode(prepared, FOLDER, Path('episode.mp4'), 'token', now=NOW)

    def test_reprocessed_episode_gets_one_new_post_and_reuses_it_on_retry(self):
        queue, state = {'posts': [flow_post()]}, {'posts': {}}
        flow_supersede.supersede(queue, state, inventory_with_queued(), OLD_ID, 'reprocess', now=NOW)
        post_id, when = self.queue_again(queue, state)
        self.assertNotEqual(post_id, OLD_ID)  # Never reuses an attempted ID.
        self.assertEqual(when, '2026-12-08T19:00:00-03:00')  # The superseded slot is released.
        self.assertEqual(self.queue_again(queue, state), (post_id, when))
        self.assertEqual([p['id'] for p in queue['posts']], [OLD_ID, post_id])

    def test_without_supersede_the_queued_entry_is_returned_not_reopened(self):
        queue, state = {'posts': [flow_post()]}, {'posts': {}}
        self.assertEqual(self.queue_again(queue, state), (OLD_ID, '2026-12-08T21:00:00-03:00'))
        self.assertEqual(len(queue['posts']), 1)

    def test_superseded_entry_does_not_count_as_aired_history(self):
        from editorial_policy import history as editorial_history
        from visual_library import history as visual_history
        queue, state = {'posts': [flow_post()]}, {'posts': {}}
        flow_supersede.supersede(queue, state, inventory_with_queued(), OLD_ID, 'reprocess', now=NOW)
        self.assertNotIn(OLD_ID, [p.get('id') for p in editorial_history(queue, state)])
        self.assertNotIn(OLD_ID, [key for key, *_ in visual_history(queue, state)])


class Reprocess(unittest.TestCase):
    """Point 3."""

    def run_with(self, inventory):
        store = Mock(); store.load.return_value = (inventory, 'rev')
        rights = {'status': 'VERIFIED', 'missing': [], 'evidence_sha256': 'e' * 64}
        prepared = {'quality': {'sha256': SHA}, 'result': {'scenes': [], 'rights': {}, 'native_min': [720, 1280], 'cuts': []}}
        drive, cwd = FakeDrive([], baixados_ids=IDS), Path.cwd()
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            try:
                with patch('video_stock.GitHubStore', return_value=store), \
                     patch.object(flow_rights, 'current', return_value=rights), \
                     patch('flow_drive.session_from_env', return_value=(None, 'sa@example.invalid')), \
                     patch('flow_drive.Drive', return_value=drive), \
                     patch.object(flow_ingest, 'process', return_value=prepared) as process, \
                     patch.object(flow_ingest, 'queue_episode', return_value=('casasem-2026-12-08-2', '2026-12-08T21:00:00-03:00')), \
                     patch.dict('os.environ', {'GH_TOKEN': 'fixture'}):
                    flow_ingest.run(now=NOW)
            finally:
                os.chdir(cwd)
        return store.save.call_args.args[0]['episodes']['ep'], process, drive

    def test_superseded_folder_back_in_entrada_is_processed_from_scratch(self):
        inventory = inventory_with_queued()
        flow_supersede.supersede({'posts': [flow_post()]}, {'posts': {}}, inventory, OLD_ID, 'reprocess', now=NOW)
        entry, process, drive = self.run_with(inventory)
        process.assert_called_once()
        self.assertEqual(drive.downloads[0], 'txt')
        self.assertEqual(set(IDS) & set(drive.downloads), set(IDS))  # All four scenes downloaded again.
        self.assertEqual((entry['status'], entry['post_id']), ('QUEUED', 'casasem-2026-12-08-2'))
        self.assertEqual(entry['superseded_history'][0]['post_id'], OLD_ID)  # Replaced attempt kept.
        self.assertEqual(drive.folder_moves[0][:2], ('ep', 'proc'))

    def test_queued_folder_left_in_entrada_is_never_reopened(self):
        entry, process, drive = self.run_with(inventory_with_queued())
        process.assert_not_called()
        self.assertEqual((entry['status'], entry['post_id']), ('QUEUED', OLD_ID))


class SlotRecovery(unittest.TestCase):
    """Point 4."""

    def setUp(self):
        contract = patch('mission14_policy.require_output')
        contract.start(); self.addCleanup(contract.stop)

    def test_missed_never_sent_post_moves_to_the_next_valid_slot(self):
        queue, state = {'posts': [flow_post('casasem-2026-12-06-1', when='2026-12-06T19:00:00-03:00')]}, {'posts': {}}
        moved, skipped = slot_recovery.recover(queue, state, NOW)
        post = queue['posts'][0]
        self.assertEqual((moved[0]['from'], post['scheduled_at']), ('2026-12-06T19:00:00-03:00', '2026-12-08T19:00:00-03:00'))
        self.assertEqual((post['original_scheduled_at'], post['schedule_recovery']),
                         ('2026-12-06T19:00:00-03:00', 'MISSED_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE'))
        self.assertIs(post['approved'], True)
        self.assertEqual((skipped, slot_recovery.recover(queue, state, NOW)), ([], ([], [])))  # Stable once moved.

    def test_new_slot_respects_one_per_day_and_18h(self):
        from mission14_policy import allowed_slot
        published = {'casasem-2026-12-07-1': {'provider': 'buffer', 'status': 'SCHEDULED', 'publicly_verified': True,
                                              'scheduled_at': '2026-12-07T19:00:00-03:00'}}
        queue = {'posts': [flow_post('casasem-2026-12-05-1', when='2026-12-05T21:00:00-03:00'),
                           flow_post('casasem-2026-12-12-1', when='2026-12-12T19:00:00-03:00', sha='b' * 64)]}
        moved, _ = slot_recovery.recover(queue, {'posts': published}, NOW)
        new = dt.datetime.fromisoformat(queue['posts'][0]['scheduled_at'])
        self.assertEqual(new.isoformat(), '2026-12-08T19:00:00-03:00')  # Next free day, 24 h after 12-07.
        self.assertIn(new.hour, (19, 21))
        others = [dt.datetime.fromisoformat(x) for x in ('2026-12-07T19:00:00-03:00', '2026-12-12T19:00:00-03:00')]
        self.assertTrue(allowed_slot(new, others))
        self.assertTrue(all(abs((new - o).total_seconds()) >= 18 * 3600 and new.date() != o.date() for o in others))

    def test_sent_superseded_or_unpublishable_posts_are_not_moved(self):
        past = '2026-12-06T19:00:00-03:00'
        provider = flow_post('casasem-2026-12-06-1', when=past)
        superseded = flow_post('casasem-2026-12-04-1', when='2026-12-04T19:00:00-03:00')
        flow_supersede.supersede({'posts': [superseded]}, {'posts': {}}, {'episodes': {}}, superseded['id'], 'x', now=NOW)
        blocked = flow_post('casasem-2026-12-02-1', when='2026-12-02T19:00:00-03:00',
                            quality={'sha256': 'c' * 64, 'technical_pass': True, 'editorial_approved': False})
        queue = {'posts': [provider, superseded, blocked]}
        state = {'posts': {provider['id']: {'provider': 'buffer', 'status': 'SUBMISSION_UNKNOWN', 'scheduled_at': past}}}
        before = copy.deepcopy(queue)
        moved, skipped = slot_recovery.recover(queue, state, NOW)
        self.assertEqual(moved, [])
        self.assertEqual(skipped, [{'post_id': blocked['id'], 'scheduled_at': blocked['scheduled_at'],
                                    'reason': 'NOT_PUBLISHABLE_LEFT_IN_PLACE'}])
        self.assertEqual(queue, before)

    def test_future_slot_is_left_alone_and_mirrors_only_existing_records(self):
        queue = {'posts': [flow_post(when='2026-12-08T21:00:00-03:00')]}
        self.assertEqual(slot_recovery.recover(queue, {'posts': {}}, NOW), ([], []))
        moved = [{'post_id': OLD_ID, 'from': 'a', 'to': 'b'}]
        ledger = {'outputs': {OLD_ID: {'status': 'QUEUED', 'scheduled_at': 'a', 'publicly_verified': False},
                              'casasem-done': {'status': 'PUBLISHED', 'scheduled_at': 'z', 'publicly_verified': True}}}
        self.assertTrue(slot_recovery.mirror_ledger(ledger, moved + [{'post_id': 'casasem-done', 'from': 'z', 'to': 'y'},
                                                                     {'post_id': 'casasem-new', 'from': 'q', 'to': 'r'}]))
        self.assertEqual(ledger['outputs'][OLD_ID]['scheduled_at'], 'b')
        self.assertEqual(ledger['outputs']['casasem-done']['scheduled_at'], 'z')
        self.assertNotIn('casasem-new', ledger['outputs'])
        inventory = slot_recovery.mirror_inventory(inventory_with_queued(), moved)
        self.assertEqual((inventory['episodes']['ep']['scheduled_at'], inventory['episodes']['ep']['original_scheduled_at']),
                         ('b', '2026-12-08T21:00:00-03:00'))

    def test_runner_workflow_reslots_after_the_lease_and_before_publication(self):
        text = (Path(__file__).resolve().parents[2]/'.github/workflows/tiktok-online-runner.yml').read_text()
        self.assertLess(text.index('python automation/cloud_lease.py\n'), text.index('python slot_recovery.py'))
        self.assertLess(text.index('python slot_recovery.py'), text.index('python automation/buffer_runner.py\n'))


if __name__ == '__main__':
    unittest.main()
