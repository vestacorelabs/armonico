Imports System.IO
Imports System.IO.Compression
Imports System.Text.RegularExpressions
Imports NAudio.Midi
Imports ArmonicoWin.Lang

' Adding songs from the computer (a file dialog, drag and drop, a ZIP, or a
' MIDI file sent to the Telegram bot) and removing them again.
'
' The rules are the ones of the lesson screen's upload (save_upload in
' lessons/piano_game.py), so a song added here and a song added on the lesson
' screen get the same name: unsafe characters become "_", the file always
' ends in ".mid" (the engine only lists *.mid), and a name already taken gets
' " (2)", " (3)"... Nothing is ever overwritten.
Public NotInheritable Class SongLibrary

    ' The same limit as UPLOAD_MAX in piano_game.py
    Public Const MaxBytes As Integer = 4 * 1024 * 1024
    ' A ZIP or a folder with more than this is most likely not a song collection
    Public Const MaxFilesPerImport As Integer = 500

    Private Shared ReadOnly MidiExtensions As String() = {".mid", ".midi", ".kar"}
    Private Shared ReadOnly gate As New Object()

    Public Class Outcome
        Public Property Added As New List(Of String)                         ' song names as saved
        Public Property Skipped As New List(Of Tuple(Of String, String))     ' file name, reason
    End Class

    Public Shared Function IsMidiName(name As String) As Boolean
        Return MidiExtensions.Contains(Path.GetExtension(If(name, "")).ToLowerInvariant())
    End Function

    Public Shared Function IsZipName(name As String) As Boolean
        Return Path.GetExtension(If(name, "")).Equals(".zip", StringComparison.OrdinalIgnoreCase)
    End Function

    ' Anything dropped or picked: MIDI files, folders (with everything inside), ZIPs of MIDI files
    Public Shared Function ImportPaths(paths As IEnumerable(Of String)) As Outcome
        Dim result As New Outcome()
        Dim count = 0
        For Each p In paths
            Try
                If Directory.Exists(p) Then
                    For Each f In Directory.EnumerateFiles(p, "*", SearchOption.AllDirectories).Where(Function(x) IsMidiName(x))
                        If count >= MaxFilesPerImport Then Exit For
                        count += 1
                        ImportFile(f, result)
                    Next
                ElseIf IsZipName(p) Then
                    ImportZip(p, result, count)
                ElseIf File.Exists(p) Then
                    count += 1
                    ImportFile(p, result)
                End If
            Catch ex As Exception
                result.Skipped.Add(Tuple.Create(Path.GetFileName(p), ex.Message))
            End Try
            If count >= MaxFilesPerImport Then Exit For
        Next
        Return result
    End Function

    Private Shared Sub ImportFile(file As String, result As Outcome)
        Dim name = Path.GetFileName(file)
        If Not IsMidiName(name) Then
            result.Skipped.Add(Tuple.Create(name, T("songs_e_notmidi")))
            Return
        End If
        Dim info As New FileInfo(file)
        If info.Length > MaxBytes Then
            result.Skipped.Add(Tuple.Create(name, T("songs_e_toolarge", MaxBytes \ (1024 * 1024))))
            Return
        End If
        AddOne(name, IO.File.ReadAllBytes(file), result)
    End Sub

    Private Shared Sub ImportZip(zipPath As String, result As Outcome, ByRef count As Integer)
        Using z = ZipFile.OpenRead(zipPath)
            For Each entry In z.Entries
                If entry.FullName.EndsWith("/") OrElse Not IsMidiName(entry.Name) Then Continue For
                If count >= MaxFilesPerImport Then Exit For
                count += 1
                If entry.Length > MaxBytes Then
                    result.Skipped.Add(Tuple.Create(entry.Name, T("songs_e_toolarge", MaxBytes \ (1024 * 1024))))
                    Continue For
                End If
                Using s = entry.Open(), m As New MemoryStream()
                    s.CopyTo(m)
                    AddOne(entry.Name, m.ToArray(), result)
                End Using
            Next
        End Using
    End Sub

    Private Shared Sub AddOne(fileName As String, data As Byte(), result As Outcome)
        Dim problem = ""
        Dim saved = Save(fileName, data, problem)
        If saved = "" Then
            result.Skipped.Add(Tuple.Create(fileName, problem))
        Else
            result.Added.Add(saved)
        End If
    End Sub

    ' Checks and saves one MIDI file. Returns the song name it got (without
    ' ".mid"), or "" with the reason in problem.
    Public Shared Function Save(fileName As String, data As Byte(), ByRef problem As String) As String
        problem = ""
        If data Is Nothing OrElse data.Length = 0 Then
            problem = T("songs_e_notmidi")
            Return ""
        End If
        If data.Length > MaxBytes Then
            problem = T("songs_e_toolarge", MaxBytes \ (1024 * 1024))
            Return ""
        End If
        ' the same first test as the engine, then a full read with the same library the player uses
        If data.Length < 4 OrElse data(0) <> AscW("M"c) OrElse data(1) <> AscW("T"c) OrElse data(2) <> AscW("h"c) OrElse data(3) <> AscW("d"c) Then
            problem = T("songs_e_notmidi")
            Return ""
        End If
        Try
            Using m As New MemoryStream(data)
                Dim mf As New MidiFile(m, False)
                If mf.Tracks < 1 Then Throw New InvalidDataException()
                ' a file with no notes plays nothing and would leave the alarm silent
                Dim hasNotes = False
                For ti = 0 To mf.Tracks - 1
                    If mf.Events(ti).OfType(Of NoteOnEvent)().Any(Function(n) n.CommandCode = MidiCommandCode.NoteOn AndAlso n.Velocity > 0) Then hasNotes = True : Exit For
                Next
                If Not hasNotes Then Throw New InvalidDataException()
            End Using
        Catch
            problem = T("songs_e_broken")
            Return ""
        End Try
        SyncLock gate
            Directory.CreateDirectory(AppPaths.SongsDir)
            Dim target = UniquePath(SafeStem(fileName))
            File.WriteAllBytes(target, data)
            Return Path.GetFileNameWithoutExtension(target)
        End SyncLock
    End Function

    ' save_upload: drop .mid/.midi/.kar, keep letters, digits, _, space, - ( ) . and Hebrew, trim " ._"
    Public Shared Function SafeStem(fileName As String) As String
        Dim stem = Regex.Replace(Path.GetFileName(If(fileName, "")), "\.(mid|midi|kar)$", "", RegexOptions.IgnoreCase)
        Dim safe = Regex.Replace(stem, "[^\w \-().֐-׿]", "_").Trim(" "c, "."c, "_"c)
        Return If(safe = "", "uploaded", safe)
    End Function

    Private Shared Function UniquePath(safe As String) As String
        Dim target = Path.Combine(AppPaths.SongsDir, safe & ".mid")
        Dim n = 2
        Do While File.Exists(target)
            target = Path.Combine(AppPaths.SongsDir, $"{safe} ({n}).mid")
            n += 1
        Loop
        Return target
    End Function

    ' ---------- removing ----------

    ' The songs that came with Armonico are copied back on every start
    ' (AppPaths.Prepare), so removing one would not last: only the user's own can go.
    Public Shared Function IsBundled(song As String) As Boolean
        Dim bundled = Path.Combine(AppContext.BaseDirectory, "songs")
        If Not Directory.Exists(bundled) Then Return False
        Return Directory.GetFiles(bundled).Any(Function(f) Path.GetFileNameWithoutExtension(f).Equals(song, StringComparison.OrdinalIgnoreCase))
    End Function

    Public Shared Function FileOf(song As String) As String
        For Each ext In {".mid", ".midi", ".kar"}
            Dim p = Path.Combine(AppPaths.SongsDir, song & ext)
            If File.Exists(p) Then Return p
        Next
        Return Nothing
    End Function

    ' To the Recycle Bin, so a wrong click can be undone from Windows
    Public Shared Sub Remove(song As String)
        Dim p = FileOf(song)
        If p Is Nothing Then Return
        Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(p, Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                                                           Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin)
        ' a song found online has its licence beside it (download_midi in piano_game.py)
        Dim credit = Path.ChangeExtension(p, ".credit.json")
        If File.Exists(credit) Then
            Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(credit, Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                                                               Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin)
        End If
    End Sub

    ' "3 songs added · 1 skipped: x.txt (not a MIDI file)"
    Public Shared Function SummaryText(o As Outcome) As String
        Dim parts As New List(Of String)
        If o.Added.Count = 1 Then
            parts.Add(T("songs_added_one", SongTitles.Title(o.Added(0))))
        ElseIf o.Added.Count > 1 Then
            parts.Add(T("songs_added", o.Added.Count))
        End If
        If o.Skipped.Count > 0 Then
            Dim shown = String.Join(", ", o.Skipped.Take(3).Select(Function(s) $"{s.Item1} ({s.Item2})"))
            If o.Skipped.Count > 3 Then shown &= " …"
            parts.Add(T("songs_skipped", o.Skipped.Count, shown))
        End If
        If parts.Count = 0 Then parts.Add(T("songs_none_found"))
        Return String.Join(" · ", parts)
    End Function

End Class
