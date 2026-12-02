import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from playerzz import components, installer
from playerzz.app import positional_files
from playerzz.config import Settings, should_remember


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class FakeResponse:
    def __init__(self, content=b"", status=200):
        self.content, self.status_code = content, status
        self.text = content.decode("latin-1")
        self.headers = {"Content-Length": str(len(content))}

    def iter_content(self, size):
        for i in range(0, len(self.content), size):
            yield self.content[i:i + size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, routes):
        self.routes = routes

    def get(self, url, **kwargs):
        return self.routes.get(url, FakeResponse(status=404))


class ComponentsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.dest = os.path.join(self.dir, "components", "v1")

    def session(self, data, sha=None):
        sha = sha or hashlib.sha256(data).hexdigest()
        return FakeSession({"https://x/components.zip": FakeResponse(data),
                            "https://x/components.zip.sha256": FakeResponse(f"{sha}  components.zip\n".encode())})

    def test_download_and_extract(self):
        data = make_zip({"libmpv-2.dll": b"MZdll", "ffmpeg.exe": b"MZexe", "NOTICE.txt": b"x"})
        seen = []
        folder = components.download(lambda got, total: seen.append((got, total)), session=self.session(data),
                                     base_url="https://x", dest=self.dest)
        self.assertEqual(folder, self.dest)
        self.assertTrue(components.is_complete(folder))
        self.assertEqual(seen[-1], (len(data), len(data)))
        self.assertFalse(os.path.exists(self.dest + ".zip.part"))

    def test_bad_checksum_keeps_nothing(self):
        data = make_zip({"libmpv-2.dll": b"a", "ffmpeg.exe": b"b"})
        with self.assertRaises(components.ComponentsError):
            components.download(session=self.session(data, "0" * 64), base_url="https://x", dest=self.dest)
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.dest + ".zip.part"))

    def test_missing_file_rejected(self):
        data = make_zip({"ffmpeg.exe": b"b"})
        with self.assertRaises(components.ComponentsError):
            components.download(session=self.session(data), base_url="https://x", dest=self.dest)
        self.assertFalse(os.path.exists(self.dest))

    def test_zip_slip_rejected(self):
        data = make_zip({"../evil.exe": b"x", "libmpv-2.dll": b"a", "ffmpeg.exe": b"b"})
        with self.assertRaises(components.ComponentsError):
            components.download(session=self.session(data), base_url="https://x", dest=self.dest)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "components", "evil.exe")))

    def test_cancel(self):
        data = make_zip({"libmpv-2.dll": b"a" * 10, "ffmpeg.exe": b"b"})
        with self.assertRaises(components.ComponentsError):
            components.download(cancelled=lambda: True, session=self.session(data), base_url="https://x",
                                dest=self.dest)
        self.assertFalse(os.path.exists(self.dest))

    def test_find_dir_uses_env(self):
        os.makedirs(self.dest)
        for name in components.REQUIRED:
            open(os.path.join(self.dest, name), "wb").close()
        with patch.dict(os.environ, {components.ENV_DIR: self.dest}):
            self.assertEqual(components.find_dir(), self.dest)


class SettingsTests(unittest.TestCase):
    def test_roundtrip_and_resume(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        s = Settings(path)
        s.update(volume=55)
        s.add_recent(r"C:\a.mp4")
        s.add_recent(r"C:\b.mp4")
        s.add_recent(r"c:\A.mp4")  # trùng (không phân biệt hoa thường) thì đưa lên đầu
        s.set_resume(r"C:\a.mp4", 123.45)
        s.save()
        t = Settings(path)
        self.assertEqual(t["volume"], 55)
        self.assertEqual(t["recent"], [r"c:\A.mp4", r"C:\b.mp4"])
        self.assertEqual(t.resume_position(r"c:\a.MP4"), 123.5)
        t.set_resume(r"C:\a.mp4", None)
        self.assertIsNone(t.resume_position(r"C:\a.mp4"))

    def test_corrupt_file_uses_defaults(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        with open(path, "w") as f:
            f.write("{oops")
        self.assertEqual(Settings(path)["volume"], 80)

    def test_should_remember(self):
        self.assertFalse(should_remember(30, 50))  # file ngắn
        self.assertFalse(should_remember(5, 600))  # mới xem
        self.assertFalse(should_remember(595, 600))  # gần hết
        self.assertTrue(should_remember(300, 600))


class ArgsTests(unittest.TestCase):
    def test_positional_files_skip_update_args(self):
        d = tempfile.mkdtemp()
        media = os.path.join(d, "a b.mp4")
        open(media, "w").close()
        argv = ["--wait-pid", "12,34", "--cleanup", media, "--installed", media]
        self.assertEqual(positional_files(argv), [os.path.abspath(media)])

    def test_install_dir_normalized(self):
        self.assertEqual(installer.normalize_install_dir(r"D:\Apps"), r"D:\Apps\PlayerzzVideo")
        self.assertEqual(installer.normalize_install_dir(r"D:\Apps\PlayerzzVideo"), r"D:\Apps\PlayerzzVideo")
        self.assertTrue(installer.default_install_dir().endswith(r"Programs\PlayerzzVideo"))


if __name__ == "__main__":
    unittest.main()
