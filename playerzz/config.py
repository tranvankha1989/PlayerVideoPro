"""Thông tin app và cài đặt người dùng (lưu ở %APPDATA%\\PlayerzzVideo\\settings.json)."""
import json
import os
import threading

APP_NAME = "PlayerVideo"  # tên hiển thị
APP_ID = "PlayerzzVideo"  # tên nội bộ (exe, thư mục, registry): KHÔNG đổi, để máy đã cài vẫn tự cập nhật
APP_VERSION = "1.0.10"  # tăng số này trước mỗi lần chạy scripts\release.bat
UPDATE_REPO = "tranvankha1989/PlayerzzVideo"  # repo GitHub chứa các bản phát hành

DEFAULTS = {
    "volume": 80,
    "muted": False,
    "always_on_top": False,
    "mini_geometry": None,  # [x, y, w, h] của cửa sổ nhỏ
    "mini_opacity": 100,  # phần trăm
    "window_geometry": None,
    "playlist": [],
    "playlist_visible": True,
    "repeat": "off",  # off | one | all
    "recent": [],
    "resume": {},  # đường dẫn -> giây đang xem
    "last_folder": "",
    "mp3_bitrate": 192,
    "cut_mode": "fast",  # fast = cắt nhanh giữ chất lượng, exact = cắt chính xác (mã hóa lại)
    "run_without_install": False,
    "last_update_check": 0,
    "glass": True,  # giao diện kính mờ (máy có hỗ trợ)
    "audio_preset": "default",  # kiểu âm thanh lúc phát (audio_fx.PRESETS)
    "audio_normalize": False,  # cân bằng âm lượng
}

RECENT_MAX = 15
RESUME_MAX = 300


def config_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_ID)


class Settings:
    def __init__(self, path=None):
        self.path = path or os.path.join(config_dir(), "settings.json")
        self._lock = threading.Lock()
        self._data = dict(DEFAULTS)
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for key, value in data.items():
                if key in DEFAULTS:
                    self._data[key] = value

    def __getitem__(self, key):
        with self._lock:
            return self._data[key]

    def get(self, key, default=None):
        with self._lock:
            return self._data.get(key, default)

    def update(self, **changes):
        with self._lock:
            self._data.update(changes)

    def save(self):
        with self._lock:
            text = json.dumps(self._data, ensure_ascii=False, indent=1)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self.path)
        except OSError:
            pass

    # ---- danh sách gần đây / vị trí đang xem
    def add_recent(self, path):
        with self._lock:
            items = [p for p in self._data["recent"] if os.path.normcase(p) != os.path.normcase(path)]
            self._data["recent"] = [path] + items[:RECENT_MAX - 1]

    def resume_position(self, path):
        with self._lock:
            return self._data["resume"].get(os.path.normcase(path))

    def set_resume(self, path, seconds):
        key = os.path.normcase(path)
        with self._lock:
            resume = dict(self._data["resume"])
            resume.pop(key, None)
            if seconds is not None:
                resume[key] = round(float(seconds), 1)
                while len(resume) > RESUME_MAX:  # dict giữ thứ tự thêm: bỏ mục cũ nhất
                    resume.pop(next(iter(resume)))
            self._data["resume"] = resume


def should_remember(position, duration):
    """Chỉ nhớ vị trí với file dài hơn 1 phút, đã xem quá 10 giây và chưa tới 10 giây cuối."""
    if not position or not duration or duration < 60:
        return False
    return 10 <= position <= duration - 10
