' PM 平台对接隧道保活 - windowless launcher（批 #84 A 路线 · 循 run_api_hidden.vbs 先例）
' launched via schtasks (pm-tunnel-keepalive, onlogon): wscript.exe tunnel_keepalive_hidden.vbs
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\1\Desktop\pm-platform\deploy"
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File tunnel_keepalive.ps1", 0, False
