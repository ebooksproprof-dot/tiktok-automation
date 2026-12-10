"""Burned-in captions for 1080x1920 episodes (owner standard, 2026-12-10).

After a frame-by-frame review of casasem-2026-12-08-2, the owner set the style for every
episode rendered from now on (published videos are NOT re-rendered):

- centered text in the lower band, block between y~1150 and y~1400: never mid-screen,
  never over the action, always above the TikTok buttons/description;
- Poppins Bold (fallbacks, in order: Montserrat Bold, Inter ExtraBold), white, ~60 px;
- black outline 5 px at 85 % opacity plus a downward-only shadow (4 px, black at 45 %);
- NO box or solid strip behind the text, ever;
- at most 2 lines, about 30 characters per line, ~77 px between lines;
- breaks follow meaning: a block is a whole sentence or a whole clause, and a line never
  ends on a numeral ("cinco / minutos"), an article, a preposition, a conjunction or a
  negation. Text that cannot follow these rules fails closed (no clipped captions).
- captions are shown only while there is speech (timings come from the narration);
  stretches without narration stay clean.
"""
import hashlib
import math
import re
from pathlib import Path

REVISION = 'lower-band-v2'
HERE = Path(__file__).resolve().parent
POPPINS = HERE / 'fonts' / 'Poppins-Bold.ttf'
POPPINS_SHA256 = '1984efdda0fbe207d7ac20feac2ba7c2768c92a90094b02a206c9d58cc30ff2e'
FALLBACK_FONTS = (  # Owner order: Montserrat Bold, then Inter ExtraBold.
    ('Montserrat Bold', ('/usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf',
                         '/usr/share/fonts/opentype/montserrat/Montserrat-Bold.otf',
                         '/usr/share/fonts/truetype/montserrat/Montserrat-Bold.otf')),
    ('Inter ExtraBold', ('/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf',
                         '/usr/share/fonts/truetype/inter/Inter-ExtraBold.ttf')),
)

FRAME_W, FRAME_H = 1080, 1920
BAND_TOP, BAND_BOTTOM = 1150, 1400   # The whole block (with outline and shadow) stays here.
SIZE = 60
SIZES = (60, 56, 52)                 # "~60 px": smaller only when a line would not fit.
LINE_STEP = 77                       # Distance between lines at 60 px (scaled for 56/52).
MAX_LINES = 2
TARGET_CHARS = 30                    # "~30 characters": preferred per line.
MAX_CHARS = 32                       # Hard limit, only when the line still fits MAX_WIDTH.
MAX_WIDTH = 900                      # Measured glyph width per line: x 90..990 at most.
OUTLINE = 5
OUTLINE_COLOR = 'black@0.85'
SHADOW_Y = 4
SHADOW_COLOR = 'black@0.45'

# Words a line (or a block) must never end on: the meaning continues in the next word.
NUMBER_WORDS = {
    'um', 'uma', 'dois', 'duas', 'tres', 'três', 'quatro', 'cinco', 'seis', 'sete', 'oito', 'nove',
    'dez', 'onze', 'doze', 'treze', 'quatorze', 'catorze', 'quinze', 'dezesseis', 'dezessete',
    'dezoito', 'dezenove', 'vinte', 'trinta', 'quarenta', 'cinquenta', 'sessenta', 'cem', 'cento',
    'duzentos', 'trezentos', 'mil', 'meia', 'meio', 'primeiro', 'primeira', 'segundo', 'segunda',
    'terceiro', 'terceira', 'alguns', 'algumas', 'poucos', 'poucas', 'cada'}
FUNCTION_WORDS = {
    'a', 'o', 'as', 'os', 'um', 'uma', 'uns', 'umas', 'de', 'do', 'da', 'dos', 'das', 'em', 'no',
    'na', 'nos', 'nas', 'num', 'numa', 'por', 'pelo', 'pela', 'pelos', 'pelas', 'para', 'pra',
    'pro', 'com', 'sem', 'sob', 'sobre', 'entre', 'até', 'ate', 'ao', 'aos', 'à', 'às', 'e', 'ou',
    'mas', 'nem', 'que', 'se', 'como', 'quando', 'porque', 'pois', 'não', 'nao', 'nunca', 'jamais',
    'evite', 'seu', 'sua', 'seus', 'suas', 'meu', 'minha', 'esse', 'essa', 'este', 'esta', 'isso',
    'muito', 'muita', 'mais', 'menos', 'tão', 'tao', 'é', 'está',
    'esta', 'são', 'sao', 'vai', 'vão', 'pode', 'deve', 'precisa', 'deixe', 'faça', 'use'}
