# Builds the two Windows example packages (both caption the game's voice chat):
#   dist\ArcaneMP-Voice-Subtitles-Overlay\   passive overlay only (recommended)
#   dist\ArcaneMP-Voice-Subtitles-InGame\    overlay + experimental in-game DLL
#
# Needs: 64-bit Python 3.10+ (3.12 tested), Visual Studio 2022 (C++ workload) and CMake.
# Run from the repository root:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

# 1. The in-game DLL
cmake -S ingame -B ingame\build -A x64
cmake --build ingame\build --config Release --target arcane_captions_ingame
$dll = "ingame\build\Release\arcane_captions_ingame.dll"
if (-not (Test-Path $dll)) { throw "DLL build failed" }

# 2. The audio capture helper (process loopback)
cmake -S native\capture -B native\capture\build -A x64
cmake --build native\capture\build --config Release
$capture = "native\capture\build\Release\arcane_capture.exe"
if (-not (Test-Path $capture)) { throw "capture helper build failed" }

# 3. The voice model for telling speakers apart (Apache-2.0), bundled so the
#    app works without fetching it. Whisper models download on first use.
New-Item -ItemType Directory -Force build\models | Out-Null
$speaker = "build\models\3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
if (-not (Test-Path $speaker)) {
  Invoke-WebRequest -Uri "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx" -OutFile $speaker
}

# 4. Two app builds
$common = @("--noconfirm", "--windowed",
  "--collect-data", "arcane_subtitles",
  "--collect-data", "faster_whisper",        # Silero VAD model
  "--collect-binaries", "ctranslate2",
  "--collect-all", "sherpa_onnx",
  "--collect-binaries", "onnxruntime",
  "--add-binary", "$capture;.",
  "--add-data", "$speaker;models",
  "run_subtitles.py")
python -m PyInstaller --name "ArcaneMP-Voice-Subtitles-Overlay" @common
python -m PyInstaller --name "ArcaneMP-Voice-Subtitles-InGame" --add-binary "$dll;." @common

Copy-Item README.md dist\ArcaneMP-Voice-Subtitles-Overlay\
Copy-Item README.md dist\ArcaneMP-Voice-Subtitles-InGame\
Copy-Item ingame\README.md dist\ArcaneMP-Voice-Subtitles-InGame\IN-GAME-MODE.md

# The optional server resource, for server owners (tests left out)
foreach ($d in "Overlay", "InGame") {
  $res = "dist\ArcaneMP-Voice-Subtitles-$d\server-resource\voice-subtitles"
  New-Item -ItemType Directory -Force $res | Out-Null
  Copy-Item -Recurse arcanemp-resource\voice-subtitles\package.json, arcanemp-resource\voice-subtitles\README.md, arcanemp-resource\voice-subtitles\server, arcanemp-resource\voice-subtitles\client $res
}

# Each zip holds one folder, so extracting it doesn't scatter files.
Compress-Archive -Force dist\ArcaneMP-Voice-Subtitles-Overlay dist\ArcaneMP-Voice-Subtitles-Overlay.zip
Compress-Archive -Force dist\ArcaneMP-Voice-Subtitles-InGame dist\ArcaneMP-Voice-Subtitles-InGame.zip
Write-Host "Done: dist\ArcaneMP-Voice-Subtitles-Overlay.zip and dist\ArcaneMP-Voice-Subtitles-InGame.zip"
