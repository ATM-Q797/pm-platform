' pm-platform desktop one-click entry (ASCII-only: WSH reads ANSI/GBK, no UTF-8 Chinese here)
' Usage: wscript open_platform.vbs             -> start missing services hidden, wait, open browser
'        wscript open_platform.vbs --no-browser -> ensure services only (exit 0 = ready, 1 = not ready)
Option Explicit

Dim sh, fso, root, i, ok, arg, noBrowser, rc, startErr, miss
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
noBrowser = False
For Each arg In WScript.Arguments
    If LCase(arg) = "--no-browser" Then noBrowser = True
Next

' missing service -> start via existing hidden scheduled tasks (no terminal window)
startErr = ""
If Not PortOpen(8000) Then
    rc = sh.Run("schtasks /run /tn pm-api-dev", 0, True)
    If rc <> 0 Then startErr = startErr & "pm-api-dev(rc=" & rc & ") "
End If
If Not PortOpen(5173) Then
    rc = sh.Run("schtasks /run /tn pm-web-dev", 0, True)
    If rc <> 0 Then startErr = startErr & "pm-web-dev(rc=" & rc & ") "
End If

' wait until both ports ready: 240 x 500ms sleeps (~120s) plus per-call netstat overhead;
' cold vite start can exceed 60s. If a schtasks start already failed, skip the wait.
ok = False
If startErr = "" Then
    For i = 1 To 240
        If PortOpen(8000) And PortOpen(5173) Then
            ok = True
            Exit For
        End If
        WScript.Sleep 500
    Next
End If

' re-check once more: a port may become ready inside the last Sleep (round-2 #9)
If Not ok Then ok = PortOpen(8000) And PortOpen(5173)

If ok Then
    If Not noBrowser Then sh.Run "http://localhost:5173/", 1, False
Else
    miss = ""
    If Not PortOpen(8000) Then miss = miss & "8000 "
    If Not PortOpen(5173) Then miss = miss & "5173 "
    If noBrowser Then
        WScript.Echo "NOT READY: missing port(s) " & miss & startErr
        WScript.Quit 1
    Else
        MsgBox "Platform services not ready. Missing port(s): " & miss & startErr & _
               "Logs: " & root & "\web.log ; " & root & "\backend\api.log", 48, "PM Platform"
        WScript.Quit 1
    End If
End If

' NOTE: PortOpen only checks that SOMETHING is LISTENING on the port
'       (assumes the platform services own 8000/5173).
'       Anchored literal match with a trailing space: ":8000 " does not match ":80000".
Function PortOpen(p)
    Dim r, q
    q = Chr(34)
    r = sh.Run("cmd /c netstat -ano | findstr LISTENING | findstr /C:" & q & ":" & p & " " & q, 0, True)
    PortOpen = (r = 0)
End Function
