# -*- mode: python ; coding: utf-8 -*-
# Đóng gói PlayerzzVideo.exe (một file, bên trong có kèm bản kiểu thư mục). Chạy qua scripts\build_exe.bat.
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
EXCLUDES = ["tkinter", "numpy", "PIL", "cryptography", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
            "PySide6.QtSvg", "unittest.mock"]
# File Qt không cần: OpenGL giả lập 20 MB, nền vẽ Direct2D, định dạng ảnh không dùng, bản dịch của Qt.
DROP = ("opengl32sw.dll", "qdirect2d.dll", "qtiff.dll", "qwebp.dll", "qicns.dll", "qtga.dll", "qwbmp.dll",
        "qpdf.dll", "qsvg.dll", "qsvgicon.dll", "qminimal.dll", "qoffscreen.dll")

a = Analysis([os.path.join(ROOT, "app.py")], pathex=[ROOT], excludes=EXCLUDES, noarchive=False)
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in DROP]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/").split("/")]
pyz = PYZ(a.pure)
ICON = os.path.join(ROOT, "build", "icon.ico")
# Bản kiểu thư mục (exe + thư mục _internal): bản cài trong máy. Mở nhanh vì không phải giải nén ~77 MB
# ra thư mục tạm mỗi lần chạy (Windows Defender quét lại mỗi lần, mất 3-7 giây).
runtime_exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PlayerzzVideoRuntime", debug=False, strip=False,
                  upx=False, console=False, icon=ICON)
# Bản 1 file (tải về, tự cập nhật): mang theo exe kiểu thư mục ở trên; lúc cài / cập nhật tự bày exe đó cùng
# thư mục _internal (chép từ chỗ nó vừa giải nén) vào thư mục cài đặt. Xem updater.deploy_to.
exe = EXE(pyz, a.scripts, a.binaries, a.datas + [("runtime/PlayerzzVideo.exe", runtime_exe.name, "DATA")], [],
          name="PlayerzzVideo", debug=False, strip=False, upx=False, console=False, icon=ICON)
