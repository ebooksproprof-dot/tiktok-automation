"""The suite runs inside tiktok-online-runner.yml: any ::warning::/::error:: a test prints
becomes a GitHub annotation on a production run. Two did (2026-12-09), one naming the real,
already-published casasem-2026-10-21-1. Tests must capture and assert such output instead."""
import ast
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
KNOWN_EMITTERS = {  # File -> test whose code path prints ::warning:: (must capture it).
    'test_buffer_recovery.py': 'test_expired_unsent_queue_alerts_without_network',
    'test_safety.py': 'test_blocked_queue_is_not_success',
}


class NoAnnotationLeaks(unittest.TestCase):
    def test_known_emitters_capture_stdout(self):
        for name, test in KNOWN_EMITTERS.items():
            tree = ast.parse((TESTS / name).read_text())
            [node] = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == test]
            source = ast.unparse(node)
            with self.subTest(test=test):
                self.assertIn('redirect_stdout', source)
                self.assertIn('::warning::', source)  # The alert is asserted, not leaked.

    def test_no_test_prints_workflow_commands_directly(self):
        for path in TESTS.glob('test_*.py'):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'print':
                    text = ast.unparse(node)
                    with self.subTest(file=path.name, line=node.lineno):
                        self.assertNotIn('::warning::', text)
                        self.assertNotIn('::error::', text)


if __name__ == '__main__':
    unittest.main()
