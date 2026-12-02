"""Cửa sổ chính: khung video, thanh điều khiển, danh sách phát, ghim trên cùng, cửa sổ nhỏ."""
import os
import random
import re

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSlider, QStackedLayout, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import components, ffmpeg_ops as ff, tools, winapi
from .config import APP_NAME, APP_VERSION, should_remember
from .ffmpeg_ops import fmt_time
from .widgets import SeekBar, Toast

SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 3.0)
EDGE = 8  # px: vùng mép cửa sổ nhỏ dùng để kéo đổi kích thước


def natural_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def media_files_in(folder):
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    files = [os.path.join(folder, n) for n in names if os.path.splitext(n)[1].lower() in ff.MEDIA_EXTS]
    return sorted(files, key=lambda p: natural_key(os.path.basename(p)))


class FloatBar(QWidget):
    """Thanh điều khiển nổi trên video, dùng khi toàn màn hình và ở cửa sổ nhỏ."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet("FloatBar { background: rgba(15,17,21,200); border-radius: 8px; }"
                           "QLabel { color: white; } QPushButton { padding: 3px 8px; }")
        self.play_btn = QPushButton("Phát")
        self.seek = SeekBar()
        self.time = QLabel("00:00 / 00:00")
        self.opacity_label = QLabel("Độ rõ")
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(20, 100)
        self.opacity.setFixedWidth(80)
        self.opacity.setToolTip("Độ rõ của cửa sổ nhỏ (kéo sang trái để nhìn xuyên qua)")
        self.through_btn = QPushButton("Bấm xuyên")
        self.through_btn.setToolTip("Chuột bấm xuyên qua video xuống app bên dưới.\nTắt bằng Ctrl + Alt + X")
        self.exit_btn = QPushButton("Thoát")
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.seek, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        for w in (self.play_btn, self.time):
            bottom.addWidget(w)
        bottom.addStretch(1)
        for w in (self.opacity_label, self.opacity, self.through_btn, self.exit_btn):
            bottom.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 6)
        lay.setSpacing(2)
        lay.addLayout(top)
        lay.addLayout(bottom)

    def set_mini(self, mini):
        for w in (self.opacity_label, self.opacity, self.through_btn):
            w.setVisible(mini)
        self.exit_btn.setText("Thoát cửa sổ nhỏ" if mini else "Thoát toàn màn hình")


class Overlay(QWidget):
    """Lớp trong suốt phủ lên video: nhận chuột (bấm, bấm đúp, lăn, kéo cửa sổ nhỏ), chữ thông báo."""

    clicked = Signal()
    double_clicked = Signal()
    wheel = Signal(int)
    context_menu = Signal(QPoint)
    hovered = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.mini = False
        self.center_text = QLabel(self)
        self.center_text.setAlignment(Qt.AlignCenter)
        self.center_text.setStyleSheet("color: #c9d1d9; font-size: 18px;")
        self.center_text.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.center_text.setWordWrap(True)
        self.toast = Toast(self)
        self.bar = FloatBar(self)
        self.bar.hide()
        self._press_global = None
        self._click_timer = QTimer(self, singleShot=True, timeout=self._emit_click)

    def _emit_click(self):
        # Ở cửa sổ nhỏ, bấm rồi kéo là di chuyển cửa sổ: không tính là bấm (không tạm dừng video).
        if self._press_global is not None and (QCursor.pos() - self._press_global).manhattanLength() > 6:
            return
        self.clicked.emit()

    def resizeEvent(self, event):
        self.center_text.setGeometry(20, 0, self.width() - 40, self.height())
        self.place_bar()

    def place_bar(self):
        h = self.bar.sizeHint().height()
        margin = 6 if self.mini else 20
        width = self.width() - 2 * margin
        if not self.mini:
            width = min(width, 900)
        self.bar.setGeometry((self.width() - width) // 2, self.height() - h - margin, width, h)

    def _edges(self, pos):
        if not self.mini:
            return Qt.Edges()
        edges = Qt.Edges()
        if pos.x() < EDGE:
            edges |= Qt.LeftEdge
        if pos.x() > self.width() - EDGE:
            edges |= Qt.RightEdge
        if pos.y() < EDGE:
            edges |= Qt.TopEdge
        if pos.y() > self.height() - EDGE:
            edges |= Qt.BottomEdge
        return edges

    def mouseMoveEvent(self, event):
        edges = self._edges(event.position().toPoint())
        if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        elif edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeBDiagCursor)
        elif edges & (Qt.LeftEdge | Qt.RightEdge):
            self.setCursor(Qt.SizeHorCursor)
        elif edges & (Qt.TopEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.unsetCursor()
        self.hovered.emit()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        edges = self._edges(event.position().toPoint())
        handle = self.window().windowHandle()
        if edges and handle:
            handle.startSystemResize(edges)
        elif self.mini and handle:
            self._press_global = event.globalPosition().toPoint()
            self._click_timer.start(QApplication.doubleClickInterval())
            handle.startSystemMove()
        else:
            self._press_global = None
            self._click_timer.start(QApplication.doubleClickInterval())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._click_timer.stop()
            self.double_clicked.emit()

    def wheelEvent(self, event):
        self.wheel.emit(1 if event.angleDelta().y() > 0 else -1)

    def contextMenuEvent(self, event):
        self.context_menu.emit(event.globalPos())


class MainWindow(QMainWindow):
    def __init__(self, settings, player_factory):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(1100, 680)
        self.current = None  # đường dẫn file đang phát
        self.mark_a = self.mark_b = None
        self.mini = False
        self.click_through = False
        self._normal_state = None
        self._last_duration = 0.0
        self._handled_eof = False
        self._loading_until = 0
        self.tray = None
        self.update_release = None

        # ---- khung video + lớp phủ
        from .video import VideoView

        self.view = VideoView()
        self.overlay = Overlay(None)
        video_box = QWidget()
        stack = QStackedLayout(video_box)
        stack.setStackingMode(QStackedLayout.StackAll)
        stack.addWidget(self.overlay)
        stack.addWidget(self.view)
        stack.setCurrentWidget(self.overlay)  # lớp phủ nằm trên video
        video_box.setObjectName("videobox")
        video_box.setAttribute(Qt.WA_StyledBackground)
        video_box.setStyleSheet("#videobox { background: black; }")
        self.player = player_factory(self.view)

        # ---- thanh điều khiển dưới
        self.controls = self._build_controls()
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(video_box, 1)
        lay.addWidget(self.controls)
        self.setCentralWidget(central)

        self._build_playlist()
        self._build_menus()
        self._build_shortcuts()
        self._connect_overlay()

        self.timer = QTimer(self, interval=200, timeout=self._tick)
        self.timer.start()
        self._hide_bar_timer = QTimer(self, singleShot=True, interval=2500, timeout=self._auto_hide_bar)

        self.player.set_volume(settings["volume"])
        self.player.set_mute(settings["muted"])
        self.volume.setValue(settings["volume"])
        self._restore_geometry()
        self._show_idle_text()

    # ================================================================== dựng giao diện

    def _build_controls(self):
        box = QWidget()
        box.setObjectName("controls")
        self.seek = SeekBar()
        self.seek.seek_requested.connect(self._seek_to)
        self.pos_label = QLabel("00:00")
        self.dur_label = QLabel("00:00")
        row1 = QHBoxLayout()
        row1.addWidget(self.pos_label)
        row1.addWidget(self.seek, 1)
        row1.addWidget(self.dur_label)

        def button(text, slot, tip=""):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if tip:
                b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            return b

        self.play_btn = button("Phát", self.toggle_pause, "Phát / tạm dừng (phím cách)")
        self.play_btn.setMinimumWidth(80)
        row2 = QHBoxLayout()
        row2.addWidget(self.play_btn)
        row2.addWidget(button("Dừng", self.stop, "Dừng hẳn"))
        row2.addWidget(button("Trước", self.play_prev, "Bài trước (P)"))
        row2.addWidget(button("Sau", self.play_next, "Bài sau (N)"))
        row2.addSpacing(8)
        row2.addWidget(button("Điểm đầu", self.set_mark_a, "Đặt điểm đầu đoạn cắt tại vị trí đang xem (phím I)"))
        row2.addWidget(button("Điểm cuối", self.set_mark_b, "Đặt điểm cuối đoạn cắt tại vị trí đang xem (phím O)"))
        self.loop_ab = QCheckBox("Lặp đoạn")
        self.loop_ab.setToolTip("Phát lặp lại đoạn từ Điểm đầu tới Điểm cuối")
        self.loop_ab.setFocusPolicy(Qt.NoFocus)
        self.loop_ab.toggled.connect(self._apply_ab_loop)
        row2.addWidget(self.loop_ab)
        row2.addWidget(button("Cắt đoạn", self.open_cut, "Cắt đoạn đã chọn ra file mới (Ctrl+X)"))
        row2.addWidget(button("Ra MP3", self.open_mp3, "Lấy tiếng ra file MP3 (Ctrl+M)"))
        row2.addStretch(1)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}x", s)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.setToolTip("Tốc độ phát ([ chậm hơn, ] nhanh hơn)")
        self.speed.setFocusPolicy(Qt.NoFocus)
        self.speed.currentIndexChanged.connect(lambda i: self.player.set_speed(self.speed.itemData(i)))
        row2.addWidget(self.speed)
        self.mute_btn = button("Tắt tiếng", self.toggle_mute, "Tắt / bật tiếng (M)")
        row2.addWidget(self.mute_btn)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 150)
        self.volume.setFixedWidth(80)
        self.volume.setFocusPolicy(Qt.NoFocus)
        self.volume.setToolTip("Âm lượng (mũi tên lên / xuống, lăn chuột trên video)")
        self.volume.valueChanged.connect(self._on_volume)
        row2.addWidget(self.volume)
        self.vol_label = QLabel("80%")
        self.vol_label.setMinimumWidth(38)
        row2.addWidget(self.vol_label)
        row2.addSpacing(6)
        self.pin_btn = button("Ghim", self.toggle_pin, "Ghim cửa sổ nằm trên các app khác (Ctrl+T)")
        self.pin_btn.setCheckable(True)
        row2.addWidget(self.pin_btn)
        row2.addWidget(button("Cửa sổ nhỏ", self.toggle_mini, "Video nhỏ không viền, nổi trên mọi app (Ctrl+N)"))
        row2.addWidget(button("Danh sách", self.toggle_playlist, "Hiện / ẩn danh sách phát (Ctrl+L)"))
        row2.setSpacing(4)
        box.setStyleSheet("QPushButton { padding: 3px 7px; }")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 4, 10, 8)
        lay.setSpacing(2)
        lay.addLayout(row1)
        lay.addLayout(row2)
        return box

    def _build_playlist(self):
        self.dock = QDockWidget("Danh sách phát", self)
        self.dock.setObjectName("playlist")
        self.dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.playlist = QListWidget()
        self.playlist.setDragDropMode(QListWidget.InternalMove)
        self.playlist.setSelectionMode(QListWidget.ExtendedSelection)
        self.playlist.itemDoubleClicked.connect(lambda item: self.play_path(item.data(Qt.UserRole)))
        self.playlist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.playlist.customContextMenuRequested.connect(self._playlist_menu)
        self.repeat = QComboBox()
        for text, key in (("Không lặp", "off"), ("Lặp 1 bài", "one"), ("Lặp cả danh sách", "all"),
                          ("Phát ngẫu nhiên", "shuffle")):
            self.repeat.addItem(text, key)
        self.repeat.setCurrentIndex(max(0, self.repeat.findData(self.settings["repeat"])))
        self.repeat.currentIndexChanged.connect(lambda _: self.settings.update(repeat=self.repeat.currentData()))
        add = QPushButton("Thêm")
        add.clicked.connect(self.open_files_to_playlist)
        remove = QPushButton("Bỏ ra")
        remove.clicked.connect(self.remove_selected)
        clear = QPushButton("Xóa hết")
        clear.clicked.connect(self.playlist.clear)
        buttons = QHBoxLayout()
        for b in (add, remove, clear):
            buttons.addWidget(b)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(self.playlist, 1)
        lay.addLayout(buttons)
        lay.addWidget(self.repeat)
        box.setMinimumWidth(220)
        self.dock.setWidget(box)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        self.resizeDocks([self.dock], [270], Qt.Horizontal)
        for path in self.settings["playlist"]:
            if os.path.exists(path):
                self._playlist_add(path)
        self.dock.setVisible(bool(self.settings["playlist_visible"]))

    def _build_menus(self):
        bar = self.menuBar()
        m = bar.addMenu("Tệp")
        self._act(m, "Mở file...", self.open_files, "Ctrl+O")
        self._act(m, "Mở thư mục...", self.open_folder, "Ctrl+Shift+O")
        self.recent_menu = m.addMenu("Mở gần đây")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self._act(m, "Mở thư mục chứa file đang phát", self.reveal_current)
        m.addSeparator()
        self._act(m, "Thoát", self.close, "Ctrl+Q")

        m = bar.addMenu("Phát")
        self._act(m, "Phát / tạm dừng", self.toggle_pause)
        self._act(m, "Dừng", self.stop)
        self._act(m, "Bài trước", self.play_prev)
        self._act(m, "Bài sau", self.play_next)
        m.addSeparator()
        self._act(m, "Tua tới 5 giây", lambda: self.seek_rel(5))
        self._act(m, "Tua lùi 5 giây", lambda: self.seek_rel(-5))
        self._act(m, "Tua tới 1 phút", lambda: self.seek_rel(60))
        self._act(m, "Tua lùi 1 phút", lambda: self.seek_rel(-60))
        self._act(m, "Xem từ đầu", lambda: self._seek_to(0))
        self._act(m, "Khung hình kế tiếp", lambda: self.player.frame_step(True))
        self._act(m, "Khung hình trước", lambda: self.player.frame_step(False))
        m.addSeparator()
        self.audio_menu = m.addMenu("Chọn tiếng (audio)")
        self.audio_menu.aboutToShow.connect(lambda: self._fill_tracks(self.audio_menu, "audio"))
        self.sub_menu = m.addMenu("Phụ đề")
        self.sub_menu.aboutToShow.connect(lambda: self._fill_tracks(self.sub_menu, "sub"))
        self._act(m, "Chụp ảnh màn hình video (lưu ra Desktop)", self.screenshot, "Ctrl+S")

        m = bar.addMenu("Xem")
        self.pin_action = self._act(m, "Ghim trên cùng", self.toggle_pin)
        self.pin_action.setCheckable(True)
        self._act(m, "Cửa sổ nhỏ nổi trên mọi app", self.toggle_mini)
        self._act(m, "Toàn màn hình", self.toggle_fullscreen)
        self._act(m, "Hiện / ẩn danh sách phát", self.toggle_playlist)

        m = bar.addMenu("Công cụ")
        self._act(m, "Cắt đoạn đã chọn...", self.open_cut, "Ctrl+X")
        self._act(m, "Chuyển video sang MP3...", self.open_mp3, "Ctrl+M")
        self._act(m, "Ghép nhiều file...", self.open_concat, "Ctrl+J")
        self._act(m, "Chỉnh âm lượng file...", self.open_volume)
        m.addSeparator()
        self._act(m, "Bỏ chọn đoạn cắt", self.clear_marks)

        m = bar.addMenu("Trợ giúp")
        self._act(m, "Phím tắt", self.show_shortcuts, "F1")
        self._act(m, "Kiểm tra cập nhật", lambda: self.check_updates(manual=True))
        self._act(m, f"Giới thiệu {APP_NAME}", self.show_about)

        self.update_btn = QPushButton()
        self.update_btn.setStyleSheet("QPushButton { background: #2e7d32; color: white; padding: 2px 10px; }")
        self.update_btn.clicked.connect(self.show_update_dialog)
        self.update_btn.hide()
        bar.setCornerWidget(self.update_btn, Qt.TopRightCorner)

    def _act(self, menu, text, slot, shortcut=None):
        action = QAction(text, self)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        menu.addAction(action)
        self.addAction(action)  # phím tắt vẫn chạy khi ẩn thanh menu (toàn màn hình, cửa sổ nhỏ)
        return action

    def _build_shortcuts(self):
        keys = {
            "Space": self.toggle_pause, "K": self.toggle_pause,
            "Right": lambda: self.seek_rel(5), "Left": lambda: self.seek_rel(-5),
            "Shift+Right": lambda: self.seek_rel(60), "Shift+Left": lambda: self.seek_rel(-60),
            "L": lambda: self.seek_rel(10), "J": lambda: self.seek_rel(-10),
            "Up": lambda: self.change_volume(5), "Down": lambda: self.change_volume(-5),
            "M": self.toggle_mute, "F": self.toggle_fullscreen, "Return": self.toggle_fullscreen,
            "Escape": self.escape, "N": self.play_next, "P": self.play_prev,
            "I": self.set_mark_a, "O": self.set_mark_b, "Home": lambda: self._seek_to(0),
            "[": lambda: self.step_speed(-1), "]": lambda: self.step_speed(1), "Backspace": self.reset_speed,
            ".": lambda: self.player.frame_step(True), ",": lambda: self.player.frame_step(False),
            "Ctrl+T": self.toggle_pin, "Ctrl+N": self.toggle_mini, "Ctrl+L": self.toggle_playlist,
        }
        for key, slot in keys.items():
            QShortcut(QKeySequence(key), self, activated=slot)

    def _connect_overlay(self):
        o = self.overlay
        o.clicked.connect(self.toggle_pause)
        o.double_clicked.connect(lambda: self.toggle_mini() if self.mini else self.toggle_fullscreen())
        o.wheel.connect(lambda d: self.change_volume(5 * d))
        o.context_menu.connect(self._video_menu)
        o.hovered.connect(self._show_bar_briefly)
        o.bar.play_btn.clicked.connect(self.toggle_pause)
        o.bar.seek.seek_requested.connect(self._seek_to)
        o.bar.exit_btn.clicked.connect(lambda: self.toggle_mini() if self.mini else self.toggle_fullscreen())
        o.bar.opacity.setValue(int(self.settings["mini_opacity"]))
        o.bar.opacity.valueChanged.connect(self._on_opacity)
        o.bar.through_btn.clicked.connect(lambda: self.set_click_through(True))

    # ================================================================== mở / phát file

    def open_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Mở file video / nhạc", self.settings["last_folder"],
                                                tools.MEDIA_FILTER)
        if files:
            self.settings.update(last_folder=os.path.dirname(files[0]))
            self.add_and_play(files)

    def open_files_to_playlist(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Thêm vào danh sách", self.settings["last_folder"],
                                                tools.MEDIA_FILTER)
        for f in files:
            self._playlist_add(f)

    def open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Mở thư mục", self.settings["last_folder"])
        if folder:
            files = media_files_in(folder)
            if not files:
                QMessageBox.information(self, APP_NAME, "Thư mục không có file video / nhạc.")
                return
            self.settings.update(last_folder=folder)
            self.add_and_play(files)

    def add_and_play(self, paths):
        """Thêm file (hoặc mọi file trong thư mục) vào danh sách rồi phát file đầu tiên."""
        files = []
        for p in paths:
            files += media_files_in(p) if os.path.isdir(p) else [p]
        files = [f for f in files if os.path.isfile(f)]
        if not files:
            return
        for f in files:
            self._playlist_add(f)
        self.play_path(files[0])

    def play_path(self, path):
        if not path or not os.path.isfile(path):
            self.overlay.toast.show_text("Không tìm thấy file")
            return
        self._remember_position()
        self.current = path
        self.clear_marks()
        start = self.settings.resume_position(path)
        self.player.load(path, start)
        self._handled_eof = False
        self._last_duration = 0.0
        self.settings.add_recent(path)
        self.setWindowTitle(f"{os.path.basename(path)} - {APP_NAME}")
        self.overlay.center_text.setText("")
        self._highlight_current()
        if start:
            self.overlay.toast.show_text(f"Xem tiếp từ {fmt_time(start)}  (phím Home: xem từ đầu)", 3500)

    def _remember_position(self):
        if not self.current:
            return
        pos, dur = self.player.position(), self.player.duration()
        self.settings.set_resume(self.current, pos if should_remember(pos, dur) else None)

    def stop(self):
        self._remember_position()
        self.player.stop()
        self.current = None
        self.setWindowTitle(APP_NAME)
        self._highlight_current()
        self._show_idle_text()

    def toggle_pause(self):
        if not self.player.has_file():
            if self.current:
                self.play_path(self.current)
            elif self.playlist.count():
                self.play_path(self.playlist.item(0).data(Qt.UserRole))
            else:
                self.open_files()
            return
        self.player.toggle_pause()

    def seek_rel(self, seconds):
        self.player.seek_rel(seconds)
        if self.player.has_file():
            self.overlay.toast.show_text(f"{'Tới' if seconds > 0 else 'Lùi'} {abs(seconds)} giây")

    def _seek_to(self, seconds):
        self.player.seek_abs(seconds)

    # ---- danh sách phát
    def _playlist_paths(self):
        return [self.playlist.item(i).data(Qt.UserRole) for i in range(self.playlist.count())]

    def _playlist_add(self, path):
        norm = os.path.normcase(os.path.abspath(path))
        if any(os.path.normcase(os.path.abspath(p)) == norm for p in self._playlist_paths()):
            return
        item = QListWidgetItem(os.path.basename(path))
        item.setData(Qt.UserRole, path)
        item.setToolTip(path)
        self.playlist.addItem(item)

    def _current_index(self):
        if not self.current:
            return -1
        norm = os.path.normcase(os.path.abspath(self.current))
        for i, p in enumerate(self._playlist_paths()):
            if os.path.normcase(os.path.abspath(p)) == norm:
                return i
        return -1

    def _highlight_current(self):
        idx = self._current_index()
        for i in range(self.playlist.count()):
            item = self.playlist.item(i)
            font = item.font()
            font.setBold(i == idx)
            item.setFont(font)
        if idx >= 0:
            self.playlist.scrollToItem(self.playlist.item(idx))

    def remove_selected(self):
        for item in self.playlist.selectedItems():
            self.playlist.takeItem(self.playlist.row(item))

    def play_next(self, auto=False):
        count = self.playlist.count()
        if not count:
            return
        mode = self.repeat.currentData()
        idx = self._current_index()
        if mode == "shuffle" and count > 1:
            nxt = random.choice([i for i in range(count) if i != idx])
        else:
            nxt = idx + 1
            if nxt >= count:
                if auto and mode != "all":
                    return
                nxt = 0
        self.play_path(self.playlist.item(nxt).data(Qt.UserRole))

    def play_prev(self):
        count = self.playlist.count()
        if not count:
            return
        if self.player.position() > 5:  # đang xem quá 5 giây: quay về đầu bài
            self._seek_to(0)
            return
        idx = self._current_index()
        self.play_path(self.playlist.item((idx - 1) % count if idx >= 0 else 0).data(Qt.UserRole))

    def _playlist_menu(self, pos):
        item = self.playlist.itemAt(pos)
        menu = QMenu(self)
        if item:
            path = item.data(Qt.UserRole)
            menu.addAction("Phát", lambda: self.play_path(path))
            menu.addAction("Chuyển sang MP3...", lambda: self.open_mp3(self._selected_paths() or [path]))
            menu.addAction("Ghép các file đã chọn...", lambda: self.open_concat(self._selected_paths()))
            menu.addAction("Mở thư mục chứa file", lambda: self._reveal(path))
            menu.addSeparator()
            menu.addAction("Bỏ ra khỏi danh sách", self.remove_selected)
        menu.addAction("Thêm file...", self.open_files_to_playlist)
        menu.exec(self.playlist.mapToGlobal(pos))

    def _selected_paths(self):
        rows = sorted(self.playlist.row(i) for i in self.playlist.selectedItems())
        return [self.playlist.item(r).data(Qt.UserRole) for r in rows]

    def toggle_playlist(self):
        if self.mini:
            return
        self.dock.setVisible(not self.dock.isVisible())

    def _fill_recent(self):
        self.recent_menu.clear()
        recent = [p for p in self.settings["recent"] if os.path.exists(p)]
        if not recent:
            self.recent_menu.addAction("(chưa có)").setEnabled(False)
        for p in recent:
            self.recent_menu.addAction(os.path.basename(p), lambda p=p: self.add_and_play([p]))

    def reveal_current(self):
        if self.current:
            self._reveal(self.current)

    def _reveal(self, path):
        import subprocess

        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    # ---- kéo thả file vào cửa sổ
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        subs = [p for p in paths if os.path.splitext(p)[1].lower() in (".srt", ".ass", ".ssa", ".vtt", ".sub")]
        if subs and self.player.has_file():
            for s in subs:
                self.player.add_subtitle(s)
            self.overlay.toast.show_text("Đã thêm phụ đề")
        media = [p for p in paths if p not in subs]
        if media:
            self.add_and_play(media)

    # ================================================================== cập nhật trạng thái

    def _tick(self):
        has_file = self.player.has_file()
        pos = self.player.position() if has_file else 0.0
        dur = self.player.duration() if has_file else 0.0
        paused = self.player.paused() if has_file else True
        if dur != self._last_duration:
            self._last_duration = dur
            self.seek.set_duration(dur)
            self.overlay.bar.seek.set_duration(dur)
            self.dur_label.setText(fmt_time(dur))
            if has_file:
                self._update_audio_text()
        self.seek.set_position(pos)
        self.overlay.bar.seek.set_position(pos)
        self.pos_label.setText(fmt_time(pos))
        self.overlay.bar.time.setText(f"{fmt_time(pos)} / {fmt_time(dur)}")
        text = "Phát" if paused else "Tạm dừng"
        self.play_btn.setText(text)
        self.overlay.bar.play_btn.setText(text)
        if has_file and self.player.eof() and not self._handled_eof:
            self._handled_eof = True
            self._on_end_of_file()
        elif has_file and not self.player.eof():
            self._handled_eof = False

    def _on_end_of_file(self):
        if self.current:
            self.settings.set_resume(self.current, None)  # đã xem hết: lần sau xem từ đầu
        mode = self.repeat.currentData()
        if mode == "one":
            self._seek_to(0)
            self.player.set_pause(False)
        elif self.playlist.count() > 1 or mode in ("all", "shuffle"):
            idx, count = self._current_index(), self.playlist.count()
            if mode in ("all", "shuffle") or 0 <= idx < count - 1:
                self.play_next(auto=True)

    def _update_audio_text(self):
        if self.current and not self.player.has_video():
            self.overlay.center_text.setText(f"Đang phát nhạc\n{os.path.basename(self.current)}")
        else:
            self.overlay.center_text.setText("")

    def _show_idle_text(self):
        self.overlay.center_text.setText("Kéo thả file video / nhạc vào đây\nhoặc bấm Ctrl+O để mở file")
        self.seek.set_duration(0)
        self.overlay.bar.seek.set_duration(0)
        self._last_duration = 0.0

    # ================================================================== âm lượng, tốc độ

    def _on_volume(self, value):
        self.player.set_volume(value)
        self.vol_label.setText(f"{value}%")
        self.settings.update(volume=value)

    def change_volume(self, delta):
        self.volume.setValue(self.volume.value() + delta)
        if self.settings["muted"]:
            self.toggle_mute()
        self.overlay.toast.show_text(f"Âm lượng {self.volume.value()}%")

    def toggle_mute(self):
        muted = not self.settings["muted"]
        self.settings.update(muted=muted)
        self.player.set_mute(muted)
        self.mute_btn.setText("Bật tiếng" if muted else "Tắt tiếng")
        self.overlay.toast.show_text("Tắt tiếng" if muted else "Bật tiếng")

    def step_speed(self, step):
        idx = min(len(SPEEDS) - 1, max(0, self.speed.currentIndex() + step))
        self.speed.setCurrentIndex(idx)
        self.overlay.toast.show_text(f"Tốc độ {SPEEDS[idx]:g}x")

    def reset_speed(self):
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.overlay.toast.show_text("Tốc độ 1x")

    # ================================================================== đoạn cắt A-B

    def set_mark_a(self):
        if not self.player.has_file():
            return
        self.mark_a = self.player.position()
        if self.mark_b is not None and self.mark_b <= self.mark_a:
            self.mark_b = None
        self._marks_changed(f"Điểm đầu: {fmt_time(self.mark_a, ms=True)}")

    def set_mark_b(self):
        if not self.player.has_file():
            return
        pos = self.player.position()
        if self.mark_a is not None and pos <= self.mark_a:
            self.overlay.toast.show_text("Điểm cuối phải sau điểm đầu")
            return
        self.mark_b = pos
        self._marks_changed(f"Điểm cuối: {fmt_time(self.mark_b, ms=True)}")

    def clear_marks(self):
        self.mark_a = self.mark_b = None
        self.loop_ab.setChecked(False)
        self._marks_changed(None)

    def _marks_changed(self, message):
        self.seek.set_marks(self.mark_a, self.mark_b)
        self.overlay.bar.seek.set_marks(self.mark_a, self.mark_b)
        self._apply_ab_loop()
        if message:
            self.overlay.toast.show_text(message)

    def _apply_ab_loop(self, *_):
        on = self.loop_ab.isChecked() and self.mark_a is not None and self.mark_b is not None
        try:
            self.player.mpv["ab-loop-a"] = self.mark_a if on else "no"
            self.player.mpv["ab-loop-b"] = self.mark_b if on else "no"
        except Exception:
            pass
        if self.loop_ab.isChecked() and not on:
            self.overlay.toast.show_text("Hãy đặt Điểm đầu và Điểm cuối trước")

    # ================================================================== công cụ

    def _run_tool(self, dialog, title):
        if dialog.exec():
            progress = tools.ProgressDialog(title, dialog.task(), self)
            progress.exec()
            return progress.outputs
        return []

    def open_cut(self):
        if not self.current:
            QMessageBox.information(self, "Cắt đoạn", "Hãy mở file video hoặc nhạc trước, rồi đặt Điểm đầu và Điểm cuối.")
            return
        dur = self.player.duration()
        dialog = tools.CutDialog(components.ffmpeg_path(), self.current, self.mark_a, self.mark_b, dur,
                                 self.settings["cut_mode"], self)
        self.player.set_pause(True)
        if dialog.exec():
            self.settings.update(cut_mode=dialog.mode())
            tools.ProgressDialog("Cắt đoạn", dialog.task(), self).exec()

    def open_mp3(self, files=None):
        files = files if isinstance(files, list) else ([self.current] if self.current else [])
        segment = None
        if len(files) == 1 and files[0] == self.current and (self.mark_a is not None or self.mark_b is not None):
            segment = (self.mark_a or 0.0, self.mark_b if self.mark_b is not None else self.player.duration())
        dialog = tools.Mp3Dialog(components.ffmpeg_path(), files, self.settings["mp3_bitrate"], segment,
                                 self.settings["last_folder"], self)
        if dialog.exec():
            self.settings.update(mp3_bitrate=dialog.chosen_bitrate())
            tools.ProgressDialog("Chuyển sang MP3", dialog.task(), self).exec()

    def open_concat(self, files=None):
        files = files if isinstance(files, list) else []
        dialog = tools.ConcatDialog(components.ffmpeg_path(), files, self.settings["last_folder"], self)
        self._run_tool(dialog, "Ghép file")

    def open_volume(self):
        path = self.current
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Chọn file", self.settings["last_folder"], tools.MEDIA_FILTER)
        if path:
            self._run_tool(tools.VolumeDialog(components.ffmpeg_path(), path, self), "Chỉnh âm lượng")

    def screenshot(self):
        if self.player.has_file() and self.player.has_video():
            self.player.screenshot()
            self.overlay.toast.show_text("Đã lưu ảnh ra Desktop")

    # ================================================================== phụ đề / tiếng

    def _fill_tracks(self, menu, kind):
        menu.clear()
        tracks = self.player.tracks(kind)
        group = QActionGroup(menu)
        if kind == "sub":
            menu.addAction("Thêm file phụ đề...", self._add_sub_file)
            menu.addSeparator()
            off = menu.addAction("Tắt phụ đề", lambda: self.player.select_track("sub", None))
            off.setCheckable(True)
            off.setChecked(not any(t.get("selected") for t in tracks))
            group.addAction(off)
        if not tracks and kind == "audio":
            menu.addAction("(không có)").setEnabled(False)
        for t in tracks:
            name = t.get("title") or t.get("lang") or f"Số {t.get('id')}"
            if t.get("lang") and t.get("title"):
                name = f"{t['title']} ({t['lang']})"
            action = menu.addAction(name, lambda tid=t.get("id"): self.player.select_track(kind, tid))
            action.setCheckable(True)
            action.setChecked(bool(t.get("selected")))
            group.addAction(action)

    def _add_sub_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file phụ đề",
                                              os.path.dirname(self.current or "") or self.settings["last_folder"],
                                              "Phụ đề (*.srt *.ass *.ssa *.vtt *.sub);;Tất cả (*.*)")
        if path and self.player.has_file():
            self.player.add_subtitle(path)

    def _video_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Phát / tạm dừng", self.toggle_pause)
        menu.addAction("Mở file...", self.open_files)
        menu.addSeparator()
        pin = menu.addAction("Ghim trên cùng", self.toggle_pin)
        pin.setCheckable(True)
        pin.setChecked(self.pin_btn.isChecked())
        menu.addAction("Thoát cửa sổ nhỏ" if self.mini else "Cửa sổ nhỏ", self.toggle_mini)
        if self.mini:
            menu.addAction("Bấm xuyên (tắt bằng Ctrl + Alt + X)", lambda: self.set_click_through(True))
        else:
            menu.addAction("Thoát toàn màn hình" if self.isFullScreen() else "Toàn màn hình", self.toggle_fullscreen)
        menu.addSeparator()
        menu.addAction("Đặt điểm đầu (I)", self.set_mark_a)
        menu.addAction("Đặt điểm cuối (O)", self.set_mark_b)
        menu.addAction("Cắt đoạn...", self.open_cut)
        menu.addAction("Ra MP3...", self.open_mp3)
        sub = menu.addMenu("Phụ đề")
        self._fill_tracks(sub, "sub")
        audio = menu.addMenu("Chọn tiếng")
        self._fill_tracks(audio, "audio")
        menu.exec(pos)

    # ================================================================== ghim, toàn màn hình, cửa sổ nhỏ

    def _hwnd(self):
        return int(self.winId())

    def toggle_pin(self):
        self.set_pinned(not self.settings["always_on_top"])
        self.overlay.toast.show_text("Đã ghim trên cùng" if self.settings["always_on_top"] else "Đã bỏ ghim")

    def set_pinned(self, on):
        self.settings.update(always_on_top=bool(on))
        self.pin_btn.setChecked(bool(on))
        self.pin_action.setChecked(bool(on))
        self.pin_btn.setText("Đã ghim" if on else "Ghim")
        if not self.mini:
            winapi.set_topmost(self._hwnd(), bool(on))

    def toggle_fullscreen(self):
        if self.mini:
            return
        if self.isFullScreen():
            self._leave_fullscreen()
        else:
            self._was_maximized = self.isMaximized()
            self._dock_was_visible = self.dock.isVisible()
            self.menuBar().hide()
            self.controls.hide()
            self.dock.hide()
            self.showFullScreen()
            self._set_float_bar(True)

    def _leave_fullscreen(self):
        self._set_float_bar(False)
        self.menuBar().show()
        self.controls.show()
        self.dock.setVisible(getattr(self, "_dock_was_visible", True))
        if getattr(self, "_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()

    def escape(self):
        if self.click_through:
            self.set_click_through(False)
        elif self.isFullScreen():
            self._leave_fullscreen()
        elif self.mini:
            self.toggle_mini()

    def toggle_mini(self):
        if self.isFullScreen():
            self._leave_fullscreen()
        if self.mini:
            self._leave_mini()
        else:
            self._enter_mini()

    def _enter_mini(self):
        self._normal_state = (self.saveGeometry(), self.isMaximized(), self.dock.isVisible())
        self.mini = True
        self.menuBar().hide()
        self.controls.hide()
        self.dock.hide()
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool)
        geo = self.settings["mini_geometry"]
        rect = QRect(*geo) if geo and len(geo) == 4 else None
        if not rect or not any(s.availableGeometry().intersects(rect) for s in QApplication.screens()):
            screen = (self.screen() or QApplication.primaryScreen()).availableGeometry()
            size = QSize(480, 270)
            rect = QRect(screen.right() - size.width() - 24, screen.bottom() - size.height() - 24,
                         size.width(), size.height())
        self.centralWidget().layout().activate()
        self.setMinimumSize(200, 113)
        self.showNormal()
        self.setGeometry(rect)
        QTimer.singleShot(0, lambda: self.setGeometry(rect))  # áp lại sau khi Qt tạo lại cửa sổ
        self.setWindowOpacity(self.overlay.bar.opacity.value() / 100)
        self.show()
        self._set_float_bar(True)
        self.overlay.toast.show_text("Kéo để di chuyển, kéo mép để đổi cỡ, bấm đúp để thoát", 3000)

    def _leave_mini(self):
        self.set_click_through(False)
        g = self.geometry()
        self.settings.update(mini_geometry=[g.x(), g.y(), g.width(), g.height()])
        self.mini = False
        self._set_float_bar(False)
        self.setWindowOpacity(1.0)
        self.setWindowFlags(self.windowFlags() & ~(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool))
        self.menuBar().show()
        self.controls.show()
        geometry, maximized, dock_visible = self._normal_state or (None, False, True)
        self.dock.setVisible(dock_visible)
        if geometry:
            self.restoreGeometry(geometry)
        self.showMaximized() if maximized else self.showNormal()
        if self.settings["always_on_top"]:
            QTimer.singleShot(100, lambda: winapi.set_topmost(self._hwnd(), True))

    def _set_float_bar(self, on):
        self.overlay.mini = self.mini
        self.overlay.bar.set_mini(self.mini)
        self.overlay.place_bar()
        if on:
            self._show_bar_briefly()
        else:
            self.overlay.bar.hide()
            self.overlay.unsetCursor()

    def _show_bar_briefly(self):
        if not (self.mini or self.isFullScreen()):
            return
        self.overlay.bar.show()
        self.overlay.bar.raise_()
        self.overlay.place_bar()
        self.overlay.unsetCursor() if self.mini else self.overlay.setCursor(Qt.ArrowCursor)
        self._hide_bar_timer.start()

    def _auto_hide_bar(self):
        bar = self.overlay.bar
        if bar.isVisible() and bar.rect().contains(bar.mapFromGlobal(QCursor.pos())):
            self._hide_bar_timer.start()  # chuột đang ở trên thanh: chưa ẩn
            return
        bar.hide()
        if self.isFullScreen():
            self.overlay.setCursor(Qt.BlankCursor)

    def _on_opacity(self, value):
        self.settings.update(mini_opacity=value)
        if self.mini:
            self.setWindowOpacity(value / 100)

    def set_click_through(self, on):
        if on == self.click_through or (on and not self.mini):
            return
        hwnd = self._hwnd()
        if on:
            if self.windowOpacity() > 0.99:  # Windows chỉ cho bấm xuyên khi cửa sổ đang trong suốt
                self.setWindowOpacity(0.99)
            self.overlay.bar.hide()
            winapi.set_click_through(hwnd, True)
            hotkey = winapi.register_hotkey(hwnd)
            self._show_tray(True)
            tip = "Nhấn Ctrl + Alt + X" if hotkey else "Bấm biểu tượng app ở khay hệ thống"
            self.overlay.toast.show_text(f"Đang bấm xuyên. {tip} để tắt.", 4000)
        else:
            winapi.set_click_through(hwnd, False)
            winapi.unregister_hotkey(hwnd)
            self._show_tray(False)
            if self.mini:
                self._show_bar_briefly()
        self.click_through = on

    def _show_tray(self, on):
        if on:
            if self.tray is None:
                self.tray = QSystemTrayIcon(self.windowIcon(), self)
                menu = QMenu(self)
                menu.addAction("Tắt bấm xuyên", lambda: self.set_click_through(False))
                menu.addAction("Thoát cửa sổ nhỏ", lambda: (self.set_click_through(False), self.toggle_mini()))
                self.tray.setContextMenu(menu)
                self.tray.activated.connect(lambda *_: self.set_click_through(False))
                self.tray.setToolTip(f"{APP_NAME}: bấm để tắt bấm xuyên")
            self.tray.show()
        elif self.tray:
            self.tray.hide()

    def nativeEvent(self, event_type, message):
        if self.click_through and winapi.is_hotkey_message(message):
            self.set_click_through(False)
            return True, 0
        return super().nativeEvent(event_type, message)

    # ================================================================== cập nhật app

    def set_update_available(self, release):
        self.update_release = release
        self.update_btn.setText(f"Có bản mới {release.version}")
        self.update_btn.show()

    def check_updates(self, manual=False):
        from . import app_update

        app_update.check_in_background(self, manual)

    def show_update_dialog(self):
        from . import app_update

        if self.update_release:
            app_update.UpdateDialog(self.update_release, self).exec()

    # ================================================================== trợ giúp

    def show_shortcuts(self):
        QMessageBox.information(self, "Phím tắt", "\n".join([
            "Phím cách / K: phát, tạm dừng",
            "Mũi tên trái / phải: lùi / tới 5 giây (giữ Shift: 1 phút)",
            "J / L: lùi / tới 10 giây",
            "Mũi tên lên / xuống, lăn chuột: âm lượng",
            "M: tắt / bật tiếng",
            "F, Enter, bấm đúp: toàn màn hình;  Esc: thoát",
            "[ / ]: chậm / nhanh;  Backspace: tốc độ thường",
            ", / . : lùi / tới 1 khung hình",
            "N / P: bài sau / bài trước;  Home: xem từ đầu",
            "I / O: đặt điểm đầu / điểm cuối đoạn cắt",
            "Ctrl+X: cắt đoạn;  Ctrl+M: ra MP3;  Ctrl+J: ghép file",
            "Ctrl+T: ghim trên cùng;  Ctrl+N: cửa sổ nhỏ",
            "Ctrl + Alt + X: tắt bấm xuyên (dùng được cả khi đang ở app khác)",
            "Ctrl+L: danh sách phát;  Ctrl+S: chụp ảnh video",
        ]))

    def show_about(self):
        QMessageBox.about(self, APP_NAME, f"<b>{APP_NAME}</b> phiên bản {APP_VERSION}<br><br>"
                          "Xem video, nghe nhạc, cắt video / MP3, chuyển video sang MP3, ghép file.<br><br>"
                          "Dùng mã nguồn mở: mpv (libmpv), FFmpeg, Qt (PySide6).")

    # ================================================================== lưu / đóng

    def _restore_geometry(self):
        geo = self.settings["window_geometry"]
        if geo:
            from PySide6.QtCore import QByteArray

            try:
                self.restoreGeometry(QByteArray.fromBase64(geo.encode("ascii")))
            except Exception:
                pass
        if self.settings["always_on_top"]:
            QTimer.singleShot(300, lambda: self.set_pinned(True))

    def closeEvent(self, event):
        if self.click_through:
            self.set_click_through(False)
        if self.mini:
            self._leave_mini()
        if self.isFullScreen():
            self._leave_fullscreen()
        self._remember_position()
        self.settings.update(
            window_geometry=bytes(self.saveGeometry().toBase64()).decode("ascii"),
            playlist=self._playlist_paths(),
            playlist_visible=self.dock.isVisible(),
        )
        self.settings.save()
        self.timer.stop()
        self.player.shutdown()
        if self.tray:
            self.tray.hide()
        super().closeEvent(event)
