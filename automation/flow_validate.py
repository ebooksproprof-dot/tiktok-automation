"""Automatic per-scene validation for Google Flow episodes (no human review).

Every decision is an observed measurement recorded with the scene SHA-256:
geometry, frame rate, audio presence, decode/freeze, light OCR and the speech
transcript compared with the scene's scripted line, including language.
"""
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

MIN_COVERAGE = 0.85   # Share of scripted words heard, in order.
MIN_PRECISION = 0.80  # Share of heard words that belong to the script.
MIN_LANGUAGE_PROBABILITY = 0.60
WATERMARK_TOKENS = {'veo'}  # A provider watermark is recorded, never removed.


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def probe(path):
    meta = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                                               '-of', 'json', str(path)], text=True, timeout=30))
    video = next((s for s in meta['streams'] if s['codec_type'] == 'video'), None)
    audio = next((s for s in meta['streams'] if s['codec_type'] == 'audio'), None)
    if video is None:
        raise ValueError('CENA_SEM_VIDEO')
    rate = Fraction(video.get('avg_frame_rate') or '0/1') if video.get('avg_frame_rate') != '0/0' else Fraction(0)
    volume = None
    if audio is not None:
        check = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(path), '-vn', '-af', 'volumedetect',
                                '-f', 'null', '-'], capture_output=True, text=True, timeout=90)
        found = re.search(r'mean_volume: ([-\w.]+) dB', check.stderr)
        volume = float(found.group(1)) if found else None
    return {'width': int(video['width']), 'height': int(video['height']), 'fps': round(float(rate), 3),
            'duration': float(meta['format']['duration']), 'video_codec': video.get('codec_name'),
            'audio_codec': audio.get('codec_name') if audio else None, 'audio_mean_db': volume}


def frame_hashes(path, duration):
    """Hashes of three decoded frames: the sequence evidence bound to the receipt."""
    result = []
    for fraction in (.2, .5, .8):
        frame = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{duration*fraction:.3f}', '-i', str(path),
                                '-frames:v', '1', '-f', 'image2pipe', '-vcodec', 'png', '-'],
                               capture_output=True, check=True, timeout=60).stdout
        result.append(hashlib.sha256(frame).hexdigest())
    return result


def ocr(path, duration):
    """Light OCR on three frames; unavailable tooling is recorded, not guessed."""
    if not shutil.which('tesseract'):
        return {'status': 'UNAVAILABLE', 'words': [], 'watermark': []}
    import tempfile
    words, watermark = [], []
    with tempfile.TemporaryDirectory() as folder:
        for index, fraction in enumerate((.2, .5, .8)):
            frame = Path(folder) / f'f{index}.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{duration*fraction:.3f}', '-i', str(path),
                            '-frames:v', '1', '-y', str(frame)], check=True, timeout=60)
            tsv = subprocess.run(['tesseract', str(frame), '-', '--psm', '11', '-l', 'por+eng', 'tsv'],
                                 capture_output=True, text=True, timeout=60).stdout
            for row in tsv.splitlines()[1:]:
                cols = row.split('\t')
                if len(cols) < 12:
                    continue
                text, conf = cols[11].strip(), float(cols[10] or -1)
                token = re.sub(r'[^A-Za-zÀ-ÿ]', '', text)
                if conf < 80 or len(token) < 3:
                    continue
                (watermark if token.lower() in WATERMARK_TOKENS else words).append(text)
    return {'status': 'CHECKED', 'words': sorted(set(words)), 'watermark': sorted(set(watermark))}


def transcribe(path):
    """Observed transcript from the isolated ASR runtime."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / 'asr.json'
        subprocess.run([os.getenv('ASR_PYTHON', sys.executable), str(Path(__file__).with_name('flow_asr.py')),
                        '--media', str(path), '--output', str(output)], check=True, timeout=900)
        return json.loads(output.read_text())


def speech_check(expected, recognition, duration):
    from audio_review import compare, words
    result = compare(expected, recognition.get('transcript', ''))
    timed = recognition.get('words') or []
    reasons = []
    if (recognition.get('language') != 'pt'
            or float(recognition.get('language_probability') or 0) < MIN_LANGUAGE_PROBABILITY):
        reasons.append('IDIOMA_NAO_PTBR')
    if result['word_coverage'] < MIN_COVERAGE or result['word_precision'] < MIN_PRECISION:
        reasons.append('FALA_DIVERGE_DO_ROTEIRO')
    expected_words = words(expected)
    heard = [t for w in timed for t in words(w.get('word', ''))]
    if timed and expected_words:
        if timed[-1]['end'] >= duration - 0.12 and (not heard or heard[-1] != expected_words[-1]):
            reasons.append('FALA_CORTADA_NO_FIM')
        if timed[0]['start'] <= 0.05 and (not heard or heard[0] != expected_words[0]):
            reasons.append('FALA_CORTADA_NO_INICIO')
    if not timed:
        reasons.append('FALA_AUSENTE')
    result.update(reasons=reasons, language=recognition.get('language'),
                  language_probability=recognition.get('language_probability'),
                  speech_start=timed[0]['start'] if timed else None, speech_end=timed[-1]['end'] if timed else None)
    return result


def scene(path, expected, transcriber=transcribe, ocr_reader=ocr):
    """Measure one scene; returns (record, reasons)."""
    from semantic_review import motion
    record = {'sha256': sha256(path), 'bytes': Path(path).stat().st_size}
    record.update(probe(path))
    record['frame_sha256'] = frame_hashes(path, record['duration'])
    reasons = []
    if record['audio_codec'] is None or record['audio_mean_db'] is None or record['audio_mean_db'] < -40:
        reasons.append('CENA_SEM_AUDIO')
    if not 6.0 <= record['duration'] <= 10.5:
        reasons.append('CENA_DURACAO_FORA_DE_8S')
    if record['fps'] < 23.5:
        reasons.append('CENA_FPS_BAIXO')
    if record['height'] <= record['width']:
        reasons.append('CENA_NAO_VERTICAL')
    try:
        record['motion'] = motion(path)
    except ValueError as exc:
        reasons.append(str(exc))  # SOURCE_FROZEN_OR_UNDECODABLE
    record['ocr'] = ocr_reader(path, record['duration'])
    if len(record['ocr']['words']) >= 2:
        reasons.append('TEXTO_NA_IMAGEM')
    if 'CENA_SEM_AUDIO' not in reasons:
        record['asr'] = transcriber(path)
        record['speech'] = speech_check(expected, record['asr'], record['duration'])
        reasons += record['speech']['reasons']
    return record, reasons
