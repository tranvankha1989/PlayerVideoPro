"""Biểu tượng app vẽ bằng code (không cần file ảnh). Chạy `python -m playerzz.icons out.ico` để tạo file .ico."""
import math
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap


def _rounded_triangle(cx, cy, size, radius):
    """Tam giác nút phát có góc bo tròn."""
    pts = [QPointF(cx - size * 0.36, cy - size / 2), QPointF(cx - size * 0.36, cy + size / 2),
           QPointF(cx + size * 0.54, cy)]
    path = QPainterPath()
    for i in range(3):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % 3]
        v1, v2 = a - b, c - b
        l1, l2 = math.hypot(v1.x(), v1.y()), math.hypot(v2.x(), v2.y())
        p1, p2 = b + v1 * (radius / l1), b + v2 * (radius / l2)
        path.moveTo(p1) if i == 0 else path.lineTo(p1)
        path.quadTo(b, p2)
    path.closeSubpath()
    return path


def render(size):
    """Mẫu A (người dùng chọn 02/12): nền xanh tím bo góc, nút phát trắng, thanh tua có đoạn cắt màu vàng."""
    s = size
    image = QImage(s, s, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    r = s * 0.05
    rect = QRectF(r, r, s - 2 * r, s - 2 * r)
    corner = s * 0.23
    p.setBrush(QColor(0, 0, 0, 60))  # bóng đổ nhẹ
    p.drawRoundedRect(rect.translated(0, s * 0.015), corner, corner)
    grad = QLinearGradient(0, r, 0, s - r)
    grad.setColorAt(0, QColor("#4f8dff"))
    grad.setColorAt(1, QColor("#6a3fd1"))
    p.setBrush(grad)
    p.drawRoundedRect(rect, corner, corner)
    shine = QLinearGradient(0, r, 0, s * 0.55)  # ánh sáng phía trên
    shine.setColorAt(0, QColor(255, 255, 255, 55))
    shine.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(shine)
    p.drawRoundedRect(rect, corner, corner)
    p.setBrush(QColor("white"))
    p.drawPath(_rounded_triangle(s * 0.5, s * 0.42, s * 0.36, s * 0.04))
    y = s * 0.74
    p.setBrush(QColor(255, 255, 255, 110))
    p.drawRoundedRect(QRectF(s * 0.2, y, s * 0.6, s * 0.06), s * 0.03, s * 0.03)
    p.setBrush(QColor("#ffc43d"))
    p.drawRoundedRect(QRectF(s * 0.38, y, s * 0.24, s * 0.06), s * 0.03, s * 0.03)
    for x in (0.37, 0.61):
        p.drawRoundedRect(QRectF(s * x, y - s * 0.045, s * 0.025, s * 0.15), s * 0.01, s * 0.01)
    p.end()
    return image


def app_icon():
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(render(s)))
    return icon


def save_ico(path):
    from io import BytesIO

    from PIL import Image
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    render(256).save(buf, "PNG")
    img = Image.open(BytesIO(bytes(buf.data())))
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    from PySide6.QtGui import QGuiApplication

    _app = QGuiApplication(sys.argv[:1])
    save_ico(sys.argv[1] if len(sys.argv) > 1 else "icon.ico")
