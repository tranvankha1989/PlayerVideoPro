"""Chọn nhiều file trong Explorer: một cửa sổ, phát file đầu, các file sau chờ trong danh sách phát."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from playerzz import app as app_mod

APP = QApplication.instance() or QApplication([])


class FakeWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.calls = []

    def add_and_play(self, files, play=True):
        self.calls.append((list(files), play))


class OpenBatcherTests(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.batcher = app_mod.OpenBatcher(self.window)

    def test_same_burst_plays_first_queues_rest(self):
        # Explorer chạy mỗi file một tiến trình, thứ tự lộn xộn
        for name, t in (("Bai 3.mp3", 100.0), ("Bai 10.mp3", 100.1), ("Bai 1.mp3", 100.2), ("Bai 2.mp3", 100.25)):
            self.batcher.add([name], t)
        self.assertEqual(self.window.calls, [])  # chưa phát gì khi còn đang gom
        self.batcher.flush()
        self.assertEqual(self.window.calls, [(["Bai 1.mp3", "Bai 2.mp3", "Bai 3.mp3", "Bai 10.mp3"], True)])

    def test_late_member_only_queued(self):
        self.batcher.add(["a.mp3"], 100.0)
        self.batcher.flush()
        self.batcher.add(["b.mp3"], 101.0)  # cùng lượt nhưng đến sau khi đã phát
        self.assertEqual(self.window.calls[-1], (["b.mp3"], False))

    def test_new_open_later_plays(self):
        self.batcher.add(["a.mp3"], 100.0)
        self.batcher.flush()
        self.batcher.add(["c.mp3"], 200.0)  # lần mở mới sau đó: phát luôn
        self.batcher.flush()
        self.assertEqual(self.window.calls[-1], (["c.mp3"], True))

    def test_flush_fires_by_timer(self):
        self.batcher.add(["a.mp3"], 100.0)
        self.assertTrue(self.batcher.timer.isActive())


class PrimaryTests(unittest.TestCase):
    def test_only_one_process_becomes_primary(self):
        name = "PlayerzzVideo-test-" + str(id(self))
        with patch.object(app_mod, "SERVER_NAME", name), patch.object(app_mod, "_primary_mutex", None):
            self.assertTrue(app_mod.become_primary())
            code = ("import sys; from unittest.mock import patch; from playerzz import app as a\n"
                    f"with patch.object(a, 'SERVER_NAME', {name!r}): sys.exit(0 if a.become_primary() else 3)")
            other = subprocess.run([sys.executable, "-c", code], cwd=".")
            self.assertEqual(other.returncode, 3)  # tiến trình thứ hai không được mở cửa sổ
            import ctypes
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(app_mod._primary_mutex))


if __name__ == "__main__":
    unittest.main()
