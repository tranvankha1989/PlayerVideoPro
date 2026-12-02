# PlayerzzVideo

Phần mềm xem video và nghe nhạc trên Windows 10/11, kèm công cụ cắt video / MP3, chuyển video sang MP3, ghép file.

## Tính năng
- Phát hầu hết mọi định dạng video / nhạc (mp4, mkv, avi, mov, wmv, flv, webm, mp3, flac, m4a...) nhờ libmpv.
- Danh sách phát (kéo thả, lặp 1 bài / cả danh sách / ngẫu nhiên), nhớ vị trí đang xem, phụ đề, chọn tiếng, tốc độ 0.25x - 3x.
- **Ghim trên cùng**: cửa sổ nằm trên mọi app khác.
- **Cửa sổ nhỏ**: video không viền nổi trên màn hình, kéo để di chuyển, kéo mép để đổi cỡ, chỉnh độ rõ,
  **bấm xuyên** (chuột bấm xuống app bên dưới; tắt bằng Ctrl + Alt + X).
- **Cắt đoạn**: đặt Điểm đầu / Điểm cuối (phím I / O) rồi Cắt. Cắt nhanh giữ nguyên chất lượng, hoặc cắt chính xác từng khung hình.
- **Chuyển sang MP3**: nhiều file một lúc, chọn chất lượng 128 - 320 kbps, hoặc chỉ lấy đoạn đã chọn.
- **Ghép file** và **chỉnh âm lượng file** (tăng / giảm dB hoặc tự cân bằng độ to).
- Tự cài vào máy, tự cập nhật qua GitHub Releases.

## Cài đặt
Tải `PlayerzzVideo.exe` ở mục Releases, mở lên và bấm Cài đặt. Lần chạy đầu app tải thêm bộ phát video và
FFmpeg (khoảng 100 MB, một lần).

## Nhà phát triển
- Chạy từ mã nguồn: `run.bat` (cần Python 3.11 và `pip install -r requirements.txt`; thành phần đặt ở `_deps\components`).
- Kiểm thử: `py -3.11 -m unittest discover -s tests -t .`
- Phát hành: tăng `APP_VERSION` trong `playerzz\config.py`, ghi `release_notes.md`, commit, chạy `scripts\release.bat`.

Dùng mã nguồn mở: [mpv](https://mpv.io) (libmpv), [FFmpeg](https://ffmpeg.org), Qt for Python (PySide6).
