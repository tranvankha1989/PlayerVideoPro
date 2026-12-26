"""Khởi động app: cài vào Windows, tải thành phần lần đầu, chỉ chạy một cửa sổ, gỡ cài đặt."""
import ctypes
import json
import logging
import os
import re
import shutil
import sys
import threading
import time

from PySide6.QtCore import QTimer, Qt, Signal, QObject
from PySide6.QtGui import QColor, QPalette
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QVBoxLayout)

from . import components, installer, logs, updater
from .config import APP_ID, APP_NAME, APP_VERSION, Settings

log = logging.getLogger("playerzz")
SERVER_NAME = f"{APP_ID}-{os.environ.get('USERNAME', 'user')}"


def setup_logging(argv):
    logs.setup()
    logs.describe_start(argv)


def positional_files(argv):
    """Các file được truyền vào (mở bằng app, kéo thả lên exe), bỏ qua tham số cài đặt / cập nhật."""
    files, i = [], 0
    while i < len(argv):
        arg = argv[i]
        if arg in updater.VALUE_ARGS:
            i += 2
            continue
        if not arg.startswith("--") and os.path.exists(arg):
            files.append(os.path.abspath(arg))
        i += 1
    return files


def apply_theme(app):
    app.setStyle("Fusion")
    pal = QPalette()
    colors = {
        QPalette.Window: "#1e2127", QPalette.WindowText: "#e6e6e6", QPalette.Base: "#15171b",
        QPalette.AlternateBase: "#22252b", QPalette.Text: "#e6e6e6", QPalette.Button: "#2b2f36",
        QPalette.ButtonText: "#e6e6e6", QPalette.Highlight: "#3d8bfd", QPalette.HighlightedText: "#ffffff",
        QPalette.ToolTipBase: "#2b2f36", QPalette.ToolTipText: "#e6e6e6", QPalette.PlaceholderText: "#8a9099",
        QPalette.Link: "#6ea8fe",
    }
    for role, color in colors.items():
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7079"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7079"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#6b7079"))
    app.setPalette(pal)
    app.setStyleSheet("QPushButton { padding: 4px 10px; } QPushButton:checked { background: #3d5a80; }")


# ------------------------------------------------------------------ chỉ chạy một cửa sổ

def send_to_running(message, wait_reply=True):
    """Gửi lệnh cho cửa sổ đang chạy. True nếu có cửa sổ đang chạy đã nhận."""
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(500):
        return False
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # cho cửa sổ đang chạy được nổi lên trước
    except Exception:
        pass
    socket.write(json.dumps(message).encode("utf-8") + b"\n")
    socket.flush()
    socket.waitForBytesWritten(1000)
    ok = True
    if wait_reply:
        # Tiến trình cũ bị treo / đang thoát vẫn giữ kênh nhưng không trả lời "ok": khi đó mở cửa sổ mới,
        # không gửi file vào chỗ không hiện gì.
        reply = b""
        while b"\n" not in reply and socket.waitForReadyRead(3000):
            reply += bytes(socket.readAll())
        ok = reply.startswith(b"ok")
        if ok:
            log.info("Đã chuyển %d file sang cửa sổ đang chạy", len(message.get("files", [])))
        else:
            log.warning("Có tiến trình khác giữ kênh nhưng không trả lời (treo hoặc đang thoát): mở cửa sổ mới")
    socket.disconnectFromServer()
    return ok


_primary_mutex = None  # giữ suốt đời tiến trình: Windows tự trả khi tiến trình thoát


def become_primary():
    """Giành quyền mở cửa sổ (mutex có tên). Chọn nhiều file trong Explorer thì Windows chạy mỗi file một
    tiến trình CÙNG LÚC: trước đây cái nào cũng chưa thấy cửa sổ nào nên mỗi cái mở một cửa sổ (đã gặp 26/12)."""
    global _primary_mutex
    if _primary_mutex:
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, f"Local\\{SERVER_NAME}-window")
    if not handle:
        return True  # không tạo được mutex: cứ mở như trước
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS: tiến trình khác đang / sắp mở cửa sổ
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return False
    _primary_mutex = handle
    return True


