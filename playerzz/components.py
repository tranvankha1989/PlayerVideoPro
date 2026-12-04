"""Thành phần lớn tải riêng một lần: libmpv-2.dll (phát video) và ffmpeg.exe (cắt, chuyển MP3).

Để file app nhỏ và cập nhật nhanh, hai file này (~100 MB) không nằm trong PlayerzzVideo.exe mà nằm
trong components.zip của bản phát hành riêng COMPONENTS_TAG trên GitHub. Lần chạy đầu app tải về
%LOCALAPPDATA%\\PlayerzzVideo\\components\\<COMPONENTS_TAG>, kiểm tra SHA-256 rồi giải nén.
"""
import hashlib
import os
import shutil
import sys
import zipfile


from .config import APP_ID, APP_VERSION, UPDATE_REPO

COMPONENTS_TAG = "components-v1"
ZIP_NAME = "components.zip"
REQUIRED = ("libmpv-2.dll", "ffmpeg.exe")
BASE_URL = f"https://github.com/{UPDATE_REPO}/releases/download/{COMPONENTS_TAG}"
ENV_DIR = "PLAYERZZ_COMPONENTS"
USER_AGENT = f"{APP_ID}/{APP_VERSION}"


class ComponentsError(Exception):
    pass


def _new_session():
    import requests  # nạp lúc cần mạng (cập nhật, tải thành phần): nạp sẵn làm chậm lúc mở app ~0,5 giây

    return requests.Session()


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def install_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_ID, "components", COMPONENTS_TAG)


def candidate_dirs():
    dirs = []
    if os.environ.get(ENV_DIR):
        dirs.append(os.environ[ENV_DIR])
    dirs.append(os.path.join(app_dir(), "components"))  # bản chạy không cài (để chung thư mục)
    dirs.append(install_dir())
    if not getattr(sys, "frozen", False):
        dirs.append(os.path.join(app_dir(), "_deps", "components"))  # máy nhà phát triển
    return dirs


def is_complete(folder):
    return all(os.path.isfile(os.path.join(folder, name)) for name in REQUIRED)


def find_dir():
    for folder in candidate_dirs():
        if folder and is_complete(folder):
            return folder
    return None


_activated = None


def activate(folder):
    """Cho Python tìm thấy libmpv-2.dll (phải gọi trước `import mpv`)."""
    global _activated
    if _activated == folder:
        return
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(folder)
    except (AttributeError, OSError):
        pass
    _activated = folder


def ffmpeg_path():
    folder = _activated or find_dir()
    return os.path.join(folder, "ffmpeg.exe") if folder else None


def _get(session, url, **kwargs):
    r = session.get(url, headers={"User-Agent": USER_AGENT}, **kwargs)
    if r.status_code != 200:
        raise ComponentsError(f"Không tải được thành phần (HTTP {r.status_code}).")
    return r


def download(on_progress=None, cancelled=lambda: False, session=None, base_url=BASE_URL, dest=None):
    """Tải components.zip, kiểm tra SHA-256, giải nén vào `dest`. Trả về thư mục đã giải nén."""
    session = session or _new_session()
    dest = dest or install_dir()
    expected = _get(session, f"{base_url}/{ZIP_NAME}.sha256", timeout=20).text.split()[0].strip().lower()
    if len(expected) != 64:
        raise ComponentsError("Thiếu mã kiểm tra SHA-256 của thành phần.")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    partial = dest + ".zip.part"
    digest, received = hashlib.sha256(), 0
    try:
        with _get(session, f"{base_url}/{ZIP_NAME}", stream=True, timeout=(15, 60)) as r:
            total = int(r.headers.get("Content-Length") or 0)
            with open(partial, "wb") as f:
                for block in r.iter_content(512 * 1024):
                    if cancelled():
                        raise ComponentsError("Đã hủy tải.")
                    if not block:
                        continue
                    f.write(block)
                    digest.update(block)
                    received += len(block)
                    if on_progress:
                        on_progress(received, total)
        if digest.hexdigest() != expected:
            raise ComponentsError("File tải về bị lỗi (mã SHA-256 không khớp). Hãy thử lại.")
        extract(partial, dest)
    finally:
        try:
            os.remove(partial)
        except OSError:
            pass
    return dest


def extract(zip_path, dest):
    """Giải nén vào thư mục tạm rồi đổi tên, để không bao giờ còn thư mục giải nén dở."""
    temp = dest + ".tmp"
    shutil.rmtree(temp, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        for member in z.namelist():  # chặn tên file kiểu "../" thoát ra ngoài thư mục
            target = os.path.abspath(os.path.join(temp, member))
            if not target.startswith(os.path.abspath(temp) + os.sep):
                raise ComponentsError("File thành phần không hợp lệ.")
        z.extractall(temp)
    if not is_complete(temp):
        shutil.rmtree(temp, ignore_errors=True)
        raise ComponentsError("File thành phần thiếu libmpv-2.dll hoặc ffmpeg.exe.")
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(temp, dest)
