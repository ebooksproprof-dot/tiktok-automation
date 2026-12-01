"""Assemble four Flow scenes into one 30 s vertical episode.

Only silence or action before the first / after the last spoken word of a scene
is trimmed (with safety margins); a word is never cut. Captions come from the
script and are timed by the observed transcript. Loudness is normalized.
"""
import difflib
from pathlib import Path
import re
import subprocess

TARGET = 30.0
TOLERANCE = 0.12
HEAD_MARGIN = 0.20  # Keep before the first spoken word.
TAIL_MARGIN = 0.25  # Keep after the last spoken word.
MAX_CAPTION_WORDS = 6


def plan(scenes, target=TARGET):
    """scenes: [{'duration', 'speech_start', 'speech_end'}] -> [(start, end)] in scene time."""
    total = sum(s['duration'] for s in scenes)
    excess = total - target
    if excess < -TOLERANCE:
        raise ValueError('FLOW_CURTO_DEMAIS_SEM_REPETIR_CENAS')
    room = []
    for s in scenes:
        head = max(0.0, (s['speech_start'] if s.get('speech_start') is not None else s['duration']) - HEAD_MARGIN)
        tail = max(0.0, s['duration'] - (s['speech_end'] if s.get('speech_end') is not None else 0.0) - TAIL_MARGIN)
        room.append([min(head, s['duration']), min(tail, s['duration'])])
    available = sum(h + t for h, t in room)
    if excess > available + 1e-6:
        raise ValueError('FLOW_NAO_CABE_EM_30S_SEM_CORTAR_FALA')
    share = 0.0 if available <= 0 else max(0.0, excess) / available
    cuts = []
    for s, (head, tail) in zip(scenes, room):
        cut_head, cut_tail = head * share, tail * share
        cuts.append((round(cut_head, 3), round(s['duration'] - cut_tail, 3)))
    return cuts


def chunks(line):
    """Sentence-aware, balanced caption chunks of at most MAX_CAPTION_WORDS."""
    sentences, current = [], []
    for word in line.split():
        current.append(word)
        if re.search(r'[.!?;:]$', word):
            sentences.append(current); current = []
    if current:
        sentences.append(current)
    parts = []
    for sentence in sentences:
        pieces = -(-len(sentence) // MAX_CAPTION_WORDS)
        size = -(-len(sentence) // pieces)
        parts += [sentence[i:i+size] for i in range(0, len(sentence), size)]
    return [' '.join(p) for p in parts]


def caption_timings(line, timed_words, window):
    """Map script chunks onto observed word times inside one scene's kept window."""
    from audio_review import words as norm
    start, end = window
    expected = [(chunk, norm(chunk)) for chunk in chunks(line)]
    flat = [t for _, toks in expected for t in toks]
    observed = [(tok, float(w['start']), float(w['end'])) for w in timed_words for tok in norm(w.get('word', ''))]
    matcher = difflib.SequenceMatcher(a=flat, b=[o[0] for o in observed], autojunk=False)
    times = {}
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            times[block.a + k] = observed[block.b + k][1:]
    if observed:
        first, last = observed[0][1], observed[-1][2]
    else:
        first, last = start, end
    result, index = [], 0
    for position, (chunk, toks) in enumerate(expected):
        idx = list(range(index, index + len(toks))); index += len(toks)
        known = [times[i] for i in idx if i in times]
        fraction_a, fraction_b = idx[0] / max(1, len(flat)), (idx[-1] + 1) / max(1, len(flat))
        a = known[0][0] if known else first + (last - first) * fraction_a
        b = known[-1][1] if known else first + (last - first) * fraction_b
        result.append([max(start, a), min(end, max(b, a + 0.4)), chunk])
    for current, following in zip(result, result[1:]):
        current[1] = min(current[1], following[0])  # Never overlap captions.
    return [tuple(r) for r in result if r[1] - r[0] >= 0.25]


def render(scene_paths, cuts, captions, folder, output, upscale_allowed=False, lufs=-14):
    """Trim, frame to 1080x1920, concatenate, burn captions and normalize loudness."""
    from caption_layout import filters as caption_filters
    folder = Path(folder)
    inputs, parts = [], []
    for index, (path, (start, end)) in enumerate(zip(scene_paths, cuts)):
        width, height = map(int, subprocess.check_output(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
             '-of', 'csv=p=0', str(path)], text=True, timeout=30).strip().split(','))
        if (width < 1080 or height < 1920) and not upscale_allowed:
            raise ValueError('HELD_UPSCALE_DECISION')
        factor = max(1080 / width, 1920 / height)
        if (1080 * 1920) / (width * height * factor * factor) < .80:
            raise ValueError('FLOW_RECORTE_PERDERIA_A_CENA')
        inputs += ['-i', str(path)]
        parts.append(f'[{index}:v]trim=start={start}:end={end},setpts=PTS-STARTPTS,'
                     'scale=1080:1920:flags=lanczos:force_original_aspect_ratio=increase,crop=1080:1920,'
                     f'setsar=1,fps=30,format=yuv420p[v{index}];'
                     f'[{index}:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,'
                     f'aresample=48000,aformat=channel_layouts=stereo[a{index}]')
    joined = ''.join(f'[v{i}][a{i}]' for i in range(len(scene_paths)))
    burn = ','.join(caption_filters(folder, captions)) or 'null'
    graph = (';'.join(parts) + f';{joined}concat=n={len(scene_paths)}:v=1:a=1[vc][ac];'
             f'[vc]{burn}[vout];[ac]loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000[aout]')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *inputs, '-filter_complex', graph, '-map', '[vout]',
                    '-map', '[aout]', '-r', '30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-map_metadata', '-1',
                    '-metadata:s:v:0', 'rotate=0', '-movflags', '+faststart', str(output)],
                   check=True, timeout=900)
    return output
