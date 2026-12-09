"""Read-only GraphQL introspection of the Buffer API (post-related names only).

Why: the runner must reschedule an existing Buffer post after a provider error
(2026-12-09) instead of creating a duplicate, and the API reference host is not
reachable from development sessions. This prints the post mutations, their input
and result types, the Post fields and the status enum. It performs no mutation,
prints no credential and touches no queue or publication state.
"""
import json
import re

FRAGMENT = 'fragment T on __Type { kind name ofType { kind name ofType { kind name ofType { kind name } } } }'


def named(ref):
    while ref and not ref.get('name'):
        ref = ref.get('ofType')
    return (ref or {}).get('name')


def probe(call, max_rounds=3):
    first = call('query { __schema { mutationType { fields { name args { name type { ...T } } type { ...T } } } } '
                 'post: __type(name: "Post") { fields { name type { ...T } } } } ' + FRAGMENT, {})
    mutations = [m for m in ((first.get('__schema') or {}).get('mutationType') or {}).get('fields') or []
                 if re.search('post', m['name'], re.I)]
    report = {'post_mutations': mutations, 'post_fields': (first.get('post') or {}).get('fields'), 'types': {}}
    pending = {named(a['type']) for m in mutations for a in m['args']} | {named(m['type']) for m in mutations}
    pending |= {named(f['type']) for f in report['post_fields'] or [] if f['name'] in ('status', 'error', 'errors')}
    for _ in range(max_rounds):
        pending = sorted(n for n in pending if n and n not in report['types'] and not n.startswith('__'))
        if not pending:
            break
        query = ' '.join(f't{i}: __type(name: {json.dumps(n)}) {{ name kind enumValues {{ name }} possibleTypes {{ name }} '
                         f'inputFields {{ name type {{ ...T }} }} fields {{ name type {{ ...T }} }} }}'
                         for i, n in enumerate(pending))
        data = call('query { ' + query + ' } ' + FRAGMENT, {})
        found = [data.get(f't{i}') or {'name': n, 'missing': True} for i, n in enumerate(pending)]
        nxt = set()
        for item in found:
            report['types'][item['name']] = item
            for field in (item.get('inputFields') or []):
                nxt.add(named(field['type']))
            for option in (item.get('possibleTypes') or []):
                nxt.add(option['name'])
        pending = nxt
    return report


if __name__ == '__main__':
    import buffer_runner as b
    state = b.common.load_json(b.common.STATE_PATH, {'posts': {}})
    client = b.Client(state)
    print(json.dumps(probe(client.call), ensure_ascii=False, indent=1))
