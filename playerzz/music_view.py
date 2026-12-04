"""Màn hình khi nghe nhạc (file không có hình): ảnh bìa ở giữa, tên bài, ca sĩ · album, dòng chất lượng,
cột sóng nhạc nhảy theo tiếng ở đáy. Màu nền / màu nhấn lấy theo ảnh bìa (màu phẳng, không chuyển màu).

Ảnh bìa + thông tin đọc bằng ffmpeg ở luồng nền. Cột sóng: ffmpeg tính sẵn ở luồng nền (nhanh hơn thời gian
bài hát ~150 lần), bắt đầu từ chỗ đang nghe; tua tới chỗ chưa tính thì tính lại từ đó.
"""
import logging
import os
import subprocess
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import ffmpeg_ops as ff

log = logging.getLogger(__name__)
NO_COVER_BG, NO_COVER_ACCENT = "#1d2026", "#e0703a"
COVER_NAMES = ("cover", "folder", "front", "album", "albumart")
GLASS_BG_ALPHA = 120  # độ đậm màu nền trên kính mờ (0-255)
BAR_GAP = 3
FALL = 0.05  # cột hạ xuống từ từ (mỗi khung), lên thì lên ngay


def _font(px, bold=False):
    f = QFont("Segoe UI")
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def cover_colors(image):
    """(màu nền, màu nhấn) phẳng lấy từ ảnh bìa: nền = màu trung bình tối đi; nhấn = màu tươi nổi bật nhất."""
    small = image.scaled(24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    total = [0, 0, 0]
    buckets = {}
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            total[0] += c.red()
            total[1] += c.green()
            total[2] += c.blue()
            h, s, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
            if h >= 0 and s > 0.25 and v > 0.35:
                key = int(h * 12) % 12
                score, best = buckets.get(key, (0.0, None))
                weight = s * v
                if best is None or weight > best[0]:
                    best = (weight, c)
                buckets[key] = (score + weight, best)
    n = small.width() * small.height()
    avg = QColor(*(int(t / n) for t in total))
    h, s, v = avg.hsvHueF(), avg.hsvSaturationF(), avg.valueF()
    bg = QColor.fromHsvF(max(h, 0.0), min(s, 0.55), min(v, 0.2) if v > 0.05 else 0.08)
    if buckets:
        _, (_, color) = max(buckets.values(), key=lambda item: item[0])
        accent = QColor.fromHsvF(max(color.hsvHueF(), 0.0), min(max(color.hsvSaturationF(), 0.45), 0.8), 0.92)
    else:  # ảnh đen trắng
        accent = QColor("#d9dde3")
    return bg, accent


def find_folder_cover(path):
    folder = os.path.dirname(path)
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        base, ext = os.path.splitext(name)
        if ext.lower() in (".jpg", ".jpeg", ".png") and base.lower() in COVER_NAMES:
            return os.path.join(folder, name)
    return None


class _Bridge(QObject):
    info = Signal(str, bytes, str, str, str)  # file, ảnh bìa (PNG/JPG), tên bài, ca sĩ · album, chất lượng


class Spectrum:
    """Độ cao cột sóng tính sẵn: từ khung start_frame trở đi, mỗi khung SPECTRUM_BANDS byte."""

    def __init__(self, ffmpeg, path, start):
        self.start_frame = int(start * ff.SPECTRUM_FPS)
        self.data = bytearray()
        self.done = False
        self._lock = threading.Lock()
        self._proc = None
        self._stop = threading.Event()
        threading.Thread(target=self._run, args=(ffmpeg, path, start), name="spectrum", daemon=True).start()

    def _run(self, ffmpeg, path, start):
        try:
            self._proc = subprocess.Popen(ff.spectrum_cmd(ffmpeg, path, start), stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                          creationflags=ff.CREATE_NO_WINDOW)
            if self._stop.is_set():
                self._proc.kill()
            while not self._stop.is_set():
                chunk = self._proc.stdout.read(ff.SPECTRUM_BANDS * ff.SPECTRUM_FPS)
                if not chunk:
                    break
                with self._lock:
                    self.data += chunk
            self._proc.wait()
        except OSError as e:
            log.warning("Không tính được cột sóng nhạc: %r", e)
        finally:
            self.done = True

    def frames(self):
        return len(self.data) // ff.SPECTRUM_BANDS

    def frame(self, index):
        """Độ cao các cột (0..1) ở khung index (tính từ đầu bài); None nếu chưa có."""
        i = index - self.start_frame
        n = ff.SPECTRUM_BANDS
        with self._lock:
            if i < 0 or (i + 1) * n > len(self.data):
                return None
            return [ff.spectrum_level(b) for b in self.data[i * n:(i + 1) * n]]

    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


class MusicView(QWidget):
    """Vẽ toàn bộ khung nghe nhạc. Không nhận chuột (bấm / bấm đúp / kéo vẫn do lớp phủ bên dưới xử lý)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.hide()
        self.ffmpeg = None
        self.position_fn = None  # -> (giây đang phát, đang tạm dừng)
        self.path = None
        self.title = self.subtitle = self.quality = ""
        self.cover = None
        self.bg, self.accent = QColor(NO_COVER_BG), QColor(NO_COVER_ACCENT)
        self.insets = (0, 0)
        self.glass = False  # giao diện kính mờ: nền chỉ phủ màu ảnh bìa một phần, thấy kính phía sau
        self.spectrum = None
        self.levels = [0.0] * ff.SPECTRUM_BANDS
        self._static = None
        self._bars_rect = QRectF()
        self._last_frame = None
        self._bridge = _Bridge(self)
        self._bridge.info.connect(self._on_info)
        self.timer = QTimer(self, interval=1000 // ff.SPECTRUM_FPS, timeout=self._animate)

    # ---- dữ liệu
    def show_track(self, path, ffmpeg, start=0.0):
        if path == self.path:
            return
        self.clear()
        self.path, self.ffmpeg = path, ffmpeg
        self.title = os.path.splitext(os.path.basename(path))[0]
        self._static = None
        self.show()
        self.lower()  # nằm dưới chữ thông báo / thanh nổi
        if ffmpeg:
            threading.Thread(target=self._load_info, args=(path, ffmpeg), name="music-info", daemon=True).start()
            self.spectrum = Spectrum(ffmpeg, path, start)
        self.timer.start()
        self.update()

    def clear(self):
        if self.spectrum:
            self.spectrum.stop()
        self.spectrum = None
        self.path = None
        self.cover = None
        self.title = self.subtitle = self.quality = ""
        self.bg, self.accent = QColor(NO_COVER_BG), QColor(NO_COVER_ACCENT)
        self.levels = [0.0] * ff.SPECTRUM_BANDS
        self._static = None
        self._last_frame = None
        self.timer.stop()
        self.hide()

    def set_insets(self, top, bottom):
        """Chừa chỗ cho thanh tiêu đề / thanh điều khiển để chữ, cột sóng không nằm dưới chúng."""
        if (top, bottom) != self.insets:
            self.insets = (top, bottom)
            self._static = None
            self.update()

    def set_glass(self, on):
        if on != self.glass:
            self.glass = on
            self.setAttribute(Qt.WA_OpaquePaintEvent, not on)  # nền trong suốt: Qt phải vẽ lại phần phía dưới
            self._static = None
            self.update()

    def _load_info(self, path, ffmpeg):
        data, text = b"", ""
        try:
            proc = subprocess.run(ff.cover_cmd(ffmpeg, path), capture_output=True, timeout=30,
                                  stdin=subprocess.DEVNULL, creationflags=ff.CREATE_NO_WINDOW)
            data, text = proc.stdout, proc.stderr.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("Không đọc được ảnh bìa / thông tin bài: %r", e)
        if not data:
            folder_cover = find_folder_cover(path)
            if folder_cover:
                try:
                    with open(folder_cover, "rb") as f:
                        data = f.read()
                except OSError:
                    pass
        title, subtitle, quality = ff.music_details(text, path)
        self._bridge.info.emit(path, bytes(data), title, subtitle, quality)

    def _on_info(self, path, data, title, subtitle, quality):
        if path != self.path:
            return  # đã chuyển bài khác
        self.title, self.subtitle, self.quality = title, subtitle, quality
        image = QImage.fromData(data) if data else QImage()
        if not image.isNull():
            self.cover = image
            self.bg, self.accent = cover_colors(image)
        log.info("Nghe nhạc: %s | %s | %s | ảnh bìa: %s", title, subtitle, quality, "có" if self.cover else "không")
        self._static = None
        self.update()

    # ---- chuyển động
    def _animate(self):
        if not self.isVisible() or not self.position_fn:
            return
        pos, paused = self.position_fn()
        frame = int((pos or 0.0) * ff.SPECTRUM_FPS)
        sp = self.spectrum
        if sp and self.ffmpeg and (frame < sp.start_frame or frame > sp.start_frame + sp.frames() + 60 * ff.SPECTRUM_FPS):
            sp.stop()  # tua tới chỗ chưa tính (hoặc lùi trước chỗ bắt đầu): tính lại từ đây
            sp = self.spectrum = Spectrum(self.ffmpeg, self.path, pos or 0.0)
        target = sp.frame(frame) if sp else None
        if paused or target is None:
            target = [0.0] * ff.SPECTRUM_BANDS if not paused else self.levels
        if paused and frame == self._last_frame:
            return
        self._last_frame = frame
        self.levels = [t if t > lv else max(t, lv - FALL) for t, lv in zip(target, self.levels)]
        if not self._bars_rect.isEmpty():
            self.update(self._bars_rect.toAlignedRect().adjusted(-2, -2, 2, 2))

    # ---- vẽ
    def resizeEvent(self, event):
        self._static = None
        super().resizeEvent(event)

    def _layout(self):
        """Vị trí các phần theo cỡ khung: khung nhỏ thì bỏ dần cột sóng, dòng chất lượng, dòng ca sĩ, ảnh bìa."""
        top, bottom = self.insets
        area = QRectF(0, top, self.width(), max(0, self.height() - top - bottom))
        h = area.height()
        bars_h = min(110.0, h * 0.14) if h > 330 else 0.0
        show_quality = bool(self.quality) and h > 340
        show_sub = bool(self.subtitle) and h > 290
        title_px = 26 if self.width() > 700 else 22 if self.width() > 420 else 17
        # cửa sổ nhỏ: chỉ ảnh bìa (chữ sẽ nằm dưới thanh điều khiển nổi)
        title_lines = self._title_lines(title_px) if h > 300 else []
        text_h = len(title_lines) * (title_px + 10) + (4 if title_lines else 0) + \
            (24 if show_sub else 0) + (40 if show_quality else 0)
        gap = 26 if h > 330 else 10
        room = h - text_h - bars_h - gap * (3 if bars_h else 2)
        size = min(self.width() * 0.62, room * (0.92 if bars_h else 1.0), 520.0)
        if size < 56:
            size = 0.0
        block = size + (gap if size else 0) + text_h
        y = area.top() + max(gap * 0.5, (h - bars_h - (gap if bars_h else 0) - block) / 2)
        cover_rect = QRectF((self.width() - size) / 2, y, size, size)
        text_top = y + size + (gap if size else 0)
        bars_w = min(self.width() - 80.0, 900.0)
        bars_rect = QRectF((self.width() - bars_w) / 2, area.bottom() - gap * 0.6 - bars_h, bars_w, bars_h) \
            if bars_h else QRectF()
        return cover_rect, text_top, title_px, title_lines, show_sub, show_quality, bars_rect

    def _title_lines(self, px):
        """Tên bài: 1 dòng, dài quá thì xuống tối đa 2 dòng (dòng 2 rút gọn "...")."""
        fm = QFontMetrics(_font(px, True))
        width = self.width() - 40
        if fm.horizontalAdvance(self.title) <= width:
            return [self.title]
        words, first = self.title.split(" "), ""
        while words and fm.horizontalAdvance((first + " " + words[0]).strip()) <= width:
            first = (first + " " + words.pop(0)).strip()
        if not first:  # một từ quá dài
            return [fm.elidedText(self.title, Qt.ElideRight, width)]
        return [first, fm.elidedText(" ".join(words), Qt.ElideRight, width)]

    def _render_static(self):
        ratio = self.devicePixelRatioF()
        pm = QPixmap(int(self.width() * ratio), int(self.height() * ratio))
        pm.setDevicePixelRatio(ratio)
        if self.glass:
            pm.fill(QColor(self.bg.red(), self.bg.green(), self.bg.blue(), GLASS_BG_ALPHA))
        else:
            pm.fill(self.bg)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        cover_rect, y, title_px, title_lines, show_sub, show_quality, self._bars_rect = self._layout()
        if cover_rect.width() > 0:
            if self.cover is not None:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 70))
                p.drawRoundedRect(cover_rect.translated(5, 7), 10, 10)
                path = QPainterPath()
                path.addRoundedRect(cover_rect, 10, 10)
                p.setClipPath(path)
                img = self.cover
                side = min(img.width(), img.height())  # ảnh không vuông: lấy phần vuông ở giữa
                src = QRectF((img.width() - side) / 2, (img.height() - side) / 2, side, side)
                p.drawImage(cover_rect, img, src)
                p.setClipping(False)
            else:
                self._draw_disc(p, cover_rect)
        width = self.width() - 40
        p.setPen(QColor("#f2f2f2"))
        p.setFont(_font(title_px, True))
        for line in title_lines:
            p.drawText(QRectF(20, y, width, title_px + 10), Qt.AlignCenter, line)
            y += title_px + 10
        y += 4 if title_lines else 0
        if show_sub:
            p.setPen(QColor("#b8bec8"))
            p.setFont(_font(15))
            p.drawText(QRectF(20, y, width, 24), Qt.AlignCenter, p.fontMetrics().elidedText(
                self.subtitle, Qt.ElideRight, width))
            y += 24
        if show_quality:
            p.setFont(_font(12, True))
            w = p.fontMetrics().horizontalAdvance(self.quality) + 24
            chip = QRectF((self.width() - w) / 2, y + 10, w, 24)
            p.setPen(QPen(self.accent, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(chip, 12, 12)
            p.setPen(self.accent)
            p.drawText(chip, Qt.AlignCenter, self.quality)
        p.end()
        self._static = pm

    def _draw_disc(self, p, rect):
        c, r = rect.center(), rect.width() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#111316"))
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.NoBrush)
        for k in range(6):
            p.setPen(QPen(QColor("#262a31"), max(1.0, r / 90)))
            rr = r * (0.55 + 0.07 * k)
            p.drawEllipse(c, rr, rr)
        p.setPen(Qt.NoPen)
        p.setBrush(self.accent)
        p.drawEllipse(c, r * 0.34, r * 0.34)
        p.setBrush(QColor("#111316"))
        p.drawEllipse(QPointF(c), r * 0.05, r * 0.05)

    def paintEvent(self, event):
        if self._static is None or self._static.devicePixelRatio() != self.devicePixelRatioF():
            self._render_static()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._static)
        rect = self._bars_rect
        if not rect.isEmpty():
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(self.accent)
            n = len(self.levels)
            w = (rect.width() - BAR_GAP * (n - 1)) / n
            for i, level in enumerate(self.levels):
                hh = max(2.0, rect.height() * level)
                p.drawRoundedRect(QRectF(rect.left() + i * (w + BAR_GAP), rect.bottom() - hh, w, hh), 1.5, 1.5)
        p.end()
