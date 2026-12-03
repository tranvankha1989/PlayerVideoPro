import os
import shutil
import subprocess
import tempfile
import threading
import unittest

from playerzz import components
from playerzz import ffmpeg_ops as ff

FFMPEG = components.ffmpeg_path() or shutil.which("ffmpeg")


class TimeTests(unittest.TestCase):
    def test_fmt_time(self):
        self.assertEqual(ff.fmt_time(83.5), "01:23")
        self.assertEqual(ff.fmt_time(83.5, ms=True), "01:23.500")
        self.assertEqual(ff.fmt_time(3723), "1:02:03")
        self.assertEqual(ff.fmt_time(None), "00:00")
        self.assertEqual(ff.fmt_time(-3), "00:00")

    def test_parse_time(self):
        self.assertEqual(ff.parse_time("1:23"), 83)
        self.assertEqual(ff.parse_time("01:02:03.5"), 3723.5)
        self.assertEqual(ff.parse_time("83,2"), 83.2)
        self.assertIsNone(ff.parse_time("1:75"))
        self.assertIsNone(ff.parse_time("abc"))
        self.assertIsNone(ff.parse_time(""))
        self.assertEqual(ff.parse_time(ff.fmt_time(754.25, ms=True)), 754.25)

    def test_file_tag_and_unique(self):
        self.assertEqual(ff.file_tag(83), "01m23s")
        self.assertEqual(ff.file_tag(3723), "1h02m03s")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.mp3")
            self.assertEqual(ff.unique_path(p), p)
            open(p, "w").close()
            self.assertEqual(ff.unique_path(p), os.path.join(d, "a (1).mp3"))


class InfoTests(unittest.TestCase):
    SAMPLE = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Duration: 00:01:02.50, start: 0.000000, bitrate: 1200 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), 1920x1080 [SAR 1:1 DAR 16:9], 4952 kb/s, 29.97 fps, 29.97 tbr
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 128 kb/s
"""
    MP3 = """Input #0, mp3, from 'a.mp3':
  Duration: 00:03:00.00, start: 0.025057, bitrate: 192 kb/s
  Stream #0:0: Audio: mp3 (mp3float), 44100 Hz, stereo, fltp, 192 kb/s
  Stream #0:1: Video: mjpeg (Baseline), yuvj420p(pc), 600x600 [SAR 1:1 DAR 1:1], 90k tbr, 90k tbn (attached pic)
