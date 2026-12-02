"""Hộp công cụ: cắt đoạn, chuyển sang MP3, ghép file, chỉnh âm lượng. Việc nặng chạy ở luồng nền."""
import os
import subprocess
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from . import ffmpeg_ops as ff
from .ffmpeg_ops import FfmpegError, fmt_time, parse_time

MEDIA_FILTER = ("File video / nhạc (" + " ".join(f"*{e}" for e in sorted(ff.MEDIA_EXTS)) + ");;Tất cả (*.*)")


# ------------------------------------------------------------------ chạy việc ở luồng nền

class Job(QThread):
    progress = Signal(float, str)  # 0..1, mô tả
    done = Signal(list, str)  # các file đã tạo, lỗi ("" nếu xong)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task  # task(report, cancel) -> list file kết quả; ném FfmpegError khi lỗi
        self.cancel = threading.Event()

    def run(self):
        try:
            outputs = self.task(lambda frac, text="": self.progress.emit(frac, text), self.cancel)
            self.done.emit(outputs or [], "Đã dừng" if self.cancel.is_set() else "")
        except FfmpegError as e:
            self.done.emit([], str(e))
        except Exception as e:  # không để luồng nền chết im lặng
            self.done.emit([], f"Lỗi không mong muốn: {e!r}")


class ProgressDialog(QDialog):
    def __init__(self, title, task, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.outputs = []
        self.label = QLabel("Đang chuẩn bị...")
        self.label.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.stop_btn = QPushButton("Dừng")
        self.open_btn = QPushButton("Mở thư mục")
        self.open_btn.hide()
        self.close_btn = QPushButton("Đóng")
        self.close_btn.hide()
        row = QHBoxLayout()
        row.addStretch(1)
        for b in (self.open_btn, self.stop_btn, self.close_btn):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.label)
        lay.addWidget(self.bar)
        lay.addLayout(row)
        self.job = Job(task, self)
        self.job.progress.connect(self._on_progress)
        self.job.done.connect(self._on_done)
        self.stop_btn.clicked.connect(self._stop)
        self.close_btn.clicked.connect(self.accept)
        self.open_btn.clicked.connect(self._open_folder)
        self.job.start()

    def _on_progress(self, frac, text):
        self.bar.setValue(int(frac * 1000))
        if text:
            self.label.setText(text)

    def _on_done(self, outputs, error):
        self.outputs = outputs
        self.stop_btn.hide()
        self.close_btn.show()
        if error:
            self.label.setText(f"Chưa xong: {error}")
        else:
            self.bar.setValue(1000)
            names = "\n".join(os.path.basename(p) for p in outputs[:8])
            more = f"\n... và {len(outputs) - 8} file khác" if len(outputs) > 8 else ""
            self.label.setText(f"Xong. Đã tạo {len(outputs)} file:\n{names}{more}")
            self.open_btn.setVisible(bool(outputs))

    def _stop(self):
        self.job.cancel.set()
        self.stop_btn.setEnabled(False)
        self.label.setText("Đang dừng...")

    def _open_folder(self):
        if self.outputs:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self.outputs[0])])

    def reject(self):
        if self.job.isRunning():
            self._stop()
            self.job.wait(5000)
        super().reject()


# ------------------------------------------------------------------ phần dùng chung

class FileList(QWidget):
    """Danh sách file có nút Thêm / Bỏ / Lên / Xuống."""

    def __init__(self, files=(), start_dir="", parent=None):
        super().__init__(parent)
        self.start_dir = start_dir
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        for f in files:
            self._add(f)
        buttons = QVBoxLayout()
        for text, slot in (("Thêm file", self.add_files), ("Bỏ ra", self.remove_selected),
                           ("Lên", lambda: self.move(-1)), ("Xuống", lambda: self.move(1))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch(1)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list, 1)
        lay.addLayout(buttons)

    def _add(self, path):
        self.list.addItem(os.path.basename(path))
        item = self.list.item(self.list.count() - 1)
        item.setData(Qt.UserRole, path)
        item.setToolTip(path)

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn file", self.start_dir, MEDIA_FILTER)
        for f in files:
            self._add(f)

    def remove_selected(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def move(self, step):
        row = self.list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)

    def files(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]


def _folder_row(parent, default_text="Cùng thư mục với file gốc"):
    edit = QLineEdit()
    edit.setPlaceholderText(default_text)
    btn = QPushButton("Chọn...")

    def pick():
        folder = QFileDialog.getExistingDirectory(parent, "Chọn thư mục lưu")
        if folder:
            edit.setText(folder)

    btn.clicked.connect(pick)
    row = QHBoxLayout()
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return edit, row