# A clause may start here when a sentence is too long for one block.
CLAUSE_STARTERS = {'e', 'mas', 'ou', 'porque', 'pois', 'quando', 'para', 'antes', 'depois',
                   'assim', 'então', 'entao', 'até', 'ate', 'sem', 'com', 'enquanto', 'se'}
# Last resort, still a phrase boundary: a prepositional or relative phrase starts here.
# "de/do/da" are excluded: they usually continue a noun ("excesso de água").
PHRASE_STARTERS = {'no', 'na', 'nos', 'nas', 'em', 'ao', 'aos', 'à', 'às', 'pelo', 'pela',
                   'conforme', 'que', 'pode', 'podem', 'deve', 'devem', 'ajuda', 'ajudam',
                   'precisa', 'precisam', 'costuma', 'costumam', 'fica', 'ficam', 'vai', 'vão'}


def _token(word):
    return re.sub(r'[^\w]', '', word.lower())


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def font_path():
    """Poppins Bold (vendored, hash-checked); else Montserrat Bold; else Inter ExtraBold."""
    if POPPINS.exists() and _sha(POPPINS) == POPPINS_SHA256:
        return str(POPPINS)
    for _, candidates in FALLBACK_FONTS:
        for candidate in candidates:
            if Path(candidate).exists():
                return candidate
    raise ValueError('CAPTION_FONT_MISSING_POPPINS_MONTSERRAT_INTER')


try:
    FONT = font_path()  # Kept for callers that measure text with the caption font.
except ValueError:
    FONT = str(POPPINS)


def _font(size):
    from PIL import ImageFont
    return ImageFont.truetype(font_path(), size)


def _ends_badly(word):
    """True when the meaning continues past this word: never end a line or block here."""
    if re.search(r'[.!?;:,]$', word):
        return False
    tok = _token(word)
    return bool(tok) and (tok.isdigit() or tok in NUMBER_WORDS or tok in FUNCTION_WORDS)


def _fits(line, font):
    return len(line) <= MAX_CHARS and font.getlength(line) <= MAX_WIDTH


def split_lines(text, size=SIZE):
    """Best meaning-preserving split of one block into at most two lines, or None."""
    # Line breaks/tabs from callers are plain whitespace here; other control characters are not.
    if any(ord(c) < 32 and c not in '\n\t\r' for c in text):
        raise ValueError('Empty or unsupported caption')
    text = ' '.join(text.split())
    words = text.split()
    if not words:
        raise ValueError('Empty or unsupported caption')
    font = _font(size)
    if len(text) <= TARGET_CHARS and _fits(text, font):
        return [text]
    best = None
    for cut in range(1, len(words)):
        first, second = ' '.join(words[:cut]), ' '.join(words[cut:])
        if not (_fits(first, font) and _fits(second, font)) or _ends_badly(words[cut - 1]):
            continue
        # Prefer a break after punctuation, then lines within ~30 characters, then balance.
        score = (abs(len(first) - len(second)) - (40 if re.search(r'[,;:]$', words[cut - 1]) else 0)
                 + 25 * sum(max(0, len(x) - TARGET_CHARS) for x in (first, second)))
        if best is None or score < best[0]:
            best = (score, [first, second])
    return best[1] if best else None


def layout(text):
    """(two-line text, font size) for one block; ValueError if it cannot be shown whole."""
    if any(ord(c) < 32 and c not in '\n\t\r' for c in text):
        raise ValueError('Empty or unsupported caption')
    text = ' '.join(text.split())
    for size in SIZES:
        lines = split_lines(text, size)
        if lines:
            return '\n'.join(lines), size
    raise ValueError('CAPTION_BLOCK_DOES_NOT_FIT_TWO_LINES_BY_MEANING')


def _fits_block(text):
    try:
        layout(text)
        return True
    except ValueError:
        return False


def sentences(text):
    parts, current = [], []
    for word in text.split():
        current.append(word)
        if re.search(r'[.!?]$', word):
            parts.append(' '.join(current)); current = []
    if current:
        parts.append(' '.join(current))
    return parts


