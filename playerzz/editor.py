"""Cửa sổ chỉnh sửa kiểu CapCut: xem trước, dải hình + sóng âm, kéo 2 tay cầm để chọn đoạn, xuất video / MP3."""
import array
import logging
import os
import subprocess
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollBar, QSlider, QStackedLayout, QVBoxLayout, QWidget)

from . import components, ffmpeg_ops as ff, tools
from .ffmpeg_ops import FfmpegError, fmt_time
from .glyphs import glyph_icon
from .main_window import BUTTON_STYLE, tool_button

log = logging.getLogger(__name__)
THUMBS = 48  # số ảnh nhỏ lấy dọc video
PEAK_RATE = 4000  # mẫu âm thanh / giây khi đọc sóng âm (đủ giữ giọng nói, tiếng nhạc tới 2 kHz)
PEAK_BUCKET = 400  # 400 mẫu = 0.1 giây cho mỗi cột sóng
HANDLE = "#ffc43d"
CREATE_NO_WINDOW = 0x08000000


# ====================================================================== đọc ảnh nhỏ và sóng âm (luồng nền)

class MediaLoader(QObject):
    info_ready = Signal(object)
    thumb_ready = Signal(int, QImage)
    peaks_ready = Signal(list, bool)  # danh sách biên độ 0..1, đã xong chưa

    def __init__(self, ffmpeg, path):
        super().__init__()
        self.ffmpeg, self.path = ffmpeg, path
        self.stop = threading.Event()
        self.procs = []

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.stop.set()
        for p in list(self.procs):
            try:
                p.kill()
            except OSError:
                pass

    def _run(self):
        try:
            info = ff.probe(self.ffmpeg, self.path)
        except Exception as e:
            log.info("Không đọc được file: %r", e)
            info = None
        self.info_ready.emit(info)
        if not info or self.stop.is_set():
            return
        if info.has_audio:
            threading.Thread(target=self._peaks, args=(info,), daemon=True).start()
        if info.has_video:
            self._thumbs(info)

    def _thumbs(self, info):
        order = []
        step = THUMBS
        while step >= 1:  # lấy thưa trước rồi dày dần: thấy toàn cảnh sớm
            for i in range(0, THUMBS, step):
                if i not in order:
                    order.append(i)
            step //= 2
        for i in order:
            if self.stop.is_set():
                return
            t = (i + 0.5) * info.duration / THUMBS
            cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", self.path,
                   "-frames:v", "1", "-vf", "scale=-2:72", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "5", "-"]
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
                self.procs.append(proc)
                data, _ = proc.communicate(timeout=20)
                self.procs.remove(proc)
            except Exception:
                continue
            img = QImage.fromData(data)
            if not img.isNull():
                self.thumb_ready.emit(i, img)

    def _peaks(self, info):
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", self.path, "-vn", "-ac", "1",
               "-ar", str(PEAK_RATE), "-f", "s16le", "-"]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                    creationflags=CREATE_NO_WINDOW)
        except OSError:
            return
        self.procs.append(proc)
        peaks, rest = [], b""
        chunk_bytes = PEAK_BUCKET * 2 * 200  # khoảng 20 giây âm thanh mỗi lần đọc
        sent = 0
        while not self.stop.is_set():
            data = proc.stdout.read(chunk_bytes)
            if not data:
                break
            data = rest + data
            usable = len(data) - len(data) % (PEAK_BUCKET * 2)
            rest = data[usable:]
            samples = array.array("h")
            samples.frombytes(data[:usable])
            for i in range(0, len(samples), PEAK_BUCKET):
                part = samples[i:i + PEAK_BUCKET]
                peaks.append(max(max(part), -min(part)) / 32768.0)
            if len(peaks) - sent > 3000:
                sent = len(peaks)
                self.peaks_ready.emit(list(peaks), False)
        proc.wait()
        self.peaks_ready.emit(peaks, True)


# ====================================================================== dòng thời gian

