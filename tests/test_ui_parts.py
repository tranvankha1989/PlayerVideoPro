import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from playerzz import glyphs  # noqa: E402
from playerzz.editor import Timeline  # noqa: E402


class GlyphTests(unittest.TestCase):
    def test_every_glyph_draws_something(self):
        for kind in glyphs.KINDS:
            img = glyphs.glyph_image(kind, 24)
            painted = sum(1 for x in range(24) for y in range(24) if img.pixelColor(x, y).alpha() > 0)
            self.assertGreater(painted, 10, kind)


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.tl = Timeline()
        self.tl.resize(1028, 200)  # 1000 px dùng được (lề 14 px mỗi bên)
        self.tl.set_media(100.0, True, True)

    def test_mapping_roundtrip(self):
        self.assertAlmostEqual(self.tl.x2t(self.tl.t2x(37.5)), 37.5)
        self.assertEqual(self.tl.x2t(-50), 0.0)
        self.assertEqual(self.tl.x2t(5000), 100.0)

    def test_zoom_keeps_anchor_and_clamps(self):
        x = self.tl.t2x(80)
        self.tl.set_zoom(4, 80)
        self.assertAlmostEqual(self.tl.t2x(80), x, delta=0.5)
        self.assertAlmostEqual(self.tl.span(), 25.0)
        self.tl.set_zoom(10000)
        self.assertEqual(self.tl.zoom, 400.0)
        self.tl.offset = 1e9
        self.tl.clamp_offset()
        self.assertAlmostEqual(self.tl.offset, 100 - self.tl.span())

    def test_selection_sorted_and_clamped(self):
        got = []
        self.tl.selection_changed.connect(lambda a, b: got.append((a, b)))
        self.tl.set_selection(70, -5)
        self.assertEqual((self.tl.a, self.tl.b), (0.0, 70))
        self.tl.set_selection(10, 500)
        self.assertEqual((self.tl.a, self.tl.b), (10, 100.0))
        self.assertEqual(got[-1], (10, 100.0))

    def test_playhead_follows_when_zoomed(self):
        self.tl.set_zoom(10, 0)
        self.tl.set_position(55)
        self.assertLessEqual(self.tl.offset, 55)
        self.assertGreaterEqual(self.tl.offset + self.tl.span(), 55)


if __name__ == "__main__":
    unittest.main()
