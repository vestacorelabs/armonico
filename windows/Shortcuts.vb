Imports System.IO

' Key-sequence shortcuts, the same rules as piano_bridge.sh:
'   1 to 3 keys: recognized only if they were all that was played before a pause
'   4 keys or more: recognized the moment the sequence appears while playing
Public Class Shortcuts

    Public Const ShortMax As Integer = 3
    Public Const ShortIdleMs As Integer = 1500
    Public Const BufferTimeoutMs As Integer = 8000
    Public Const MaxBuffer As Integer = 70

    Public Event Fired(name As String, keys As String)

    Private ReadOnly filePath As String
    Private fileStamp As String = ""
    Private ReadOnly entries As New List(Of KeyValuePair(Of String, String))  ' keys -> name
    Private ReadOnly buffer As New List(Of Integer)
    Private lastKey As DateTime = DateTime.MinValue
    Private idleDone As Boolean = True

    Public Sub New(path As String)
        filePath = path
    End Sub

    Public ReadOnly Property Count As Integer
        Get
            Return entries.Count
        End Get
    End Property

    ' Reads the file again only when it changed, so editing it in
    ' Notepad takes effect without restarting the program.
    Public Function Reload() As Boolean
        If Not File.Exists(filePath) Then
            entries.Clear()
            fileStamp = ""
            Return False
        End If
        Dim info As New FileInfo(filePath)
        Dim stamp = info.LastWriteTimeUtc.Ticks.ToString() & ":" & info.Length.ToString()
        If stamp = fileStamp Then Return False
        Dim lines As String()
        Try
            lines = File.ReadAllLines(filePath)
        Catch ex As IOException
            Return False      ' being saved by another program right now; the next key reads it again
        End Try
        fileStamp = stamp
        entries.Clear()
        For Each line In lines
            Dim t = line.Trim()
            If t = "" OrElse t.StartsWith("#") Then Continue For
            Dim bar = t.IndexOf("|"c)
            If bar <= 0 OrElse bar = t.Length - 1 Then Continue For
            Dim keys = Normalize(t.Substring(0, bar))
            If keys <> "" Then entries.Add(New KeyValuePair(Of String, String)(keys, t.Substring(bar + 1).Trim()))
        Next
        Return True
    End Function

    Public Sub OnKey(note As Integer)
        If (Clock.Invoke() - lastKey).TotalMilliseconds > BufferTimeoutMs Then buffer.Clear()
        buffer.Add(note)
        If buffer.Count > MaxBuffer Then buffer.RemoveAt(0)
        lastKey = Clock.Invoke()
        idleDone = False
        ' While a shortcut is being learned the keys are the lesson, not commands,
        ' so they never reach the matching below (see ShortcutsEdit.vb).
        If LearnKey(note) Then Return
        Reload()
        MatchLong()
    End Sub

    ' Called from a timer a few times a second.
    Public Sub OnIdle()
        ' Learning has its own timing (5 s to save, 60 s to give up), so it is
        ' checked first; when nothing is being learned it returns False at once.
        If LearnIdle() Then Return
        If idleDone OrElse buffer.Count = 0 Then Return
        If (Clock.Invoke() - lastKey).TotalMilliseconds < ShortIdleMs Then Return
        idleDone = True
        Reload()
        MatchShort()
    End Sub

    Private Sub MatchLong()
        Dim played = " " & String.Join(" ", buffer) & " "
        For Each e In entries
            If e.Key.Split(" "c).Length <= ShortMax Then Continue For
            If played.Contains(" " & e.Key & " ") Then
                Fire(e)
                Return
            End If
        Next
    End Sub

    Private Sub MatchShort()
        Dim played = String.Join(" ", buffer)
        For Each e In entries
            If e.Key.Split(" "c).Length > ShortMax Then Continue For
            If played = e.Key Then
                Fire(e)
                Return
            End If
        Next
    End Sub

    Private Sub Fire(e As KeyValuePair(Of String, String))
        buffer.Clear()
        RaiseEvent Fired(e.Value, e.Key)
    End Sub

    Private Shared Function Normalize(keys As String) As String
        Dim parts = keys.Split({" "c, ControlChars.Tab}, StringSplitOptions.RemoveEmptyEntries)
        For Each p In parts
            Dim n As Integer
            If Not Integer.TryParse(p, n) OrElse n < 0 OrElse n > 127 Then Return ""
        Next
        Return String.Join(" ", parts)
    End Function

End Class