class Timeline(QWidget):
    seek = Signal(float)  # bấm / kéo đầu phát
    selection_changed = Signal(float, float)
    view_changed = Signal()

    M = 14  # lề trái / phải
    RULER = 24
    VIDEO_H = 64
    AUDIO_H = 46

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.pos = 0.0
        self.a = 0.0
        self.b = 0.0
        self.zoom = 1.0
        self.offset = 0.0
        self.has_video = False
        self.has_audio = False
        self.thumbs = [None] * THUMBS
        self.peaks = []
        self.peaks_done = False
        self._drag = None
        self.setMouseTracking(True)
        self.setMinimumHeight(self.RULER + 8 + self.VIDEO_H + 6 + self.AUDIO_H + 10)
        self.setFocusPolicy(Qt.StrongFocus)

    # ---- toạ độ
    def _pps(self):
        return max(1e-9, (self.width() - 2 * self.M) * self.zoom / max(self.duration, 0.001))

    def span(self):
        return self.duration / self.zoom if self.duration else 0.0

    def t2x(self, t):
        return self.M + (t - self.offset) * self._pps()

    def x2t(self, x):
        return min(self.duration, max(0.0, self.offset + (x - self.M) / self._pps()))

    def clamp_offset(self):
        self.offset = min(max(0.0, self.offset), max(0.0, self.duration - self.span()))

    def set_media(self, duration, has_video, has_audio):
        self.duration, self.has_video, self.has_audio = duration, has_video, has_audio
        self.a, self.b = 0.0, duration
        self.update()
        self.view_changed.emit()

    def set_zoom(self, zoom, anchor_t=None):
        anchor_t = self.pos if anchor_t is None else anchor_t
        anchor_x = self.t2x(anchor_t)
        self.zoom = min(400.0, max(1.0, zoom))
        self.offset = anchor_t - (anchor_x - self.M) / self._pps()
        self.clamp_offset()
        self.update()
        self.view_changed.emit()

    def set_position(self, t, follow=True):
        self.pos = t
        if follow and self.zoom > 1 and self._drag is None:
            if t < self.offset or t > self.offset + self.span():  # đầu phát chạy ra ngoài: lật trang
                self.offset = t - self.span() * 0.1
                self.clamp_offset()
                self.view_changed.emit()
        self.update()

    def set_selection(self, a, b):
        self.a, self.b = max(0.0, min(a, b)), min(self.duration, max(a, b))
        self.update()
        self.selection_changed.emit(self.a, self.b)

    def _tracks(self):
        y = self.RULER + 8
        video = QRectF(self.M, y, self.width() - 2 * self.M, self.VIDEO_H) if self.has_video else None
        if video:
            y += self.VIDEO_H + 6
        audio = QRectF(self.M, y, self.width() - 2 * self.M, self.AUDIO_H if self.has_video else self.AUDIO_H + 30)
        return video, audio

    # ---- vẽ
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#15171b"))
        if not self.duration:
            p.setPen(QColor("#8a9099"))
            p.drawText(self.rect(), Qt.AlignCenter, "Đang đọc file...")
            return
        self._paint_ruler(p)
        video, audio = self._tracks()
        p.save()
        p.setClipRect(QRectF(self.M, 0, self.width() - 2 * self.M, self.height()))
        if video:
            self._paint_thumbs(p, video)
        if self.has_audio:
            self._paint_wave(p, audio)
        else:
            p.setPen(QColor("#6b7079"))
            p.drawText(audio, Qt.AlignCenter, "File không có tiếng")
        p.restore()
        self._paint_selection(p, video, audio)
        self._paint_playhead(p)

    def _paint_ruler(self, p):
        pps = self._pps()
        step = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200)
                     if s * pps >= 90), 7200)
        p.setPen(QColor("#8a9099"))
        p.setFont(QFont("Segoe UI", 8))
        t = (int(self.offset / step)) * step
        end = self.offset + self.span()
        while t <= end + step:
            x = self.t2x(t)
            if self.M - 1 <= x <= self.width() - self.M + 1:
                p.drawLine(QPointF(x, self.RULER - 8), QPointF(x, self.RULER))
                p.drawText(QPointF(x + 3, self.RULER - 10), fmt_time(t, ms=step < 1))
                for k in range(1, 5):  # vạch nhỏ
                    xs = self.t2x(t + step * k / 5)
                    if xs <= self.width() - self.M:
                        p.drawLine(QPointF(xs, self.RULER - 3), QPointF(xs, self.RULER))
            t += step

    def _paint_thumbs(self, p, rect):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#23262c"))
        p.drawRoundedRect(rect, 6, 6)
        sample = next((img for img in self.thumbs if img is not None), None)
        if sample is None:
            p.setPen(QColor("#6b7079"))
            p.drawText(rect, Qt.AlignCenter, "Đang tải hình...")
            return
        tile_w = max(24.0, rect.height() * sample.width() / max(1, sample.height()))
        path = QPainterPath()
        path.addRoundedRect(rect, 6, 6)
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        x = rect.left()
        while x < rect.right():
            t = self.x2t(x + tile_w / 2)
            idx = min(THUMBS - 1, max(0, int(t / self.duration * THUMBS)))
            img = self.thumbs[idx]
            if img is None:  # chưa tải: dùng ảnh gần nhất đã có
                for d in range(1, THUMBS):
                    for j in (idx - d, idx + d):
                        if 0 <= j < THUMBS and self.thumbs[j] is not None:
                            img = self.thumbs[j]
                            break
                    if img is not None:
                        break
            if img is not None:
                p.drawImage(QRectF(x, rect.top(), tile_w, rect.height()), img)
            x += tile_w
        p.restore()

    def _paint_wave(self, p, rect):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1d3557"))
        p.drawRoundedRect(rect, 6, 6)
        if not self.peaks:
            p.setPen(QColor("#8aa0c0"))
            p.drawText(rect, Qt.AlignCenter, "Đang tải sóng âm...")
            return
        mid = rect.center().y()
        half = rect.height() / 2 - 3
        if self.peaks_done or not hasattr(self, "_peak_max"):
            self._peak_max = max(0.02, max(self.peaks))  # tự co giãn theo độ to của file
        per_sec = PEAK_RATE / PEAK_BUCKET
        p.setPen(QPen(QColor("#6ea8fe"), 1))
        n = len(self.peaks)
        x = int(rect.left())
        while x < rect.right():
            t0, t1 = self.x2t(x), self.x2t(x + 1)
            i0, i1 = int(t0 * per_sec), max(int(t0 * per_sec) + 1, int(t1 * per_sec))
            if i0 >= n:
                break
            v = max(self.peaks[i0:min(i1, n)])
            h = max(0.5, min(1.0, v / self._peak_max) * half * 0.95)
            p.drawLine(QPointF(x, mid - h), QPointF(x, mid + h))
            x += 1

    def _paint_selection(self, p, video, audio):
        top = (video or audio).top()
        bottom = audio.bottom()
        xa, xb = self.t2x(self.a), self.t2x(self.b)
        left_edge, right_edge = self.M, self.width() - self.M
        dim = QColor(0, 0, 0, 150)
        if xa > left_edge:
            p.fillRect(QRectF(left_edge, top, min(xa, right_edge) - left_edge, bottom - top), dim)
        if xb < right_edge:
            p.fillRect(QRectF(max(xb, left_edge), top, right_edge - max(xb, left_edge), bottom - top), dim)
        p.setPen(QPen(QColor(HANDLE), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(xa, top - 1, xb - xa, bottom - top + 2))
        for x, side in ((xa, -1), (xb, 1)):
            r = QRectF(x - 12 if side < 0 else x, top - 1, 12, bottom - top + 2)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(HANDLE))
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QPen(QColor("#5a4300"), 1.5))
            cx = r.center().x()
            p.drawLine(QPointF(cx - 1.5, r.center().y() - 7), QPointF(cx - 1.5, r.center().y() + 7))
            p.drawLine(QPointF(cx + 1.5, r.center().y() - 7), QPointF(cx + 1.5, r.center().y() + 7))

    def _paint_playhead(self, p):
        x = self.t2x(self.pos)
        if not (self.M - 2 <= x <= self.width() - self.M + 2):
            return
        p.setPen(QPen(QColor("white"), 2))
        p.drawLine(QPointF(x, 6), QPointF(x, self.height() - 4))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 2), QPointF(x + 6, 2), QPointF(x, 10)]))

    # ---- chuột
    def _hit(self, pos):
        if not self.duration:
            return None
        x = pos.x()
        video, audio = self._tracks()
        top = (video or audio).top()
        if pos.y() >= top - 4:
            xa, xb = self.t2x(self.a), self.t2x(self.b)
            if xa - 14 <= x <= xa + 2:
                return "a"
            if xb - 2 <= x <= xb + 14:
                return "b"
        if abs(x - self.t2x(self.pos)) <= 5:
            return "pos"
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.duration:
            return
        hit = self._hit(event.position())
        self._drag = hit or "pos"
        if self._drag == "pos":
            self.pos = self.x2t(event.position().x())
            self.seek.emit(self.pos)
        self.update()

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._drag is None:
            hit = self._hit(event.position())
            self.setCursor(Qt.SizeHorCursor if hit in ("a", "b") else Qt.ArrowCursor)
            return
        t = self.x2t(x)
        if self._drag == "a":
            self.a = min(t, self.b - 0.05)
            self.pos = self.a
            self.selection_changed.emit(self.a, self.b)
            self.seek.emit(self.a)
        elif self._drag == "b":
            self.b = max(t, self.a + 0.05)
            self.pos = self.b
            self.selection_changed.emit(self.a, self.b)
            self.seek.emit(self.b)
        else:
            self.pos = t
            self.seek.emit(t)
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag = None

    def wheelEvent(self, event):
        if not self.duration:
            return
        steps = event.angleDelta().y() / 120
        if event.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.25 ** steps), self.x2t(event.position().x()))
        else:
            self.offset -= steps * self.span() * 0.1
            self.clamp_offset()
            self.update()
            self.view_changed.emit()