"""

    def test_video(self):
        info = ff.parse_info(self.SAMPLE)
        self.assertAlmostEqual(info.duration, 62.5)
        self.assertTrue(info.has_video and info.has_audio)
        self.assertEqual((info.width, info.height), (1920, 1080))
        self.assertAlmostEqual(info.fps, 29.97)

    def test_mp3_cover_is_not_video(self):
        info = ff.parse_info(self.MP3)
        self.assertFalse(info.has_video)
        self.assertTrue(info.has_audio)
        self.assertEqual(info.duration, 180)

    def test_progress_line(self):
        self.assertEqual(ff.progress_seconds("out_time_us=12500000\n"), 12.5)
        self.assertEqual(ff.progress_seconds("out_time_ms=1000000"), 1.0)
        self.assertIsNone(ff.progress_seconds("progress=continue"))


class CommandTests(unittest.TestCase):
    def test_cut_fast_copies(self):
        cmd = ff.cut_cmd("ffmpeg", "a.mp4", "b.mp4", 5, 12)
        self.assertIn("copy", cmd)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "5.000")
        self.assertEqual(cmd[cmd.index("-t") + 1], "7.000")

    def test_cut_exact_reencodes_video_only(self):
        info = ff.MediaInfo(has_video=True, has_audio=True)
        self.assertIn("libx264", ff.cut_cmd("ffmpeg", "a.mp4", "b.mp4", 1, 2, True, info))
        audio = ff.MediaInfo(has_video=False, has_audio=True)
        self.assertNotIn("libx264", ff.cut_cmd("ffmpeg", "a.mp3", "b.mp3", 1, 2, True, audio))
        self.assertEqual(ff.cut_output_ext("a.avi", True, info), ".mp4")
        self.assertEqual(ff.cut_output_ext("a.avi", False, info), ".avi")

    def test_lossless_read_only_formats_write_flac(self):
        audio = ff.MediaInfo(has_video=False, has_audio=True)
        self.assertTrue(ff.is_audio_file("a.APE") and ff.is_audio_file("a.dsf") and ff.is_audio_file("a.wv"))
        self.assertEqual(ff.cut_output_ext("a.ape", False, audio), ".flac")
        self.assertEqual(ff.cut_output_ext("a.wv", False, audio), ".wv")
        self.assertTrue(ff.out_path(r"C:\x\a.dsf", "cat").endswith("a_cat.flac"))
        cmd = ff.cut_cmd("ffmpeg", "a.ape", "b.flac", 1, 2, False, audio)
        self.assertIn("flac", cmd)
        self.assertNotIn("copy", cmd)
        self.assertEqual(ff.concat_output_ext(["a.tak", "b.tak"], [audio, audio], True), ".flac")

    def test_music_details(self):
        text = ("Input #0, mp3, from 'a.mp3':\n  Metadata:\n    title           : Đêm Khuya\n"
                "    artist          : Max Chill\n    album           : LoFi\n"
                "  Duration: 00:03:00.00, start: 0.0, bitrate: 322 kb/s\n"
                "  Stream #0:0: Audio: mp3 (mp3float), 44100 Hz, stereo, fltp, 320 kb/s\n"
                "  Stream #0:1: Video: mjpeg (Baseline), yuvj420p, 600x600, 90k tbr (attached pic)\n")
        self.assertEqual(ff.music_details(text, r"C:\x\bai.mp3"),
                         ("Đêm Khuya", "Max Chill  ·  LoFi", "MP3  ·  320 kbps  ·  44.1 kHz"))
        flac = "  Stream #0:0: Audio: flac, 96000 Hz, stereo, s32 (24 bit)\n"
        self.assertEqual(ff.music_details(flac, "Bài hát.flac"),
                         ("Bài hát", "", "FLAC  ·  24-bit  ·  96 kHz  ·  Lossless"))
        dsd = "  Stream #0:0: Audio: dsd_lsbf_planar, 352800 Hz, stereo, fltp, 5644 kb/s\n"
        self.assertEqual(ff.music_details(dsd, "x.dsf")[2], "DSD64  ·  Lossless")
        wav = "  Stream #0:0: Audio: pcm_s24le ([1][0][0][0] / 0x0001), 48000 Hz, 2 channels, s32, 2304 kb/s\n"
        self.assertEqual(ff.music_details(wav, "x.wav")[2], "WAV  ·  24-bit  ·  48 kHz  ·  Lossless")
        self.assertEqual(ff.music_details("", "y.mp3"), ("y", "", ""))

    def test_spectrum_level_stretches_range(self):
        self.assertEqual(ff.spectrum_level(0), 0.0)
        self.assertEqual(ff.spectrum_level(255), 1.0)
        self.assertAlmostEqual(ff.spectrum_level(int(0.21 * 255)), 0.5, delta=0.05)

    def test_cut_rejects_reversed(self):
        with self.assertRaises(ff.FfmpegError):
            ff.cut_cmd("ffmpeg", "a.mp4", "b.mp4", 10, 5)

    def test_concat_list_escapes_quote(self):
        text = ff.concat_list_text([r"C:\x\it's.mp3"])
        self.assertIn("it'\\''s.mp3", text)
        self.assertIn("C:/x/", text)

    def test_concat_rejects_mixed(self):
        with self.assertRaises(ff.FfmpegError):
            ff.concat_exact_cmd("ffmpeg", ["a.mp4", "b.mp3"],
                                [ff.MediaInfo(has_video=True, has_audio=True), ff.MediaInfo(has_audio=True)], "c.mp4")


@unittest.skipUnless(FFMPEG, "không có ffmpeg")
class RealFfmpegTests(unittest.TestCase):
    """Chạy FFmpeg thật trên file tự tạo (vài giây)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.video = os.path.join(cls.dir, "clip.mp4")
        cls.silent = os.path.join(cls.dir, "silent clip.mp4")
        cls.small = os.path.join(cls.dir, "small.mkv")
        cls.mp3 = os.path.join(cls.dir, "tone.mp3")
        gen = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
        subprocess.run(gen + ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=6", "-f", "lavfi",
                              "-i", "sine=frequency=440:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                              "-c:a", "aac", "-shortest", cls.video], check=True)
        subprocess.run(gen + ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=3", "-c:v", "libx264",
                              "-pix_fmt", "yuv420p", cls.silent], check=True)
        subprocess.run(gen + ["-f", "lavfi", "-i", "testsrc=size=160x90:rate=30:duration=2", "-f", "lavfi",
                              "-i", "sine=duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                              "-shortest", cls.small], check=True)
        subprocess.run(gen + ["-f", "lavfi", "-i", "sine=frequency=300:duration=5", "-c:a", "libmp3lame",
                              cls.mp3], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _run(self, cmd, total=1.0):
        seen = []
        error = ff.run(cmd, total, seen.append)
        self.assertIsNone(error)
        self.assertTrue(os.path.getsize(cmd[-1]) > 0)
        self.assertEqual(seen[-1], 1.0)
        return ff.probe(FFMPEG, cmd[-1])

    def test_probe(self):
        info = ff.probe(FFMPEG, self.video)
        self.assertTrue(info.has_video and info.has_audio)
        self.assertEqual((info.width, info.height), (320, 240))
        self.assertAlmostEqual(info.duration, 6, delta=0.2)

    def test_cut_exact(self):
        dst = os.path.join(self.dir, "cut_exact.mp4")
        info = self._run(ff.cut_cmd(FFMPEG, self.video, dst, 1.5, 4.0, True, ff.probe(FFMPEG, self.video)), 2.5)
        self.assertAlmostEqual(info.duration, 2.5, delta=0.15)

    def test_cut_fast(self):
        dst = os.path.join(self.dir, "cut_fast.mp4")
        info = self._run(ff.cut_cmd(FFMPEG, self.video, dst, 0, 3), 3)
        self.assertTrue(info.has_video and info.has_audio)

    def test_cut_mp3(self):
        dst = os.path.join(self.dir, "cut.mp3")
        info = self._run(ff.cut_cmd(FFMPEG, self.mp3, dst, 1, 3), 2)
        self.assertAlmostEqual(info.duration, 2, delta=0.15)

    def test_video_to_mp3(self):
        dst = os.path.join(self.dir, "clip.mp3")
        info = self._run(ff.mp3_cmd(FFMPEG, self.video, dst, 192), 6)
        self.assertFalse(info.has_video)
        self.assertTrue(info.has_audio)

    def test_mp3_segment(self):
        dst = os.path.join(self.dir, "seg.mp3")
        info = self._run(ff.mp3_cmd(FFMPEG, self.video, dst, 128, 2, 4), 2)
        self.assertAlmostEqual(info.duration, 2, delta=0.15)

    def test_mp3_without_audio_fails_clearly(self):
        error = ff.run(ff.mp3_cmd(FFMPEG, self.silent, os.path.join(self.dir, "x.mp3")), 3)
        self.assertEqual(error, "File không có tiếng (âm thanh) để xử lý.")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "x.mp3")))

    def test_lossless_cut_and_volume(self):
        for ext in (".wv", ".aiff", ".tta", ".flac"):
            src = os.path.join(self.dir, "lossless" + ext)
            subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                            "-i", "sine=frequency=500:duration=5", src], check=True)
            info = self._run(ff.cut_cmd(FFMPEG, src, ff.out_path(src, "cut"), 1, 3), 2)
            self.assertAlmostEqual(info.duration, 2, delta=0.15)
            self._run(ff.volume_cmd(FFMPEG, src, ff.out_path(src, "vol"), 3), 5)

    def test_spectrum_and_cover(self):
        data = subprocess.run(ff.spectrum_cmd(FFMPEG, self.mp3, 1.0), capture_output=True, check=True).stdout
        frames = len(data) // ff.SPECTRUM_BANDS
        self.assertEqual(len(data) % ff.SPECTRUM_BANDS, 0)
        self.assertAlmostEqual(frames, 4 * ff.SPECTRUM_FPS, delta=ff.SPECTRUM_FPS // 3)  # 5 giây, bắt đầu từ giây 1
        self.assertTrue(any(data))
        proc = subprocess.run(ff.cover_cmd(FFMPEG, self.mp3), capture_output=True)
        self.assertEqual(proc.stdout, b"")  # không có ảnh bìa
        self.assertIn("MP3", ff.music_details(proc.stderr.decode("utf-8", "replace"), self.mp3)[2])

    def test_volume(self):
        dst = os.path.join(self.dir, "loud.mp4")
        info = self._run(ff.volume_cmd(FFMPEG, self.video, dst, 6, info=ff.probe(FFMPEG, self.video)), 6)
        self.assertTrue(info.has_video and info.has_audio)
        dst2 = os.path.join(self.dir, "norm.mp3")
        self._run(ff.volume_cmd(FFMPEG, self.mp3, dst2, normalize=True), 5)

    def test_concat_fast(self):
        list_path = os.path.join(self.dir, "list.txt")
        with open(list_path, "w", encoding="utf-8") as f:
            f.write(ff.concat_list_text([self.mp3, self.mp3]))
        info = self._run(ff.concat_fast_cmd(FFMPEG, list_path, os.path.join(self.dir, "twice.mp3")), 10)
        self.assertAlmostEqual(info.duration, 10, delta=0.3)

    def test_concat_exact_mixed_sizes_and_silent(self):
        files = [self.video, self.small, self.silent]
        infos = [ff.probe(FFMPEG, f) for f in files]
        dst = os.path.join(self.dir, "joined.mp4")
        info = self._run(ff.concat_exact_cmd(FFMPEG, files, infos, dst), 11)
        self.assertEqual((info.width, info.height), (320, 240))
        self.assertTrue(info.has_audio)
        self.assertAlmostEqual(info.duration, 11, delta=0.4)

    def test_cancel_removes_partial(self):
        dst = os.path.join(self.dir, "cancel.mp4")
        cancel = threading.Event()
        cancel.set()
        self.assertEqual(ff.run(ff.cut_cmd(FFMPEG, self.video, dst, 0, 6, True), 6, None, cancel), "Đã dừng")
        self.assertFalse(os.path.exists(dst))


if __name__ == "__main__":
    unittest.main()
