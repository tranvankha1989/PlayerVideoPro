"""Chỉ cho nhà phát triển: mở cửa sổ thật, phát file mẫu, chụp ảnh từng chế độ rồi tự đóng.

python scripts/dev_snapshot.py <file media> <thư mục ảnh>
Dùng cài đặt tạm (không đụng cài đặt thật của người dùng).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from playerzz import components  # noqa: E402
from playerzz.app import apply_theme  # noqa: E402
from playerzz.config import Settings  # noqa: E402


def main():
    media, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    components.activate(components.find_dir())
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    apply_theme(app)
    from playerzz.icons import app_icon
    from playerzz.main_window import MainWindow
    from playerzz.video import Player

    app.setWindowIcon(app_icon())
    settings = Settings(os.path.join(tempfile.mkdtemp(), "settings.json"))
    w = MainWindow(settings, Player)
    w.resize(1100, 650)
    w.show()
    w.add_and_play([media])
    steps = []

    def shot(name):
        def do():
            img = w.grab()
            img.save(os.path.join(out, name + ".png"))
            print("saved", name, "pos", w.player.position(), "dur", w.player.duration(),
                  "video", w.player.has_video(), flush=True)
        return do

    def mark():
        w._seek_to(2)
        QTimer.singleShot(300, w.set_mark_a)
        QTimer.singleShot(400, lambda: w._seek_to(5))
        QTimer.singleShot(700, w.set_mark_b)

    steps += [(2500, shot("1_normal")), (100, mark), (1200, shot("2_marks")), (100, w.toggle_mini),
              (1500, shot("3_mini")), (100, w.toggle_mini), (1200, shot("4_back")),
              (100, w.toggle_fullscreen), (1200, shot("5_full")), (100, w.toggle_fullscreen),
              (500, w.close), (300, app.quit)]
    t = 0
    for delay, fn in steps:
        t += delay
        QTimer.singleShot(t, fn)
    app.exec()


if __name__ == "__main__":
    main()
