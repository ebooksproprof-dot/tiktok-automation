"""Archived queue entries (owner decision, 2026-12-10).

An archived entry stays in queue.json exactly as it was: nothing is deleted or rewritten.
The registry `archived_episodes.json` records the reason per ID and the MP4 sha256 it
covers. Archived entries leave pending/readiness lists and the stock, are never published,
approved or rescheduled, and keep their editorial history. `release_concept: true` frees
only the theme for a NEW episode with a NEW ID (the archived MP4 itself stays archived).
"""
import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parent / 'archived_episodes.json'


def load(path=None):
    path = Path(path or REGISTRY)
    return json.loads(path.read_text()) if path.exists() else {'episodes': {}}


def record(post, registry=None):
    """The archive entry for this queue post, or None. Bound to the archived MP4's sha256:
    a different file under the same ID is not covered."""
    registry = registry if registry is not None else load()
    entry = registry.get('episodes', {}).get(post.get('id'))
    if not entry:
        return None
    sha = (post.get('quality') or {}).get('sha256')
    return entry if not entry.get('sha256') or entry['sha256'] == sha else None


def is_archived(post, registry=None):
    return record(post, registry) is not None


def released_concepts(registry=None):
    registry = registry if registry is not None else load()
    return {e['concept'] for e in registry.get('episodes', {}).values()
            if e.get('release_concept') is True and e.get('concept')}


def released_ids(registry=None):
    registry = registry if registry is not None else load()
    return {key for key, e in registry.get('episodes', {}).items() if e.get('release_concept') is True}
