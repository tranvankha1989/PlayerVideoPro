"""Cắt, chuyển MP3, ghép, chỉnh âm lượng bằng FFmpeg.

Các hàm *_cmd chỉ tạo dòng lệnh (kiểm thử được, không chạy gì). `run` chạy lệnh và báo tiến độ.
"""
import logging
import os
import re
import subprocess
import threading
from dataclasses import dataclass

log = logging.getLogger(__name__)
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma", ".ac3", ".amr",
              ".ape", ".wv", ".aiff", ".aif", ".dsf", ".dff", ".tta", ".tak", ".mka"}
# Loại lossless FFmpeg chỉ đọc được, không ghi được: cắt / chỉnh âm lượng / ghép xuất ra .flac (vẫn lossless).
READ_ONLY_AUDIO_EXTS = {".ape", ".dsf", ".dff", ".tak"}
# Lossless nén: cắt bằng cách mã hóa lại (không chép nguyên), xem cut_cmd.
REENCODE_CUT_EXTS = {".flac", ".wv", ".tta"} | READ_ONLY_AUDIO_EXTS
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg",
              ".ts", ".m2ts", ".mts", ".3gp", ".vob", ".ogv"}
MEDIA_EXTS = AUDIO_EXTS | VIDEO_EXTS

# Bộ mã hóa âm thanh hợp với từng loại file khi phải mã hóa lại âm thanh.
AUDIO_ENCODERS = {
    ".mp3": ["libmp3lame", "-q:a", "2"],
    ".wav": ["pcm_s16le"],
    ".flac": ["flac"],
    ".aiff": ["pcm_s16be"],
    ".aif": ["pcm_s16be"],
    ".wv": ["wavpack"],
    ".tta": ["tta"],
    ".mka": ["flac"],
    ".ogg": ["libvorbis", "-q:a", "6"],
    ".opus": ["libopus", "-b:a", "160k"],
    ".webm": ["libopus", "-b:a", "160k"],
    ".wma": ["wmav2", "-b:a", "192k"],
    ".wmv": ["wmav2", "-b:a", "192k"],
    ".avi": ["libmp3lame", "-q:a", "2"],
}
DEFAULT_AUDIO_ENCODER = ["aac", "-b:a", "192k"]
# Loại file giữ được video H.264 + âm thanh AAC khi cắt chính xác; loại khác xuất ra .mp4.
EXACT_VIDEO_KEEP_EXT = {".mp4", ".mkv", ".mov", ".m4v"}
MP3_BITRATES = (128, 192, 256, 320)

CREATE_NO_WINDOW = 0x08000000


class FfmpegError(Exception):
    pass


# ------------------------------------------------------------------ thời gian

