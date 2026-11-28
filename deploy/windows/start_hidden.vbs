' Starts run_forever.cmd without a console window. Put a shortcut to this file into shell:startup.
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
CreateObject("WScript.Shell").Run """" & dir & "\run_forever.cmd""", 0, False
