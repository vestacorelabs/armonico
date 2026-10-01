Imports System.IO
Imports System.IO.Compression
Imports System.Runtime.InteropServices
Imports System.Text
Imports Microsoft.Win32

' "Create diagnostics file": one ZIP on the Desktop with everything needed to
' look at a problem: the logs, the settings (with passwords and tokens hidden),
' the shortcuts file, and what this computer is (Windows, .NET, MIDI devices).
Public NotInheritable Class Diagnostics

    ' Values that must never leave the computer. key_low / key_high / stop_key
    ' are note numbers, not secrets, so a "key" only counts when its value is not a number.
    Public Shared Function IsSecret(name As String, value As String) As Boolean
        Dim k = name.ToLowerInvariant()
        Dim v = If(value, "").Trim()
        If v.StartsWith("dpapi:", StringComparison.OrdinalIgnoreCase) Then Return True
        For Each word In {"pass", "token", "secret", "pwd", "auth", "cookie", "session"}
            If k.Contains(word) Then Return True
        Next
        If k.Contains("key") Then
            Dim n As Double
            If v = "" OrElse Double.TryParse(v, Globalization.NumberStyles.Float, Globalization.CultureInfo.InvariantCulture, n) Then Return False
            Return True
        End If
        Return False
    End Function

    Public Shared Function RedactIni(lines As IEnumerable(Of String)) As String
        Dim sb As New StringBuilder()
        For Each row In lines
            Dim eq = row.IndexOf("="c)
            If eq > 0 AndAlso IsSecret(row.Substring(0, eq).Trim(), row.Substring(eq + 1)) Then
                sb.AppendLine(row.Substring(0, eq).Trim() & "=***")
            Else
                sb.AppendLine(row)
            End If
        Next
        Return sb.ToString()
    End Function

    Private Shared Function WindowsVersion() As String
        Dim s = RuntimeInformation.OSDescription
        Try
            Using k = Registry.LocalMachine.OpenSubKey("SOFTWARE\Microsoft\Windows NT\CurrentVersion")
                If k IsNot Nothing Then
                    s &= $" | {k.GetValue("ProductName")} {k.GetValue("DisplayVersion")} build {k.GetValue("CurrentBuild")}.{k.GetValue("UBR")}"
                End If
            End Using
        Catch
        End Try
        Return s
    End Function

    ' extra: lines the window adds (keyboard state, theme, etc.)
    Public Shared Function Create(extra As IEnumerable(Of String)) As String
        Dim desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory)
        If desktop = "" OrElse Not Directory.Exists(desktop) Then desktop = AppPaths.DataDir
        Dim target = Path.Combine(desktop, $"Armonico-diagnostics-{DateTime.Now:yyyy-MM-dd-HHmm}.zip")
        Dim tmp = target & ".tmp"
        Using fs As New FileStream(tmp, FileMode.Create, FileAccess.Write)
            Using zip As New ZipArchive(fs, ZipArchiveMode.Create)
                ' about this computer
                Dim info As New StringBuilder()
                info.AppendLine("Armonico " & If(Reflection.Assembly.GetExecutingAssembly().GetName().Version?.ToString(), "?"))
                info.AppendLine("Created: " & DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss zzz"))
                info.AppendLine("Windows: " & WindowsVersion())
                info.AppendLine(".NET: " & RuntimeInformation.FrameworkDescription & " (" & RuntimeInformation.ProcessArchitecture.ToString() & ")")
                info.AppendLine("Program: " & Environment.ProcessPath)
                info.AppendLine("Data folder: " & AppPaths.DataDir)
                info.AppendLine("Culture: " & Globalization.CultureInfo.CurrentUICulture.Name)
                info.AppendLine()
                info.AppendLine("MIDI inputs:")
                Try
                    For Each n In PianoLink.InputNames() : info.AppendLine("  " & n) : Next
                Catch ex As Exception
                    info.AppendLine("  (error: " & ex.Message & ")")
                End Try
                info.AppendLine("MIDI outputs:")
                Try
                    For Each n In PianoLink.OutputNames() : info.AppendLine("  " & n) : Next
                Catch ex As Exception
                    info.AppendLine("  (error: " & ex.Message & ")")
                End Try
                If extra IsNot Nothing Then
                    info.AppendLine()
                    For Each l In extra : info.AppendLine(l) : Next
                End If
                AddText(zip, "system.txt", info.ToString())

                ' settings, with secrets hidden
                If File.Exists(AppPaths.SettingsFile) Then AddText(zip, "armonico.ini", RedactIni(ReadShared(AppPaths.SettingsFile).Split({vbCrLf, vbLf}, StringSplitOptions.None)))
                If File.Exists(AppPaths.ShortcutsFile) Then AddText(zip, "shortcuts.conf", ReadShared(AppPaths.ShortcutsFile))

                ' logs: Armonico's own and the lesson engine's
                For Each f In AppLog.Files()
                    AddText(zip, "logs/" & Path.GetFileName(f), ReadShared(f))
                Next
                For Each f In {"engine.log", "engine.log.1"}
                    Dim p = Path.Combine(AppPaths.DataDir, f)
                    If File.Exists(p) Then AddText(zip, "logs/" & f, ReadShared(p))
                Next
            End Using
        End Using
        File.Move(tmp, target, True)
        AppLog.Write("Diagnostics file created: " & target)
        Return target
    End Function

    ' the logs are open for writing while this runs, so they are read with sharing allowed
    Private Shared Function ReadShared(path As String) As String
        Try
            Using fs As New FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite Or FileShare.Delete)
                Using r As New StreamReader(fs, Encoding.UTF8)
                    Return r.ReadToEnd()
                End Using
            End Using
        Catch ex As Exception
            Return "(could not read: " & ex.Message & ")"
        End Try
    End Function

    Private Shared Sub AddText(zip As ZipArchive, name As String, text As String)
        Dim e = zip.CreateEntry(name, CompressionLevel.Optimal)
        Using w As New StreamWriter(e.Open(), New UTF8Encoding(False))
            w.Write(text)
        End Using
    End Sub

    Public Shared Sub ShowInExplorer(file As String)
        Try
            Process.Start("explorer.exe", "/select,""" & file & """")
        Catch
        End Try
    End Sub

End Class
