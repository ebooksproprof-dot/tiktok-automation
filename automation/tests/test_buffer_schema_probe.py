"""The Buffer schema probe is introspection only: it can never send a mutation."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import buffer_schema_probe as probe

ROOT = Path(__file__).resolve().parents[2]


class SchemaProbe(unittest.TestCase):
    def test_only_introspection_queries_are_sent(self):
        sent = []

        def call(query, variables):
            sent.append(query)
            if '__schema' in query:
                return {'__schema': {'mutationType': {'fields': [
                    {'name': 'editPost', 'args': [{'name': 'input', 'type': {'kind': 'NON_NULL', 'name': None,
                                                                             'ofType': {'kind': 'INPUT_OBJECT', 'name': 'EditPostInput'}}}],
                     'type': {'kind': 'UNION', 'name': 'EditPostPayload'}},
                    {'name': 'createIdea', 'args': [], 'type': {'kind': 'OBJECT', 'name': 'Idea'}}]}},
                    'post': {'fields': [{'name': 'status', 'type': {'kind': 'ENUM', 'name': 'PostStatus'}}]}}
            names = re.findall(r'(t\d+): __type\(name: "(\w+)"\)', query)
            return {alias: {'name': name, 'kind': 'INPUT_OBJECT',
                            'inputFields': [{'name': 'dueAt', 'type': {'kind': 'SCALAR', 'name': 'DateTime'}}]}
                    for alias, name in names}
        report = probe.probe(call)
        self.assertEqual([m['name'] for m in report['post_mutations']], ['editPost'])
        self.assertIn('EditPostInput', report['types'])
        self.assertTrue(all(q.lstrip().startswith('query') and 'mutation {' not in q and 'mutation(' not in q
                            for q in sent))
        self.assertLessEqual(len(sent), 4)

    def test_workflow_is_manual_and_does_not_persist_state(self):
        text = (ROOT/'.github/workflows/buffer-schema-probe.yml').read_text()
        self.assertIn('workflow_dispatch:', text)
        self.assertNotIn('schedule:', text)
        self.assertIn('contents: read', text)
        self.assertNotIn('git commit', text)


if __name__ == '__main__':
    unittest.main()
