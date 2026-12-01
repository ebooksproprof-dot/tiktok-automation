"""Measured CPU captions. No change to narration timing or editorial state."""
import math
from pathlib import Path

REVISION = 'measured-v51'
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
MAX_WIDTH = 744


def chunks(text):
    """Measured chunks preserve a negation with the instruction it qualifies."""
    import re
    negative={'sem','não','nao','nunca','jamais','evite'}
    def token(word):return re.sub(r'[^\w]','',word.lower())
    result=[];current=[]
    for word in text.split():
        try:layout(' '.join([*current,word]))
        except ValueError:
            if not current:raise
            count=1 if token(current[-1]) in negative else 0
            if len(current)>=2 and token(current[-1])=='se' and token(current[-2]) in negative:count=2
            carry=current[-count:] if count else []
            body=current[:-count] if count else current
            if not body:raise ValueError('NEGATED_CAPTION_CANNOT_FIT_SAFELY')
            result.append(' '.join(body));current=[*carry,word];layout(' '.join(current))
        else:current.append(word)
    if current:result.append(' '.join(current))
    return result


def layout(text):
    from PIL import ImageFont
    words = text.split()
    if not words or any(ord(c) < 32 and c not in '\n\t\r' for c in text):
        raise ValueError('Empty or unsupported caption')
    for size in (58, 54, 50, 46, 42):
        font = ImageFont.truetype(FONT, size)
        lines = []
        for word in words:
            if font.getlength(word) > MAX_WIDTH:
                break
            if lines and font.getlength(lines[-1] + ' ' + word) <= MAX_WIDTH:
                lines[-1] += ' ' + word
            else:
                lines.append(word)
        else:
            if len(lines) <= 2:
                return '\n'.join(lines), size
    raise ValueError('Caption cannot fit safely; shorten editorial text')


def filters(folder, timings):
    folder = Path(folder)
    # Paths are generated internally; reject filter metacharacters rather than guessing escapes.
    if any(c in str(folder) for c in "':,;[]\\"):
        raise ValueError('Unsafe caption directory')
    result, previous = [], 0.0
    for index, (start, end, text) in enumerate(timings):
        if not all(math.isfinite(t) for t in (start, end)) or start < previous - 1e-6 or end <= start:
            raise ValueError('Invalid or overlapping caption timings')
        rendered, size = layout(text)
        # Render lines independently: some runner FFmpeg builds draw the
        # newline itself as a missing-glyph box even with text_shaping disabled.
        for line_index, line in enumerate(rendered.split('\n')):
            suffix = '' if line_index == 0 else f'-line-{line_index}'
            path = folder / f'caption-v51-{index}{suffix}.txt'
            path.write_text(line, encoding='utf8')
            result.append(
                f"drawtext=fontfile={FONT}:textfile={path}:expansion=none:text_shaping=0:fontsize={size}:"
                "fontcolor=white:box=1:boxcolor=black@0.78:boxborderw=18:"
                f"x=132+(744-text_w)/2:y={1080+line_index*(size+12)}:"
                f"alpha='min(1,max(0,(t-{start:.6f})/0.08))':"
                f"enable='gte(t,{start:.6f})*lt(t,{end:.6f})'")
        previous = end
    return result
