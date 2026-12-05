# Chia sẻ dashboard qua link công khai (không cần đăng nhập, không cần chung wifi).
#
#   powershell -ExecutionPolicy Bypass -File chia_se_dashboard.ps1
#
# Bật Streamlit trên máy này (cổng 8501) rồi mở Cloudflare Quick Tunnel: Cloudflare cấp một địa chỉ
# https://<ngẫu nhiên>.trycloudflare.com chuyển tiếp về máy này. Ai có link đều mở được.
# Lưu ý: máy này phải bật và chạy script suốt thời gian chia sẻ; mỗi lần chạy lại link sẽ ĐỔI.
# Dừng: Ctrl+C (tắt cả đường hầm lẫn dashboard).

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$port = 8501

$cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
if ($null -ne $cloudflared) { $cloudflared = $cloudflared.Source }
else { $cloudflared = "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe" }
if (-not (Test-Path -LiteralPath $cloudflared)) {
    Write-Host "Chưa có cloudflared. Cài: winget install --id Cloudflare.cloudflared -e" -ForegroundColor Red
    exit 1
}

$busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($null -ne $busy) {
    # Không đưa lên mạng một tiến trình lạ đang giữ cổng (có thể chạy từ thư mục khác, không có
    # .streamlit/config.toml của dự án → lộ stack trace và đường dẫn máy).
    Write-Host "Cổng $port đang bận. Tắt dashboard/chương trình đang dùng cổng này rồi chạy lại." -ForegroundColor Red
    exit 1
}
Write-Host "Đang bật dashboard trên cổng $port ..."
# Chỉ nghe trên localhost: người xem đi qua đường hầm, không ai trong LAN vào thẳng được.
$app = Start-Process python -ArgumentList "-m", "streamlit", "run", "app.py", "--server.port", "$port", `
    "--server.address", "127.0.0.1" -WindowStyle Hidden -PassThru
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    try { Invoke-WebRequest "http://127.0.0.1:$port/_stcore/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; break }
    catch { Start-Sleep -Milliseconds 500 }
}

$log = Join-Path $env:TEMP "cloudflared_dashboard.log"
Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
$tunnel = Start-Process $cloudflared -ArgumentList "tunnel", "--no-autoupdate", "--protocol", "http2", `
    "--url", "http://127.0.0.1:$port", `
    "--logfile", $log -WindowStyle Hidden -PassThru
$url = $null
$deadline = (Get-Date).AddSeconds(90)
while ((Get-Date) -lt $deadline -and $null -eq $url) {
    Start-Sleep -Milliseconds 500
    if (Test-Path -LiteralPath $log) {
        $m = Select-String -LiteralPath $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($null -ne $m) { $url = $m.Matches[0].Value }
    }
}
if ($null -eq $url) {
    Write-Host "Không lấy được link (lỗi 429 = Cloudflare tạm giới hạn, chờ vài phút rồi chạy lại). Nhật ký: $log" -ForegroundColor Red
    Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue
    Stop-Process -Id $app.Id -ErrorAction SilentlyContinue
    exit 1
}
Write-Host ""
Write-Host "LINK DASHBOARD (gửi cho mọi người): $url" -ForegroundColor Green
Write-Host "Giữ cửa sổ này mở. Ctrl+C để dừng chia sẻ."
try { Wait-Process -Id $tunnel.Id }
finally {
    Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue
    Stop-Process -Id $app.Id -ErrorAction SilentlyContinue
}