def hand_over(files, launched, timeout=20.0):
    """True nếu đã đưa file sang cửa sổ đang chạy (tiến trình này thoát). False: tiến trình này mở cửa sổ.
    Tiến trình khác đang khởi động cửa sổ thì chờ nó sẵn sàng (vài giây) rồi gửi file sang."""
    deadline = time.monotonic() + timeout
    while True:
        if send_to_running({"files": files, "launched": launched}):
            return True
        if become_primary():
            return False
        if time.monotonic() >= deadline:
            log.warning("Chờ cửa sổ đang khởi động quá %d giây: mở cửa sổ mới", timeout)
            return False
        time.sleep(0.2)


def natural_key(path):
    """Sắp xếp như Explorer: "Bai 2" trước "Bai 10"."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", os.path.normcase(path))]


class OpenBatcher:
    """Gom file của các lần mở gần như cùng lúc (chọn nhiều file rồi Enter / Mở bằng) thành một lượt:
    phát file đầu tiên (theo thứ tự tên), các file sau chờ trong danh sách phát."""
    BURST = 3.0  # các lần mở bắt đầu cách nhau dưới 3 giây: cùng một lượt chọn
    DELAY = 600  # ms chờ thêm file sau lần nhận cuối

    def __init__(self, window):
        self.window = window
        self.pending = []
        self.burst_at = None
        self.flushed = False
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.setInterval(self.DELAY)
        self.timer.timeout.connect(self.flush)

    def add(self, files, launched=None):
        if not files:
            return
        launched = time.time() if launched is None else launched
        same = self.burst_at is not None and abs(launched - self.burst_at) <= self.BURST
        if same and self.flushed:  # đến trễ của lượt đã phát: chỉ thêm vào danh sách
            self.window.add_and_play(sorted(files, key=natural_key), play=False)
            return
        if not same:
            if self.pending:
                self.flush()
            self.burst_at, self.flushed = launched, False
        self.pending += files
        self.timer.start()

    def flush(self):
        self.timer.stop()
        files, self.pending = sorted(self.pending, key=natural_key), []
        self.flushed = True
        if files:
            log.info("Mở %d file: phát file đầu, %d file chờ trong danh sách", len(files), len(files) - 1)
            self.window.add_and_play(files)


def start_server(window, batcher):
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer(window)

    def on_connection():
        sock = server.nextPendingConnection()

        def on_ready():
            if not sock.canReadLine():
                return
            try:
                message = json.loads(bytes(sock.readLine()).decode("utf-8"))
            except ValueError:
                return
            if message.get("quit"):
                log.info("Nhận lệnh thoát từ tiến trình khác")
                window.close()
                QApplication.instance().quit()
                return
            if not window.isVisible():  # cửa sổ đã đóng, app đang thoát: không nhận (không trả lời "ok")
                log.warning("Nhận lệnh mở file lúc cửa sổ đã đóng: bỏ qua")
                return
            files = [f for f in message.get("files", []) if os.path.exists(f)]
            log.info("Lần mở mới gửi sang %d file", len(files))
            launched = message.get("launched")
            batcher.add(files, launched if isinstance(launched, (int, float)) else None)
            if window.isMinimized():
                window.showNormal()
            window.raise_()
            window.activateWindow()
            sock.write(b"ok\n")
            sock.flush()

        sock.readyRead.connect(on_ready)

    server.newConnection.connect(on_connection)
    if not server.listen(SERVER_NAME):
        log.warning("Không mở được kênh nhận file (%s): %s", SERVER_NAME, server.errorString())
    return server


# ------------------------------------------------------------------ cài vào Windows

class InstallDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Cài {APP_NAME} {APP_VERSION}")
        self.setMinimumWidth(520)
        self.choice = None
        self.folder = QLineEdit(installer.default_install_dir())
        browse = QPushButton("Chọn...")
        browse.clicked.connect(self._browse)
        self.desktop = QCheckBox("Tạo lối tắt ngoài Desktop")
        self.desktop.setChecked(True)
        install = QPushButton("Cài đặt")
        install.setDefault(True)
        portable = QPushButton("Chạy không cài")
        cancel = QPushButton("Hủy")
        install.clicked.connect(self._install)
        portable.clicked.connect(lambda: self._done(("portable",)))
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for b in (install, portable, cancel):
            buttons.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Cài app vào máy để mở từ Start Menu, tự cập nhật và hiện trong mục \"Mở bằng\" "
                             "của file video / nhạc."))
        lay.addWidget(QLabel("Thư mục cài đặt:"))
        lay.addLayout(row)
        lay.addWidget(self.desktop)
        lay.addLayout(buttons)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục cài đặt", self.folder.text())
        if folder:
            self.folder.setText(installer.normalize_install_dir(folder))

    def _install(self):
        self._done(("install", installer.normalize_install_dir(self.folder.text()), self.desktop.isChecked()))

    def _done(self, choice):
        self.choice = choice
        self.accept()


def own_pids():
    return ",".join(map(str, updater.own_pids()))


def launch_installed(target, args, files):
    extra = ["--installed"]
    if args.get("updated"):
        extra += ["--updated", args["updated"]]
    if args.get("cleanup"):
        extra += ["--cleanup", args["cleanup"]]
    updater.launch([target, *extra, "--wait-pid", own_pids(), *files])


def maybe_install(args, settings, files):
    """Bản exe chưa cài: cài rồi chuyển sang bản đã cài. True = tiến trình này thoát."""
    if not getattr(sys, "frozen", False) or args.get("portable") or installer.is_installed_copy():
        return False
    existing = installer.installed_exe()
    try:
        if existing and os.path.exists(existing):
            if installer.version_tuple(APP_VERSION) > installer.version_tuple(installer.installed_version()):
                target = installer.install_to(os.path.dirname(existing), desktop=False)
            else:
                target = existing
        elif "install-to" in args:
            target = installer.install_to(installer.normalize_install_dir(args["install-to"]),
                                          desktop=not args.get("no-desktop"))
        else:
            if settings["run_without_install"]:
                return False
            dialog = InstallDialog()
            if not dialog.exec() or not dialog.choice:
                return True
            if dialog.choice[0] == "portable":
                settings.update(run_without_install=True)
                settings.save()
                return False
            _, folder, desktop = dialog.choice
            target = installer.install_to(folder, desktop=desktop)
    except installer.InstallCancelled:
        QMessageBox.information(None, APP_NAME, "Chưa cài được vì chưa cấp quyền quản trị. App sẽ chạy tạm không cài.")
        return False
    except OSError as e:
        log.warning("Cài đặt thất bại: %r", e)
        QMessageBox.warning(None, APP_NAME, f"Cài đặt thất bại: {e}\nApp sẽ chạy tạm không cài.")
        return False
    launch_installed(target, args, files)
    return True


def uninstall(quiet=False):
    exe = installer.installed_exe() or sys.executable
    folder = os.path.dirname(exe)
    if not quiet and QMessageBox.question(None, f"Gỡ {APP_NAME}", f"Gỡ {APP_NAME} khỏi máy?") != QMessageBox.Yes:
        return
    send_to_running({"quit": True}, wait_reply=False)
    installer.remove_shortcuts(exe)
    installer.unregister()
    base = os.environ.get("LOCALAPPDATA") or ""
    if base:
        shutil.rmtree(os.path.join(base, APP_ID), ignore_errors=True)  # thành phần đã tải, bản cập nhật
    installer.remove_files_later(folder)
    if not quiet:
        QMessageBox.information(None, APP_NAME, f"Đã gỡ {APP_NAME}.")


# ------------------------------------------------------------------ tải thành phần lần đầu

class _Bridge(QObject):
    progress = Signal(int, int)
    finished = Signal(str, str)


class ComponentsDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}: chuẩn bị lần đầu")
        self.setMinimumWidth(460)
        self.folder = None
        self._cancel = threading.Event()
        self.label = QLabel("Đang tải bộ phát video và bộ cắt / chuyển MP3 (khoảng 100 MB, chỉ tải 1 lần)...")
        self.label.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.retry = QPushButton("Thử lại")
        self.retry.hide()
        self.retry.clicked.connect(self.start)
        cancel = QPushButton("Hủy")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.retry)
        row.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addWidget(self.label)
        lay.addWidget(self.bar)
        lay.addLayout(row)
        self.bridge = _Bridge(self)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.finished.connect(self._on_finished)
        QTimer.singleShot(0, self.start)

    def start(self):
        self.retry.hide()
        self._cancel.clear()

        def work():
            try:
                folder = components.download(lambda got, total: self.bridge.progress.emit(got, total),
                                             self._cancel.is_set)
                self.bridge.finished.emit(folder, "")
            except Exception as e:
                log.warning("Tải thành phần lỗi: %r", e)
                self.bridge.finished.emit("", str(e) if isinstance(e, components.ComponentsError)
                                          else "Không kết nối được mạng hoặc máy chủ tải.")

        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, got, total):
        if total:
            self.bar.setValue(int(got * 1000 / total))
            self.label.setText(f"Đang tải bộ phát video và bộ cắt / chuyển MP3: "
                               f"{got / 1e6:.0f} / {total / 1e6:.0f} MB (chỉ tải 1 lần)")

    def _on_finished(self, folder, error):
        if folder:
            self.folder = folder
            self.accept()
        elif not self._cancel.is_set():
            self.label.setText(f"Chưa tải được: {error}")
            self.retry.show()

    def reject(self):
        self._cancel.set()
        super().reject()


def ensure_components():
    folder = components.find_dir()
    if folder:
        return folder
    dialog = ComponentsDialog()
    return dialog.folder if dialog.exec() else None


# ------------------------------------------------------------------ main

def main():
    launched = time.time()
    argv = sys.argv[1:]
    args = updater.parse_args(argv)
    if "copy-to" in args:  # tiến trình phụ có quyền quản trị: chỉ chép file exe rồi thoát
        sys.exit(0 if updater.copy_self_to(args["copy-to"]) else 1)
    setup_logging(argv)
    if "install-update" in args:
        try:
            if not updater.install_update(args["install-update"], args.get("wait-pid", [])):
                log.warning("Chưa cài được bản cập nhật, đã mở lại bản cũ")
        except Exception as e:
            log.warning("Cài bản cập nhật thất bại: %r", e)
        return
    files = positional_files(argv)

    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    logs.install_qt_handler()
    from .icons import app_icon

    app.setWindowIcon(app_icon())
    apply_theme(app)

    if args.get("uninstall"):
        uninstall(quiet=bool(args.get("quiet")))
        return
    if args.get("wait-pid"):
        updater.wait_for_pids(args["wait-pid"], timeout=15)
    if "cleanup" in args:
        threading.Thread(target=updater.cleanup, args=(args["cleanup"],), daemon=True).start()

    if hand_over(files, launched):
        return  # đã có cửa sổ đang chạy: đưa file sang đó
    settings = Settings()
    if maybe_install(args, settings, files):
        return
    if installer.is_installed_copy():
        try:
            installer.repair()
        except OSError:
            pass

    folder = ensure_components()
    if not folder:
        return
    components.activate(folder)
    try:
        from .main_window import MainWindow
        from .video import Player

        window = MainWindow(settings, Player)
    except Exception as e:
        log.exception("Không khởi động được trình phát")
        QMessageBox.critical(None, APP_NAME, f"Không khởi động được trình phát video:\n{e}")
        return
    window.closing.connect(logs.exit_watchdog)  # đóng bị treo thì buộc thoát, không để chạy ngầm
    window.show()
    batcher = OpenBatcher(window)
    window._server = start_server(window, batcher)  # sau khi cửa sổ hiện; giữ tham chiếu để máy chủ không bị thu hồi
    batcher.add(files, launched)  # các tiến trình mở cùng lượt đang chờ sẽ gửi file sang ngay sau đây
    if args.get("updated"):
        QTimer.singleShot(800, lambda: window.overlay.toast.show_text(f"Đã cập nhật lên bản {args['updated']}", 4000))
    if updater.can_self_update():
        QTimer.singleShot(5000, window.check_updates)
    log.info("%s %s khởi động xong", APP_NAME, APP_VERSION)
    code = app.exec()
    log.info("Đã thoát app (mã %s)", code)
    logging.shutdown()
    # Thoát ngay, không chờ luồng nền / dọn dẹp của Python: lúc đóng cửa sổ đã lưu cài đặt và tắt mpv.
    os._exit(code)
