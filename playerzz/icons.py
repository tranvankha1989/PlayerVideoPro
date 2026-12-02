"""Biểu tượng app vẽ bằng code (không cần file ảnh). Chạy `python -m playerzz.icons out.ico` để tạo file .ico."""
import math
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPixmap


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


DARK, AMBER, CREAM, RIM = QColor("#23272f"), QColor("#f5a524"), QColor("#fff6e0"), QColor("#d9d4c7")


def render(size):
    """Mẫu "Bảng clap" (người dùng chọn 02/12, thay mẫu A): màu phẳng, thân tối có viền sáng để
    không chìm trên thanh tác vụ tối, 2 thanh sọc kem, nút phát vàng cam."""
    s = size
    image = QImage(s, s, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    rim = max(1.0, s * 0.03)
    body = QRectF(s * 0.1, s * 0.4, s * 0.8, s * 0.5)
    corner = s * 0.06
    p.setBrush(RIM)
    p.drawRoundedRect(body.adjusted(-rim, -rim, rim, rim), corner + rim, corner + rim)
    p.setBrush(DARK)
    p.drawRoundedRect(body, corner, corner)
    _striped_bar(p, s, QRectF(s * 0.1, s * 0.27, s * 0.8, s * 0.13), 0)  # thanh dưới, nằm yên
    _striped_bar(p, s, QRectF(s * 0.1, s * 0.1, s * 0.8, s * 0.13), -14)  # thanh trên, mở lên
    p.setBrush(AMBER)
    p.drawPath(_rounded_triangle(s * 0.51, s * 0.65, s * 0.26, s * 0.025))
    p.end()
    return image


def _striped_bar(p, s, rect, angle):
    """Thanh sọc chéo của bảng clap, xoay quanh góc dưới trái."""
    p.save()
    p.translate(rect.left(), rect.bottom())
    p.rotate(angle)
    p.translate(-rect.left(), -rect.bottom())
    clip = QPainterPath()
    clip.addRoundedRect(rect, s * 0.03, s * 0.03)
    p.setClipPath(clip)
    p.fillRect(rect, DARK)
    step = rect.width() / 4
    for i in range(-1, 5):
        x = rect.left() + i * step
        stripe = QPainterPath()
        stripe.moveTo(x, rect.bottom())
        stripe.lineTo(x + step * 0.5, rect.bottom())
        stripe.lineTo(x + step, rect.top())
        stripe.lineTo(x + step * 0.5, rect.top())
        stripe.closeSubpath()
        p.fillPath(stripe, CREAM)
    p.restore()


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
