"""Trình phát dùng libmpv, vẽ hình qua OpenGL vào QOpenGLWidget.

Dùng "render API" của mpv (không nhúng cửa sổ con của mpv) nên mọi thao tác chuột/bàn phím trên
khung video đi qua Qt bình thường: bấm đúp toàn màn hình, kéo cửa sổ nhỏ, lớp nút điều khiển nổi.
"""
import ctypes
import logging
from ctypes import wintypes

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtOpenGLWidgets import QOpenGLWidget

log = logging.getLogger(__name__)

_opengl32 = ctypes.WinDLL("opengl32")
_opengl32.wglGetProcAddress.argtypes = [ctypes.c_char_p]
_opengl32.wglGetProcAddress.restype = ctypes.c_void_p
_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.GetProcAddress.argtypes = [wintypes.HMODULE, ctypes.c_char_p]
_kernel32.GetProcAddress.restype = ctypes.c_void_p
_BAD_WGL = {1, 2, 3, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF}


def gl_proc_address(_ctx, name):
    """Địa chỉ hàm OpenGL: hàm mở rộng qua wglGetProcAddress, hàm gốc 1.1 qua opengl32.dll."""
    addr = _opengl32.wglGetProcAddress(name)
    if not addr or addr in _BAD_WGL:
        addr = _kernel32.GetProcAddress(_opengl32._handle, name)
    return addr or 0


class VideoView(QOpenGLWidget):
    frame_ready = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.player = None
        self.render_ctx = None
        self._proc_fn = None
        self.see_through = False  # kính mờ: không có hình (nghe nhạc, chưa mở file) thì ẩn đi
        self.setMinimumSize(160, 90)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.frame_ready.connect(self.update, Qt.QueuedConnection)

    def attach(self, player):
        """Gọi sau khi tạo mpv.MPV(vo="libmpv"). Render context tạo khi OpenGL sẵn sàng."""
        self.player = player
        if self.isValid():
            self.makeCurrent()
            self._create_context()
            self.doneCurrent()

    def _create_context(self):
        if self.render_ctx is not None or self.player is None:
            return
        import mpv

        self._proc_fn = mpv.MpvGlGetProcAddressFn(gl_proc_address)
        self.render_ctx = mpv.MpvRenderContext(self.player, "opengl",
                                               opengl_init_params={"get_proc_address": self._proc_fn})
        self.render_ctx.update_cb = self._on_update  # gọi từ luồng của mpv

    def _on_update(self):
        self.frame_ready.emit()

    def initializeGL(self):
        # Đổi kiểu cửa sổ (cửa sổ nhỏ không viền) làm Qt tạo lại OpenGL: giải phóng khung vẽ cũ trước
        # khi OpenGL cũ bị hủy, rồi initializeGL được gọi lại và tạo khung vẽ mới.
        self.context().aboutToBeDestroyed.connect(self.release, Qt.DirectConnection)
        try:
            self._create_context()
        except Exception:
            log.exception("Không tạo được khung vẽ OpenGL cho mpv")
        if self.see_through:
            QTimer.singleShot(0, self._apply_see_through)

    def paintGL(self):
        if self.render_ctx is None:
            return
        ratio = self.devicePixelRatioF()
        w, h = int(self.width() * ratio), int(self.height() * ratio)
        try:
            self.render_ctx.render(flip_y=True, opengl_fbo={"w": w, "h": h, "fbo": self.defaultFramebufferObject()})
        except Exception:
            log.exception("Lỗi vẽ khung hình")

    def set_see_through(self, on):
        """Kính mờ: lúc không có hình thì ẩn khung video cho thấy kính phía sau. Qt luôn vẽ khung OpenGL đặc
        (bỏ qua độ trong suốt) nên không thể chỉ vẽ trong suốt. Ẩn không làm mất khung vẽ của mpv."""
        if on != self.see_through:
            self.see_through = on
            self._apply_see_through()

    def _apply_see_through(self):
        # Chỉ ẩn khi mpv đã có khung vẽ: khung chưa tạo (mới mở app, vừa tạo lại cửa sổ) thì để hiện cho Qt tạo,
        # nếu không thì lúc mở video mpv không có chỗ vẽ và tắt luồng hình.
        self.setVisible(not (self.see_through and self.render_ctx is not None))

    def release(self):
        """Phải gọi trước khi hủy mpv: giải phóng render context trong lúc OpenGL còn hiệu lực."""
        if self.render_ctx is None:
            return
        try:
            self.makeCurrent()
            self.render_ctx.free()
            self.doneCurrent()
        except Exception:
            pass
        self.render_ctx = None
        if self.see_through and self.player is not None:  # cửa sổ được tạo lại: hiện để Qt tạo khung vẽ mới
            QTimer.singleShot(0, self._apply_see_through)


