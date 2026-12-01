"""Current Google Flow/Veo terms evidence, retrieved on the cloud runner.

Positive evidence only: an official page must state that Google does not claim
ownership of generated content, and commercial use must be supported either by
an official statement captured verbatim or by the owner's explicit confirmation
in owner_review_policy.json. Otherwise the episode is HELD, never published.
"""
import datetime as dt
import hashlib
import html
import json
from pathlib import Path
import re

EVIDENCE = Path(__file__).with_name('flow_rights.json')
POLICY = Path(__file__).with_name('owner_review_policy.json')
PAGES = {
    'flow_help_get_started': 'https://support.google.com/flow/answer/16353333?hl=en',
    'flow_faq': 'https://labs.google/fx/tools/flow/faq',
    'google_terms': 'https://policies.google.com/terms?hl=en',
    'generative_ai_additional_terms': 'https://policies.google.com/terms/generative-ai?hl=en',
    'generative_ai_prohibited_use': 'https://policies.google.com/terms/generative-ai/use-policy?hl=en',
}
OWNERSHIP = re.compile(r"(won[’']t|will not|does not|doesn[’']t) claim ownership", re.I)
COMMERCIAL_QUESTION = re.compile(r'commercial (purposes|use)', re.I)
AFFIRMATIVE = re.compile(r'^\W*(yes\b|you (can|may) use)', re.I)
MAX_AGE = dt.timedelta(days=30)


def text_of(body):
    body = re.sub(r'(?is)<(script|style)[^>]*>.*?</\1>', ' ', body.decode('utf-8', errors='replace'))
    return ' '.join(html.unescape(re.sub('<[^>]+>', ' ', body)).split())


def fetch(url):
    from urllib.request import Request, urlopen
    with urlopen(Request(url, headers={'User-Agent': 'CasaSemEsforco/flow-rights'}), timeout=45) as response:
        body = response.read(3_000_001)
    if len(body) > 3_000_000:
        raise ValueError('RIGHTS_PAGE_TOO_LARGE')
    return text_of(body)


def browser_fetch(url):
    """Ordinary public rendering for JavaScript pages; no login, no challenge solving."""
    import shutil
    from playwright.sync_api import sync_playwright
    executable = next((shutil.which(x) for x in ('google-chrome', 'chromium', 'chromium-browser') if shutil.which(x)), None)
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if executable:
            options['executable_path'] = executable  # Runner image browser (ubuntu 26.04).
        browser = p.chromium.launch(**options)
        try:
            page = browser.new_page()
            page.goto(url, wait_until='networkidle', timeout=60000)
            return ' '.join(page.inner_text('body').split())
        finally:
            browser.close()


def excerpts(text):
    found = {}
    match = OWNERSHIP.search(text)
    if match:
        found['ownership'] = text[max(0, match.start()-200):match.end()+200]
    question = COMMERCIAL_QUESTION.search(text)
    if question:
        after = text[question.end():question.end()+600]
        answer = after.split('?', 1)[-1] if '?' in after[:40] else after
        found['commercial'] = text[max(0, question.start()-120):question.end()] + ' ' + answer[:480]
        found['commercial_affirmative'] = bool(AFFIRMATIVE.search(answer))
    return found


def collect(fetcher=fetch, browser=browser_fetch, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    pages = {}
    for name, url in PAGES.items():
        entry = {'url': url, 'retrieved_at': now.isoformat()}
        try:
            text = fetcher(url)
            if len(text) < 400 and browser:
                text = browser(url)
            entry.update(text_sha256=hashlib.sha256(text.encode()).hexdigest(), characters=len(text),
                         excerpts=excerpts(text), status='FETCHED')
        except Exception as exc:  # Body and credentials are never logged.
            entry.update(status='UNAVAILABLE', error_type=type(exc).__name__)
        pages[name] = entry
    return evaluate({'schema_version': 1, 'retrieved_at': now.isoformat(), 'pages': pages}, now=now)


def evaluate(evidence, policy=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    policy = policy if policy is not None else json.loads(POLICY.read_text()).get('google_flow', {})
    pages = evidence.get('pages', {})
    ownership = [n for n, p in pages.items() if p.get('status') == 'FETCHED' and p.get('excerpts', {}).get('ownership')]
    official = [n for n, p in pages.items() if p.get('status') == 'FETCHED'
                and p.get('excerpts', {}).get('commercial_affirmative') is True]
    try:
        fresh = now - dt.datetime.fromisoformat(evidence['retrieved_at']) <= MAX_AGE
    except (KeyError, TypeError, ValueError):
        fresh = False
    basis = ('official_statement' if official else
             'owner_confirmation' if policy.get('commercial_use_confirmed_by_owner') is True else None)
    status = 'VERIFIED' if fresh and ownership and basis else 'UNVERIFIED'
    missing = [] if status == 'VERIFIED' else (
        (['fresh_evidence'] if not fresh else []) + (['ownership_statement'] if not ownership else [])
        + (['commercial_use_basis'] if not basis else []))
    body = {k: v for k, v in evidence.items() if k not in ('status', 'evidence_sha256', 'missing', 'commercial_basis')}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return dict(body, status=status, missing=missing, commercial_basis=basis,
                ownership_pages=ownership, commercial_pages=official, evidence_sha256=digest)


def current(refresh=True, now=None):
    """Reuse evidence younger than 7 days; otherwise refresh on the runner."""
    now = now or dt.datetime.now(dt.timezone.utc)
    stored = json.loads(EVIDENCE.read_text()) if EVIDENCE.exists() else {}
    try:
        recent = now - dt.datetime.fromisoformat(stored['retrieved_at']) <= dt.timedelta(days=7)
    except (KeyError, TypeError, ValueError):
        recent = False
    evidence = evaluate(stored, now=now) if recent or not refresh else collect(now=now)
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
    return evidence


def binding(evidence, scene_hashes):
    """The rights record stored with an episode: evidence hash bound to scene hashes."""
    return {'status': evidence['status'], 'evidence_sha256': evidence['evidence_sha256'],
            'commercial_basis': evidence.get('commercial_basis'), 'retrieved_at': evidence.get('retrieved_at'),
            'pages': {n: p['url'] for n, p in evidence.get('pages', {}).items()},
            'scene_sha256': list(scene_hashes), 'missing': evidence.get('missing', [])}
