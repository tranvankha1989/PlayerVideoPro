"""Nhật ký (log) để theo dõi app.

%APPDATA%\\PlayerzzVideo\\app.log (giữ 3 file cũ app.log.1..3, mỗi file tối đa 2 MB): khởi động, mở file,
đổi chế độ, cắt / xuất, lỗi, thoát.

KHÔNG bật faulthandler: mpv dùng LuaJIT, LuaJIT ném ngoại lệ Windows nội bộ (đã tự xử lý), faulthandler tưởng
là lỗi chết, ghi dấu vết mọi luồng giữa chừng và làm app sập thật (đã gặp khi thử).
"""
import logging
import os
import platform
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler

from .config import APP_ID, APP_VERSION, config_dir

log = logging.getLogger("playerzz")
_keep = {}  # giữ hàm nhận thông báo Qt khỏi bị thu hồi


def log_path():
    return os.path.join(config_dir(), "app.log")


class RepeatFilter(logging.Filter):
    """Gộp dòng lặp lại liên tục (mpv có thể báo cùng một câu mỗi khung hình): giữ vài dòng đầu,
    sau đó cứ 100 lần ghi 1 dòng kèm số lần lặp."""

    def __init__(self, keep=3, every=100):
        super().__init__()
        self.keep, self.every = keep, every
        self.last, self.count = None, 0
        self.lock = threading.Lock()

    def filter(self, record):
        key = (record.name, record.levelno, record.getMessage())
        with self.lock:
            if key != self.last:
                self.last, self.count = key, 1
                return True
            self.count += 1
            count = self.count
        if count <= self.keep:
            return True
        if count % self.every == 0:
            record.msg, record.args = f"{key[2]} (lặp lại {count} lần)", None
            return True
        return False


def setup():
    os.makedirs(config_dir(), exist_ok=True)
    handler = RotatingFileHandler(log_path(), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(process)d %(threadName)s] %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RepeatFilter())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def describe_start(argv):
    frozen = getattr(sys, "frozen", False)
    from .updater import is_onefile

    kind = ("bản 1 file" if is_onefile() else "bản thư mục") if frozen else "chạy từ mã nguồn"
    log.info("===== %s %s bắt đầu: pid %d, %s (%s), Python %s, Windows %s", APP_ID, APP_VERSION, os.getpid(),
             sys.executable, kind, platform.python_version(), platform.version())
    if argv:
        log.info("Tham số: %s", argv)


def _excepthook(kind, value, tb):
    log.critical("Lỗi không bắt được", exc_info=(kind, value, tb))
    if sys.stderr is not None:  # chạy từ mã nguồn có cửa sổ lệnh: vẫn in ra như cũ
        sys.__excepthook__(kind, value, tb)


def _thread_excepthook(args):
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "?"
    log.critical("Lỗi không bắt được ở luồng %s", name, exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def install_qt_handler():
    """Ghi cảnh báo / lỗi của Qt (mặc định Qt in ra cửa sổ lệnh, bản exe không có nên bị mất)."""
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    qt_log = logging.getLogger("qt")

    def handler(mode, _context, message):
        if mode in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg):
            return
        qt_log.log(logging.WARNING if mode == QtMsgType.QtWarningMsg else logging.ERROR, "%s", message)

    _keep["qt"] = handler
    qInstallMessageHandler(handler)


def thread_stacks():
    """Đang chạy dòng code nào ở từng luồng (để biết app treo ở đâu)."""
    frames = sys._current_frames()
    lines = []
    for t in threading.enumerate():
        lines.append(f"-- luồng {t.name} (daemon={t.daemon})")
        frame = frames.get(t.ident)
        if frame is not None:
            lines += [line.rstrip() for line in traceback.format_stack(frame)]
    return "\n".join(lines)


def exit_watchdog(seconds=15):
    """Gọi khi bắt đầu đóng app: nếu sau `seconds` giây tiến trình vẫn chưa thoát (treo lúc đóng),
    ghi lại các luồng đang chạy rồi buộc thoát, để không còn tiến trình chạy ngầm giữ kênh mở file."""
    def watch():
        time.sleep(seconds)
        log.error("Đóng app bị treo quá %d giây, buộc thoát. Các luồng đang chạy:\n%s", seconds, thread_stacks())
        logging.shutdown()
        os._exit(1)

    threading.Thread(target=watch, name="exit-watchdog", daemon=True).start()
