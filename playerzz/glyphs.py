"""Biểu tượng nút điều khiển (vẽ đơn sắc bằng code, kiểu media player; không dùng emoji).

Vẽ trên lưới 24 x 24 rồi phóng theo cỡ nút. glyph_icon("play") trả về QIcon nhiều cỡ (rõ nét cả màn hình 4K).
"""
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

NORMAL = "#e8eaed"
ACCENT = "#ffc43d"


def _poly(*pts):
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _draw(p, kind, color):
    c = QColor(color)
    fill = Qt.NoPen
    line = QPen(c, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(fill)
    p.setBrush(c)
    if kind == "play":
        path = QPainterPath()
        path.addPolygon(_poly((7, 4.5), (7, 19.5), (19.5, 12)))
        path.closeSubpath()
        p.setPen(QPen(c, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    elif kind == "pause":
        p.drawRoundedRect(QRectF(6, 4.5, 4, 15), 1, 1)
        p.drawRoundedRect(QRectF(14, 4.5, 4, 15), 1, 1)
    elif kind == "stop":
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 1.5, 1.5)
    elif kind == "prev":
        p.drawRoundedRect(QRectF(5, 5.5, 2.4, 13), 1, 1)
        p.drawPolygon(_poly((19, 5.5), (19, 18.5), (8.5, 12)))
    elif kind == "next":
        p.drawRoundedRect(QRectF(16.6, 5.5, 2.4, 13), 1, 1)
        p.drawPolygon(_poly((5, 5.5), (5, 18.5), (15.5, 12)))
    elif kind in ("volume", "mute"):
        p.drawPolygon(_poly((3.5, 9), (7.5, 9), (12.5, 4.5), (12.5, 19.5), (7.5, 15), (3.5, 15)))
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        if kind == "volume":
            p.drawArc(QRectF(9.5, 8, 8, 8), -60 * 16, 120 * 16)
            p.drawArc(QRectF(8, 4.5, 13, 15), -60 * 16, 120 * 16)
        else:
            p.drawLine(QPointF(15.5, 9), QPointF(21, 15))
            p.drawLine(QPointF(21, 9), QPointF(15.5, 15))
    elif kind in ("pin", "pin_on"):
        if kind == "pin_on":
            c2 = QColor(ACCENT)
            p.setBrush(c2)
            line = QPen(c2, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.save()
        p.translate(12, 12)
        p.rotate(45)
        p.translate(-12, -12)
        p.drawRoundedRect(QRectF(8.5, 3, 7, 2.4), 1, 1)
        p.drawPolygon(_poly((9.6, 5), (14.4, 5), (15.4, 12.5), (8.6, 12.5)))
        p.drawRoundedRect(QRectF(6.5, 12.2, 11, 2.2), 1, 1)
        p.setPen(line)
        p.drawLine(QPointF(12, 14.5), QPointF(12, 21))
        p.restore()
    elif kind == "mini":
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 2, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(12, 11.5, 7, 5.5), 1, 1)
    elif kind == "playlist":
        p.setPen(line)
        for y in (6.5, 12, 17.5):
            p.drawLine(QPointF(9, y), QPointF(20, y))
        p.setPen(Qt.NoPen)
        for y in (6.5, 12, 17.5):
            p.drawEllipse(QPointF(5, y), 1.4, 1.4)
    elif kind in ("fullscreen", "exit_fullscreen"):
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        corners = (((4, 9), (4, 4), (9, 4)), ((15, 4), (20, 4), (20, 9)),
                   ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15)))
        if kind == "exit_fullscreen":
            corners = (((4, 9), (9, 9), (9, 4)), ((15, 4), (15, 9), (20, 9)),
                       ((20, 15), (15, 15), (15, 20)), ((9, 20), (9, 15), (4, 15)))
        for a, b, d in corners:
            path = QPainterPath(QPointF(*a))
            path.lineTo(QPointF(*b))
            path.lineTo(QPointF(*d))
            p.drawPath(path)
    elif kind == "edit":  # cây kéo
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawEllipse(QPointF(6.5, 17.5), 3, 3)
        p.drawEllipse(QPointF(17.5, 17.5), 3, 3)
        p.drawLine(QPointF(8.6, 15.3), QPointF(18.5, 3.5))
        p.drawLine(QPointF(15.4, 15.3), QPointF(5.5, 3.5))
    elif kind == "mark_in":
        p.setPen(line)
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(_poly((11, 4), (6, 4), (6, 20), (11, 20)))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPolygon(_poly((11, 8), (11, 16), (18, 12)))
    elif kind == "mark_out":
        p.setPen(line)
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(_poly((13, 4), (18, 4), (18, 20), (13, 20)))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPolygon(_poly((13, 8), (13, 16), (6, 12)))
    elif kind == "loop":
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawArc(QRectF(4, 5, 16, 14), 30 * 16, 300 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPolygon(_poly((17, 2.5), (21.5, 7.5), (15, 9)))
    elif kind == "play_range":  # phát đoạn đã chọn
        p.setPen(line)
        p.drawLine(QPointF(4, 5), QPointF(4, 19))
        p.drawLine(QPointF(20, 5), QPointF(20, 19))
        p.setPen(Qt.NoPen)
        p.drawPolygon(_poly((8.5, 7), (8.5, 17), (16.5, 12)))
    elif kind == "through":  # bấm xuyên: mũi tên chuột + đường đứt
        p.drawPolygon(_poly((5, 3), (5, 17), (8.5, 13.5), (11, 19), (13, 18), (10.5, 12.5), (15, 12.5)))
        p.setPen(QPen(c, 1.6, Qt.DashLine, Qt.RoundCap))
        p.drawLine(QPointF(14, 21), QPointF(21, 21))
    elif kind in ("equalizer", "equalizer_on"):  # bộ chỉnh âm: 3 thanh trượt dọc; đang bật kiểu âm thanh: màu nhấn
        if kind == "equalizer_on":
            c = QColor(ACCENT)
            line = QPen(c, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(line)
        for x in (6, 12, 18):
            p.drawLine(QPointF(x, 4), QPointF(x, 20))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        for x, y in ((6, 14.5), (12, 8), (18, 12.5)):
            p.drawRoundedRect(QRectF(x - 3, y - 2, 6, 4), 1.5, 1.5)
    elif kind == "opacity":
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawEllipse(QPointF(12, 12), 8, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        path = QPainterPath()
        path.moveTo(12, 4)
        path.arcTo(QRectF(4, 4, 16, 16), 90, 180)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "open":
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawPolyline(_poly((3, 18), (3, 6), (9, 6), (11, 8.5), (19, 8.5), (19, 11)))
        p.drawPolygon(_poly((3, 18), (6.5, 11), (21.5, 11), (18, 18)))
    elif kind == "add":
        p.setPen(line)
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif kind == "remove":
        p.setPen(line)
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif kind == "trash":
        p.setBrush(Qt.NoBrush)
        p.setPen(line)
        p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
        p.drawPolyline(_poly((9, 6.5), (9, 4), (15, 4), (15, 6.5)))
        p.drawPolygon(_poly((6, 6.5), (7.2, 20), (16.8, 20), (18, 6.5)))
    elif kind == "close":
        p.setPen(QPen(c, 1.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, 7), QPointF(17, 17))
        p.drawLine(QPointF(17, 7), QPointF(7, 17))
    elif kind == "minimize":
        p.setPen(QPen(c, 1.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, 12), QPointF(17, 12))
    elif kind == "maximize":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 1.4))
        p.drawRect(QRectF(7, 7, 10, 10))
    elif kind == "restore":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 1.4))
        p.drawRect(QRectF(6.5, 9, 8.5, 8.5))
        p.drawPolyline(_poly((9, 9), (9, 6.5), (17.5, 6.5), (17.5, 15), (15, 15)))
    elif kind == "music":
        p.drawEllipse(QPointF(7.5, 17.5), 3, 2.4)
        p.drawEllipse(QPointF(17, 15.5), 3, 2.4)
        p.setPen(line)
        p.drawLine(QPointF(10.2, 17.5), QPointF(10.2, 5.5))
        p.drawLine(QPointF(19.7, 15.5), QPointF(19.7, 3.5))
        p.drawLine(QPointF(10.2, 5.5), QPointF(19.7, 3.5))
    else:
        raise ValueError(kind)


def glyph_image(kind, size, color=NORMAL):
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 24.0, size / 24.0)
    _draw(p, kind, color)
    p.end()
    return img


@lru_cache(maxsize=None)
def glyph_icon(kind, color=NORMAL):
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64):
        icon.addPixmap(QPixmap.fromImage(glyph_image(kind, size, color)), QIcon.Normal)
        icon.addPixmap(QPixmap.fromImage(glyph_image(kind, size, "#6b7079")), QIcon.Disabled)
    return icon


KINDS = ("play", "pause", "stop", "prev", "next", "volume", "mute", "pin", "pin_on", "mini", "playlist",
         "fullscreen", "exit_fullscreen", "edit", "mark_in", "mark_out", "loop", "play_range", "through", "opacity",
         "open", "add", "remove", "trash", "close", "minimize", "maximize", "restore", "music", "equalizer",
         "equalizer_on")
