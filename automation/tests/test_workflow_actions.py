"""Workflows must not pin actions that run on the deprecated Node.js 20 runtime (2026-12-09).

Run #1170 warned: "Node.js 20 is deprecated ... actions/checkout@v4, actions/setup-python@v5,
actions/upload-artifact@v4". The minimum majors below declare `runs.using: node24`.
"""
import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / '.github' / 'workflows'
MINIMUM_NODE24 = {'actions/checkout': 5, 'actions/setup-python': 6, 'actions/upload-artifact': 6,
                  'actions/download-artifact': 7, 'actions/cache': 5}
USES = re.compile(r'uses:\s*([\w.-]+/[\w.-]+)@v(\d+)')


class WorkflowActionVersions(unittest.TestCase):
    def test_no_node20_action_majors(self):
        found = []
        for path in sorted(WORKFLOWS.glob('*.yml')):
            for name, major in USES.findall(path.read_text()):
                if name in MINIMUM_NODE24 and int(major) < MINIMUM_NODE24[name]:
                    found.append(f'{path.name}: {name}@v{major}')
        self.assertEqual(found, [])

    def test_every_official_action_is_known(self):
        names = {name for path in WORKFLOWS.glob('*.yml')
                 for name, _ in USES.findall(path.read_text()) if name.startswith('actions/')}
        self.assertLessEqual(names, set(MINIMUM_NODE24))  # A new action must get a node24 floor here.


if __name__ == '__main__':
    unittest.main()
