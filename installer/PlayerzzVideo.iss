; File cài đặt PlayerzzVideo (Inno Setup 7). Chỉ build 1 lần (người dùng yêu cầu 02/12/2026); các bản sau
; phát hành qua tự cập nhật, không cần build lại file này.
; Build: "C:\Program Files\Inno Setup 7\ISCC.exe" /DAppVersion=1.0.1 installer\PlayerzzVideo.iss
;
; Cách hoạt động: Setup chép PlayerzzVideo.exe + thư mục components (libmpv-2.dll, ffmpeg.exe) vào
; %LOCALAPPDATA%\Programs\PlayerzzVideo, rồi chạy "PlayerzzVideo.exe --install-to <thư mục>" để chính app
; ghi mục gỡ cài đặt, lối tắt, "Mở bằng" (giống khi cài từ exe) và mở app. Gỡ cài đặt do app làm
; (Settings > Apps), nên Setup không tạo mục gỡ riêng.

#ifndef AppVersion
  #define AppVersion "1.0.1"
#endif
#define Root ".."

[Setup]
AppId={{8F3C2A51-6D1E-4B7A-9C55-5A1E2F7B9D10}
AppName=PlayerzzVideo
AppVersion={#AppVersion}
AppPublisher=PlayerzzVideo
AppPublisherURL=https://github.com/tranvankha1989/PlayerzzVideo
DefaultDirName={localappdata}\Programs\PlayerzzVideo
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
CreateUninstallRegKey=no
Uninstallable=no
UsePreviousAppDir=no
OutputDir={#Root}\installer_output
OutputBaseFilename=PlayerzzVideo_Setup
SetupIconFile={#Root}\build\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
WizardStyle=modern
ShowLanguageDialog=no

[Languages]
Name: "vi"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupAppTitle=Cài đặt
SetupWindowTitle=Cài đặt %1
WelcomeLabel1=Cài đặt [name]
WelcomeLabel2=Chương trình sẽ cài [name/ver] vào máy.%n%nPlayerzzVideo: xem video, nghe nhạc, cắt video / MP3, chuyển video sang MP3, ghim cửa sổ trên cùng.%n%nBấm Tiếp tục để cài.
ButtonNext=&Tiếp tục >
ButtonBack=< &Quay lại
ButtonInstall=&Cài đặt
ButtonCancel=Hủy
ButtonFinish=&Xong
ButtonYes=&Có
ButtonNo=&Không
SelectTasksDesc=Chọn thêm
SelectTasksLabel2=Chọn các mục muốn có rồi bấm Tiếp tục.
InstallingLabel=Đang cài [name] vào máy, vui lòng chờ...
WizardInstalling=Đang cài
FinishedHeadingLabel=Đã cài xong [name]
FinishedLabelNoIcons=Đã cài xong [name]. App sẽ tự mở.
FinishedLabel=Đã cài xong [name]. App sẽ tự mở.
ExitSetupTitle=Thoát cài đặt
ExitSetupMessage=Chưa cài xong. Thoát bây giờ thì app chưa được cài.%n%nVẫn thoát?
StatusExtractFiles=Đang chép file...
StatusRunProgram=Đang hoàn tất...

[Tasks]
Name: "desktopicon"; Description: "Tạo lối tắt ngoài Desktop"

[Files]
Source: "{#Root}\release\PlayerzzVideo.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\_deps\components\libmpv-2.dll"; DestDir: "{app}\components"; Flags: ignoreversion
Source: "{#Root}\_deps\components\ffmpeg.exe"; DestDir: "{app}\components"; Flags: ignoreversion

[Run]
Filename: "{app}\PlayerzzVideo.exe"; Parameters: "--install-to ""{app}"""; Tasks: desktopicon; Flags: nowait
Filename: "{app}\PlayerzzVideo.exe"; Parameters: "--install-to ""{app}"" --no-desktop"; Tasks: not desktopicon; Flags: nowait