def _buttons(dialog, ok_text):
    box = QDialogButtonBox()
    box.addButton(ok_text, QDialogButtonBox.AcceptRole)
    box.addButton("Hủy", QDialogButtonBox.RejectRole)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def _need_ffmpeg(parent, ffmpeg):
    if ffmpeg and os.path.isfile(ffmpeg):
        return True
    QMessageBox.warning(parent, "Thiếu FFmpeg", "Chưa có thành phần FFmpeg. Hãy mở lại app để tải thành phần.")
    return False


# ------------------------------------------------------------------ cắt đoạn

class CutDialog(QDialog):
    def __init__(self, ffmpeg, path, start, end, duration, mode="fast", parent=None):
        super().__init__(parent)
        self.ffmpeg, self.path, self.duration = ffmpeg, path, duration
        self.setWindowTitle("Cắt đoạn")
        self.setMinimumWidth(480)
        self.start_edit = QLineEdit(fmt_time(start or 0, ms=True))
        self.end_edit = QLineEdit(fmt_time(end if end is not None else duration, ms=True))
        self.fast = QRadioButton("Cắt nhanh, giữ nguyên chất lượng (điểm đầu video có thể lệch 1-2 giây)")
        self.exact = QRadioButton("Cắt chính xác từng khung hình (chậm hơn, mã hóa lại video)")
        group = QButtonGroup(self)
        group.addButton(self.fast)
        group.addButton(self.exact)
        (self.exact if mode == "exact" else self.fast).setChecked(True)
        self.also_mp3 = QCheckBox("Lưu thêm file MP3 của đoạn này")
        is_audio = ff.is_audio_file(path)
        if is_audio:
            self.exact.setEnabled(False)
            self.fast.setText("Cắt giữ nguyên chất lượng (file âm thanh cắt luôn chính xác)")
            self.also_mp3.hide()
        self.folder_edit, folder_row = _folder_row(self)
        form = QFormLayout()
        form.addRow("File:", QLabel(os.path.basename(path)))
        form.addRow("Từ (phút:giây):", self.start_edit)
        form.addRow("Đến (phút:giây):", self.end_edit)
        form.addRow("Lưu vào:", folder_row)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.fast)
        lay.addWidget(self.exact)
        lay.addWidget(self.also_mp3)
        lay.addWidget(_buttons(self, "Cắt"))

    def mode(self):
        return "exact" if self.exact.isChecked() else "fast"

    def accept(self):
        start, end = parse_time(self.start_edit.text()), parse_time(self.end_edit.text())
        if start is None or end is None:
            QMessageBox.warning(self, "Sai thời gian", "Nhập thời gian dạng phút:giây, ví dụ 1:23 hoặc 01:02:03.5")
            return
        if self.duration:
            end = min(end, self.duration)
        if end - start < 0.1:
            QMessageBox.warning(self, "Sai thời gian", "Điểm cuối phải sau điểm đầu.")
            return
        if not _need_ffmpeg(self, self.ffmpeg):
            return
        self.task_args = (start, end, self.mode() == "exact", self.also_mp3.isChecked(),
                          self.folder_edit.text().strip() or None)
        super().accept()

    def task(self):
        ffmpeg, src = self.ffmpeg, self.path
        start, end, exact, also_mp3, folder = self.task_args

        def run(report, cancel):
            info = ff.probe(ffmpeg, src)
            ext = ff.cut_output_ext(src, exact, info)
            dst = ff.out_path(src, f"cat_{ff.file_tag(start)}-{ff.file_tag(end)}", ext, folder)
            outputs = []
            weight = 0.5 if also_mp3 and info.has_audio else 1.0
            report(0, f"Đang cắt {os.path.basename(src)} ...")
            error = ff.run(ff.cut_cmd(ffmpeg, src, dst, start, end, exact, info), end - start,
                           lambda f: report(f * weight), cancel)
            if error:
                raise FfmpegError(error)
            outputs.append(dst)
            if also_mp3 and info.has_audio and not cancel.is_set():
                mp3 = ff.out_path(src, f"cat_{ff.file_tag(start)}-{ff.file_tag(end)}", ".mp3", folder)
                report(0.5, "Đang lưu MP3 ...")
                error = ff.run(ff.mp3_cmd(ffmpeg, src, mp3, 192, start, end), end - start,
                               lambda f: report(0.5 + f * 0.5), cancel)
                if error:
                    raise FfmpegError(error)
                outputs.append(mp3)
            return outputs

        return run


