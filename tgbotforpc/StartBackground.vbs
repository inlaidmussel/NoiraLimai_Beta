' StartBackground.vbs — Бесшумный пассивный запуск PC Assistant в фоне
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strPath = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = strPath

If fso.FileExists(strPath & "\PCAssistant.exe") Then
    WshShell.Run """" & strPath & "\PCAssistant.exe"" --hidden", 0, False
ElseIf fso.FileExists(fso.GetParentFolderName(strPath) & "\.venv\Scripts\pythonw.exe") Then
    WshShell.Run """" & fso.GetParentFolderName(strPath) & "\.venv\Scripts\pythonw.exe"" """ & strPath & "\telegram_userbot.py"" --hidden", 0, False
Else
    WshShell.Run "pythonw.exe """ & strPath & "\telegram_userbot.py"" --hidden", 0, False
End If