# ====================================================================== cửa sổ chỉnh sửa

class EditorWindow(QDialog):
    def __init__(self, settings, path, start, player_factory, parent=None):
        super().__init__(parent)
        self.settings, self.path = settings, path
        self.ffmpeg = components.ffmpeg_path()
        self.info = None
        self._play_until = None
        self.setWindowTitle(f"Chỉnh sửa - {os.path.basename(path)}")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(1180, 760)
        self.setStyleSheet(BUTTON_STYLE + "QDialog { background: #1b1e23; }")

        from .video import VideoView

        self.view = VideoView()
        self.cover = QLabel()
        self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setStyleSheet("color: #c9d1d9; font-size: 16px; background: transparent;")
        self.cover.setAttribute(Qt.WA_TransparentForMouseEvents)
        preview = QWidget()
        preview.setObjectName("preview")
        preview.setAttribute(Qt.WA_StyledBackground)
        preview.setStyleSheet("#preview { background: black; border-radius: 6px; }")
        stack = QStackedLayout(preview)
        stack.setStackingMode(QStackedLayout.StackAll)
        stack.addWidget(self.cover)
        stack.addWidget(self.view)
        stack.setCurrentWidget(self.cover)
        self.player = player_factory(self.view)

        # ---- hàng điều khiển xem trước
        self.in_btn = tool_button("mark_in", "Đặt điểm ĐẦU đoạn cắt tại đầu phát (phím I)", self.set_in)
        self.play_btn = tool_button("play", "Phát / tạm dừng (phím cách)", self.toggle_play, size=30)
        self.out_btn = tool_button("mark_out", "Đặt điểm CUỐI đoạn cắt tại đầu phát (phím O)", self.set_out)
        self.range_btn = tool_button("play_range", "Phát thử đoạn đã chọn", self.play_range)
        self.loop_btn = tool_button("loop", "Phát lặp đoạn đã chọn", self.toggle_loop, checkable=True)
        self.time = QLabel("00:00.000 / 00:00.000")
        self.time.setStyleSheet("color: #e6e6e6; font-family: Consolas; font-size: 13px;")
        self.sel_label = QLabel()
        self.sel_label.setStyleSheet("color: #ffc43d;")
        zoom_out = tool_button("remove", "Thu nhỏ dòng thời gian (Ctrl + lăn chuột)", lambda: self._zoom_by(1 / 1.5), 18)
        zoom_in = tool_button("add", "Phóng to dòng thời gian (Ctrl + lăn chuột)", lambda: self._zoom_by(1.5), 18)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(0, 1000)
        self.zoom.setFixedWidth(120)
        self.zoom.setToolTip("Phóng to dòng thời gian để chọn điểm cắt chính xác hơn")
        self.zoom.valueChanged.connect(self._zoom_slider)
        row = QHBoxLayout()
        row.addWidget(self.time)
        row.addStretch(1)
        for w in (self.in_btn, self.play_btn, self.out_btn, self.range_btn, self.loop_btn):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.sel_label)
        row.addSpacing(12)
        row.addWidget(zoom_out)
        row.addWidget(self.zoom)
        row.addWidget(zoom_in)

        # ---- dòng thời gian
        self.timeline = Timeline()
        self.timeline.seek.connect(self._scrub)
        self.timeline.selection_changed.connect(self._selection_changed)
        self.timeline.view_changed.connect(self._sync_scroll)
        self.scroll = QScrollBar(Qt.Horizontal)
        self.scroll.valueChanged.connect(self._scrolled)
        hint = QLabel("Kéo 2 tay cầm màu vàng để chọn đoạn cần cắt.  Bấm hoặc kéo trên dòng thời gian để tua.  "
                      "Ctrl + lăn chuột: phóng to.")
        hint.setStyleSheet("color: #8a9099;")

        # ---- xuất file
        self.mode = QComboBox()
        self.mode.addItem("Cắt nhanh, giữ nguyên chất lượng", "fast")
        self.mode.addItem("Cắt chính xác từng khung hình (chậm hơn)", "exact")
        self.mode.setCurrentIndex(max(0, self.mode.findData(settings["cut_mode"])))
        self.mode.setToolTip("Cắt nhanh: điểm đầu video có thể lệch 1-2 giây.\nCắt chính xác: đúng khung hình, "
                             "mã hóa lại video.")
        self.bitrate = QComboBox()
        for b in ff.MP3_BITRATES:
            self.bitrate.addItem(f"MP3 {b} kbps", b)
        self.bitrate.setCurrentIndex(max(0, self.bitrate.findData(settings["mp3_bitrate"])))
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("Lưu cùng thư mục với file gốc")
        pick = QPushButton("Chọn...")
        pick.clicked.connect(self._pick_folder)
        self.export_btn = QPushButton("  Xuất đoạn cắt")
        self.export_btn.setIcon(glyph_icon("edit", "#ffffff"))
        self.export_btn.setIconSize(QSize(18, 18))
        self.export_btn.setStyleSheet("QPushButton { background: #2f6fdf; color: white; padding: 7px 16px; "
                                      "border-radius: 6px; font-weight: bold; } QPushButton:hover { background: #3d8bfd; }"
                                      "QPushButton:disabled { background: #3a3f47; color: #8a9099; }")
        self.export_btn.clicked.connect(self.export_cut)
        self.mp3_btn = QPushButton("  Xuất MP3")
        self.mp3_btn.setIcon(glyph_icon("music", "#ffffff"))
        self.mp3_btn.setIconSize(QSize(18, 18))
        self.mp3_btn.setStyleSheet(self.export_btn.styleSheet().replace("#2f6fdf", "#7c3aed").replace("#3d8bfd", "#8b5cf6"))
        self.mp3_btn.clicked.connect(self.export_mp3)
        export = QHBoxLayout()
        export.addWidget(self.mode)
        export.addWidget(self.bitrate)
        export.addWidget(self.folder, 1)
        export.addWidget(pick)
        export.addSpacing(10)
        export.addWidget(self.export_btn)
        export.addWidget(self.mp3_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addWidget(preview, 1)
        lay.addLayout(row)
        lay.addWidget(self.timeline)
        lay.addWidget(self.scroll)
        lay.addWidget(hint)
        lay.addLayout(export)
        for w in (self.export_btn, self.mp3_btn, self.in_btn, self.out_btn, self.range_btn, self.loop_btn):
            w.setEnabled(False)

        for key, slot in {"Space": self.toggle_play, "I": self.set_in, "O": self.set_out,
                          "Left": lambda: self._nudge(-1), "Right": lambda: self._nudge(1),
                          ",": lambda: self.player.frame_step(False), ".": lambda: self.player.frame_step(True)}.items():
            QShortcut(QKeySequence(key), self, activated=slot)

        self._start = start or None
        self._loaded = False
        self.loader = MediaLoader(self.ffmpeg, path)
        self.loader.info_ready.connect(self._on_info)
        self.loader.thumb_ready.connect(self._on_thumb)
        self.loader.peaks_ready.connect(self._on_peaks)
        if self.ffmpeg:
            self.loader.start()
        self.timer = QTimer(self, interval=40, timeout=self._tick)
        self.timer.start()

    # ---- nạp dữ liệu
    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded:  # mở file sau khi khung vẽ OpenGL đã sẵn sàng, nếu không mpv tắt luồng hình
            self._loaded = True
            QTimer.singleShot(50, self._load_preview)

    def _load_preview(self):
        self.player.load(self.path, self._start)
        self.player.set_pause(True)

    def _on_info(self, info):
        if not info or not info.duration:
            self.cover.setText("Không đọc được file này.")
            return
        self.info = info
        self.timeline.set_media(info.duration, info.has_video, info.has_audio)
        if not info.has_video:
            self.cover.setText(f"Tệp âm thanh\n{os.path.basename(self.path)}")
            self.export_btn.setText("  Xuất đoạn cắt (âm thanh)")
            self.mode.setEnabled(False)
        for w in (self.export_btn, self.in_btn, self.out_btn, self.range_btn, self.loop_btn):
            w.setEnabled(True)
        self.mp3_btn.setEnabled(info.has_audio)
        self._selection_changed(0.0, info.duration)
        self._sync_scroll()

    def _on_thumb(self, index, img):
        self.timeline.thumbs[index] = img
        self.timeline.update()

    def _on_peaks(self, peaks, done):
        self.timeline.peaks = peaks
        self.timeline.peaks_done = done
        self.timeline.update()

    # ---- phát / tua
    def _tick(self):
        pos = self.player.position() or 0.0
        dur = self.info.duration if self.info else (self.player.duration() or 0.0)
        self.time.setText(f"{fmt_time(pos, ms=True)} / {fmt_time(dur, ms=True)}")
        if self.timeline._drag is None:
            self.timeline.set_position(pos)
        paused = self.player.paused()
        if getattr(self, "_shown_paused", None) != paused:
            self._shown_paused = paused
            self.play_btn.setIcon(glyph_icon("play" if paused else "pause"))
        if self._play_until is not None and not paused and pos >= self._play_until:
            self._play_until = None
            self.player.set_pause(True)

    def toggle_play(self):
        self._play_until = None
        self.player.toggle_pause()

    def _scrub(self, t):
        self._play_until = None
        self.player.seek_abs(t)

    def _nudge(self, seconds):
        self.player.seek_rel(seconds)

    def play_range(self):
        tl = self.timeline
        self.player.seek_abs(tl.a)
        self._play_until = None if self.loop_btn.isChecked() else tl.b
        self.player.set_pause(False)

    def toggle_loop(self):
        self._apply_loop()
        if self.loop_btn.isChecked():
            self.play_range()

    def _apply_loop(self):
        on = self.loop_btn.isChecked()
        try:
            self.player.mpv["ab-loop-a"] = self.timeline.a if on else "no"
            self.player.mpv["ab-loop-b"] = self.timeline.b if on else "no"
        except Exception:
            pass

    # ---- chọn đoạn
    def set_in(self):
        tl = self.timeline
        t = self.player.position() or 0.0
        if t >= tl.b - 0.05:
            tl.set_selection(t, tl.duration)
        else:
            tl.set_selection(t, tl.b)

    def set_out(self):
        tl = self.timeline
        t = self.player.position() or 0.0
        if t <= tl.a + 0.05:
            tl.set_selection(0.0, t)
        else:
            tl.set_selection(tl.a, t)

    def _selection_changed(self, a, b):
        self.sel_label.setText(f"Đoạn chọn: {fmt_time(a, ms=True)}  ->  {fmt_time(b, ms=True)}   "
                               f"(dài {fmt_time(b - a, ms=True)})")
        if self.loop_btn.isChecked():
            self._apply_loop()

    # ---- phóng to / cuộn
    def _zoom_by(self, factor):
        self.timeline.set_zoom(self.timeline.zoom * factor)

    def _zoom_slider(self, value):
        zoom = 400 ** (value / 1000)  # 1x .. 400x
        if abs(zoom - self.timeline.zoom) > 1e-6:
            self.timeline.set_zoom(zoom)

    def _sync_scroll(self):
        tl = self.timeline
        self.zoom.blockSignals(True)
        import math

        self.zoom.setValue(int(1000 * math.log(tl.zoom) / math.log(400)))
        self.zoom.blockSignals(False)
        self.scroll.blockSignals(True)
        total = max(0.0, tl.duration - tl.span())
        self.scroll.setRange(0, int(total * 100))
        self.scroll.setPageStep(max(1, int(tl.span() * 100)))
        self.scroll.setValue(int(tl.offset * 100))
        self.scroll.setVisible(total > 0)
        self.scroll.blockSignals(False)

    def _scrolled(self, value):
        self.timeline.offset = value / 100
        self.timeline.clamp_offset()
        self.timeline.update()

    # ---- xuất
    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu", self.folder.text() or os.path.dirname(self.path))
        if folder:
            self.folder.setText(folder)

    def _out_folder(self):
        return self.folder.text().strip() or None

    def export_cut(self):
        if not self.info:
            return
        a, b = self.timeline.a, self.timeline.b
        exact = self.mode.currentData() == "exact" and self.info.has_video
        self.settings.update(cut_mode=self.mode.currentData())
        ffmpeg, src, info, folder = self.ffmpeg, self.path, self.info, self._out_folder()

        def task(report, cancel):
            ext = ff.cut_output_ext(src, exact, info)
            dst = ff.out_path(src, f"cat_{ff.file_tag(a)}-{ff.file_tag(b)}", ext, folder)
            report(0, f"Đang cắt đoạn {fmt_time(a)} - {fmt_time(b)} ...")
            error = ff.run(ff.cut_cmd(ffmpeg, src, dst, a, b, exact, info), b - a, report, cancel)
            if error:
                raise FfmpegError(error)
            return [dst]

        self.player.set_pause(True)
        tools.ProgressDialog("Xuất đoạn cắt", task, self).exec()

    def export_mp3(self):
        if not self.info or not self.info.has_audio:
            return
        a, b = self.timeline.a, self.timeline.b
        bitrate = self.bitrate.currentData()
        self.settings.update(mp3_bitrate=bitrate)
        ffmpeg, src, folder = self.ffmpeg, self.path, self._out_folder()
        whole = a <= 0.01 and b >= self.info.duration - 0.01

        def task(report, cancel):
            if whole:
                base = os.path.splitext(os.path.basename(src))[0]
                dst = ff.unique_path(os.path.join(folder or os.path.dirname(src), base + ".mp3"))
            else:
                dst = ff.out_path(src, f"{ff.file_tag(a)}-{ff.file_tag(b)}", ".mp3", folder)
            report(0, "Đang xuất MP3 ...")
            error = ff.run(ff.mp3_cmd(ffmpeg, src, dst, bitrate, None if whole else a, None if whole else b),
                           b - a, report, cancel)
            if error:
                raise FfmpegError(error)
            return [dst]

        self.player.set_pause(True)
        tools.ProgressDialog("Xuất MP3", task, self).exec()

    def done(self, result):
        self.timer.stop()
        self.loader.cancel()
        self.player.shutdown()
        super().done(result)
