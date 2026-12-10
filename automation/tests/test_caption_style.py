"""Burned-in caption standard (owner, 2026-12-10), checked on rendered pixels.

Review of casasem-2026-12-08-2: captions sat mid-screen over the action, every line had its
own solid black box, text was left-aligned and a break cut the idea ("Deixe ferver cinco /
minutos, espere"). New standard: centered, lower band y~1150..1400, Poppins Bold white ~60 px,
5 px outline at 85 %, downward shadow 4 px at 45 %, no box, at most 2 lines of ~30 characters,
~77 px apart, breaks by meaning. Published videos are not re-rendered.
"""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import caption_layout as c
import flow_assemble

BG = (0x3a, 0x7a, 0x5a)
CASES = [
    'Deixe ferver cinco minutos, espere esfriar e enxágue bem.',
    'Sua esponja fica molhada o dia todo?',
    'Torça bem depois do uso, sem pressa.',
    'Misturar produtos de limpeza não limpa melhor e ainda pode liberar gases perigosos dentro de casa.',
    'Coloque duas colheres de bicarbonato e deixe agir por dez minutos antes de esfregar.',
    'Separe 3 panos: um para a pia, um para o fogão e um para a mesa.',
]


def drawtext_ok():
    if not shutil.which('ffmpeg'):
        return False
    out = subprocess.run(['ffmpeg', '-hide_banner', '-filters'], capture_output=True, text=True).stdout
    return ' drawtext ' in out


