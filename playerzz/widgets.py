"""Các khung giao diện nhỏ: thanh tua có đánh dấu đoạn cắt, thông báo nổi."""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QLabel, QToolTip, QWidget

from .ffmpeg_ops import fmt_time

ACCENT = QColor("#3d8bfd")
TRACK = QColor("#3a3f47")
SELECTION = QColor(255, 190, 60, 110)
MARK = QColor("#ffbe3c")


class SeekBar(QWidget):
    """Thanh tua: kéo / bấm để tua, hiện đoạn đã chọn [A, B] để cắt, di chuột hiện thời điểm."""

    seek_requested = Signal(float)  # giây

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.position = 0.0
        self.mark_a = None
        self.mark_b = None
        self._dragging = False
        self.setMinimumHeight(22)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_duration(self, value):
        self.duration = max(0.0, float(value or 0))
        self.update()

    def set_position(self, value):
        if not self._dragging:
            self.position = max(0.0, float(value or 0))
            self.update()

    def set_marks(self, a, b):
        self.mark_a, self.mark_b = a, b
        self.update()

    def _x_of(self, seconds):
        margin = 7
        width = max(1, self.width() - 2 * margin)
        return margin + width * (seconds / self.duration if self.duration else 0)

    def _seconds_at(self, x):
        margin = 7
        width = max(1, self.width() - 2 * margin)
        ratio = min(1.0, max(0.0, (x - margin) / width))
        return ratio * self.duration

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        cy = h / 2
        left, right = self._x_of(0), self._x_of(self.duration) if self.duration else self.width() - 7
        p.setPen(Qt.NoPen)
        p.setBrush(TRACK)
        p.drawRoundedRect(QRectF(left, cy - 2.5, right - left, 5), 2.5, 2.5)
        if self.duration:
            if self.mark_a is not None or self.mark_b is not None:
                a = self.mark_a if self.mark_a is not None else 0.0
                b = self.mark_b if self.mark_b is not None else self.duration
                p.setBrush(SELECTION)
                p.drawRect(QRectF(self._x_of(a), cy - 7, max(1.0, self._x_of(b) - self._x_of(a)), 14))
            px = self._x_of(self.position)
            p.setBrush(ACCENT)
            p.drawRoundedRect(QRectF(left, cy - 2.5, px - left, 5), 2.5, 2.5)
            for mark in (self.mark_a, self.mark_b):
                if mark is not None:
                    x = self._x_of(mark)
                    p.setBrush(MARK)
                    p.drawRect(QRectF(x - 1, cy - 9, 2, 18))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(px, cy), 6, 6)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.duration:
            self._dragging = True
            self.position = self._seconds_at(event.position().x())
            self.update()
            self.seek_requested.emit(self.position)

    def mouseMoveEvent(self, event):
        if self.duration:
            seconds = self._seconds_at(event.position().x())
            QToolTip.showText(event.globalPosition().toPoint(), fmt_time(seconds), self)
            if self._dragging:
                self.position = seconds
                self.update()
                self.seek_requested.emit(seconds)

    def mouseReleaseEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.seek_requested.emit(self._seconds_at(event.position().x()))


class Toast(QLabel):
    """Chữ thông báo ngắn hiện ở góc trên khung video rồi tự ẩn."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet("background: rgba(0,0,0,170); color: white; padding: 6px 12px;"
                           "border-radius: 6px; font-size: 14px;")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)

    def show_text(self, text, ms=1500):
        self.setText(text)
        self.adjustSize()
        self.move(14, 46)  # dưới thanh tiêu đề
        self.raise_()
        self.show()
        self._timer.start(ms)

