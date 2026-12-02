# -*- mode: python ; coding: utf-8 -*-
# Đóng gói PlayerzzVideo.exe (một file). Chạy qua scripts\build_exe.bat.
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
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="PlayerzzVideo", debug=False, strip=False, upx=False,
          console=False, icon=os.path.join(ROOT, "build", "icon.ico"))
