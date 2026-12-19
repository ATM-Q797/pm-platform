# PM 平台对接隧道保活（批 #84 A 路线）：
# 本机 -> 服务器(10.53.9.38:22) 反向隧道，把本机 8765 映射为服务器回环 127.0.0.1:18765。
# 断线自动重连（5s 间隔）；日志落本脚本旁 tunnel_keepalive.log。
$log = Join-Path $PSScriptRoot 'tunnel_keepalive.log'
function Write-Log($msg) {
  try { Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding utf8 } catch {}
}
Write-Log "keepalive loop start (pid=$PID)"
while ($true) {
  Write-Log "ssh tunnel attempt..."
  & ssh -N -R 127.0.0.1:18765:127.0.0.1:8765 `
      -o ServerAliveInterval=30 -o ServerAliveCountMax=3 `
      -o ExitOnForwardFailure=yes -o ConnectTimeout=10 `
      -o BatchMode=yes -o StrictHostKeyChecking=accept-new `
      root@10.53.9.38 2>> $log
  Write-Log ("ssh exited code=" + $LASTEXITCODE + " -> retry in 5s")
  Start-Sleep -Seconds 5
}
