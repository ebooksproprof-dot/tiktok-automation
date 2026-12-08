"""Ingest Google Flow episodes from Drive into the existing queue (primary source).

Owner decisions (2026-12-01, written in chat): Flow/Veo episodes are the primary
source; Veo PT-BR narration is approved for them; validation is automated and
recorded with human_review=false. Upscaling stays off until the owner decides.

States per Drive folder (automation/flow_inventory.json):
  AWAITING_FILES / AWAITING_COMPLETE  - not ready, left untouched in entrada/
  REJECTED                            - moved to reprovados/ with the reason
  HELD_UPSCALE_DECISION / HELD_FLOW_RIGHTS_UNVERIFIED - left in entrada/, re-checked
                                        only when the policy or rights evidence changes
  QUEUED                              - in the Buffer queue; moved to processados/
Publication is confirmed later by the existing runner (publicly_verified).
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent
INVENTORY = 'automation/flow_inventory.json'
FINAL = {'REJECTED', 'QUEUED'}
HELD = {'HELD_UPSCALE_DECISION', 'HELD_FLOW_RIGHTS_UNVERIFIED'}
MAX_EPISODES_PER_RUN = 2
HANDOFF_LEAD = dt.timedelta(hours=2)
SCENE_NAMES = [f'cena{n}.mp4' for n in range(1, 5)]
REASON_CODE = re.compile(r'[A-Z][A-Z0-9_]{2,80}(:[A-Za-z0-9_,.=x-]{1,200})?')


def empty_inventory():
    return {'schema_version': 1, 'episodes': {}, 'last_run': None}


def policy():
    return json.loads((ROOT/'owner_review_policy.json').read_text()).get('google_flow') or {}


def hold_key(rights):
    """Held episodes are re-processed only when this changes."""
    flow = policy()
    return hashlib.sha256(json.dumps([flow.get('flow_upscale_allowed'), flow.get('commercial_use_confirmed_by_owner'),
                                      rights.get('status')], sort_keys=True).encode()).hexdigest()[:16]


def slug(text):
    from flow_episode import key
    return key(text).replace('_', '-')[:60] or 'tema'


def scene_review(record):
    """Source-review fields the automated receipt requires, from measurements."""
    motion = record.get('motion') or {}
    return {'source_sha256': record['sha256'], 'accepted': True, 'decoder_pass': motion.get('decoder_pass') is True,
            'freeze_intervals_over_1s': motion.get('freeze_intervals_over_1s'), 'human_review': False,
            'frame_sha256': record.get('frame_sha256') or [], 'family': 'flow', 'captions': [],
            'method': 'flow_measured_scene_checks', 'ocr': record.get('ocr')}


def process(folder_name, episode, scene_paths, workdir, queue, state, rights, previous_visuals=(),
            validator=None, renderer=None):
    """Validate, assemble and build the queue-ready post; raises ValueError with a reason code."""
    import flow_validate
    import flow_assemble
    from flow_episode import require
    from editorial_policy import reason
    from content_catalog import fingerprint as script_sha
    validator = validator or flow_validate.scene
    renderer = renderer or flow_assemble.render
    episode = require(episode, folder_name)
    records, problems = [], []
    for index, (path, line) in enumerate(zip(scene_paths, episode['script_lines']), 1):
        record, reasons = validator(path, line)
        record['scene'] = index
        record['prompt'] = episode['cenas'][index-1].get('prompt')
        records.append(record)
        problems += [f'cena{index}:{r}' for r in reasons]
    result = {'scenes': records, 'model': episode['modelo'], 'generated_on': episode['data'],
              'native_resolutions': [[r['width'], r['height']] for r in records]}
    if problems:
        raise FlowOutcome('REJECTED', ';'.join(problems), result)
    concept = 'flow-' + slug(episode['tema'])
    blocked = reason({'concept': concept, 'script_lines': episode['script_lines']}, queue, state)
    if blocked:
        raise FlowOutcome('REJECTED', 'ORIGINALIDADE:' + blocked, result)
    from flow_rights import binding
    result['rights'] = binding(rights, [r['sha256'] for r in records])
    if rights.get('status') != 'VERIFIED':
        raise FlowOutcome('HELD_FLOW_RIGHTS_UNVERIFIED', 'missing:' + ','.join(rights.get('missing', [])), result)
    native = [min(r['width'] for r in records), min(r['height'] for r in records)]
    result['native_min'] = native
    upscale = policy().get('flow_upscale_allowed') is True
    if (native[0] < 1080 or native[1] < 1920) and not upscale:
        raise FlowOutcome('HELD_UPSCALE_DECISION', f'resolucao_nativa={native[0]}x{native[1]}', result)
    cuts = flow_assemble.plan([{'duration': r['duration'], 'speech_start': r['speech']['speech_start'],
                                'speech_end': r['speech']['speech_end']} for r in records])
    captions, offset = [], 0.0
    for (start, end), record, line in zip(cuts, records, episode['script_lines']):
        for a, b, text in flow_assemble.caption_timings(line, record['asr']['words'], (start, end)):
            captions.append((round(offset + a - start, 3), round(offset + b - start, 3), text))
        offset += end - start
    workdir = Path(workdir)
    (workdir/'captions').mkdir(parents=True, exist_ok=True)
    output = workdir/'episode.mp4'
    renderer(scene_paths, cuts, captions, workdir/'captions', output, upscale_allowed=upscale,
             lufs=policy().get('loudness_lufs', -14))
    result['cuts'] = cuts
    result['captions'] = captions
    return finalize(episode, records, result, output, concept, script_sha, scene_paths, previous_visuals, folder_name)


class FlowOutcome(ValueError):
    def __init__(self, status, reason, details):
        super().__init__(status)
        self.status, self.reason, self.details = status, reason, details


def finalize(episode, records, result, output, concept, script_sha, scene_paths, previous_visuals, folder_name=None):
    from media_quality import validate
    from semantic_review import motion
    import visual_library as visuals
    from photoreal_policy import automated_source_receipt, automated_video_receipt
    from mission14_policy import FLOW_ORIGIN, FLOW_MISSION, FLOW_VOICE
    quality = validate(output, ai_only30=True)
    quality.update(motion(output))
    fingerprints = [visuals.fingerprint(path, f'flow:{episode_id(episode)}:cena{r["scene"]}:{r["sha256"]}')
                    for path, r in zip(scene_paths, records)]
    quality.update(visuals.check_sources(fingerprints, list(previous_visuals)))
    receipts = []
    for record in records:
        measured = {'provider': FLOW_ORIGIN, 'sha256': record['sha256'], 'width': record['width'],
                    'height': record['height'], 'duration': record['duration']}
        license_proof = {'source_sha256': record['sha256'], 'commercial_use': True,
                         'license_url': result['rights']['pages'].get('generative_ai_additional_terms')}
        receipts.append(automated_source_receipt(measured, scene_review(record), license_proof))
    by_sha = {r['sha256'] for r in records}
    quality['visual_sources'] = [dict(fp, sha256=r['sha256']) for fp, r in zip(quality['visual_sources'], records)]
    quality.update(mission=FLOW_MISSION, video_origin=FLOW_ORIGIN, voice=FLOW_VOICE, visual_style='photorealistic',
                   scene_reuse_policy='sequential_no_loop', audio_content_verified=True,
                   audio_review={'method': 'per-scene faster-whisper vs scripted line (coverage/precision/language)',
                                 'scenes': [r['speech'] for r in records]},
                   captions_reviewed=True, caption_review_method='script text timed by observed words; measured glyph bounds',
                   full_frame_reviewed=True, framing_review_method='native vertical scenes, proportional 9:16 crop',
                   flow_native_min=result['native_min'], flow_rights=result['rights'], flow_cuts=result['cuts'],
                   flow_model=result['model'], human_perceptual_review=False, source_urls=sorted(f'flow:{s}' for s in by_sha))
    quality.update(automated_video_receipt(quality, receipts))
    # The runner requires editorial_approved; issued only from the automated checks above.
    import flow_review
    quality.update(flow_review.issue(quality, folder_name or episode_id(episode)))
    from mission14_policy import require_output
    require_output(quality)
    return {'quality': quality, 'concept': concept, 'script_lines': episode['script_lines'],
            'script_sha256': script_sha(episode['script_lines']), 'title': episode['title'], 'result': result}


def episode_id(episode):
    return episode.get('episodio') or slug(episode.get('tema', ''))


def queue_episode(prepared, folder_name, output, token, now=None):
    """Same CAS queue, cadence and Release path as the reviewed-episode handoff."""
    from video_stock import GitHubStore
    from autonomous_production import choose_slot
    from editorial_policy import require as require_editorial
    from visual_library import require_evidence, history
    from release_media import publish
    from mission15_stage import register_output
    now = now or dt.datetime.now(dt.timezone.utc)
    queue_store = GitHubStore(token, path='automation/queue.json', validate=False)
    queue, revision = queue_store.load()
    state, _ = GitHubStore(token, path='automation/state.json', validate=False).load()
    from flow_supersede import is_superseded
    existing = next((p for p in queue['posts'] if p.get('origin_draft_id') == folder_name
                     and not is_superseded(p, state)), None)
    if existing:
        if existing['quality']['sha256'] != prepared['quality']['sha256']:
            raise ValueError('EXISTING_FLOW_EPISODE_MEDIA_CHANGED')
        return existing['id'], existing['scheduled_at']
    post_id, when = choose_slot(queue, state, now + HANDOFF_LEAD)
    post = {'id': post_id, 'origin_draft_id': folder_name, 'concept': prepared['concept'],
            'video_origin': 'google_flow_veo', 'publication_provider': 'buffer', 'owner_mission': 'flow-1',
            'title': prepared['title'], 'scheduled_at': when.isoformat(), 'approved': True,
            'consented_at': now.isoformat(),
            'approval_scope': 'owner_authorized_flow_automated_checks_2026_12_01',
            'script_lines': prepared['script_lines'], 'script_sha256': prepared['script_sha256'],
            'quality': prepared['quality'], 'media_storage': 'release',
            'publishing_status': 'READY_FOR_EXISTING_BUFFER_RUNNER'}
    post['editorial'] = require_editorial(post, queue, state)
    require_evidence(post, history(queue, state) + [json.loads((ROOT/'visual_history.json').read_text())])
    post['video_url'] = publish(output, post_id, prepared['quality'])
    queue['posts'].append(post)
    queue_store.save(queue, revision)
    register_output(post, token)
    return post_id, when.isoformat()


def run(limit=MAX_EPISODES_PER_RUN, now=None):
    from video_stock import GitHubStore
    from flow_drive import Drive, DriveUnavailable, session_from_env
    from flow_episode import parse, FOLDER
    import flow_rights
    now = now or dt.datetime.now(dt.timezone.utc)
    token = os.environ['GH_TOKEN']
    store = GitHubStore(token, path=INVENTORY, validate=False)
    inventory, revision = store.load()
    if not isinstance(inventory.get('episodes'), dict):
        inventory, revision = empty_inventory(), revision
    summary = {'at': now.isoformat(), 'status': 'OK', 'queued': [], 'held': [], 'rejected': [], 'waiting': []}
    rights = flow_rights.current()  # Evidence is useful even before Drive access exists.
    summary.update(rights_status=rights['status'], rights_missing=rights.get('missing', []),
                   rights_evidence_sha256=rights['evidence_sha256'])
    try:
        session, account = session_from_env()
        drive = Drive(session)
        root = drive.find_root(os.getenv('FLOW_DRIVE_FOLDER_ID') or None)
        folders = drive.layout(root)
    except DriveUnavailable as exc:
        summary['status'] = str(exc)
        inventory['last_run'] = summary
        store.save(inventory, revision)
        return summary
    work = Path('tmp/flow'); work.mkdir(parents=True, exist_ok=True)
    handled = 0
    for folder in sorted(drive.children(folders['entrada'], folders=True), key=lambda f: f['name']):
        record = inventory['episodes'].get(folder['id'], {})
        name = folder['name']
        if record.get('status') in FINAL:
            if not record.get('drive_moved'):
                target = folders['processados' if record['status'] == 'QUEUED' else 'reprovados']
                record['drive_move'] = drive.move(folder['id'], folders['entrada'], target, note(record))
                record['drive_moved'] = record['drive_move'].get('moved') is True
            continue
        if record.get('status') in HELD and record.get('hold_key') == hold_key(rights):
            summary['held'].append({'folder': name, 'status': record['status'], 'reason': record.get('reason')})
            continue
        files = {f['name'].lower(): f for f in drive.children(folder['id'], folders=False)}
        if 'episodio.txt' not in files:
            inventory['episodes'][folder['id']] = dict(record, folder=name, status='AWAITING_FILES', checked_at=now.isoformat(),
                                                       missing=['episodio.txt'])
            summary['waiting'].append(name)
            continue
        if handled >= limit:
            break
        target = work/re.sub(r'[^a-z0-9-]', '-', name.lower())
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        drive.download(files['episodio.txt']['id'], target/'episodio.txt', limit=200_000)
        episode = parse((target/'episodio.txt').read_text(encoding='utf-8', errors='replace'))
        if str(episode.get('status', '')).strip().lower() != 'completo':
            inventory['episodes'][folder['id']] = dict(record, folder=name, status='AWAITING_COMPLETE', checked_at=now.isoformat(),
                                                       missing=['episodio.txt: status ainda nao e completo'])
            summary['waiting'].append(name)
            continue
        sources, missing = resolve_scenes(drive, episode, files, root)
        if missing:
            inventory['episodes'][folder['id']] = dict(record, folder=name, status='AWAITING_FILES',
                                                       checked_at=now.isoformat(), missing=missing)
            summary['waiting'].append(name)
            continue
        handled += 1
        scenes = [drive.download(src['drive_file_id'], target/f"cena{src['scene']}.mp4") for src in sources]
        entry = {'folder': name, 'drive_folder_id': folder['id'], 'checked_at': now.isoformat(),
                 'drive_files': {'episodio.txt': {'id': files['episodio.txt']['id'], 'md5': files['episodio.txt'].get('md5Checksum')}},
                 'scene_sources': sources,
                 'episodio_txt_sha256': hashlib.sha256((target/'episodio.txt').read_bytes()).hexdigest()}
        try:
            if not FOLDER.fullmatch(name):
                raise FlowOutcome('REJECTED', 'PASTA_FORA_DO_PADRAO_casasem-AAAA-MM-DD-tema', {})
            queue = json.loads((ROOT/'queue.json').read_text()); state = json.loads((ROOT/'state.json').read_text())
            from visual_library import history
            prepared = process(name, episode, scenes, target, queue, state, rights,
                               history(queue, state) + [json.loads((ROOT/'visual_history.json').read_text())])
            post_id, when = queue_episode(prepared, name, target/'episode.mp4', token, now)
            entry.update(status='QUEUED', post_id=post_id, scheduled_at=when, video_sha256=prepared['quality']['sha256'],
                         scenes=summarize(prepared['result']['scenes']), rights=prepared['result']['rights'],
                         native_min=prepared['result']['native_min'], cuts=prepared['result']['cuts'],
                         publication_confirmed=False)
            summary['queued'].append({'folder': name, 'post_id': post_id, 'scheduled_at': when})
        except FlowOutcome as outcome:
            details = outcome.details or {}
            entry.update(status=outcome.status, reason=outcome.reason, scenes=summarize(details.get('scenes', [])),
                         native_resolutions=details.get('native_resolutions'), rights=details.get('rights'))
            if outcome.status in HELD:
                entry['hold_key'] = hold_key(rights)
                summary['held'].append({'folder': name, 'status': outcome.status, 'reason': outcome.reason})
            else:
                summary['rejected'].append({'folder': name, 'reason': outcome.reason})
        except ValueError as exc:  # Controlled codes from policy, rights, cadence or assembly.
            code = str(exc) if REASON_CODE.fullmatch(str(exc)) else 'FLOW_PROCESSING_FAILED'
            status = 'HELD_UPSCALE_DECISION' if code == 'HELD_UPSCALE_DECISION' else 'REJECTED'
            entry.update(status=status, reason=code)
            (summary['held'] if status in HELD else summary['rejected']).append({'folder': name, 'reason': code})
            if status in HELD:
                entry['hold_key'] = hold_key(rights)
        if entry['status'] in FINAL:
            # Scene files delivered by arquivo_id (e.g. in baixados/) travel with the episode.
            entry['scene_file_moves'] = {f"cena{src['scene']}": drive.move_file(src['drive_file_id'], folder['id'])
                                         for src in sources if src['source'] == 'arquivo_id'}
            destination = folders['processados' if entry['status'] == 'QUEUED' else 'reprovados']
            entry['drive_move'] = drive.move(folder['id'], folders['entrada'], destination, note(entry))
            entry['drive_moved'] = entry['drive_move'].get('moved') is True
        if record.get('superseded_history'):
            entry['superseded_history'] = record['superseded_history']  # Keep the replaced attempt.
        inventory['episodes'][folder['id']] = entry
    inventory['last_run'] = summary
    store.save(inventory, revision)
    return summary


DRIVE_ID = re.compile(r'[A-Za-z0-9_-]{10,200}')


def resolve_scenes(drive, episode, files, root):
    """Each scene comes from cenaN.mp4 in the folder or from its arquivo_id (a video under
    casasemesforco-flow, e.g. baixados/). Returns (sources, missing reasons)."""
    sources, missing, used = [], [], set()
    for number, scene in enumerate(episode.get('cenas', []), 1):
        name = f'cena{number}.mp4'
        if name in files:
            item = files[name]
            sources.append({'scene': number, 'source': 'folder', 'drive_file_id': item['id'],
                            'name': item.get('name'), 'md5': item.get('md5Checksum')})
            used.add(item['id'])
            continue
        file_id = str(scene.get('arquivo_id') or '').strip()
        if not file_id:
            missing.append(f'cena{number}: sem cena{number}.mp4 nem arquivo_id'); continue
        if not DRIVE_ID.fullmatch(file_id):
            missing.append(f'cena{number}: arquivo_id invalido'); continue
        if file_id in used:
            missing.append(f'cena{number}: arquivo_id repetido'); continue
        meta = drive.metadata(file_id)
        if not meta or meta.get('trashed'):
            missing.append(f'cena{number}: arquivo_id inexistente ou sem acesso'); continue
        if not str(meta.get('mimeType', '')).startswith('video/'):
            missing.append(f'cena{number}: arquivo_id nao e video'); continue
        if not drive.within(meta, root):
            missing.append(f'cena{number}: arquivo_id fora de casasemesforco-flow'); continue
        used.add(file_id)
        sources.append({'scene': number, 'source': 'arquivo_id', 'drive_file_id': file_id,
                        'name': meta.get('name'), 'md5': meta.get('md5Checksum')})
    if len(episode.get('cenas', [])) != len(SCENE_NAMES):
        missing.append('cenas: o episodio precisa de 4 blocos de cena')
    return sources, missing


def summarize(scenes):
    keep = ('scene', 'sha256', 'bytes', 'width', 'height', 'fps', 'duration', 'audio_mean_db', 'prompt', 'ocr')
    result = []
    for record in scenes:
        item = {k: record.get(k) for k in keep}
        speech = record.get('speech') or {}
        item['speech'] = {k: speech.get(k) for k in ('word_coverage', 'word_precision', 'language',
                                                       'language_probability', 'reasons', 'mismatches')}
        item['transcript'] = (record.get('asr') or {}).get('transcript')
        result.append(item)
    return result


def note(entry):
    return (f"CasaSemEsforço automação: {entry['status']}"
            + (f" — {entry.get('reason')}" if entry.get('reason') else '')
            + (f" — post {entry.get('post_id')} {entry.get('scheduled_at')}" if entry.get('post_id') else '')
            + f" — {entry.get('checked_at')}. Nada foi apagado.")


if __name__ == '__main__':
    result = run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result['status'] != 'OK':
        print('::warning::' + result['status'] + ' — veja docs/FLOW_SETUP.md; nenhuma publicação foi feita.')
