Imports System.IO

' Small things Program.vb needs before the window exists: one value from
' armonico.ini, and waiting for the previous copy after a restart (Restore).
Public NotInheritable Class AppStart

    Public Shared Function IniValue(key As String) As String
        Try
            If Not File.Exists(AppPaths.SettingsFile) Then Return ""
            For Each row In File.ReadAllLines(AppPaths.SettingsFile)
                Dim eq = row.IndexOf("="c)
                If eq > 0 AndAlso row.Substring(0, eq).Trim().Equals(key, StringComparison.OrdinalIgnoreCase) Then Return row.Substring(eq + 1).Trim()
            Next
        Catch
        End Try
        Return ""
    End Function

    ' start_mode=window: a start with Windows ("--tray") opens the window anyway
    Public Shared Function StartHidden(args As IEnumerable(Of String)) As Boolean
        Dim tray = args.Any(Function(a) a.Equals("--tray", StringComparison.OrdinalIgnoreCase))
        Return tray AndAlso Not IniValue("start_mode").Equals("window", StringComparison.OrdinalIgnoreCase)
    End Function

    ' "--after <pid>": started by the copy that is restarting itself; wait (up to
    ' 15 s) until it has ended and let go of the single-instance lock
    Public Shared Sub WaitForPrevious(args As String())
        For i = 0 To args.Length - 2
            If args(i).Equals("--after", StringComparison.OrdinalIgnoreCase) Then
                Dim pid As Integer
                If Integer.TryParse(args(i + 1), pid) Then
                    Try
                        Using p = Process.GetProcessById(pid)
                            p.WaitForExit(15000)
                        End Using
                    Catch
                        ' already gone
                    End Try
                End If
            End If
        Next
    End Sub

    ' "--backup <folder>": -1 when the switch is not there, 0 done, 1 failed
    Public Shared Function RunBackupSwitch(args As String()) As Integer
        For i = 0 To args.Length - 1
            If Not args(i).Equals("--backup", StringComparison.OrdinalIgnoreCase) Then Continue For
            Try
                Dim folder = If(i + 1 < args.Length, args(i + 1), Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments))
                Directory.CreateDirectory(folder)
                Backup.Create(Path.Combine(folder, $"Armonico-backup-{DateTime.Now:yyyy-MM-dd-HHmm}.zip"))
                Return 0
            Catch ex As Exception
                AppLog.Write("Backup (--backup): " & ex.Message)
                Return 1
            End Try
        Next
        Return -1
    End Function

    ' Starts a fresh copy that waits for this one, then the caller closes this one
    Public Shared Sub RestartLater()
        Dim psi As New ProcessStartInfo(Environment.ProcessPath) With {.UseShellExecute = False}
        psi.ArgumentList.Add("--after")
        psi.ArgumentList.Add(Environment.ProcessId.ToString())
        Process.Start(psi)
    End Sub

End Class