# ------------------------------------------------------------------ chuyển sang MP3

class Mp3Dialog(QDialog):
    def __init__(self, ffmpeg, files, bitrate=192, segment=None, start_dir="", parent=None):
        """segment = (start, end) khi chỉ lấy đoạn đã chọn của file đang mở (files có đúng 1 file)."""
        super().__init__(parent)
        self.ffmpeg = ffmpeg
        self.setWindowTitle("Chuyển sang MP3")
        self.setMinimumSize(560, 380)
        self.file_list = FileList(files, start_dir)
        self.bitrate = QComboBox()
        for b in ff.MP3_BITRATES:
            self.bitrate.addItem(f"{b} kbps" + ("  (khuyên dùng)" if b == 192 else ""), b)
        self.bitrate.setCurrentIndex(max(0, self.bitrate.findData(bitrate)))
        self.segment = segment
        self.segment_box = QCheckBox()
        if segment:
            self.segment_box.setText(f"Chỉ lấy đoạn đã chọn {fmt_time(segment[0])} - {fmt_time(segment[1])}")
            self.segment_box.setChecked(True)
        else:
            self.segment_box.hide()
        self.folder_edit, folder_row = _folder_row(self)
        form = QFormLayout()
        form.addRow("Chất lượng:", self.bitrate)
        form.addRow("Lưu vào:", folder_row)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Các file cần lấy tiếng ra MP3 (video hoặc nhạc):"))
        lay.addWidget(self.file_list, 1)
        lay.addWidget(self.segment_box)
        lay.addLayout(form)
        lay.addWidget(_buttons(self, "Chuyển"))

    def accept(self):
        if not self.file_list.files():
            QMessageBox.warning(self, "Chưa có file", "Hãy thêm ít nhất 1 file.")
            return
        if not _need_ffmpeg(self, self.ffmpeg):
            return
        super().accept()

    def chosen_bitrate(self):
        return self.bitrate.currentData()

    def task(self):
        ffmpeg, files, bitrate = self.ffmpeg, self.file_list.files(), self.chosen_bitrate()
        folder = self.folder_edit.text().strip() or None
        segment = self.segment if (self.segment and self.segment_box.isChecked() and len(files) == 1) else None

        def run(report, cancel):
            outputs, failed = [], []
            for i, src in enumerate(files):
                if cancel.is_set():
                    break
                name = os.path.basename(src)
                report(i / len(files), f"({i + 1}/{len(files)}) Đang chuyển {name} ...")
                try:
                    info = ff.probe(ffmpeg, src)
                except FfmpegError as e:
                    failed.append(f"{name}: {e}")
                    continue
                if not info.has_audio:
                    failed.append(f"{name}: không có tiếng")
                    continue
                start, end = segment if segment else (None, None)
                suffix = f"{ff.file_tag(start)}-{ff.file_tag(end)}" if segment else "mp3"
                if ff.is_audio_file(src) or segment:
                    dst = ff.out_path(src, suffix, ".mp3", folder)
                else:
                    base = os.path.splitext(os.path.basename(src))[0]
                    dst = ff.unique_path(os.path.join(folder or os.path.dirname(src), base + ".mp3"))
                total = (end - start) if segment else info.duration
                error = ff.run(ff.mp3_cmd(ffmpeg, src, dst, bitrate, start, end), total,
                               lambda f: report((i + f) / len(files)), cancel)
                if error and error != "Đã dừng":
                    failed.append(f"{name}: {error}")
                elif not error:
                    outputs.append(dst)
            if failed and not outputs:
                raise FfmpegError("\n".join(failed[:5]))
            if failed:
                report(1, "Một số file lỗi:\n" + "\n".join(failed[:5]))
            return outputs

        return run


# ------------------------------------------------------------------ ghép file