def _split_clauses(sentence):
    """Split a too-long sentence into the fewest whole clauses/phrases that each fit in two
    lines. Cuts only at punctuation, then before a conjunction, then before a prepositional or
    relative phrase; never after a numeral or function word. Ties go to balanced blocks."""
    if _fits_block(sentence):
        return [sentence]
    words = sentence.split()
    n = len(words)
    rank = {}
    for i in range(1, n):
        previous, following = words[i - 1], _token(words[i])
        if _ends_badly(previous):
            continue
        if re.search(r'[,;:]$', previous):
            rank[i] = 0
        elif following in CLAUSE_STARTERS:
            rank[i] = 1
        elif following in PHRASE_STARTERS:
            rank[i] = 2
    fits = {}
    def block_ok(i, j):
        if (i, j) not in fits:
            fits[(i, j)] = _fits_block(' '.join(words[i:j]))
        return fits[(i, j)]
    # best[j] = (blocks, cut cost, imbalance, cuts) for words[:j]
    best = {0: (0, 0, 0, [])}
    for j in sorted([*rank, n]):
        for i in sorted(best):
            if i >= j or not block_ok(i, j):
                continue
            blocks, cost, spread, cuts = best[i]
            length = len(' '.join(words[i:j]))
            short = 30 if length < 14 and not re.search(r'[.!?]$', words[j - 1]) else 0  # No "Escolher" alone.
            candidate = (blocks + 1, cost + (rank[j] * 10 if j < n else 0) + short, spread + abs(length - 45), cuts + [j])
            if j not in best or candidate[:3] < best[j][:3]:
                best[j] = candidate
    if n not in best:
        raise ValueError('CAPTION_SENTENCE_HAS_NO_MEANINGFUL_SPLIT; rewrite the line')
    bounds = [0, *best[n][3]]
    return [' '.join(words[a:b]) for a, b in zip(bounds, bounds[1:])]


def chunks(text):
    """Caption blocks for one narrated line: whole sentences, or whole clauses when a
    sentence cannot be shown in two lines. Never cut a phrase mid-idea."""
    if any(ord(c) < 32 and c not in '\n\t\r' for c in text):
        raise ValueError('Empty or unsupported caption')
    result = []
    for sentence in sentences(text):
        result.extend(_split_clauses(sentence))
    return result


def placement(line_count, size):
    """Top y of each line so the block (glyphs + outline + shadow) sits in the lower band."""
    step = round(LINE_STEP * size / SIZE)
    block = (line_count - 1) * step + size + 2 * OUTLINE + SHADOW_Y
    top = BAND_TOP + (BAND_BOTTOM - BAND_TOP - block) // 2 + OUTLINE
    return [top + i * step for i in range(line_count)]


def filters(folder, timings):
    folder = Path(folder)
    # Paths are generated internally; reject filter metacharacters rather than guessing escapes.
    if any(c in str(folder) for c in "':,;[]\\"):
        raise ValueError('Unsafe caption directory')
    font = font_path()
    if any(c in font for c in "':,;[]\\"):
        raise ValueError('Unsafe font path')
    result, previous = [], 0.0
    for index, (start, end, text) in enumerate(timings):
        if not all(math.isfinite(t) for t in (start, end)) or start < previous - 1e-6 or end <= start:
            raise ValueError('Invalid or overlapping caption timings')
        rendered, size = layout(text)
        lines = rendered.split('\n')
        # One drawtext per line: some runner FFmpeg builds draw the newline itself as a
        # missing-glyph box. Each line is centered on its own measured width.
        for line_index, (line, y) in enumerate(zip(lines, placement(len(lines), size))):
            suffix = '' if line_index == 0 else f'-line-{line_index}'
            path = folder / f'caption-{REVISION}-{index}{suffix}.txt'
            path.write_text(line, encoding='utf8')
            result.append(
                f"drawtext=fontfile={font}:textfile={path}:expansion=none:text_shaping=0:fontsize={size}:"
                f"fontcolor=white:box=0:borderw={OUTLINE}:bordercolor={OUTLINE_COLOR}:"
                f"shadowx=0:shadowy={SHADOW_Y}:shadowcolor={SHADOW_COLOR}:"
                f"x=(w-text_w)/2:y={y}:"
                f"alpha='min(1,max(0,(t-{start:.6f})/0.08))':"
                f"enable='gte(t,{start:.6f})*lt(t,{end:.6f})'")
        previous = end
    return result
