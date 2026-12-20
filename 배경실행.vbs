' Electrical Facility Manager v1.3.0 - Start server in background (no console window)
Option Explicit
Dim fso, shell, baseDir, cmd, env
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir

On Error Resume Next
Set env = shell.Environment("PROCESS")
env("PYTHONUTF8") = "1"
env("PYTHONIOENCODING") = "utf-8"
On Error GoTo 0

If fso.FileExists(baseDir & "\python\python.exe") Then
    cmd = """" & baseDir & "\python\python.exe"" server.py --open"
    shell.Run cmd, 0, False
    WScript.Quit 0
End If

' Fallback 1: python on PATH (window style 0 = completely hidden)
On Error Resume Next
shell.Run "python server.py --open", 0, False
If Err.Number = 0 Then
    On Error GoTo 0
    WScript.Quit 0
End If
Err.Clear

' Fallback 2: py launcher
shell.Run "py -3 server.py --open", 0, False
If Err.Number = 0 Then
    On Error GoTo 0
    WScript.Quit 0
End If
Err.Clear
On Error GoTo 0

MsgBox "[ERROR] Python 3 not found." & vbCrLf & "Please extract the zip file completely first, then run this file again.", vbExclamation, "Electrical Facility Manager"
WScript.Quit 1
