"""Giao diện tự cập nhật: kiểm tra bản mới ở luồng nền, hộp "Có bản mới", tải và cài."""
import logging
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QTextEdit, QVBoxLayout)

from . import updater
from .config import APP_NAME, APP_VERSION

log = logging.getLogger(__name__)
CHECK_EVERY = 12 * 3600  # giây


class _Bridge(QObject):
    found = Signal(object, bool, str)  # release (hoặc None), manual, lỗi
    progress = Signal(float)
    downloaded = Signal(str, str)  # đường dẫn file mới, lỗi


def check_in_background(window, manual=False):
    settings = window.settings
    if not manual and time.time() - float(settings["last_update_check"] or 0) < CHECK_EVERY:
        return
    bridge = _Bridge(window)

    def on_found(release, is_manual, error):
        if release:
            window.set_update_available(release)
            if is_manual:
                window.show_update_dialog()
        elif is_manual:
            if error:
                QMessageBox.warning(window, "Kiểm tra cập nhật", f"Chưa kiểm tra được: {error}")
            else:
                QMessageBox.information(window, "Kiểm tra cập nhật", f"Bạn đang dùng bản mới nhất ({APP_VERSION}).")

    bridge.found.connect(on_found)

    def work():
        try:
            release = updater.check()
            settings.update(last_update_check=time.time())
            bridge.found.emit(release, manual, "")
        except Exception as e:
            log.info("Kiểm tra cập nhật lỗi: %r", e)
            bridge.found.emit(None, manual, str(e))

    threading.Thread(target=work, daemon=True).start()


class UpdateDialog(QDialog):
    def __init__(self, release, window):
        super().__init__(window)
        self.release, self.window_ = release, window
        self.setWindowTitle("Có bản mới")
        self.setMinimumSize(460, 320)
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(updater.whats_new(release.notes))
        self.info = QLabel(f"Bản mới {release.version} (bạn đang dùng {APP_VERSION}).")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.ok = QPushButton("Cập nhật ngay")
        later = QPushButton("Để sau")
        self.ok.clicked.connect(self.start)
        later.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.ok)
        row.addWidget(later)
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addWidget(QLabel("Có gì mới:"))
        lay.addWidget(notes, 1)
        lay.addWidget(self.bar)
        lay.addLayout(row)
        self.bridge = _Bridge(self)
        self.bridge.progress.connect(lambda f: self.bar.setValue(int(f * 1000)))
        self.bridge.downloaded.connect(self._installed)

    def start(self):
        if not updater.can_self_update():
            QMessageBox.information(self, APP_NAME, "Bản chạy từ mã nguồn không tự cập nhật. "
                                    f"Tải bản mới tại:\n{self.release.page_url}")
            return
        self.ok.setEnabled(False)
        self.bar.show()
        self.info.setText("Đang tải bản mới...")
        exe = sys.executable

        def work():
            try:
                path = updater.download(self.release, updater.download_path(exe), self.bridge.progress.emit)
                self.bridge.downloaded.emit(path, "")
            except Exception as e:
                log.info("Tải bản cập nhật lỗi: %r", e)
                self.bridge.downloaded.emit("", str(e))

        threading.Thread(target=work, daemon=True).start()

    def _installed(self, path, error):
        if error:
            self.info.setText(f"Chưa cập nhật được: {error}")
            self.ok.setEnabled(True)
            return
        self.info.setText("Đang cài bản mới, app sẽ tự mở lại...")
        self.window_.close()  # lưu cài đặt, vị trí đang xem
        updater.start_install(path, sys.executable)
        QApplication.instance().quit()


def notify_updated(window, version):
    window.overlay.toast.show_text(f"Đã cập nhật lên bản {version}", 4000)


def cleanup_later(path):
    if path and os.path.basename(path).lower().endswith(".update.exe"):
        threading.Thread(target=updater.cleanup, args=(path,), daemon=True).start()