class ConcatDialog(QDialog):
    def __init__(self, ffmpeg, files, start_dir="", parent=None):
        super().__init__(parent)
        self.ffmpeg = ffmpeg
        self.setWindowTitle("Ghép file")
        self.setMinimumSize(560, 400)
        self.file_list = FileList(files, start_dir)
        self.fast = QRadioButton("Ghép nhanh (các file cùng loại, cùng kích thước, ví dụ các đoạn cắt từ 1 video)")
        self.exact = QRadioButton("Ghép mọi loại file (chậm hơn, mã hóa lại; video theo kích thước file đầu)")
        self.fast.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.fast)
        group.addButton(self.exact)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Thứ tự ghép từ trên xuống (dùng Lên / Xuống để đổi):"))
        lay.addWidget(self.file_list, 1)
        lay.addWidget(self.fast)
        lay.addWidget(self.exact)
        lay.addWidget(_buttons(self, "Ghép"))

    def accept(self):
        files = self.file_list.files()
        if len(files) < 2:
            QMessageBox.warning(self, "Chưa đủ file", "Cần ít nhất 2 file để ghép.")
            return
        if not _need_ffmpeg(self, self.ffmpeg):
            return
        first = files[0]
        exact = self.exact.isChecked()
        guess_ext = ".mp4" if exact and not ff.is_audio_file(first) else os.path.splitext(first)[1]
        suggest = ff.out_path(first, "ghep", guess_ext)
        dst, _ = QFileDialog.getSaveFileName(self, "Lưu file ghép", suggest)
        if not dst:
            return
        self.dst = dst
        super().accept()

    def task(self):
        ffmpeg, files, exact, dst = self.ffmpeg, self.file_list.files(), self.exact.isChecked(), self.dst

        def run(report, cancel):
            report(0, "Đang đọc thông tin các file ...")
            infos = [ff.probe(ffmpeg, f) for f in files]
            total = sum(i.duration for i in infos)
            if exact:
                cmd = ff.concat_exact_cmd(ffmpeg, files, infos, dst)
                list_path = None
            else:
                list_path = dst + ".list.txt"
                with open(list_path, "w", encoding="utf-8") as f:
                    f.write(ff.concat_list_text(files))
                cmd = ff.concat_fast_cmd(ffmpeg, list_path, dst)
            report(0, f"Đang ghép {len(files)} file ...")
            try:
                error = ff.run(cmd, total, report, cancel)
            finally:
                if list_path:
                    try:
                        os.remove(list_path)
                    except OSError:
                        pass
            if error:
                if not exact and error != "Đã dừng":
                    error += "\n\nCác file khác loại hoặc khác kích thước: hãy chọn \"Ghép mọi loại file\"."
                raise FfmpegError(error)
            return [dst]

        return run


# ------------------------------------------------------------------ âm lượng

class VolumeDialog(QDialog):
    def __init__(self, ffmpeg, path, parent=None):
        super().__init__(parent)
        self.ffmpeg, self.path = ffmpeg, path
        self.setWindowTitle("Chỉnh âm lượng file")
        self.setMinimumWidth(460)
        self.db_mode = QRadioButton("Tăng / giảm theo mức (dB):")
        self.norm_mode = QRadioButton("Tự cân bằng độ to (tiếng nhỏ to lên, tiếng to nhỏ xuống)")
        self.db_mode.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.db_mode)
        group.addButton(self.norm_mode)
        self.db = QDoubleSpinBox()
        self.db.setRange(-30, 30)
        self.db.setSingleStep(1)
        self.db.setValue(6)
        self.db.setSuffix(" dB")
        hint = QLabel("+6 dB to gấp khoảng 2 lần, -6 dB nhỏ còn khoảng một nửa.")
        hint.setStyleSheet("color: gray")
        row = QHBoxLayout()
        row.addWidget(self.db_mode)
        row.addWidget(self.db)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"File: {os.path.basename(path)}"))
        lay.addLayout(row)
        lay.addWidget(hint)
        lay.addWidget(self.norm_mode)
        lay.addWidget(_buttons(self, "Lưu file mới"))

    def accept(self):
        if self.db_mode.isChecked() and abs(self.db.value()) < 0.1:
            QMessageBox.warning(self, "Chưa đổi gì", "Mức thay đổi đang là 0 dB.")
            return
        if not _need_ffmpeg(self, self.ffmpeg):
            return
        super().accept()

    def task(self):
        ffmpeg, src = self.ffmpeg, self.path
        normalize, db = self.norm_mode.isChecked(), self.db.value()

        def run(report, cancel):
            info = ff.probe(ffmpeg, src)
            if not info.has_audio:
                raise FfmpegError("File không có tiếng.")
            suffix = "canbang" if normalize else f"amluong{db:+g}dB"
            dst = ff.out_path(src, suffix)
            report(0, "Đang chỉnh âm lượng ...")
            error = ff.run(ff.volume_cmd(ffmpeg, src, dst, db, normalize, info), info.duration, report, cancel)
            if error:
                raise FfmpegError(error)
            return [dst]

        return run
