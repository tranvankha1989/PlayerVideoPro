"""Cửa sổ chính: khung video, thanh điều khiển biểu tượng, thanh tiêu đề tự ẩn, danh sách phát trượt,
ghim trên cùng, cửa sổ nhỏ, toàn màn hình."""
import logging
import os
import random
import re
import time

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMenuBar, QMessageBox, QPushButton, QSizePolicy,
                               QSlider, QStackedLayout, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget)

from . import audio_fx, components, ffmpeg_ops as ff, tools, winapi
from .config import APP_NAME, APP_VERSION, should_remember
from .ffmpeg_ops import fmt_time
from .glyphs import glyph_icon
from .music_view import MusicView
from .widgets import SeekBar, Toast

log = logging.getLogger(__name__)

SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 3.0)
EDGE = 6  # px: mép cửa sổ dùng để kéo đổi kích thước (cửa sổ không viền)
IDLE_HIDE = 3.0  # giây: đang phát mà để chuột yên trên video thì ẩn 2 thanh (như YouTube)
PANEL_W = 300
BAR_BG = "#181a1f"
GLASS_BAR_BG = "rgba(20,22,27,120)"  # nền các thanh khi bật kính mờ: thấy mờ phía sau
GLASS_PANEL_BG = "rgba(20,22,27,200)"  # danh sách phát hay nằm đè lên video: đậm hơn cho dễ đọc chữ
CONTROLS_BG = "#1b1e23"
# nền khung video khi bật kính (lúc chưa có hình): phủ nhẹ cho chữ dễ đọc; không để trong suốt hẳn
# vì chỗ trong suốt hẳn có thể bị Windows cho chuột bấm xuyên qua
GLASS_VIDEO_BG = "rgba(10,12,16,20)"


def natural_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def media_files_in(folder):
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    files = [os.path.join(folder, n) for n in names if os.path.splitext(n)[1].lower() in ff.MEDIA_EXTS]
    return sorted(files, key=lambda p: natural_key(os.path.basename(p)))


def tool_button(icon, tip, slot=None, size=22, checkable=False):
    b = QToolButton()
    b.setIcon(glyph_icon(icon))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAutoRaise(True)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


BUTTON_STYLE = """
QToolButton { border: none; border-radius: 6px; padding: 4px; background: transparent; }
QToolButton:hover { background: rgba(255,255,255,30); }
QToolButton:pressed { background: rgba(255,255,255,55); }
QToolButton:checked { background: rgba(255,196,61,45); }
"""


class Fader(QObject):
    """Hiện / ẩn một thanh bằng cách tăng / giảm dần độ rõ (không bật tắt đột ngột)."""

    def __init__(self, widget, show_ms=220, hide_ms=450):
        super().__init__(widget)
        self.w = widget
        self.effect = QGraphicsOpacityEffect(widget)
        self.effect.setOpacity(1.0)
        widget.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)
        self.anim.finished.connect(self._finished)
        self.show_ms, self.hide_ms = show_ms, hide_ms
        self.shown = True

    def fade_in(self):
        if self.shown and self.w.isVisible():
            return
        self.shown = True
        if not self.w.isVisible():
            self.effect.setOpacity(0.0)
            self.w.show()
            self.w.raise_()
        self._animate(1.0, self.show_ms)

    def fade_out(self):
        if not self.shown:
            return
        self.shown = False
        self._animate(0.0, self.hide_ms)

    def hide_now(self):
        self.shown = False
        self.anim.stop()
        self.effect.setOpacity(0.0)
        self.w.hide()

    def _animate(self, target, ms):
        self.anim.stop()
        start = self.effect.opacity()
        self.anim.setDuration(max(1, int(ms * abs(start - target))))
        self.anim.setStartValue(start)
        self.anim.setEndValue(target)
        self.anim.start()

    def _finished(self):
        if not self.shown:
            self.w.hide()


# ====================================================================== thanh tiêu đề tự ẩn

class ElidedLabel(QLabel):
    """Chữ dài tự rút gọn "..." khi thiếu chỗ, không chiếm chỗ của menu (cửa sổ hẹp / video dựng đứng)."""

    def __init__(self, text=""):
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setAlignment(Qt.AlignCenter)
        self.setText(text)

    def setText(self, text):
        self._full = text
        self._elide()

    def text(self):
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(0, self.width())))


