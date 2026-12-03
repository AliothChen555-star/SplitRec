# SplitRec Spike S1 - real Desktop Duplication multi-region capture
# Run this in YOUR OWN PowerShell window (unlocked desktop), not through the AI agent:
#   powershell -ExecutionPolicy Bypass -File x:\Work\SplitRec\spikes\s1_ddagrab.ps1
# It records ~3 seconds of monitor 0 into 3 regions, then verifies them. Paste the output back.
param(
    [string]$FFmpegDir = "F:\ffmpeg-master-latest-win64-gpl-shared\bin",
    [string]$Out = (Join-Path $PSScriptRoot "out_s1")
)
$ErrorActionPreference = "Continue"
$ff = Join-Path $FFmpegDir "ffmpeg.exe"
$verify = "x:\Work\desktop-capture-skills\skills\ffmpeg-screen-capture\scripts\verify_outputs.py"
New-Item -ItemType Directory -Force $Out | Out-Null
Remove-Item (Join-Path $Out "*.mkv") -ErrorAction SilentlyContinue
$env:PATH = "$FFmpegDir;$env:PATH"

$graph = "ddagrab=output_idx=0:framerate=30:draw_mouse=1,hwdownload,format=bgra,split=3[s1][s2][s3];" +
         "[s1]crop=640:360:0:0,format=nv12[o1];[s2]crop=480:480:640:0,format=nv12[o2];[s3]crop=320:240:100:400,format=nv12[o3]"

function Run-Case([string]$name, [string[]]$encArgs2) {
    Write-Host "`n=== $name ==="
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $argv = @("-hide_banner", "-loglevel", "error", "-y", "-filter_complex", $graph,
        "-map", "[o1]", "-frames:v", "90", "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "24", "-b:v", "0", (Join-Path $Out "$name-1.mkv")) +
        @("-map", "[o2]", "-frames:v", "90") + $encArgs2 + @((Join-Path $Out "$name-2.mkv")) +
        @("-map", "[o3]", "-frames:v", "90", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", (Join-Path $Out "$name-3.mkv"))
    & $ff @argv 2>&1 | Select-Object -First 5 | ForEach-Object { Write-Host "  $_" }
    Write-Host ("  exit={0}  elapsed={1:N1}s" -f $LASTEXITCODE, $sw.Elapsed.TotalSeconds)
    python $verify (Join-Path $Out "$name-*.mkv")
}

Run-Case "nvenc_nvenc_x264" @("-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "24", "-b:v", "0")
Run-Case "nvenc_qsv_x264"   @("-c:v", "h264_qsv", "-global_quality", "24")

Write-Host "`nDone. Files in $Out (delete them after checking)."

