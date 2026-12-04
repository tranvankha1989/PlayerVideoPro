import shutil
import subprocess
import unittest

from playerzz import audio_fx, components

FFMPEG = components.ffmpeg_path() or shutil.which("ffmpeg")


class ChainTests(unittest.TestCase):
    def test_default_is_untouched(self):
        self.assertEqual(audio_fx.filter_chain("default", False), "")
        self.assertEqual(audio_fx.mpv_af("default", False), "")
        self.assertEqual(audio_fx.mpv_af("khong-co", False), "")  # kiểu lạ: phát nguyên gốc

    def test_limiter_always_last(self):
        for key in audio_fx.PRESET_KEYS:
            for normalize in (False, True):
                chain = audio_fx.filter_chain(key, normalize)
                if key == "default" and not normalize:
                    continue
                self.assertTrue(chain.endswith(audio_fx.LIMITER), (key, normalize))
                self.assertEqual(audio_fx.NORMALIZE in chain, normalize)

    def test_mpv_value(self):
        self.assertEqual(audio_fx.mpv_af("bass", False), f"lavfi=[{audio_fx.filter_chain('bass', False)}]")


@unittest.skipUnless(FFMPEG, "không có ffmpeg")
class FfmpegAcceptsTests(unittest.TestCase):
    def test_every_chain_runs(self):
        for key in audio_fx.PRESET_KEYS:
            for normalize in (False, True):
                chain = audio_fx.filter_chain(key, normalize) or "anull"
                r = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1,aformat=channel_layouts=stereo",
                                    "-af", chain, "-f", "null", "-"], capture_output=True, text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.assertEqual(r.returncode, 0, (key, normalize, r.stderr))
                self.assertEqual(r.stderr.strip(), "", (key, normalize))


if __name__ == "__main__":
    unittest.main()
