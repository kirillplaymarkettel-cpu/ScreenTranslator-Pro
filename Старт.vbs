Option Explicit

Dim fso, shell, currentDir, mainScript, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

currentDir = fso.GetParentFolderName(WScript.ScriptFullName)
mainScript = fso.BuildPath(currentDir, "main.py")

If Not fso.FileExists(mainScript) Then
    MsgBox "Не найден файл запуска:" & vbCrLf & mainScript, vbCritical, "ScreenTranslator Pro v3.2"
    WScript.Quit 1
End If

shell.CurrentDirectory = currentDir
cmd = "pythonw.exe """ & mainScript & """"

On Error Resume Next
shell.Run cmd, 0, False
If Err.Number <> 0 Then
    MsgBox "Не удалось запустить pythonw.exe." & vbCrLf & _
           "Убедитесь, что установлен Python 3.10-3.12 (Add Python to PATH) " & _
           "и запущен скрипт «Установить_зависимости.bat»." & vbCrLf & vbCrLf & _
           "Ошибка: " & Err.Description, vbCritical, "ScreenTranslator Pro v3.2"
    Err.Clear
    WScript.Quit 1
End If
On Error GoTo 0