def _mpv_log(level, prefix, text):
    text = text.strip()
    if text:  # lỗi nặng của mpv ghi mức cảnh báo cho dễ tìm; cảnh báo thường ghi mức thông tin như cũ
        log.log(logging.WARNING if level in ("fatal", "error") else logging.INFO, "mpv %s %s: %s", level, prefix, text)


class Player(QObject):
    """Bọc mpv.MPV: các lệnh phát cơ bản, đọc trạng thái bằng hàm (gọi từ luồng giao diện)."""

    end_of_file = Signal()

    def __init__(self, view):
        super().__init__()
        import mpv

        self.view = view
        self.mpv = mpv.MPV(
            vo="libmpv", hwdec="auto-safe", keep_open="yes", idle="yes", osc=False,
            input_default_bindings=False, input_vo_keyboard=False, ytdl=False,
            sub_auto="fuzzy", volume_max=150, audio_display="no",
            screenshot_directory="~~desktop/", loglevel="warn",
            log_handler=_mpv_log,
        )
        view.attach(self.mpv)

    # ---- lệnh
    def load(self, path, start=None):
        options = {}
        if start:
            options["start"] = f"{start:.2f}"
        self.mpv.command("loadfile", path, "replace", -1, ",".join(f"{k}={v}" for k, v in options.items()))
        self.mpv.pause = False

    def stop(self):
        self.mpv.command("stop")

    def toggle_pause(self):
        if self.has_file():
            if self.eof():
                self.seek_abs(0)
            self.mpv.pause = not self.mpv.pause

    def set_pause(self, value):
        self.mpv.pause = bool(value)

    def seek_abs(self, seconds):
        if self.has_file():
            self.mpv.command("seek", max(0.0, float(seconds)), "absolute+exact")

    def seek_rel(self, seconds):
        if self.has_file():
            self.mpv.command("seek", float(seconds), "relative+exact")

    def frame_step(self, forward=True):
        if self.has_file():
            self.mpv.command("frame-step" if forward else "frame-back-step")

    def set_volume(self, value):
        self.mpv.volume = max(0, min(150, int(value)))

    def set_mute(self, value):
        self.mpv.mute = bool(value)

    def set_speed(self, value):
        self.mpv.speed = float(value)

    def set_audio_filter(self, af):
        """Bộ lọc âm thanh của mpv (audio_fx.mpv_af); "" = phát nguyên gốc. Trả về False nếu mpv không nhận."""
        try:
            self.mpv._set_property("af", af)
            return True
        except Exception:
            log.exception("mpv không nhận bộ lọc âm thanh: %s", af)
            return False

    def add_subtitle(self, path):
        self.mpv.command("sub-add", path, "select")

    def cycle(self, prop):
        self.mpv.command("cycle", prop)

    def screenshot(self):
        self.mpv.command("screenshot", "video")

    # ---- trạng thái (None khi chưa mở file)
    def _get(self, name, default=None):
        try:
            value = self.mpv._get_property(name)
        except Exception:
            return default
        return default if value is None else value

    def has_file(self):
        return not self._get("idle-active", True)

    def position(self):
        return self._get("time-pos", 0.0)

    def duration(self):
        return self._get("duration", 0.0)

    def paused(self):
        return bool(self._get("pause", True))

    def eof(self):
        return bool(self._get("eof-reached", False))

    def has_video(self):
        """Có hình thật (không tính ảnh bìa MP3)."""
        tracks = self._get("track-list", []) or []
        return any(t.get("type") == "video" and t.get("selected") and not t.get("albumart") for t in tracks)

    def video_aspect(self):
        """Tỉ lệ rộng / cao của hình đang hiện (đã tính xoay hình); None nếu không có hình (nhạc)."""
        w, h = self._get("dwidth", 0), self._get("dheight", 0)
        if not (w and h) or not self.has_video():
            return None
        return round(w / h, 4)

    def tracks(self, kind):
        return [t for t in (self._get("track-list", []) or []) if t.get("type") == kind]

    def select_track(self, kind, track_id):
        prop = {"audio": "aid", "sub": "sid", "video": "vid"}[kind]
        self.mpv._set_property(prop, track_id if track_id is not None else "no")

    def media_title(self):
        return self._get("media-title", "")

    def shutdown(self):
        self.view.player = None  # đang tắt: không tạo lại khung vẽ
        self.view.release()
        try:
            self.mpv.terminate()
        except Exception:
            pass
