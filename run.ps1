$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Free port 8765 if an old instance is running
$existing = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
foreach ($conn in $existing) {
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
}

if (-not (Test-Path "$root\frontend\dist\index.html")) {
    Write-Host "Building SONIQ Frontend..." -ForegroundColor Cyan
    Push-Location "$root\frontend"
    bun run build
    Pop-Location
}

Write-Host "Starting SONIQ System Tray Controller..." -ForegroundColor Cyan
Start-Process -FilePath "$root\backend\.venv\Scripts\pythonw.exe" -ArgumentList "`"$root\backend\soniq_tray.py`"" -WorkingDirectory "$root\backend" -WindowStyle Hidden

Write-Host "Starting SONIQ Local Server & Auto-Enabling Whole-System Boost..." -ForegroundColor Green
Start-Job -ScriptBlock {
    $base = "http://127.0.0.1:8765"
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $null = Invoke-RestMethod -Uri "$base/api/v1/health" -TimeoutSec 2
            $vol = Invoke-RestMethod -Uri "$base/api/v1/windows/volume" -TimeoutSec 3
            if ($vol.vbcable_installed) {
                $cfg = @{
                    mode = "bypass"
                    volume_boost_db = 18.0
                    maximizer_intensity = 0.80
                    bass_punch_db = 5.0
                    clarity_boost_db = 4.5
                    multiband_comp_enabled = $true
                    eq_preset = "broadcast_voice"
                    spatial_mode = "stereo"
                    sample_rate = 48000
                } | ConvertTo-Json
                $null = Invoke-RestMethod -Uri "$base/api/v1/live/system-boost/start" -Method Post -ContentType "application/json" -Body $cfg
            }
            Start-Process $base
            break
        } catch {}
    }
} | Out-Null

Push-Location "$root\backend"
& "$root\backend\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765
Pop-Location
