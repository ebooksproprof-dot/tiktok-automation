"""Owner decision 2026-12-01: no megabyte ceiling on produced or published videos.

Only an integrity floor (empty/corrupt files) remains; provider limits apply on their side.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]


class NoMegabyteCeiling(unittest.TestCase):
    def test_policies_have_no_upper_size(self):
        from experimental81.quality import Policy
        import stock_import
        self.assertIsNone(Policy().max_bytes)
        Policy().check()
        self.assertIsNone(stock_import.MAX_VIDEO_BYTES)

    def test_publishing_paths_do_not_reject_by_megabytes(self):
        for name in ('media_quality.py', 'release_media.py', 'buffer_runner.py', 'tiktok_runner.py',
                     'symphony_intake.py', 'experimental81/render.py',
                     'experimental81/wan104_finish.py', 'experimental81/auto_collect.py'):
            text = (ROOT / name).read_text()
            with self.subTest(file=name):
                self.assertNotIn('20_000_000', text)
                self.assertNotIn('-maxrate', text)

    def test_large_release_asset_is_not_refused_locally(self):
        import release_media
        with patch.dict('os.environ', {}, clear=True), \
                patch('pathlib.Path.read_bytes', return_value=b'x' * 25_000_000):
            quality = {'technical_pass': True, 'sha256': __import__('hashlib').sha256(b'x' * 25_000_000).hexdigest()}
            with self.assertRaisesRegex(RuntimeError, 'authorized cloud runner token'):
                release_media.publish('/nonexistent.mp4', 'casasem-2030-01-01-1', quality)


if __name__ == '__main__':
    unittest.main()