class TopBar(QWidget):
    """Thanh tiêu đề + menu tự vẽ (cửa sổ không viền). Kéo để di chuyển, bấm đúp để phóng to."""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("topbar")
        self.set_glass(False)
        self.setFixedHeight(34)
        icon = QLabel()
        icon.setPixmap(window.windowIcon().pixmap(18, 18))
        self.menu = QMenuBar()
        self.title = ElidedLabel(APP_NAME)
        self.title.setStyleSheet("color: #c9d1d9;")
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.update_btn = QPushButton()
        self.update_btn.setStyleSheet("QPushButton { background: #2e7d32; color: white; padding: 2px 10px;"
                                      "border-radius: 4px; }")
        self.update_btn.hide()
        self.min_btn = tool_button("minimize", "Thu nhỏ", window.showMinimized, 18)
        self.max_btn = tool_button("maximize", "Phóng to", window.toggle_maximize, 18)
        self.close_btn = tool_button("close", "Đóng", window.close, 18)
        self.close_btn.setStyleSheet("QToolButton:hover { background: #c42b1c; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 4, 0)
        lay.setSpacing(6)
        lay.addWidget(icon)
        lay.addWidget(self.menu)
        lay.addWidget(self.title, 1)
        for w in (self.update_btn, self.min_btn, self.max_btn, self.close_btn):
            lay.addWidget(w)

    def set_glass(self, on):
        self.setStyleSheet(f"#topbar {{ background: {GLASS_BAR_BG if on else BAR_BG}; }}" + BUTTON_STYLE +
                           "QMenuBar { background: transparent; } QMenuBar::item { padding: 6px 10px; }"
                           "QMenuBar::item:selected { background: rgba(255,255,255,30); border-radius: 4px; }")

    def set_maximized(self, on):
        self.max_btn.setIcon(glyph_icon("restore" if on else "maximize"))
        self.max_btn.setToolTip("Thu về" if on else "Phóng to")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.win.windowHandle():
            self.win.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.win.toggle_maximize()


# ====================================================================== danh sách phát trượt

class PlaylistPanel(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("panel")
        self.set_glass(False)
        title = QLabel("Danh sách phát")
        title.setStyleSheet("font-weight: bold; padding: 4px 2px;")
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.InternalMove)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.add_btn = tool_button("add", "Thêm file")
        self.remove_btn = tool_button("remove", "Bỏ file đã chọn ra")
        self.clear_btn = tool_button("trash", "Xóa hết danh sách")
        self.repeat = QComboBox()
        for text, key in (("Không lặp", "off"), ("Lặp 1 bài", "one"), ("Lặp cả danh sách", "all"),
                          ("Phát ngẫu nhiên", "shuffle")):
            self.repeat.addItem(text, key)
        head = QHBoxLayout()
        head.addWidget(title, 1)
        for b in (self.add_btn, self.remove_btn, self.clear_btn):
            head.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 8, 8)
        lay.addLayout(head)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.repeat)

    def set_glass(self, on):
        border = "rgba(255,255,255,28)" if on else "#333842"
        self.setStyleSheet(f"#panel {{ background: {GLASS_PANEL_BG if on else BAR_BG}; border-left: 1px solid {border}; }}"
                           + BUTTON_STYLE +
                           "QListWidget { background: transparent; border: none; }"
                           "QListWidget::item { padding: 5px 4px; border-radius: 4px; }"
                           "QListWidget::item:selected { background: rgba(61,139,253,90); }")


# ====================================================================== thanh nổi (toàn màn hình, cửa sổ nhỏ)

