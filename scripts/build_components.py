"""Chỉ cho nhà phát triển: đóng gói thành phần (libmpv-2.dll + ffmpeg.exe) thành components.zip + .sha256.

python scripts/build_components.py <thư mục chứa libmpv-2.dll và ffmpeg.exe> <thư mục ra>
Tải lên bản phát hành riêng COMPONENTS_TAG (xem playerzz/components.py) MỘT lần; chỉ làm lại khi đổi COMPONENTS_TAG.
"""
import hashlib
import os
import sys
import zipfile

NOTICE = """Thành phần mã nguồn mở đi kèm PlayerzzVideo

libmpv-2.dll: mpv (https://mpv.io), giấy phép GPLv2+ / LGPLv2.1+.
  Bản dựng: https://github.com/shinchiro/mpv-winbuild-cmake
  Mã nguồn: https://github.com/mpv-player/mpv
ffmpeg.exe: FFmpeg (https://ffmpeg.org), bản dựng GPL (kèm x264, LAME...).
  Bản dựng: https://github.com/BtbN/FFmpeg-Builds
  Mã nguồn: https://git.ffmpeg.org/ffmpeg.git
"""


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    zip_path = os.path.join(out, "components.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in ("libmpv-2.dll", "ffmpeg.exe"):
            z.write(os.path.join(src, name), name)
        z.writestr("NOTICE.txt", NOTICE)
    digest = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
    with open(zip_path + ".sha256", "w", encoding="ascii") as f:
        f.write(f"{digest}  components.zip\n")
    print(zip_path, os.path.getsize(zip_path), digest)


if __name__ == "__main__":
    main()
