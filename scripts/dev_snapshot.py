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
    w._playlist_add(media.replace(".mp4", ".mp3"))
    holder = {}

    def shot(name, widget=None):
        def do():
            target = widget() if callable(widget) else (widget or w)
            target.grab().save(os.path.join(out, name + ".png"))
            print("saved", name, flush=True)
        return do

    def show_top():
        w.hover_timer.stop()
        w.top_fader.fade_in()
        w.controls_fader.fade_in()

    def open_editor():
        from playerzz.editor import EditorWindow

        e = EditorWindow(settings, media, 2.0, Player, w)
        holder["e"] = e
        e.show()
        QTimer.singleShot(400, lambda: e.timeline.set_selection(1.5, 5.0))

    def hide_bars():
        w.hover_timer.stop()
        w.top_fader.fade_out()
        w.controls_fader.fade_out()

    steps = [(1500, hide_bars), (800, shot("1_hidden_top")), (100, show_top), (400, shot("2_top")),
             (100, w.show_playlist), (600, shot("3_playlist")), (100, w.hide_playlist),
             (100, lambda: w.hover_timer.start()), (400, open_editor), (5000, shot("4_editor", lambda: holder["e"])),
             (100, lambda: holder["e"].timeline.set_zoom(4, 3.0)), (500, shot("5_editor_zoom", lambda: holder["e"])),
             (100, lambda: holder["e"].reject()), (500, w.toggle_mini), (1500, shot("6_mini")), (100, w.toggle_mini),
             (800, w.close), (300, app.quit)]
    t = 0
    for delay, fn in steps:
        t += delay
        QTimer.singleShot(t, fn)
    app.exec()


if __name__ == "__main__":
    main()