class FloatBar(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet("FloatBar { background: rgba(15,17,21,210); border-radius: 8px; }"
                           "QLabel { color: white; }" + BUTTON_STYLE)
        self.play_btn = tool_button("play", "Phát / tạm dừng (phím cách)", size=22)
        self.seek = SeekBar()
        self.time = QLabel("00:00 / 00:00")
        self.opacity_icon = QLabel()
        self.opacity_icon.setPixmap(glyph_icon("opacity").pixmap(18, 18))
        self.opacity_icon.setToolTip("Độ rõ của cửa sổ nhỏ")
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(20, 100)
        self.opacity.setFixedWidth(80)
        self.opacity.setToolTip("Độ rõ của cửa sổ nhỏ (kéo sang trái để nhìn xuyên qua)")
        self.through_btn = tool_button("through", "Bấm xuyên: chuột bấm xuống app bên dưới.\nTắt bằng Ctrl + Alt + X")
        self.exit_btn = tool_button("exit_fullscreen", "Thoát")
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.seek, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addWidget(self.play_btn)
        bottom.addWidget(self.time)
        bottom.addStretch(1)
        for w in (self.opacity_icon, self.opacity, self.through_btn, self.exit_btn):
            bottom.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(0)
        lay.addLayout(top)
        lay.addLayout(bottom)

    def set_mini(self, mini):
        for w in (self.opacity_icon, self.opacity, self.through_btn):
            w.setVisible(mini)
        self.exit_btn.setIcon(glyph_icon("fullscreen" if mini else "exit_fullscreen"))
        self.exit_btn.setToolTip("Về cửa sổ thường" if mini else "Thoát toàn màn hình (Esc)")


# ====================================================================== lớp phủ trên video

class Overlay(QWidget):
    """Lớp trong suốt phủ lên video: bấm (phát / dừng), bấm đúp, lăn chuột, kéo cửa sổ nhỏ, chữ thông báo."""

    clicked = Signal()
    double_clicked = Signal()
    wheel = Signal(int)
    context_menu = Signal(QPoint)
    hovered = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.mini = False
        self.music = MusicView(self)  # màn hình nghe nhạc, nằm dưới chữ thông báo và thanh nổi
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
        self.music.setGeometry(self.rect())
        self.center_text.setGeometry(20, 0, self.width() - 40, self.height())
        self.place_bar()

    def place_bar(self):
        h = self.bar.sizeHint().height()
        margin = 6 if self.mini else 20
        width = self.width() - 2 * margin
        if not self.mini:
            width = min(width, 900)
        self.bar.setGeometry((self.width() - width) // 2, self.height() - h - margin, width, h)

    def mouseMoveEvent(self, event):
        self.hovered.emit()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        handle = self.window().windowHandle()
        self._click_timer.start(QApplication.doubleClickInterval())
        if self.mini and handle:
            self._press_global = event.globalPosition().toPoint()
            handle.startSystemMove()
        else:
            self._press_global = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._click_timer.stop()
            self.double_clicked.emit()

    def wheelEvent(self, event):
        self.wheel.emit(1 if event.angleDelta().y() > 0 else -1)

    def contextMenuEvent(self, event):
        self.context_menu.emit(event.globalPos())


# ====================================================================== cửa sổ chính

class MainWindow(QMainWindow):
    BASE_FLAGS = Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowSystemMenuHint
    closing = Signal()  # bắt đầu đóng app

    def __init__(self, settings, player_factory):
        super().__init__()
        self.settings = settings
        self.player_factory = player_factory
        self.setWindowFlags(self.BASE_FLAGS)
        # Kính mờ: cửa sổ phải trong suốt từ lúc tạo (bật / tắt kính sau đó không cần tạo lại cửa sổ).
        # Kính tắt thì nền video đen phủ kín nên trông như cũ.
        self.glass_supported = winapi.glass_supported()
        if self.glass_supported:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(1100, 660)
        self.setMinimumSize(560, 300)
        self._aspect = None  # tỉ lệ rộng / cao của video đang phát (None: nhạc / chưa mở)
        self.current = None  # đường dẫn file đang phát
        self.mini = False
        self.click_through = False
        self._normal_state = None
        self._last_duration = 0.0
        self._handled_eof = False
        self._override_cursor = None
        self.tray = None
        self.update_release = None

        from .video import VideoView

        self.view = VideoView()
        self.overlay = Overlay()
        video_box = QWidget()
        stack = QStackedLayout(video_box)
        stack.setStackingMode(QStackedLayout.StackAll)
        stack.addWidget(self.overlay)
        stack.addWidget(self.view)
        stack.setCurrentWidget(self.overlay)  # lớp phủ nằm trên video
        video_box.setObjectName("videobox")
        video_box.setAttribute(Qt.WA_StyledBackground)
        self.video_box = video_box
        self.player = player_factory(self.view)
        self.overlay.music.position_fn = lambda: (self.player.position(), self.player.paused())

        self.controls = self._build_controls()
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(video_box, 1)
        self.setCentralWidget(root)
        self.root = root
        self.controls.setParent(root)  # thanh dưới nổi trên video, hiện / ẩn dần như thanh tiêu đề

        self.panel = PlaylistPanel(root)
        self.panel.hide()
        self._panel_anim = QPropertyAnimation(self.panel, b"pos", self)
        self._panel_anim.setDuration(180)
        self._panel_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._closing_panel = False
        self._panel_anim.finished.connect(lambda: self.panel.hide() if self._closing_panel else None)
        self.top = TopBar(self)
        self.top.setParent(root)
        self.top_fader = Fader(self.top)
        self.controls_fader = Fader(self.controls)
        self._last_mouse = None
        self._last_move = time.monotonic()
        self._build_playlist()
        self._build_menus()
        self._build_shortcuts()
        self._connect_overlay()

        self.timer = QTimer(self, interval=200, timeout=self._tick)
        self.timer.start()
        self.hover_timer = QTimer(self, interval=80, timeout=self._watch_mouse)
        self.hover_timer.start()
        self._hide_bar_timer = QTimer(self, singleShot=True, interval=2500, timeout=self._auto_hide_bar)
        QApplication.instance().installEventFilter(self)

        self._apply_audio_fx()
        self.player.set_volume(settings["volume"])
        self.player.set_mute(settings["muted"])
        self.volume.setValue(settings["volume"])
        self._update_mute_icon()
        self._restore_geometry()
        self._apply_glass()
        self._show_idle_text()

    # ================================================================== dựng giao diện

    def _build_controls(self):
        box = QWidget()
        box.setObjectName("controls")
        box.setAttribute(Qt.WA_StyledBackground)
        self.seek = SeekBar()
        self.seek.seek_requested.connect(self._seek_to)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setStyleSheet("color: #c9d1d9;")
        self.time_label.setMinimumWidth(self.time_label.fontMetrics().horizontalAdvance("0:00:00 / 0:00:00") + 4)
        self.prev_btn = tool_button("prev", "Bài trước (P)", self.play_prev)
        self.play_btn = tool_button("play", "Phát / tạm dừng (phím cách)", self.toggle_pause, size=30)
        self.next_btn = tool_button("next", "Bài sau (N)", self.play_next)
        self.stop_btn = tool_button("stop", "Dừng hẳn", self.stop)
        self.edit_btn = tool_button("edit", "Chỉnh sửa: cắt video, xuất MP3 (Ctrl+E)", self.open_editor)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}x", s)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.setToolTip("Tốc độ phát ([ chậm hơn, ] nhanh hơn)")
        self.speed.setFocusPolicy(Qt.NoFocus)
        self.speed.currentIndexChanged.connect(lambda i: self.player.set_speed(self.speed.itemData(i)))
        self.mute_btn = tool_button("volume", "Tắt / bật tiếng (M)", self.toggle_mute)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 150)
        self.volume.setFixedWidth(100)
        self.volume.setFocusPolicy(Qt.NoFocus)
        self.volume.valueChanged.connect(self._on_volume)
        self.fx_btn = tool_button("equalizer", "Âm thanh: kiểu nghe (bass, rõ giọng...), cân bằng âm lượng",
                                  self.show_audio_menu)
        self.pin_btn = tool_button("pin", "Ghim cửa sổ nằm trên các app khác (Ctrl+T)", self.toggle_pin,
                                   checkable=True)
        self.mini_btn = tool_button("mini", "Cửa sổ nhỏ nổi trên mọi app (Ctrl+N)", self.toggle_mini)
        self.full_btn = tool_button("fullscreen", "Toàn màn hình (F)", self.toggle_fullscreen)
        self.list_btn = tool_button("playlist", "Danh sách phát (Ctrl+L)", self.toggle_playlist, checkable=True)
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.addWidget(self.seek, 1)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(2)
        for w in (self.prev_btn, self.play_btn, self.next_btn, self.stop_btn):
            row2.addWidget(w)
        row2.addSpacing(10)
        row2.addWidget(self.time_label)
        row2.addStretch(1)
        row2.addWidget(self.edit_btn)
        row2.addSpacing(6)
        row2.addWidget(self.speed)
        row2.addSpacing(6)
        row2.addWidget(self.fx_btn)
        row2.addWidget(self.mute_btn)
        row2.addWidget(self.volume)
        row2.addSpacing(10)
        for w in (self.pin_btn, self.mini_btn, self.full_btn, self.list_btn):
            row2.addWidget(w)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 2, 10, 6)
        lay.setSpacing(0)
        lay.addLayout(row1)
        lay.addLayout(row2)
        self._row2 = row2
        return box

    def _fit_controls(self):
        """Cửa sổ hẹp: ẩn bớt nút ít dùng (vẫn còn phím tắt / menu) để các nút còn lại không đè lên nhau."""
        optional = (self.speed, self.stop_btn, self.edit_btn, self.fx_btn, self.volume)  # ẩn theo thứ tự này
        margins = self.controls.layout().contentsMargins()
        room = self.controls.width() - margins.left() - margins.right()
        for w in optional:
            w.setVisible(True)
        for w in optional:
            self._row2.invalidate()
            if self._row2.sizeHint().width() <= room:
                break
            w.setVisible(False)

    def _build_playlist(self):
        p = self.panel
        self.playlist = p.list
        self.repeat = p.repeat
        self.playlist.itemDoubleClicked.connect(lambda item: self.play_path(item.data(Qt.UserRole)))
        self.playlist.customContextMenuRequested.connect(self._playlist_menu)
        self.repeat.setCurrentIndex(max(0, self.repeat.findData(self.settings["repeat"])))
        self.repeat.currentIndexChanged.connect(lambda _: self.settings.update(repeat=self.repeat.currentData()))
        p.add_btn.clicked.connect(self.open_files_to_playlist)
        p.remove_btn.clicked.connect(self.remove_selected)
        p.clear_btn.clicked.connect(self.playlist.clear)
        for path in self.settings["playlist"]:
            if os.path.exists(path):
                self._playlist_add(path)

    def _build_menus(self):
        bar = self.top.menu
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
        m.addSeparator()
        m.addMenu(self._build_audio_menu())

        m = bar.addMenu("Xem")
        self.pin_action = self._act(m, "Ghim trên cùng", self.toggle_pin)
        self.pin_action.setCheckable(True)
        self._act(m, "Cửa sổ nhỏ nổi trên mọi app", self.toggle_mini)
        self._act(m, "Toàn màn hình", self.toggle_fullscreen)
        self._act(m, "Danh sách phát", self.toggle_playlist)
        self.glass_action = None
        if self.glass_supported:
            m.addSeparator()
            self.glass_action = self._act(m, "Giao diện kính mờ", self.toggle_glass)
            self.glass_action.setCheckable(True)
            self.glass_action.setChecked(self.glass_on())

        m = bar.addMenu("Công cụ")
        self._act(m, "Chỉnh sửa video / MP3 (cắt, xuất MP3)...", self.open_editor, "Ctrl+E")
        m.addSeparator()
        self._act(m, "Chuyển nhiều file sang MP3...", self.open_mp3, "Ctrl+M")
        self._act(m, "Ghép nhiều file...", self.open_concat, "Ctrl+J")
        self._act(m, "Chỉnh âm lượng file...", self.open_volume)

        m = bar.addMenu("Trợ giúp")
        self._act(m, "Phím tắt", self.show_shortcuts, "F1")
        self._act(m, "Kiểm tra cập nhật", lambda: self.check_updates(manual=True))
        self._act(m, "Mở file nhật ký (log)", self.reveal_log)
        self._act(m, f"Giới thiệu {APP_NAME}", self.show_about)
        self.top.update_btn.clicked.connect(self.show_update_dialog)

    def _act(self, menu, text, slot, shortcut=None):
        action = QAction(text, self)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        menu.addAction(action)
        self.addAction(action)  # phím tắt vẫn chạy khi thanh tiêu đề đang ẩn
        return action

    def _build_shortcuts(self):
        keys = {
            "Space": self.toggle_pause, "K": self.toggle_pause,
            "Right": lambda: self.seek_rel(5), "Left": lambda: self.seek_rel(-5),
            "Shift+Right": lambda: self.seek_rel(60), "Shift+Left": lambda: self.seek_rel(-60),
            "L": lambda: self.seek_rel(10), "J": lambda: self.seek_rel(-10),
            "Up": lambda: self.change_volume(5), "Down": lambda: self.change_volume(-5),
            "M": self.toggle_mute, "F": self.toggle_fullscreen, "Return": self.toggle_fullscreen,
            "Escape": self.escape, "N": self.play_next, "P": self.play_prev, "Home": lambda: self._seek_to(0),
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

    # ================================================================== bố cục lớp nổi

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_overlays()
        self.top.set_maximized(self.isMaximized())

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self.top.set_maximized(self.isMaximized())
        super().changeEvent(event)

    def _panel_height(self):
        # nằm giữa thanh tiêu đề và thanh điều khiển để không bị che
        return self.root.height() - self.top.height() - self.controls.sizeHint().height()

    def _layout_overlays(self):
        w, h = self.root.width(), self.root.height()
        self.top.setGeometry(0, 0, w, self.top.height())
        ch = self.controls.sizeHint().height()
        self.controls.setGeometry(0, h - ch, w, ch)
        self._fit_controls()
        if self.mini:
            self.overlay.music.set_insets(0, 0)
        elif self.isFullScreen():
            self.overlay.music.set_insets(0, 80)
        else:
            self.overlay.music.set_insets(self.top.height(), ch)
        if self.panel.isVisible() and self._panel_anim.state() != QPropertyAnimation.Running:
            self.panel.setGeometry(w - PANEL_W, self.top.height(), PANEL_W, self._panel_height())
        self.controls.raise_()
        self.top.raise_()

    # ================================================================== thanh tiêu đề tự ẩn, kéo mép

    def _bars_must_stay(self):
        """Luôn hiện 2 thanh: chưa mở file, đang mở menu, đang mở danh sách phát, đang kéo thanh tua."""
        return ((not self.current) or QApplication.activePopupWidget() is not None
                or bool(self.top.menu.activeAction()) or self.panel.isVisible() or self.seek._dragging)

    def _watch_mouse(self):
        gpos = QCursor.pos()
        if self.isFullScreen() or self.mini:  # 2 chế độ này dùng thanh nổi riêng
            if self.top.isVisible() or self.controls.isVisible():
                self._hide_bars_now()
            self._set_edge_cursor(self._edges_at(gpos) if self.mini else Qt.Edges())
            return
        if gpos != self._last_mouse:
            self._last_mouse = gpos
            self._last_move = time.monotonic()
        pos = self.mapFromGlobal(gpos)
        inside = self.rect().contains(pos)
        over_bars = inside and (pos.y() < self.top.height() or pos.y() >= self.height() - self.controls.height())
        playing = self.player.has_file() and not self.player.paused()
        idle = time.monotonic() - self._last_move > IDLE_HIDE
        show = self._bars_must_stay() or (inside and (over_bars or not playing or not idle))
        if show:
            self.top_fader.fade_in()
            self.controls_fader.fade_in()
            self.overlay.unsetCursor()
        else:
            self.top_fader.fade_out()
            self.controls_fader.fade_out()
            if inside and playing:
                self.overlay.setCursor(Qt.BlankCursor)  # đang xem: ẩn luôn con trỏ chuột trên video
        self._set_edge_cursor(self._edges_at(gpos))

    def _hide_bars_now(self):
        self.top_fader.hide_now()
        self.controls_fader.hide_now()

    def _edges_at(self, global_pos):
        if self.isMaximized() or self.isFullScreen():
            return Qt.Edges()
        pos = self.mapFromGlobal(global_pos)
        if not self.rect().adjusted(-1, -1, 1, 1).contains(pos):
            return Qt.Edges()
        edges = Qt.Edges()
        if pos.x() < EDGE:
            edges |= Qt.LeftEdge
        if pos.x() >= self.width() - EDGE:
            edges |= Qt.RightEdge
        if pos.y() < EDGE - 2:  # mép trên mỏng hơn để không lấn chỗ rê chuột hiện thanh tiêu đề
            edges |= Qt.TopEdge
        if pos.y() >= self.height() - EDGE:
            edges |= Qt.BottomEdge
        return edges

    def _set_edge_cursor(self, edges):
        shape = None
        if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            shape = Qt.SizeFDiagCursor
        elif edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            shape = Qt.SizeBDiagCursor
        elif edges & (Qt.LeftEdge | Qt.RightEdge):
            shape = Qt.SizeHorCursor
        elif edges & (Qt.TopEdge | Qt.BottomEdge):
            shape = Qt.SizeVerCursor
        if shape == self._override_cursor:
            return
        if self._override_cursor is not None:
            QApplication.restoreOverrideCursor()
        if shape is not None:
            QApplication.setOverrideCursor(shape)
        self._override_cursor = shape

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            widget = obj if isinstance(obj, QWidget) else None
            if widget is not None and widget.window() is self:
                edges = self._edges_at(event.globalPosition().toPoint())
                if edges and self.windowHandle():
                    self.windowHandle().startSystemResize(edges)
                    return True
                if self.panel.isVisible() and not self._inside(widget, self.panel) and widget is not self.list_btn:
                    self.hide_playlist()
        return super().eventFilter(obj, event)

    @staticmethod
    def _inside(widget, parent):
        while widget is not None:
            if widget is parent:
                return True
            widget = widget.parentWidget()
        return False

    def toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    # ================================================================== danh sách phát trượt

    def toggle_playlist(self):
        if self.mini or self.isFullScreen():
            return
        self.hide_playlist() if self.panel.isVisible() else self.show_playlist()

    def show_playlist(self):
        w, y = self.root.width(), self.top.height()
        self.panel.setGeometry(w, y, PANEL_W, self._panel_height())
        self.panel.show()
        self.panel.raise_()
        self.top.raise_()
        self._panel_anim.stop()
        self._panel_anim.setStartValue(QPoint(w, y))
        self._panel_anim.setEndValue(QPoint(w - PANEL_W, y))
        self._closing_panel = False
        self._panel_anim.start()
        self.list_btn.setChecked(True)
        self._highlight_current()

    def hide_playlist(self):
        if not self.panel.isVisible():
            return
        w = self.root.width()
        self._panel_anim.stop()
        self._panel_anim.setStartValue(self.panel.pos())
        self._panel_anim.setEndValue(QPoint(w, self.top.height()))
        self._closing_panel = True
        self._panel_anim.start()
        self.list_btn.setChecked(False)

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

    def add_and_play(self, paths, play=True):
        """Thêm file (hoặc mọi file trong thư mục) vào danh sách rồi phát file đầu tiên (play=False: chỉ thêm)."""
        files = []
        for p in paths:
            files += media_files_in(p) if os.path.isdir(p) else [p]
        files = [f for f in files if os.path.isfile(f)]
        if not files:
            return
        for f in files:
            self._playlist_add(f)
        if play:
            self.play_path(files[0])

    def play_path(self, path):
        if not path or not os.path.isfile(path):
            log.warning("Không tìm thấy file: %s", path)
            self.overlay.toast.show_text("Không tìm thấy file")
            return
        self._remember_position()
        self.current = path
        # Kính mờ: file nhạc thì giữ kính (không chớp nền đen giữa 2 bài), file khác thì về nền đặc và hiện khung
        # video trước khi mở để mpv có chỗ vẽ ngay; mở xong biết chắc có hình hay không thì chỉnh lại.
        self._apply_glass(no_video=os.path.splitext(path)[1].lower() in ff.AUDIO_EXTS)
        start = self.settings.resume_position(path)
        log.info("Mở file: %s%s", path, f" (xem tiếp từ {fmt_time(start)})" if start else "")
        try:
            self.player.load(path, start)
        except Exception:
            log.exception("Bộ phát không mở được file")
            self.overlay.toast.show_text("Không mở được file này")
            return
        self._handled_eof = False
        self._last_duration = 0.0
        self.settings.add_recent(path)
        self._set_title(os.path.basename(path))
        self.overlay.center_text.setText("")
        self._highlight_current()
        if start:
            self.overlay.toast.show_text(f"Xem tiếp từ {fmt_time(start)}  (phím Home: xem từ đầu)", 3500)

    def _set_title(self, name):
        text = f"{name} - {APP_NAME}" if name else APP_NAME
        self.setWindowTitle(text)
        self.top.title.setText(text)

    def _remember_position(self):
        if not self.current:
            return
        pos, dur = self.player.position(), self.player.duration()
        self.settings.set_resume(self.current, pos if should_remember(pos, dur) else None)

    def stop(self):
        self._remember_position()
        self.player.stop()
        self.current = None
        self._set_title("")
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
            item.setForeground(Qt.white if i != idx else Qt.yellow)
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
            menu.addAction("Chỉnh sửa / cắt...", lambda: self.open_editor(path))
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

    def reveal_log(self):
        from .logs import log_path

        self._reveal(log_path())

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
            if has_file:
                self._update_audio_text()
        self.seek.set_position(pos)
        self.overlay.bar.seek.set_position(pos)
        text = f"{fmt_time(pos)} / {fmt_time(dur)}"
        self.time_label.setText(text)
        self.overlay.bar.time.setText(text)
        icon = glyph_icon("play" if paused else "pause")
        if getattr(self, "_paused_shown", None) != paused:
            self._paused_shown = paused
            self.play_btn.setIcon(icon)
            self.overlay.bar.play_btn.setIcon(icon)
        aspect = self.player.video_aspect() if has_file else None
        if aspect != self._aspect:
            self._aspect = aspect
            self._fit_to_video()
        if has_file and self.player.eof() and not self._handled_eof:
            self._handled_eof = True
            self._on_end_of_file()
        elif has_file and not self.player.eof():
            self._handled_eof = False

    def _fit_to_video(self):
        """Mở video mới: đổi cỡ cửa sổ cho đúng tỉ lệ hình (giữ chiều rộng, giữ tâm), không còn viền đen."""
        aspect = self._aspect
        if not aspect or self.isMaximized() or self.isFullScreen():
            return
        g = self.geometry()
        avail = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        w = g.width()
        h = round(w / aspect)
        if h > avail.height():
            h = avail.height()
            w = round(h * aspect)
        if w > avail.width():
            w = avail.width()
            h = round(w / aspect)
        if (w, h) == (g.width(), g.height()):
            return
        rect = QRect(0, 0, w, h)
        rect.moveCenter(g.center())
        rect.moveLeft(max(avail.left(), min(rect.left(), avail.right() - w + 1)))
        rect.moveTop(max(avail.top(), min(rect.top(), avail.bottom() - h + 1)))
        self.setGeometry(rect)

    def _on_end_of_file(self):
        log.info("Phát hết file (lặp: %s)", self.repeat.currentData())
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
        self.overlay.center_text.setText("")
        if self.current and not self.player.has_video():
            self.overlay.music.show_track(self.current, components.ffmpeg_path(), self.player.position() or 0.0)
            self._layout_overlays()
        else:
            self.overlay.music.clear()
        self._apply_glass()

    def _show_idle_text(self):
        self.overlay.music.clear()
        self.overlay.center_text.setText("Kéo thả file video / nhạc vào đây\nhoặc bấm Ctrl+O để mở file")
        self.seek.set_duration(0)
        self.overlay.bar.seek.set_duration(0)
        self._last_duration = 0.0
        self._apply_glass()

    # ================================================================== âm lượng, tốc độ

    # ================================================================== kiểu âm thanh

    def _build_audio_menu(self):
        menu = QMenu("Âm thanh", self)
        group = QActionGroup(self)
        self.fx_actions = {}
        for key, name, _ in audio_fx.PRESETS:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setData(key)
            group.addAction(action)
            action.triggered.connect(lambda _=False, k=key: self.set_audio_preset(k))
            self.fx_actions[key] = action
        menu.addSeparator()
        self.normalize_action = menu.addAction("Cân bằng âm lượng (bài to bài nhỏ đều nhau)")
        self.normalize_action.setCheckable(True)
        self.normalize_action.triggered.connect(self.toggle_normalize)
        self.audio_menu_fx = menu
        return menu

    def show_audio_menu(self):
        btn = self.fx_btn
        size = self.audio_menu_fx.sizeHint()
        self.audio_menu_fx.exec(btn.mapToGlobal(QPoint(0, -size.height() - 4)))

    def set_audio_preset(self, key):
        self.settings.update(audio_preset=key)
        self._apply_audio_fx(announce=True)

    def toggle_normalize(self):
        self.settings.update(audio_normalize=not self.settings["audio_normalize"])
        self._apply_audio_fx(announce=True)

    def _apply_audio_fx(self, announce=False):
        preset = self.settings["audio_preset"]
        if preset not in audio_fx.PRESET_KEYS:
            preset = "default"
        normalize = bool(self.settings["audio_normalize"])
        ok = self.player.set_audio_filter(audio_fx.mpv_af(preset, normalize))
        for key, action in self.fx_actions.items():
            action.setChecked(key == preset)
        self.normalize_action.setChecked(normalize)
        self.fx_btn.setIcon(glyph_icon("equalizer_on" if preset != "default" or normalize else "equalizer"))
        if announce:
            name = dict((k, n) for k, n, _ in audio_fx.PRESETS)[preset]
            log.info("Âm thanh: %s, cân bằng âm lượng: %s", name, "bật" if normalize else "tắt")
            text = f"Âm thanh: {name}" + (", cân bằng âm lượng" if normalize else "")
            self.overlay.toast.show_text(text if ok else "Không đổi được âm thanh (xem file nhật ký)")

    def _on_volume(self, value):
        self.player.set_volume(value)
        self.volume.setToolTip(f"Âm lượng {value}% (mũi tên lên / xuống, lăn chuột trên video)")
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
        self._update_mute_icon()
        self.overlay.toast.show_text("Tắt tiếng" if muted else "Bật tiếng")

    def _update_mute_icon(self):
        self.mute_btn.setIcon(glyph_icon("mute" if self.settings["muted"] else "volume"))

    def step_speed(self, step):
        idx = min(len(SPEEDS) - 1, max(0, self.speed.currentIndex() + step))
        self.speed.setCurrentIndex(idx)
        self.overlay.toast.show_text(f"Tốc độ {SPEEDS[idx]:g}x")

    def reset_speed(self):
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.overlay.toast.show_text("Tốc độ 1x")

    # ================================================================== công cụ

    def _run_tool(self, dialog, title):
        log.info("Mở công cụ: %s", title)
        if dialog.exec():
            tools.ProgressDialog(title, dialog.task(), self).exec()

    def open_editor(self, path=None):
        path = path if isinstance(path, str) else self.current
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Chọn video / nhạc để chỉnh sửa", self.settings["last_folder"],
                                                  tools.MEDIA_FILTER)
            if not path:
                return
        from .editor import EditorWindow

        start = self.player.position() if path == self.current else 0.0
        self.player.set_pause(True)
        log.info("Mở cửa sổ Chỉnh sửa: %s", path)
        EditorWindow(self.settings, path, start, self.player_factory, self).exec()
        log.info("Đóng cửa sổ Chỉnh sửa")

    def open_mp3(self, files=None):
        files = files if isinstance(files, list) else ([self.current] if self.current else [])
        dialog = tools.Mp3Dialog(components.ffmpeg_path(), files, self.settings["mp3_bitrate"], None,
                                 self.settings["last_folder"], self)
        log.info("Mở công cụ: Chuyển sang MP3")
        if dialog.exec():
            self.settings.update(mp3_bitrate=dialog.chosen_bitrate())
            tools.ProgressDialog("Chuyển sang MP3", dialog.task(), self).exec()

    def open_concat(self, files=None):
        files = files if isinstance(files, list) else []
        self._run_tool(tools.ConcatDialog(components.ffmpeg_path(), files, self.settings["last_folder"], self),
                       "Ghép file")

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
        menu.addAction("Về cửa sổ thường" if self.mini else "Cửa sổ nhỏ", self.toggle_mini)
        if self.mini:
            menu.addAction("Bấm xuyên (tắt bằng Ctrl + Alt + X)", lambda: self.set_click_through(True))
        else:
            menu.addAction("Thoát toàn màn hình" if self.isFullScreen() else "Toàn màn hình", self.toggle_fullscreen)
            menu.addAction("Danh sách phát", self.toggle_playlist)
        menu.addSeparator()
        menu.addAction("Chỉnh sửa: cắt video, xuất MP3...", self.open_editor)
        sub = menu.addMenu("Phụ đề")
        self._fill_tracks(sub, "sub")
        audio = menu.addMenu("Chọn tiếng")
        self._fill_tracks(audio, "audio")
        menu.exec(pos)

    # ================================================================== ghim, toàn màn hình, cửa sổ nhỏ

    def _hwnd(self):
        return int(self.winId())

    # ================================================================== kính mờ

    def glass_on(self):
        return self.glass_supported and bool(self.settings["glass"])

    def toggle_glass(self):
        self.settings.update(glass=not self.settings["glass"])
        self._apply_glass()
        log.info("Giao diện kính mờ: %s", "bật" if self.glass_on() else "tắt")
        self.overlay.toast.show_text("Đã bật giao diện kính mờ" if self.glass_on() else "Đã tắt giao diện kính mờ")

    def _apply_glass(self, no_video=None):
        """Kính mờ chỉ dùng lúc không có hình (nghe nhạc, chưa mở file). Xem video thì nền đặc như cũ:
        thanh trong mờ đè lên video khó xem (người dùng yêu cầu). no_video=None: hỏi bộ phát."""
        if no_video is None:
            no_video = not (self.current and self.player.has_video())
        on = self.glass_on() and no_video
        if on != getattr(self, "_glass_shown", None):
            self._glass_shown = on
            self.video_box.setStyleSheet(f"#videobox {{ background: {GLASS_VIDEO_BG if on else 'black'}; }}")
            self.controls.setStyleSheet(f"#controls {{ background: {GLASS_BAR_BG if on else CONTROLS_BG}; }}"
                                        + BUTTON_STYLE)
            self.top.set_glass(on)
            self.panel.set_glass(on)
            self.overlay.music.set_glass(on)
            if self.glass_supported and self.windowHandle():
                winapi.set_glass(self._hwnd(), on)
        self.view.set_see_through(on)  # Qt vẽ khung video đặc: không có hình thì ẩn đi cho thấy kính
        if self.glass_action:
            self.glass_action.setChecked(self.glass_on())

    def showEvent(self, event):
        super().showEvent(event)
        if self.glass_supported:  # cửa sổ có thể vừa được tạo lại (cửa sổ nhỏ): đặt lại kính cho cửa sổ mới
            winapi.set_glass(self._hwnd(), bool(getattr(self, "_glass_shown", False)))

    def toggle_pin(self):
        self.set_pinned(not self.settings["always_on_top"])
        self.overlay.toast.show_text("Đã ghim trên cùng" if self.settings["always_on_top"] else "Đã bỏ ghim")

    def set_pinned(self, on):
        self.settings.update(always_on_top=bool(on))
        self.pin_btn.setChecked(bool(on))
        self.pin_btn.setIcon(glyph_icon("pin_on" if on else "pin"))
        self.pin_action.setChecked(bool(on))
        if not self.mini:
            winapi.set_topmost(self._hwnd(), bool(on))

    def toggle_fullscreen(self):
        if self.mini:
            return
        if self.isFullScreen():
            self._leave_fullscreen()
        else:
            log.info("Vào toàn màn hình")
            self._was_maximized = self.isMaximized()
            self.hide_playlist()
            self._hide_bars_now()
            self.showFullScreen()
            self._set_float_bar(True)

    def _leave_fullscreen(self):
        log.info("Thoát toàn màn hình")
        self._set_float_bar(False)
        if getattr(self, "_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()

    def escape(self):
        if self.click_through:
            self.set_click_through(False)
        elif self.panel.isVisible():
            self.hide_playlist()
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
        log.info("Vào cửa sổ nhỏ")
        self._normal_state = (self.saveGeometry(), self.isMaximized())
        self.mini = True
        self.panel.hide()
        self.list_btn.setChecked(False)
        self._hide_bars_now()
        self.setWindowFlags(self.BASE_FLAGS | Qt.WindowStaysOnTopHint | Qt.Tool)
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
        self.overlay.toast.show_text("Kéo để di chuyển, kéo mép để đổi cỡ, bấm đúp để về cửa sổ thường", 3000)

    def _leave_mini(self):
        log.info("Về cửa sổ thường")
        self.set_click_through(False)
        g = self.geometry()
        self.settings.update(mini_geometry=[g.x(), g.y(), g.width(), g.height()])
        self.mini = False
        self._set_float_bar(False)
        self.setWindowOpacity(1.0)
        self.setWindowFlags(self.BASE_FLAGS)
        self.setMinimumSize(560, 300)
        geometry, maximized = self._normal_state or (None, False)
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
                menu.addAction("Về cửa sổ thường", lambda: (self.set_click_through(False), self.toggle_mini()))
                self.tray.setContextMenu(menu)
                self.tray.activated.connect(lambda *_: self.set_click_through(False))
                self.tray.setToolTip(f"{APP_NAME}: bấm để tắt bấm xuyên")
            self.tray.show()
        elif self.tray:
            self.tray.hide()

    def nativeEvent(self, event_type, message):
        if (getattr(self, "_aspect", None) and not (self.isMaximized() or self.isFullScreen())
                and winapi.keep_aspect_on_sizing(message, self._aspect)):
            return True, 1
        if self.click_through and winapi.is_hotkey_message(message):
            self.set_click_through(False)
            return True, 0
        return super().nativeEvent(event_type, message)

    # ================================================================== cập nhật app

    def set_update_available(self, release):
        self.update_release = release
        self.top.update_btn.setText(f"Có bản mới {release.version}")
        self.top.update_btn.show()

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
            "Ctrl+E: chỉnh sửa (cắt video, xuất MP3)",
            "Ctrl+M: chuyển nhiều file sang MP3;  Ctrl+J: ghép file",
            "Ctrl+T: ghim trên cùng;  Ctrl+N: cửa sổ nhỏ;  Ctrl+L: danh sách phát",
            "Ctrl + Alt + X: tắt bấm xuyên (dùng được cả khi đang ở app khác)",
            "Ctrl+S: chụp ảnh video",
            "Rê chuột lên mép trên cửa sổ: hiện thanh tiêu đề và menu",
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
        log.info("Đóng cửa sổ (cửa sổ nhỏ: %s, toàn màn hình: %s)", self.mini, self.isFullScreen())
        self.closing.emit()
        server = getattr(self, "_server", None)
        if server is not None:
            server.close()  # thôi nhận file từ lần mở mới: lần mở sau tự tạo cửa sổ mới
        QApplication.instance().removeEventFilter(self)
        self.hover_timer.stop()
        self._set_edge_cursor(Qt.Edges())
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
        )
        self.settings.save()
        self.timer.stop()
        self.overlay.music.clear()  # dừng ffmpeg tính cột sóng
        t0 = time.monotonic()
        self.player.shutdown()
        log.info("Đã tắt bộ phát (%.1f giây)", time.monotonic() - t0)
        if self.tray:
            self.tray.hide()
        super().closeEvent(event)
        # Đóng lúc đang ở cửa sổ nhỏ phải đổi lại kiểu cửa sổ, Qt không còn tự thoát khi cửa sổ cuối đóng:
        # app ẩn mà vẫn chạy ngầm, lần mở file sau bị gửi vào đó nên không hiện gì. Luôn thoát rõ ràng.
        QApplication.instance().quit()
