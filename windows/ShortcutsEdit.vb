Imports System.IO
Imports System.Text

' Managing shortcuts from the program: list, add, delete and learning mode.
' The rules and messages are ported from piano_bridge.sh (shortcut_save,
' shortcut_delete, shortcut_list, on_key, on_idle) so a shortcut behaves the
' same whether it was made on Linux or on Windows.
'
' This is the second half of the Shortcuts class ("Partial"): matching stays
' in Shortcuts.vb untouched, editing lives here, so the tested code is easy to
' tell apart from the new code.
Partial Public Class Shortcuts

    ' Same timings as LEARN_IDLE_MS and LEARN_TIMEOUT in piano_bridge.sh
    Public Const LearnIdleMs As Integer = 5000
    Public Const LearnTimeoutMs As Integer = 60000

    ' A shortcut with 1 to 3 keys waits for a pause; 4 or more fire instantly.
    Public Enum ShortcutMode
        AfterPause
        Instant
    End Enum

    Public Class ShortcutInfo
        Public Property Name As String = ""
        Public Property Keys As String = ""
        Public Property KeyCount As Integer
        Public Property Mode As ShortcutMode
    End Class

    ' Every edit answers with a human message, like the bot's replies on Linux,
    ' so the window and Telegram can both show it without extra wording.
    Public Class ShortcutResult
        Public Property Success As Boolean
        Public Property Message As String = ""
        Public Property Name As String = ""
        Public Property Keys As String = ""
    End Class

    Public Event LearnFinished(name As String, keys As String, message As String, requesterId As String)
    Public Event LearnCancelled(message As String, requesterId As String)
    ' >>> actions
    ' so the actions kept for a shortcut (shortcut-actions.json) go when it goes
    Public Event Deleted(name As String)
    ' <<< actions

    ' The clock is a property so a test can move time forward without waiting.
    ' It defaults to DateTime.Now, which is exactly what the class used before.
    Public Property Clock As Func(Of DateTime) = Function() DateTime.Now

    ' The alarm stop key cannot be a one-key shortcut, or stopping the alarm
    ' would also fire an automation. 36 is the default on Linux and in the window;
    ' the window should set this when the user changes the stop key.
    Public Property StopKey As Integer = 36

    ' True when the last learned sequence was saved; the event carries only the
    ' message, so this lets the caller tell a save from a refusal.
    Public ReadOnly Property LastLearnSucceeded As Boolean
        Get
            Return lastLearnOk
        End Get
    End Property

    Public ReadOnly Property IsLearning As Boolean
        Get
            SyncLock learnLock
                Return learnName IsNot Nothing
            End SyncLock
        End Get
    End Property

    ' Telegram commands arrive on a background thread while keys arrive on the
    ' window's thread. One lock for the file (like flock on Linux) and one for
    ' the learning state keep the two from stepping on each other.
    Private ReadOnly fileLock As New Object()
    Private ReadOnly learnLock As New Object()
    Private learnName As String = Nothing        ' Nothing = not learning
    Private learnRequester As String = ""
    Private learnStarted As DateTime
    Private learnArmed As Boolean                ' set by the first key of the lesson
    Private lastLearnOk As Boolean

    ' ---------- list ----------

    ' Read from the file itself, like shortcut_list, so the list is right even
    ' before the next key makes the matcher reload. Lines the matcher would
    ' ignore (bad numbers, no name) are left out, so the list shows only what works.
    Public Function List() As List(Of ShortcutInfo)
        Dim result As New List(Of ShortcutInfo)
        SyncLock fileLock
            For Each line In ReadLines()
                Dim keys As String = Nothing, name As String = Nothing
                If Not ParseLine(line, keys, name) Then Continue For
                Dim n = keys.Split(" "c).Length
                result.Add(New ShortcutInfo With {
                    .Name = name, .Keys = keys, .KeyCount = n,
                    .Mode = If(n <= ShortMax, ShortcutMode.AfterPause, ShortcutMode.Instant)})
            Next
        End SyncLock
        Return result
    End Function

    ' ---------- add ----------

    Public Function Add(name As String, keys As String) As ShortcutResult
        ' Spaces become underscores so a name stays one word, as on Linux.
        Dim id = If(name, "").Replace(" ", "_")
        ' "|" separates keys from the name in the file. A line break would split
        ' the entry in two; Linux never gets one from Telegram, Windows might.
        If id = "" OrElse id.Contains("|"c) OrElse id.Contains(vbCr) OrElse id.Contains(vbLf) Then
            Return Fail(Msg("sc_m_invalid_name"))
        End If

        Dim parts = If(keys, "").Split({" "c, ControlChars.Tab, ControlChars.Cr, ControlChars.Lf}, StringSplitOptions.RemoveEmptyEntries)
        If parts.Length < 1 OrElse parts.Length > MaxBuffer Then
            Return Fail(Msg("sc_m_count", MaxBuffer))
        End If
        ' Only plain digits, like the [0-9]+ test on Linux: no signs, no letters.
        Dim numbers As New List(Of Integer)
        For Each p In parts
            Dim n As Integer
            If Not p.All(AddressOf Char.IsAsciiDigit) OrElse Not Integer.TryParse(p, n) OrElse n > 127 Then
                Return Fail(Msg("sc_m_bad_key", p))
            End If
            numbers.Add(n)
        Next
        ' Written as plain numbers ("7", not "007"): the player sends plain
        ' numbers, so a padded one would be saved but could never match.
        Dim notes = String.Join(" ", numbers)

        If numbers.Count = 1 AndAlso StopKey > 0 AndAlso numbers(0) = StopKey Then     ' 0: no stop key
            Return Fail(Msg("sc_m_stop_key", StopKey, NoteNameOf(StopKey)))
        End If

        SyncLock fileLock
            Dim lines = ReadLines()
            ' The same melody under another name would make one of them never
            ' fire, so it is refused. The same name is simply replaced below.
            For Each line In lines
                Dim k As String = Nothing, nm As String = Nothing
                If ParseLine(line, k, nm) AndAlso k = notes AndAlso nm <> id Then
                    Return Fail(Msg("sc_m_dup", nm))
                End If
            Next
            Dim kept = lines.Where(Function(l) Not IsEntryFor(l, id)).ToList()
            kept.Add(notes & "|" & id)
            WriteLinesSafely(kept)
        End SyncLock

        Dim count = numbers.Count
        Dim howToTest = Lang.T(If(count <= ShortMax, "sc_m_test_short", "sc_m_test_long"))
        Return New ShortcutResult With {
            .Success = True, .Name = id, .Keys = notes,
            .Message = Lang.ForChat(Lang.T("sc_m_saved", id) & vbLf & notes & vbLf & KeysWord(count) & " · " & ModeWord(count) & vbLf & howToTest)}
    End Function

    ' ---------- delete ----------

    Public Function Delete(name As String) As ShortcutResult
        Dim id = If(name, "").Replace(" ", "_")
        SyncLock fileLock
            Dim lines = ReadLines()
            If Not lines.Any(Function(l) IsEntryFor(l, id)) Then
                Return Fail(Msg("sc_m_no_such", id))
            End If
            WriteLinesSafely(lines.Where(Function(l) Not IsEntryFor(l, id)).ToList())
        End SyncLock
        ' >>> actions
        RaiseEvent Deleted(id)
        ' <<< actions
        Return New ShortcutResult With {.Success = True, .Name = id, .Message = Msg("sc_m_deleted", id)}
    End Function

    ' ---------- learning mode ----------

    ' requesterId is whoever asked (a Telegram chat id, or "ui"); it is handed
    ' back in the events so the answer goes to the same place the request came from.
    Public Function StartLearn(name As String, requesterId As String) As ShortcutResult
        Dim args = If(name, "")
        ' "/seqlearn name 60 62 64" on Linux saves right away, like /seqadd.
        Dim space = args.IndexOf(" "c)
        If space > 0 Then
            Dim rest = args.Substring(space + 1)
            If rest <> "" AndAlso rest.All(Function(c) Char.IsAsciiDigit(c) OrElse c = " "c) Then
                Return Add(args.Substring(0, space), rest)
            End If
        End If

        Dim id = args.Replace(" ", "_")
        If id = "" Then Return Fail(Msg("sc_m_need_name"))
        ' Checked now rather than at save time, so nobody plays a whole
        ' melody only to hear the name was never valid.
        If id.Contains("|"c) OrElse id.Contains(vbCr) OrElse id.Contains(vbLf) Then Return Fail(Msg("sc_m_invalid_name"))

        ' A new request replaces one already running, as on Linux.
        SyncLock learnLock
            learnName = id
            learnRequester = If(requesterId, "")
            learnStarted = Clock.Invoke()
            learnArmed = False
        End SyncLock
        Return New ShortcutResult With {
            .Success = True, .Name = id,
            .Message = Msg("sc_m_learn", id)}
    End Function

    ' The returned result answers whoever cancelled; LearnCancelled tells the
    ' one who started the learning (often the same, then show only one of them).
    Public Function CancelLearn() As ShortcutResult
        Dim requester As String
        SyncLock learnLock
            If learnName Is Nothing Then Return Fail(Msg("sc_m_nothing"))
            requester = learnRequester
            learnName = Nothing
        End SyncLock
        Dim answer = Msg("sc_m_cancelled")
        RaiseEvent LearnCancelled(answer, requester)
        Return New ShortcutResult With {.Success = True, .Message = answer}
    End Function

    ' Called by OnKey after the note was added to the buffer. Returns True when
    ' the key belongs to a lesson, so OnKey skips matching.
    Private Function LearnKey(note As Integer) As Boolean
        SyncLock learnLock
            If learnName Is Nothing Then Return False
            If Not learnArmed Then
                ' The first key of the lesson: start clean from it, so keys
                ' played before the request are not learned by mistake.
                learnArmed = True
                buffer.Clear()
                buffer.Add(note)
            End If
            Return True
        End SyncLock
    End Function

    ' Called first thing in OnIdle. Returns True while learning, so OnIdle does
    ' not match short shortcuts against the melody being taught.
    Private Function LearnIdle() As Boolean
        Dim finishedName As String = Nothing, requester As String = ""
        Dim timedOut As Boolean = False
        Dim played As String = ""
        SyncLock learnLock
            If learnName Is Nothing Then Return False
            Dim now = Clock.Invoke()
            ' Nothing played for a minute: give up instead of waiting forever.
            ' Once a key was played the 5 s silence below ends it instead.
            If Not learnArmed AndAlso (now - learnStarted).TotalMilliseconds > LearnTimeoutMs Then
                finishedName = learnName : requester = learnRequester : timedOut = True
                learnName = Nothing
            ElseIf learnArmed AndAlso Not idleDone AndAlso buffer.Count > 0 AndAlso
                   (now - lastKey).TotalMilliseconds >= LearnIdleMs Then
                finishedName = learnName : requester = learnRequester
                played = String.Join(" ", buffer)
                learnName = Nothing
                buffer.Clear()
                idleDone = True
            End If
        End SyncLock

        ' Events are raised outside the lock, so a handler that calls back
        ' into this class (for example StartLearn again) cannot deadlock.
        If timedOut Then
            RaiseEvent LearnCancelled(Msg("sc_m_timeout", finishedName), requester)
        ElseIf finishedName IsNot Nothing Then
            Dim r = Add(finishedName, played)
            lastLearnOk = r.Success
            RaiseEvent LearnFinished(finishedName, played, r.Message, requester)
        End If
        Return True
    End Function

    ' ---------- file helpers ----------

    Private Function ReadLines() As List(Of String)
        If Not File.Exists(filePath) Then Return New List(Of String)
        Return File.ReadAllLines(filePath).ToList()
    End Function

    ' The same reading as Reload(): trimmed, comments skipped, valid numbers only.
    Private Shared Function ParseLine(line As String, ByRef keys As String, ByRef name As String) As Boolean
        Dim t = line.Trim()
        If t = "" OrElse t.StartsWith("#") Then Return False
        Dim bar = t.IndexOf("|"c)
        If bar <= 0 OrElse bar = t.Length - 1 Then Return False
        keys = Normalize(t.Substring(0, bar))
        name = t.Substring(bar + 1).Trim()
        Return keys <> ""
    End Function

    ' A line "belongs" to a name when its name part matches. Comment lines never
    ' do, so the explanations at the top of the file always survive an edit.
    Private Shared Function IsEntryFor(line As String, id As String) As Boolean
        Dim t = line.Trim()
        If t = "" OrElse t.StartsWith("#") Then Return False
        Dim bar = t.IndexOf("|"c)
        If bar < 0 Then Return False
        Return t.Substring(bar + 1).Trim() = id
    End Function

    ' Write everything to a temporary file first, then swap it in. If the
    ' program dies halfway, the old file is still whole; a half-written
    ' shortcuts.conf would silently lose shortcuts.
    Private Sub WriteLinesSafely(lines As List(Of String))
        Dim newline = vbLf
        Dim bom = False
        If File.Exists(filePath) Then
            Dim raw = File.ReadAllBytes(filePath)
            ' Keep the file's own style, so Notepad and Linux both stay happy.
            bom = raw.Length >= 3 AndAlso raw(0) = &HEF AndAlso raw(1) = &HBB AndAlso raw(2) = &HBF
            If Encoding.UTF8.GetString(raw).Contains(vbCrLf) Then newline = vbCrLf
        End If
        Dim tmp = filePath & ".tmp"
        Dim text = String.Concat(lines.Select(Function(l) l & newline))
        File.WriteAllText(tmp, text, New UTF8Encoding(bom))
        File.Move(tmp, filePath, True)
    End Sub

    Private Function Fail(message As String) As ShortcutResult
        Return New ShortcutResult With {.Success = False, .Message = message}
    End Function

    ' keys_word and mode_word from piano_bridge.sh, in the app's language like the bridge's replies.
    Private Shared Function KeysWord(n As Integer) As String
        Return If(n = 1, Lang.T("sc_m_one_key"), Lang.T("sc_m_keys", n))
    End Function

    Private Shared Function ModeWord(n As Integer) As String
        Return Lang.T(If(n <= ShortMax, "sc_m_after_pause", "sc_m_instant"))
    End Function

    ' A reply in the app's language, Hebrew with its right-to-left mark (Lang.ForChat).
    Private Shared Function Msg(key As String, ParamArray args As Object()) As String
        Return Lang.ForChat(Lang.T(key, args))
    End Function

    ' Same naming as note_name on Linux and NoteName in the window (60 = C4).
    Private Shared Function NoteNameOf(note As Integer) As String
        Dim names = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"}
        Return names(note Mod 12) & (note \ 12 - 1).ToString()
    End Function

End Class