class MeaningfulBreaks(unittest.TestCase):
    def test_every_word_kept_in_order(self):
        for text in CASES:
            with self.subTest(text=text):
                blocks = c.chunks(text)
                self.assertEqual(' '.join(blocks).split(), text.split())

    def test_at_most_two_lines_of_about_30_characters(self):
        for text in CASES:
            for block in c.chunks(text):
                rendered, size = c.layout(block)
                lines = rendered.split('\n')
                with self.subTest(block=block):
                    self.assertLessEqual(len(lines), 2)
                    self.assertTrue(all(len(line) <= c.MAX_CHARS for line in lines))  # ~30 (hard 32).
                    self.assertIn(size, c.SIZES)

    def test_cinco_minutos_is_never_split(self):
        for block in c.chunks(CASES[0]):
            rendered, _ = c.layout(block)
            for line in rendered.split('\n'):
                self.assertFalse(line.endswith('cinco'), rendered)
        self.assertEqual(c.chunks(CASES[0]), [CASES[0]])  # The whole sentence, one block.
        self.assertEqual(c.layout(CASES[0])[0].split('\n'),
                         ['Deixe ferver cinco minutos,', 'espere esfriar e enxágue bem.'])

    def test_no_line_or_block_ends_mid_idea(self):
        for text in CASES:
            for block in c.chunks(text):
                rendered, _ = c.layout(block)
                for line in rendered.split('\n'):
                    last = line.split()[-1]
                    with self.subTest(line=line):
                        self.assertFalse(c._ends_badly(last), f'line ends on "{last}"')

    def test_no_truncated_sentence(self):
        """Each block is a whole sentence or a whole clause: it ends on punctuation or the
        next block opens a new clause (conjunction/preposition), never in the middle."""
        for text in CASES:
            blocks = c.chunks(text)
            for block, following in zip(blocks, blocks[1:] + [None]):
                with self.subTest(block=block):
                    ends_clause = re.search(r'[.!?,;:]$', block)
                    opens_clause = following and c._token(following.split()[0]) in (c.CLAUSE_STARTERS | c.PHRASE_STARTERS)
                    self.assertTrue(ends_clause or opens_clause)
                    self.assertFalse(c._ends_badly(block.split()[-1]))

    def test_flow_uses_the_same_meaningful_blocks(self):
        self.assertEqual(flow_assemble.chunks(CASES[0]), c.chunks(CASES[0]))
        self.assertEqual(flow_assemble.chunks('Sua esponja fica molhada o dia todo?'),
                         ['Sua esponja fica molhada o dia todo?'])

    def test_every_real_script_line_fits_by_meaning(self):
        import json
        root = Path(__file__).resolve().parents[1]
        # The narrated text of each episode (older entries stored it pre-broken into the
        # old display lines, so lines are joined and re-split into sentences).
        texts = [' '.join(p['script_lines']) for p in json.loads((root / 'queue.json').read_text())['posts']
                 if p.get('script_lines')]
        from editorial_topics import TOPICS
        from render_daily import IDEAS
        texts += [' '.join(t['script_lines']) for t in TOPICS] + [' '.join(i[2]) for i in IDEAS]
        lines = {sentence for text in texts for sentence in c.sentences(text)}
        self.assertGreater(len(lines), 300)
        for line in sorted(lines):
            with self.subTest(line=line):
                blocks = c.chunks(line)
                self.assertEqual(' '.join(blocks).split(), line.split())
                for block in blocks:
                    rendered, _ = c.layout(block)
                    self.assertLessEqual(len(rendered.split('\n')), 2)
                    self.assertTrue(all(len(x) <= c.MAX_CHARS for x in rendered.split('\n')))
                    self.assertFalse(c._ends_badly(block.split()[-1]))

    def test_noun_phrases_stay_together(self):
        blocks = c.chunks('Depois do uso, enxágue e retire o excesso de água conforme a orientação do fabricante.')
        self.assertFalse(any(b.endswith('excesso') for b in blocks))
        self.assertFalse(any(b.split()[-1] in ('Escolher', 'enxágue') for b in blocks))

    def test_caller_line_breaks_are_whitespace_but_control_characters_fail(self):
        # validation_v51 and older callers pass text with newlines (run #8 of that workflow).
        self.assertEqual(c.layout('Deixe ferver cinco minutos,\nespere esfriar e enxágue bem.'),
                         c.layout('Deixe ferver cinco minutos, espere esfriar e enxágue bem.'))
        self.assertEqual(c.chunks('Torça bem\tdepois do uso,\r\nsem pressa.'), ['Torça bem depois do uso, sem pressa.'])
        for bad in ('texto\x00nulo', 'sino\x07', ''):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                c.layout(bad)

    def test_unsplittable_text_fails_closed(self):
        with self.assertRaises(ValueError):
            c.chunks('W' * 80)

    def test_reserve_narration_timings_feed_the_new_layout(self):
        # validation-v51 #8 and render_daily pass narration.synthesize timings straight
        # to caption_layout.filters; those blocks must already follow the new standard.
        import json, wave
        import narration
        item = next(x for x in json.loads((Path(__file__).resolve().parents[1] /
            'catalog_extension.json').read_text())['items'] if x['id'] == 'mesa-caneca-afastada')
        lines = [item['hook'], item['steps'], item['cta']]

        class Silent:
            def speak(self, text, path):
                with wave.open(str(path), 'wb') as out:
                    out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
                    out.writeframes(bytes(2 * 16000 * max(1, len(text) // 12)))

        with tempfile.TemporaryDirectory() as tmp:
            _, timings = narration.synthesize(Silent(), lines, tmp)
            expected = [b for sentence in narration.sentences(lines) for b in c.chunks(sentence)]
            self.assertEqual([t[2] for t in timings], expected)
            self.assertTrue(all('\n' not in t[2] for t in timings))
            for a, b in zip(timings, timings[1:]):
                self.assertLessEqual(a[1], b[0] + 1e-9)
            if c.FONT:
                self.assertEqual(len(c.filters(Path(tmp), timings)),
                                 sum(c.layout(t[2])[0].count('\n') + 1 for t in timings))


class FilterContract(unittest.TestCase):
    def filters(self, text='Deixe ferver cinco minutos, espere esfriar e enxágue bem.'):
        with tempfile.TemporaryDirectory() as d:
            return c.filters(Path(d), [(0.5, 2.0, text)])

    def test_no_box_outline_shadow_and_centered(self):
        for f in self.filters():
            self.assertIn('box=0', f)
            self.assertNotIn('box=1', f)
            self.assertNotIn('boxcolor', f)
            self.assertIn('borderw=5:bordercolor=black@0.85', f)
            self.assertIn('shadowx=0:shadowy=4:shadowcolor=black@0.45', f)
            self.assertIn('x=(w-text_w)/2', f)
            self.assertIn('fontcolor=white', f)

    def test_poppins_bold_is_the_font(self):
        self.assertEqual(c.font_path(), str(c.POPPINS))
        self.assertEqual(c._sha(c.POPPINS), c.POPPINS_SHA256)
        self.assertTrue((c.POPPINS.parent / 'OFL-Poppins.txt').exists())  # License travels with it.
        for f in self.filters():
            self.assertIn('fontfile=' + str(c.POPPINS), f)

    def test_fallback_order_montserrat_then_inter(self):
        self.assertEqual([name for name, _ in c.FALLBACK_FONTS], ['Montserrat Bold', 'Inter ExtraBold'])

    def test_line_positions_in_the_lower_band_77px_apart(self):
        tops = c.placement(2, 60)
        self.assertEqual(tops[1] - tops[0], 77)
        self.assertGreaterEqual(tops[0] - c.OUTLINE, 1150)
        self.assertLessEqual(tops[1] + 60 + c.OUTLINE + c.SHADOW_Y, 1400)
        [single] = c.placement(1, 60)
        self.assertGreater(single, 1150)
        self.assertGreater(min(tops), 1920 // 2 + 150)  # Never mid-screen.

    def test_caption_only_while_speech_window(self):
        f = self.filters()[0]
        self.assertIn("enable='gte(t,0.500000)*lt(t,2.000000)'", f)


@unittest.skipUnless(drawtext_ok(), 'ffmpeg with drawtext is installed by the render workflows')
class RenderedPixels(unittest.TestCase):
    def render(self, text, at=1.0):
        with tempfile.TemporaryDirectory() as d:
            vf = ','.join(c.filters(Path(d), [(0.5, 2.0, text)]))
            png = Path(d) / 'frame.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            'color=c=0x3a7a5a:s=1080x1920:d=3', '-vf', vf, '-ss', str(at),
                            '-frames:v', '1', str(png)], check=True, timeout=60)
            from PIL import Image
            import numpy as np
            return np.asarray(Image.open(png).convert('RGB')).astype(int)

    def test_band_centering_and_no_solid_box(self):
        import numpy as np
        for text in ('Deixe ferver cinco minutos, espere esfriar e enxágue bem.', 'Sua esponja fica molhada o dia todo?'):
            with self.subTest(text=text):
                a = self.render(text)
                ink = np.abs(a - BG).sum(axis=2) > 12
                ys, xs = np.nonzero(ink)
                self.assertGreaterEqual(ys.min(), 1150)       # Lower band only.
                self.assertLessEqual(ys.max(), 1400)
                white = a.min(axis=2) > 235
                wy, wx = np.nonzero(white)
                self.assertAlmostEqual((wx.min() + wx.max()) / 2, 540, delta=12)  # Centered.
                for top in c.placement(len(c.layout(text)[0].split('\n')), c.layout(text)[1]):
                    row = white[top:top + 70]
                    cols = np.nonzero(row.any(axis=0))[0]
                    self.assertAlmostEqual((cols.min() + cols.max()) / 2, 540, delta=12)  # Each line.
                # No box: inside the text's bounding box the background still shows through
                # (a solid box would leave ~0 %), and the gap between letters is not black.
                box = ~ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                self.assertGreater(box.mean(), 0.25)
                self.assertTrue((~ink[ys.min():ys.max() + 1, :xs.min()]).all())

    def test_clean_frame_without_speech(self):
        import numpy as np
        a = self.render('Deixe ferver cinco minutos, espere esfriar e enxágue bem.', at=2.5)
        self.assertFalse((np.abs(a - BG).sum(axis=2) > 12).any())


if __name__ == '__main__':
    unittest.main()
