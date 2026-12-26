# Builds "Video Indirici.exe". Needs Python 3.13 with: yt-dlp[default] PySide6-Essentials pyinstaller imageio-ffmpeg
param([string]$Python = 'python', [string]$Out = $PSScriptRoot)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$work = Join-Path $env:TEMP 'video-indirici-build'
New-Item -ItemType Directory -Force $work | Out-Null
$ff = & $Python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'
Copy-Item $ff "$work\ffmpeg.exe" -Force
$ErrorActionPreference = 'Continue'   # PyInstaller writes its progress to the error stream
& $Python -m PyInstaller --noconfirm --clean --onefile --noconsole --log-level ERROR --name 'Video Indirici' `
    --icon "$PSScriptRoot\app\icon.ico" --add-data "$PSScriptRoot\eklenti;eklenti" --add-binary "$work\ffmpeg.exe;." `
    --collect-submodules yt_dlp --collect-all yt_dlp_ejs `
    --exclude-module tkinter --exclude-module imageio_ffmpeg --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick `
    --distpath $Out --workpath "$work\work" --specpath $work main.py
if ($LASTEXITCODE) { throw 'Derleme hatasi' }
'OK: {0:N0} MB' -f ((Get-Item "$Out\Video Indirici.exe").Length / 1MB)
