"""Transcribe one Flow scene with local faster-whisper (CPU), detecting the language.

Runs inside the isolated ASR virtualenv (ASR_PYTHON). Observed output only:
the script is never used to fill or correct the transcript.
"""
import argparse
import json
from pathlib import Path
import subprocess


def transcribe(path, model='small'):
    import numpy as np
    from faster_whisper import WhisperModel
    asr = WhisperModel(model, device='cpu', compute_type='int8', cpu_threads=2, num_workers=1)
    pcm = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-f', 'f32le',
                                   '-ar', '16000', '-ac', '1', '-'], timeout=120)
    samples = np.frombuffer(pcm, dtype=np.float32).copy()
    segments, info = asr.transcribe(samples, language=None, beam_size=5, word_timestamps=True,
                                    condition_on_previous_text=False)
    segments = list(segments)
    return {'transcript': ' '.join(s.text.strip() for s in segments), 'language': info.language,
            'language_probability': float(info.language_probability), 'asr_model': 'Systran/faster-whisper-' + model,
            'words': [{'start': float(w.start), 'end': float(w.end), 'word': w.word, 'probability': float(w.probability)}
                      for s in segments for w in (s.words or [])],
            'method': 'automatic ASR; not a perceptual review'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(transcribe(args.media), ensure_ascii=False, indent=2) + '\n')
