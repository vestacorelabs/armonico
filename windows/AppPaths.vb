Imports System.IO
Imports Microsoft.Win32

' Where Armonico keeps its files on Windows, and the "start with Windows" switch.
' Settings live in %LOCALAPPDATA%\Armonico and not next to Armonico.exe, because
' a program folder (Downloads, Program Files) is the wrong place for data:
' Program Files is not writable without admin, and Downloads gets cleaned.
Public Module AppPaths

    Public ReadOnly DataDir As String = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Armonico")
    Public ReadOnly SongsDir As String = Path.Combine(DataDir, "songs")
    Public ReadOnly SettingsFile As String = Path.Combine(DataDir, "armonico.ini")
    Public ReadOnly ShortcutsFile As String = Path.Combine(DataDir, "shortcuts.conf")

    Private Const RunKey As String = "Software\Microsoft\Windows\CurrentVersion\Run"
    Private Const RunName As String = "Armonico"

    ' First run: create the folders and copy what came in the ZIP (the songs,
    ' the example shortcuts file, and the settings of version 0.1 if it was used).
    ' Nothing is ever overwritten, so the user's own files are safe.
    Public Sub Prepare()
        Directory.CreateDirectory(SongsDir)
        Dim exeDir = AppContext.BaseDirectory
        Dim bundled = Path.Combine(exeDir, "songs")
        If Directory.Exists(bundled) Then
            For Each f In Directory.GetFiles(bundled, "*.mid")
                Dim target = Path.Combine(SongsDir, Path.GetFileName(f))
                If Not File.Exists(target) Then File.Copy(f, target)
            Next
        End If
        CopyIfMissing(Path.Combine(exeDir, "shortcuts.conf"), ShortcutsFile)
        CopyIfMissing(Path.Combine(exeDir, "armonico.ini"), SettingsFile)
    End Sub

    Private Sub CopyIfMissing(source As String, target As String)
        Try
            If File.Exists(source) AndAlso Not File.Exists(target) Then File.Copy(source, target)
        Catch
        End Try
    End Sub

    ' The per-user Run key: no admin needed, and it only affects this user.
    ' "--tray" makes Armonico start hidden next to the clock.
    Public Property StartWithWindows As Boolean
        Get
            Using k = Registry.CurrentUser.OpenSubKey(RunKey)
                Return k IsNot Nothing AndAlso k.GetValue(RunName) IsNot Nothing
            End Using
        End Get
        Set(value As Boolean)
            Using k = Registry.CurrentUser.CreateSubKey(RunKey)
                If value Then
                    k.SetValue(RunName, """" & Environment.ProcessPath & """ --tray")
                Else
                    k.DeleteValue(RunName, False)
                End If
            End Using
        End Set
    End Property

End Module
