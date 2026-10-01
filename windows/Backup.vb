Imports System.IO
Imports System.IO.Compression
Imports System.Text

' Backup and Restore of everything that is the user's own: armonico.ini,
' the shortcuts and their actions, the songs, and the lesson engine's data
' (it keeps history, profiles, recordings and its settings straight in the
' data folder, its DATA_DIR). One plain ZIP with one folder at the top.
'
' Passwords and the bot token are stored with Windows DPAPI ("dpapi:...") and
' only open on the PC and user that wrote them, so they are left out of the
' backup; after a restore on another PC they have to be typed in again.
Public NotInheritable Class Backup

    Public Const InfoFile As String = "backup-info.txt"

    ' Not the user's data: the unpacked engine, run flags, logs, temporary files
    Private Shared ReadOnly SkipDirs As String() = {"engine", "run", "logs", "restore-tmp"}
    Private Shared ReadOnly SkipFiles As String() = {"armonico-notify.png", ".restore.zip", "update-request", "update-status.json", "armonico.ini", "crashes.txt"}

    Private Shared Function Skip(relative As String) As Boolean
        Dim parts = relative.Split({"\"c, "/"c}, StringSplitOptions.RemoveEmptyEntries)
        If parts.Length = 0 Then Return True
        If parts.Length > 1 AndAlso SkipDirs.Contains(parts(0), StringComparer.OrdinalIgnoreCase) Then Return True
        Dim name = parts.Last()
        If parts.Length = 1 AndAlso SkipFiles.Contains(name, StringComparer.OrdinalIgnoreCase) Then Return True
        Dim lower = name.ToLowerInvariant()
        Return lower.EndsWith(".tmp") OrElse lower.Contains(".log") OrElse lower.StartsWith("armonico-diagnostics-") OrElse lower.StartsWith("armonico-backup-")
    End Function

    ' Returns the names of the settings that were left out (DPAPI secrets)
    Public Shared Function Create(target As String) As List(Of String)
        Dim left As New List(Of String)
        Directory.CreateDirectory(AppPaths.DataDir)
        Dim top = Path.GetFileNameWithoutExtension(target)
        Dim tmp = target & ".tmp"
        Using fs As New FileStream(tmp, FileMode.Create, FileAccess.Write)
            Using zip As New ZipArchive(fs, ZipArchiveMode.Create)
                ' armonico.ini without the secrets
                Dim ini As New StringBuilder()
                If File.Exists(AppPaths.SettingsFile) Then
                    For Each row In File.ReadAllLines(AppPaths.SettingsFile)
                        Dim eq = row.IndexOf("="c)
                        If eq > 0 AndAlso row.Substring(eq + 1).Trim().StartsWith("dpapi:", StringComparison.OrdinalIgnoreCase) Then
                            left.Add(row.Substring(0, eq).Trim())
                        Else
                            ini.AppendLine(row)
                        End If
                    Next
                End If
                AddText(zip, top & "/armonico.ini", ini.ToString())

                ' everything else of the user's in the data folder
                For Each f In Directory.EnumerateFiles(AppPaths.DataDir, "*", SearchOption.AllDirectories)
                    Dim rel = Path.GetRelativePath(AppPaths.DataDir, f)
                    If Skip(rel) Then Continue For
                    Try
                        Using src As New FileStream(f, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)
                            Dim e = zip.CreateEntry(top & "/" & rel.Replace("\"c, "/"c), CompressionLevel.Optimal)
                            e.LastWriteTime = File.GetLastWriteTime(f)
                            Using dst = e.Open()
                                src.CopyTo(dst)
                            End Using
                        End Using
                    Catch ex As IOException
                        AppLog.Write("Backup: skipped " & rel & " (" & ex.Message & ")")
                    End Try
                Next

                Dim info As New StringBuilder()
                info.AppendLine("Armonico backup")
                info.AppendLine("version=" & If(Reflection.Assembly.GetExecutingAssembly().GetName().Version?.ToString(), "?"))
                info.AppendLine("created=" & DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"))
                info.AppendLine("computer=" & Environment.MachineName)
                info.AppendLine("left_out=" & String.Join(",", left))
                AddText(zip, top & "/" & InfoFile, info.ToString())
            End Using
        End Using
        File.Move(tmp, target, True)
        AppLog.Write("Backup created: " & target)
        Return left
    End Function

    Private Shared Sub AddText(zip As ZipArchive, name As String, text As String)
        Dim e = zip.CreateEntry(name, CompressionLevel.Optimal)
        Using w As New StreamWriter(e.Open(), New UTF8Encoding(False))
            w.Write(text)
        End Using
    End Sub

    ' ---------- restore ----------

    Public Class RestoreCheck
        Public Ok As Boolean
        Public Problem As String = ""
        Public Top As String = ""
        Public LeftOut As New List(Of String)
        Public Created As String = ""
    End Class

    ' A real Armonico backup: one folder at the top with backup-info.txt and
    ' armonico.ini, and no entry that points outside it.
    Public Shared Function Check(zipPath As String) As RestoreCheck
        Dim r As New RestoreCheck()
        Try
            Using zip = ZipFile.OpenRead(zipPath)
                Dim tops = zip.Entries.Select(Function(e) e.FullName.Replace("\"c, "/"c).Split("/"c)(0)).Distinct().ToList()
                If tops.Count <> 1 Then r.Problem = Lang.T("restore_bad") : Return r
                r.Top = tops(0)
                For Each e In zip.Entries
                    Dim n = e.FullName.Replace("\"c, "/"c)
                    If n.Contains("..") OrElse Path.IsPathRooted(n) OrElse n.Contains(":") Then r.Problem = Lang.T("restore_unsafe", n) : Return r
                Next
                Dim infoEntry = zip.GetEntry(r.Top & "/" & InfoFile)
                If infoEntry Is Nothing OrElse zip.GetEntry(r.Top & "/armonico.ini") Is Nothing Then r.Problem = Lang.T("restore_bad") : Return r
                Using rd As New StreamReader(infoEntry.Open())
                    Dim first = rd.ReadLine()
                    If first <> "Armonico backup" Then r.Problem = Lang.T("restore_bad") : Return r
                    Do
                        Dim l = rd.ReadLine()
                        If l Is Nothing Then Exit Do
                        If l.StartsWith("left_out=") Then r.LeftOut.AddRange(l.Substring(9).Split(","c, StringSplitOptions.RemoveEmptyEntries))
                        If l.StartsWith("created=") Then r.Created = l.Substring(8)
                    Loop
                End Using
            End Using
            r.Ok = True
        Catch ex As Exception
            r.Problem = Lang.T("restore_unreadable", ex.Message)
        End Try
        Return r
    End Function

    ' Unpacks into a side folder first, then copies over the data folder, so a
    ' broken ZIP never leaves half a restore. The current PC's own secrets are
    ' kept when the backup left them out (same PC: nothing to type again).
    ' Returns the settings that still have to be entered again.
    Public Shared Function Apply(zipPath As String, chk As RestoreCheck) As List(Of String)
        Dim side = Path.Combine(AppPaths.DataDir, "restore-tmp")
        If Directory.Exists(side) Then Directory.Delete(side, True)
        Directory.CreateDirectory(side)
        Try
            ZipFile.ExtractToDirectory(zipPath, side, True)
            Dim root = Path.Combine(side, chk.Top)
            Dim current As New Dictionary(Of String, String)(StringComparer.OrdinalIgnoreCase)
            If File.Exists(AppPaths.SettingsFile) Then
                For Each row In File.ReadAllLines(AppPaths.SettingsFile)
                    Dim eq = row.IndexOf("="c)
                    If eq > 0 Then current(row.Substring(0, eq).Trim()) = row.Substring(eq + 1).Trim()
                Next
            End If
            Dim missing As New List(Of String)
            Dim ini = File.ReadAllLines(Path.Combine(root, "armonico.ini")).ToList()
            For Each k In chk.LeftOut
                Dim v As String = Nothing
                If current.TryGetValue(k, v) AndAlso v.StartsWith("dpapi:") AndAlso SecretStore.Unprotect(v) <> "" Then
                    ini.Add(k & "=" & v)
                Else
                    missing.Add(k)
                End If
            Next
            For Each f In Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories)
                Dim rel = Path.GetRelativePath(root, f)
                If rel.Equals(InfoFile, StringComparison.OrdinalIgnoreCase) OrElse rel.Equals("armonico.ini", StringComparison.OrdinalIgnoreCase) Then Continue For
                Dim dst = Path.Combine(AppPaths.DataDir, rel)
                Directory.CreateDirectory(Path.GetDirectoryName(dst))
                File.Copy(f, dst, True)
            Next
            Dim tmpIni = AppPaths.SettingsFile & ".tmp"
            File.WriteAllLines(tmpIni, ini)
            File.Move(tmpIni, AppPaths.SettingsFile, True)
            AppLog.Write("Restore: applied " & zipPath & If(missing.Count > 0, " (to enter again: " & String.Join(", ", missing) & ")", ""))
            Return missing
        Finally
            Try
                Directory.Delete(side, True)
            Catch
            End Try
        End Try
    End Function

End Class
