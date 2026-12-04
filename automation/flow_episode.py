"""Parse the episodio.txt the Google Flow agent delivers with each episode.

Tolerant to accents, case and two common layouts (see docs/FLOW_EPISODE_FORMAT.md):
global "chave: valor" lines plus either "Cena N" blocks or cenaN_<campo> keys.
Values may continue on following lines. Missing fields are reported, never guessed.
"""
import re
import unicodedata

SCENES = 4
SCENE_FIELDS = {'fala': ('fala', 'narracao', 'narração', 'roteiro', 'texto', 'locucao', 'locução'),
                'prompt': ('prompt', 'prompt_veo', 'descricao', 'descrição'),
                'arquivo_id': ('arquivo_id', 'arquivo id', 'file_id', 'id_arquivo', 'drive_id')}
GLOBAL_ALIASES = {'status': ('status', 'estado'), 'tema': ('tema', 'titulo', 'título', 'assunto'),
                  'modelo': ('modelo', 'model', 'modelo_veo'), 'data': ('data', 'data_geracao', 'gerado_em', 'data_de_geracao'),
                  'legenda_tiktok': ('legenda_tiktok', 'legenda', 'caption', 'legenda_do_tiktok'),
                  'hashtags': ('hashtags', 'tags'), 'episodio': ('episodio', 'id', 'episodio_id')}
REQUIRED = ('status', 'tema', 'modelo', 'data', 'legenda_tiktok', 'hashtags')
FOLDER = re.compile(r'casasem-(\d{4})-(\d{2})-(\d{2})-([a-z0-9][a-z0-9-]{1,60})')


def key(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.strip().lower()) if not unicodedata.combining(c))
    return re.sub(r'[^a-z0-9]+', '_', text).strip('_')


def canonical(name, aliases):
    for target, options in aliases.items():
        if name in {key(o) for o in options}:
            return target
    return None


def parse(text):
    data, scenes, scene, last = {}, {n: {} for n in range(1, SCENES+1)}, None, None
    for raw in str(text).replace('\r\n', '\n').split('\n'):
        line = raw.strip()
        if not line or line.startswith('---'):
            continue
        header = re.fullmatch(r'#*\s*\[?\s*cena\s*(\d+)\s*\]?\s*[:\-–]?\s*(.*)', line, re.I)
        if header and int(header.group(1)) in scenes and ':' not in header.group(2):
            scene, last = int(header.group(1)), None
            continue
        if re.match(r'#{1,6}\s', line):
            scene, last = None, None  # Another section (e.g. "## Registro") ends the scene block.
            continue
        match = re.match(r'^[-*•]?\s*([^:]{1,40}):\s*(.*)$', line)
        name = key(match.group(1)) if match else None
        per = re.fullmatch(r'cena_?(\d+)_(.+)', name or '')
        if per and int(per.group(1)) in scenes:
            field = canonical(per.group(2), SCENE_FIELDS)
            if field:
                target = scenes[int(per.group(1))]; target[field] = match.group(2).strip(); last = (target, field)
                continue
        if match and scene and canonical(name, SCENE_FIELDS):
            field = canonical(name, SCENE_FIELDS)
            scenes[scene][field] = match.group(2).strip(); last = (scenes[scene], field)
            continue
        if match and canonical(name, GLOBAL_ALIASES):
            field = canonical(name, GLOBAL_ALIASES)
            data[field] = match.group(2).strip(); last = (data, field); scene = None if field in REQUIRED else scene
            continue
        if match and re.fullmatch(r'[a-z0-9_]+', match.group(1).strip()):
            data.setdefault('extras', {})[name] = match.group(2).strip(); last = None
            continue  # Unknown structured key (creditos_inicio, observacoes...): never part of a fala.
        if last:  # Continuation of a multi-line value.
            target, field = last
            target[field] = (target[field] + ' ' + line).strip()
    data['cenas'] = [scenes[n] for n in range(1, SCENES+1)]
    return data


def hashtags(value):
    tags = re.findall(r'#?([0-9A-Za-zÀ-ÿ_]+)', str(value or ''))
    return ['#' + t for t in dict.fromkeys(tags) if t]


def require(episode, folder_name=None):
    """Return the normalized episode or raise with every missing field named."""
    missing = [f for f in REQUIRED if not str(episode.get(f, '')).strip()]
    missing += [f'cena{i}_fala' for i, s in enumerate(episode.get('cenas', []), 1) if not s.get('fala')]
    if len(episode.get('cenas', [])) != SCENES:
        missing.append('cenas')
    if missing:
        raise ValueError('EPISODIO_TXT_INCOMPLETO:' + ','.join(missing))
    if key(episode['status']) != 'completo':
        raise ValueError('EPISODIO_NAO_COMPLETO')
    tags = hashtags(episode['hashtags'])
    if not tags or len(tags) > 5:
        raise ValueError('HASHTAGS_INVALIDAS')
    caption = ' '.join(str(episode['legenda_tiktok']).split())
    title = (caption + ' ' + ' '.join(t for t in tags if t.lower() not in caption.lower())).strip()
    if not caption or len(title) > 2200:
        raise ValueError('LEGENDA_TIKTOK_INVALIDA')
    if folder_name is not None and not FOLDER.fullmatch(folder_name):
        raise ValueError('PASTA_FORA_DO_PADRAO_casasem-AAAA-MM-DD-tema')
    return dict(episode, hashtags=tags, title=title, script_lines=[s['fala'].strip() for s in episode['cenas']])
