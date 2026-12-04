"""Chỉnh âm thanh lúc phát (không đổi file gốc): kiểu âm thanh chọn nhanh + cân bằng âm lượng.

Dùng bộ lọc âm thanh của FFmpeg có sẵn trong mpv (thuộc tính "af" của mpv, dạng lavfi=[chuỗi bộ lọc]).
Cuối chuỗi luôn có bộ chặn đỉnh để tăng âm không bị rè / vỡ tiếng. Mức tăng / giảm đã đo bằng FFmpeg trên bài thật
(Bass mạnh: dải trầm +5 dB, Rõ giọng: dải giọng +4 dB, âm lượng cả bài gần như giữ nguyên).
"""

# (mã, tên hiển thị, chuỗi bộ lọc FFmpeg)
PRESETS = (
    ("default", "Mặc định", ""),
    ("bass", "Bass mạnh", "bass=g=5:f=100:w=0.7"),
    ("vocal", "Rõ giọng",
     "equalizer=f=200:t=q:w=1:g=-2,equalizer=f=2500:t=q:w=1:g=4,equalizer=f=5000:t=q:w=1.2:g=2"),
    # extrastereo (mở rộng) làm nhạc stereo nhỏ đi ~3 dB: bù lại bằng volume
    ("vivid", "Sống động",
     "volume=3dB,bass=g=5:f=100:w=0.7,equalizer=f=3000:t=q:w=1:g=1.5,treble=g=2.5:f=9000:w=0.7,"
     "extrastereo=m=1.2,crystalizer=i=0.6"),
    # crossfeed: trộn nhẹ 2 bên tai như nghe loa (không bị dồn trong đầu), extrastereo: rộng hơn
    ("headphone", "Tai nghe rộng", "crossfeed=strength=0.25:range=0.5:level_in=1,extrastereo=m=1.3,volume=3dB"),
)
PRESET_KEYS = tuple(key for key, _, _ in PRESETS)
NORMALIZE = "dynaudnorm=f=150:g=13:p=0.75:m=10"  # bài to bài nhỏ, đoạn to đoạn nhỏ về đều nhau
LIMITER = "alimiter=limit=0.97:attack=5:release=50:level=disabled"  # chặn đỉnh, không cho vượt mức gây rè


def filter_chain(preset, normalize):
    """Chuỗi bộ lọc FFmpeg cho kiểu âm thanh + cân bằng âm lượng; "" = phát nguyên gốc."""
    parts = [chain for key, _, chain in PRESETS if key == preset and chain]
    if normalize:
        parts.append(NORMALIZE)
    if not parts:
        return ""
    return ",".join(parts + [LIMITER])


def mpv_af(preset, normalize):
    """Giá trị cho thuộc tính "af" của mpv."""
    chain = filter_chain(preset, normalize)
    return f"lavfi=[{chain}]" if chain else ""
