"""Biểu tượng app vẽ bằng code (không cần file ảnh). Chạy `python -m playerzz.icons out.ico` để tạo file .ico."""
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPixmap, QPolygonF


def render(size):
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor("#3d8bfd"))
    grad.setColorAt(1, QColor("#6f42c1"))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    r = size * 0.06
    p.drawRoundedRect(QRectF(r, r, size - 2 * r, size - 2 * r), size * 0.22, size * 0.22)
    p.setBrush(QColor("white"))
    p.drawPolygon(QPolygonF([QPointF(size * 0.38, size * 0.27), QPointF(size * 0.38, size * 0.63),
                             QPointF(size * 0.70, size * 0.45)]))
    p.setBrush(QColor(255, 255, 255, 200))  # thanh tua có đoạn chọn: gợi ý tính năng cắt
    p.drawRoundedRect(QRectF(size * 0.22, size * 0.74, size * 0.56, size * 0.055), size * 0.03, size * 0.03)
    p.setBrush(QColor("#ffbe3c"))
    p.drawRect(QRectF(size * 0.40, size * 0.70, size * 0.035, size * 0.13))
    p.drawRect(QRectF(size * 0.60, size * 0.70, size * 0.035, size * 0.13))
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