def fmt_time(seconds, ms=False):
    """83.5 -> "01:23" (ms=True: "01:23.500"); có giờ thì "1:01:23"."""
    if seconds is None or seconds != seconds:  # None hoặc NaN
        seconds = 0
    seconds = max(0.0, float(seconds))
    total_ms = int(round(seconds * 1000))
    if not ms:
        total_ms = (total_ms // 1000) * 1000
    h, rest = divmod(total_ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, millis = divmod(rest, 1000)
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
    return f"{text}.{millis:03d}" if ms else text


def parse_time(text):
    """ "1:23", "01:02:03.5", "83.2", "83,2" -> giây; None nếu sai."""
    text = (text or "").strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        return None
    try:
        values = [float(p) for p in parts]
    except ValueError:
        return None
    if any(v < 0 for v in values) or any(v >= 60 for v in values[1:]):
        return None
    total = 0.0
    for v in values:
        total = total * 60 + v
    return total


def file_tag(seconds):
    """Mốc thời gian dùng trong tên file: 83 -> "01m23s", 3723 -> "1h02m03s"."""
    seconds = int(max(0, seconds or 0))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m:02d}m{s:02d}s"


def unique_path(path):
    """Không ghi đè file có sẵn: thêm " (1)", " (2)"... vào tên."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def out_path(src, suffix, ext=None, folder=None):
    base = os.path.splitext(os.path.basename(src))[0]
    ext = ext or os.path.splitext(src)[1]
    if ext.lower() in READ_ONLY_AUDIO_EXTS:
        ext = ".flac"
    return unique_path(os.path.join(folder or os.path.dirname(src), f"{base}_{suffix}{ext}"))


def is_audio_file(path):
    return os.path.splitext(path)[1].lower() in AUDIO_EXTS


# ------------------------------------------------------------------ thông tin file

@dataclass
class MediaInfo:
    duration: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    width: int = 0
    height: int = 0
    fps: float = 0.0


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_VIDEO_RE = re.compile(r"Stream #\d+:\d+.*?: Video: .*?(\d{2,5})x(\d{2,5})")
_FPS_RE = re.compile(r"([\d.]+) (?:fps|tbr)")


def parse_info(text):
    """Đọc phần "Input #0" mà `ffmpeg -i file` in ra."""
    info = MediaInfo()
    text = (text or "").split("Output #", 1)[0]
    match = _DURATION_RE.search(text)
    if match:
        h, m, s = match.groups()
        info.duration = int(h) * 3600 + int(m) * 60 + float(s)
    for line in text.splitlines():
        if "Stream #" not in line:
            continue
        if ": Audio:" in line:
            info.has_audio = True
        elif ": Video:" in line and "(attached pic)" not in line:  # ảnh bìa MP3 không phải video
            video = _VIDEO_RE.search(line)
            if video and not info.has_video:
                info.has_video = True
                info.width, info.height = int(video.group(1)), int(video.group(2))
                fps = _FPS_RE.search(line)
                if fps:
                    try:
                        info.fps = float(fps.group(1))
                    except ValueError:
                        pass
    return info


# ------------------------------------------------------------------ màn hình nghe nhạc

LOSSLESS_CODECS = {"flac", "alac", "ape", "wavpack", "tta", "tak", "mlp", "truehd"}
CODEC_NAMES = {"mp3": "MP3", "aac": "AAC", "flac": "FLAC", "alac": "ALAC", "ape": "APE", "wavpack": "WavPack",
               "tta": "TTA", "tak": "TAK", "vorbis": "OGG Vorbis", "opus": "Opus", "wmav2": "WMA", "wmav1": "WMA",
               "wmapro": "WMA Pro", "wmalossless": "WMA Lossless", "ac3": "AC3", "eac3": "E-AC3", "amr_nb": "AMR",
               "mlp": "MLP", "truehd": "TrueHD"}
_TAG_RE = re.compile(r"^\s{4,6}(title|artist|album_artist|album)\s*:\s(.+)$", re.IGNORECASE)


def _khz(rate):
    return f"{rate / 1000:g} kHz"


def music_details(text, path=""):
    """Từ chữ `ffmpeg -i file` in ra: (tên bài, ca sĩ · album, dòng chất lượng). Thiếu thì chuỗi rỗng."""
    text = (text or "").split("Output #", 1)[0]
    tags = {}
    for line in text.splitlines():
        match = _TAG_RE.match(line)
        if match:
            tags.setdefault(match.group(1).lower(), match.group(2).strip())
    artist = tags.get("artist") or tags.get("album_artist") or ""
    subtitle = "  ·  ".join(x for x in (artist, tags.get("album", "")) if x)
    quality = ""
    line = next((x for x in text.splitlines() if "Stream #" in x and ": Audio:" in x), "")
    codec = re.search(r": Audio: ([A-Za-z0-9_]+)", line)
    if codec:
        codec = codec.group(1).lower()
        rate = re.search(r"(\d+) Hz", line)
        rate = int(rate.group(1)) if rate else 0
        ext = os.path.splitext(path)[1].lower()
        parts = []
        if codec.startswith("dsd"):
            parts = ["DSD" + (str(round(rate * 8 / 44100)) if rate else ""), "Lossless"]
        elif codec.startswith("pcm_") or codec in LOSSLESS_CODECS or codec == "wmalossless":
            name = ("AIFF" if ext in (".aiff", ".aif") else "WAV") if codec.startswith("pcm_") else CODEC_NAMES[codec]
            bits = re.search(r"\((\d+) bit\)", line) or re.match(r"pcm_[a-z]+?(\d+)", codec)
            parts = [name] + ([f"{bits.group(1)}-bit"] if bits else []) + ([_khz(rate)] if rate else []) + ["Lossless"]
        else:
            kbps = re.search(r"(\d+) kb/s", line) or re.search(r"bitrate: (\d+) kb/s", text)
            parts = [CODEC_NAMES.get(codec, codec.upper())] + ([f"{kbps.group(1)} kbps"] if kbps else []) + \
                ([_khz(rate)] if rate else [])
        quality = "  ·  ".join(parts)
    title = tags.get("title") or os.path.splitext(os.path.basename(path))[0]
    return title, subtitle, quality


def cover_cmd(ffmpeg, path):
    """Lấy ảnh bìa gắn trong file nhạc ra PNG (stdout). Không có ảnh bìa thì stdout rỗng; stderr có thông tin file."""
    return [ffmpeg, "-hide_banner", "-nostdin", "-i", path, "-map", "0:v:0?", "-frames:v", "1", "-c:v", "png",
            "-f", "image2pipe", "-"]


SPECTRUM_FPS = 30
SPECTRUM_BANDS = 48
# Độ cao cột (thang log) của nhạc thật thường chỉ nằm trong khoảng này: kéo dãn ra 0..1 để cột nhảy rõ.
SPECTRUM_LOW, SPECTRUM_HIGH = 0.12, 0.30


def spectrum_level(byte):
    return min(1.0, max(0.0, (byte / 255 - SPECTRUM_LOW) / (SPECTRUM_HIGH - SPECTRUM_LOW)))


def spectrum_cmd(ffmpeg, path, start=0.0):
    """Cột sóng nhạc: mỗi khung (1/30 giây) là SPECTRUM_BANDS byte, mỗi byte 0..255 là độ cao một cột
    (trầm bên trái, cao bên phải). FFmpeg vẽ cột rồi thu mỗi cột về 1 điểm ảnh: độ sáng = độ cao."""
    return [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}", "-i", path,
            # 32 kHz: chỉ xét tới 16 kHz (trên nữa gần như không có tiếng, nhất là MP3 / file 96 kHz)
            "-filter_complex", f"[0:a:0]aformat=channel_layouts=mono,aresample=32000,"
            f"showfreqs=s={SPECTRUM_BANDS}x64:mode=bar:"
            f"ascale=log:fscale=log:win_size=2048:rate={SPECTRUM_FPS},format=gray,"
            f"scale={SPECTRUM_BANDS}:1:flags=area", "-f", "rawvideo", "-"]


def probe(ffmpeg, path, timeout=30):
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    text = proc.stderr.decode("utf-8", "replace")
    if "Invalid data found" in text or "No such file" in text:
        raise FfmpegError(f"Không đọc được file: {os.path.basename(path)}")
    return parse_info(text)


# ------------------------------------------------------------------ dòng lệnh

def _base(ffmpeg):
    return [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1"]


def _audio_encoder(dst):
    return list(AUDIO_ENCODERS.get(os.path.splitext(dst)[1].lower(), DEFAULT_AUDIO_ENCODER))


def cut_output_ext(src, exact, info):
    ext = os.path.splitext(src)[1].lower()
    if exact and info.has_video and ext not in EXACT_VIDEO_KEEP_EXT:
        return ".mp4"
    return ".flac" if ext in READ_ONLY_AUDIO_EXTS else ext


def cut_cmd(ffmpeg, src, dst, start, end, exact=False, info=None):
    """Cắt đoạn [start, end] giây.

    exact=False: chép nguyên luồng, rất nhanh, giữ nguyên chất lượng; với video điểm đầu có thể lùi
    về khung hình khóa gần nhất (lệch khoảng 0-2 giây).
    exact=True: mã hóa lại video (H.264) để cắt đúng khung hình. File chỉ có âm thanh luôn chép nguyên
    vì cắt âm thanh đã chính xác.
    """
    info = info or MediaInfo(has_video=not is_audio_file(src), has_audio=True)
    if end <= start:
        raise FfmpegError("Điểm cuối phải sau điểm đầu.")
    cmd = _base(ffmpeg) + ["-ss", f"{start:.3f}", "-i", src, "-t", f"{end - start:.3f}"]
    if exact and info.has_video:
        cmd += ["-map", "0:v:0", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k"]
        if os.path.splitext(dst)[1].lower() in (".mp4", ".m4v", ".mov"):
            cmd += ["-movflags", "+faststart"]
    elif not info.has_video and os.path.splitext(src)[1].lower() in REENCODE_CUT_EXTS:
        # Chép nguyên thì file ghi sai độ dài (FLAC) hoặc cắt lệch cả giây (TTA), APE / DSD không ghi được:
        # mã hóa lại bằng bộ mã lossless, vẫn giữ nguyên chất lượng.
        cmd += ["-map", "0:a:0", "-c:a"] + _audio_encoder(dst)
    else:
        cmd += ["-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-c", "copy", "-avoid_negative_ts", "make_zero"]
    cmd += ["-map_metadata", "0", dst]
    return cmd


def mp3_cmd(ffmpeg, src, dst, bitrate=192, start=None, end=None):
    """Lấy tiếng (luồng âm thanh đầu tiên) ra MP3. start/end: chỉ lấy một đoạn."""
    cmd = _base(ffmpeg)
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", src]
    if end is not None:
        cmd += ["-t", f"{end - (start or 0):.3f}"]
    cmd += ["-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", f"{int(bitrate)}k",
            "-map_metadata", "0", "-id3v2_version", "3", dst]
    return cmd


def volume_cmd(ffmpeg, src, dst, db=0.0, normalize=False, info=None):
    """Tăng/giảm âm lượng (dB) hoặc tự cân bằng độ to (normalize). Video giữ nguyên, chỉ mã hóa lại tiếng."""
    info = info or MediaInfo(has_video=not is_audio_file(src), has_audio=True)
    audio_filter = "loudnorm=I=-16:TP=-1.5:LRA=11" if normalize else f"volume={db:g}dB"
    cmd = _base(ffmpeg) + ["-i", src]
    if info.has_video:
        cmd += ["-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-c", "copy"]
    else:
        cmd += ["-map", "0:a:0"]
    cmd += ["-af", audio_filter, "-c:a"] + _audio_encoder(dst) + ["-map_metadata", "0", dst]
    return cmd


def concat_list_text(files):
    """Nội dung file danh sách cho bộ ghép "concat" của FFmpeg."""
    lines = []
    for path in files:
        escaped = os.path.abspath(path).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    return "\n".join(lines) + "\n"


def concat_fast_cmd(ffmpeg, list_path, dst):
    """Ghép nhanh không mã hóa lại: các file phải cùng loại, cùng độ phân giải (ví dụ cắt từ cùng 1 video)."""
    return _base(ffmpeg) + ["-f", "concat", "-safe", "0", "-i", list_path,
                            "-map", "0:v?", "-map", "0:a?", "-c", "copy", dst]


def _even(n):
    n = int(n)
    return n - (n % 2)


def concat_exact_cmd(ffmpeg, files, infos, dst):
    """Ghép có mã hóa lại: ghép được file khác loại / khác độ phân giải (theo kích thước file đầu tiên)."""
    if len(files) < 2:
        raise FfmpegError("Cần ít nhất 2 file để ghép.")
    videos = [i.has_video for i in infos]
    if any(videos) and not all(videos):
        raise FfmpegError("Không ghép chung video với file chỉ có âm thanh.")
    cmd = _base(ffmpeg)
    for path in files:
        cmd += ["-i", path]
    parts, labels = [], []
    extra = len(files)
    if all(videos):
        first = infos[0]
        w, h = _even(first.width or 1280), _even(first.height or 720)
        fps = first.fps if 5 <= (first.fps or 0) <= 120 else 30
        for i, info in enumerate(infos):
            parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                         f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:g},format=yuv420p[v{i}]")
            if info.has_audio:
                parts.append(f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
            else:  # video không có tiếng: chèn khoảng lặng cho đủ độ dài
                cmd += ["-f", "lavfi", "-t", f"{max(info.duration, 0.1):.3f}", "-i",
                        "anullsrc=r=48000:cl=stereo"]
                parts.append(f"[{extra}:a]aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
                extra += 1
            labels.append(f"[v{i}][a{i}]")
        parts.append("".join(labels) + f"concat=n={len(files)}:v=1:a=1[v][a]")
        cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", dst]
    else:
        for i in range(len(files)):
            parts.append(f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
            labels.append(f"[a{i}]")
        parts.append("".join(labels) + f"concat=n={len(files)}:v=0:a=1[a]")
        cmd += ["-filter_complex", ";".join(parts), "-map", "[a]", "-c:a"] + _audio_encoder(dst) + [dst]
    return cmd


def concat_output_ext(files, infos, exact):
    if exact:
        if all(i.has_video for i in infos):
            return ".mp4"
        first = os.path.splitext(files[0])[1].lower()
        if first in READ_ONLY_AUDIO_EXTS:
            return ".flac"
        return first if first in AUDIO_EXTS else ".mp3"
    return os.path.splitext(files[0])[1].lower()


# ------------------------------------------------------------------ chạy lệnh

def progress_seconds(line):
    """Dòng "out_time_us=12500000" (hoặc out_time_ms, cũng là micro giây) -> 12.5; None nếu không phải."""
    match = re.match(r"out_time_(?:us|ms)=(\d+)", line.strip())
    return int(match.group(1)) / 1_000_000 if match else None


def run(cmd, total=0.0, on_progress=None, cancel=None):
    """Chạy FFmpeg. on_progress(0..1). cancel: threading.Event để dừng giữa chừng.

    Trả về None nếu xong, hoặc chuỗi lỗi. Bị dừng thì trả về "Đã dừng" và xóa file dở dang.
    """
    cancel = cancel or threading.Event()
    dst = cmd[-1]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
    except OSError as e:
        log.warning("Không chạy được FFmpeg: %r", e)
        return f"Không chạy được FFmpeg: {e}"
    errors = []
    reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
    reader.start()
    for raw in proc.stdout:
        if cancel.is_set():
            proc.kill()
            break
        seconds = progress_seconds(raw.decode("ascii", "ignore"))
        if seconds is not None and total > 0 and on_progress:
            on_progress(min(1.0, seconds / total))
    if cancel.is_set():
        proc.kill()
    proc.wait()
    reader.join(timeout=5)
    for pipe in (proc.stdout, proc.stderr):
        try:
            pipe.close()
        except OSError:
            pass
    if cancel.is_set():
        _remove(dst)
        return "Đã dừng"
    if proc.returncode != 0:
        _remove(dst)
        text = (errors[0] if errors else b"").decode("utf-8", "replace").strip()
        log.warning("FFmpeg lỗi (mã %s): %s\n%s", proc.returncode, subprocess.list2cmdline(cmd[1:]), text[-1500:])
        return friendly_error(text) or f"FFmpeg báo lỗi (mã {proc.returncode})"
    if on_progress:
        on_progress(1.0)
    return None


def friendly_error(text):
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return ""
    joined = "\n".join(lines[-4:])
    if ("matches no streams" in joined or "Output file does not contain any stream" in joined
            or "add a trailing '?' to the map" in joined):
        return "File không có tiếng (âm thanh) để xử lý."
    if "Permission denied" in joined:
        return "Không ghi được file kết quả (thư mục bị cấm ghi hoặc file đang mở)."
    if "No space left" in joined:
        return "Ổ đĩa đã đầy."
    return joined[-600:]


def _remove(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
