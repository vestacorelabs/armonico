Imports System.Text.RegularExpressions
Imports System.Threading

' The live log: on Linux the bridge's log() mirrors its event lines to piano/log while
' piano/log/control is "start", and Home Assistant forwards them to the chat that sent /showlog.
' On Windows the lines are the app's own log (armonico.log, without the Telegram bot's own lines)
' and what the app reports on its MQTT topics (keyboard, songs, alarm, shortcuts, keys played),
' worded like the bridge's lines and kept in English like them.
'
' Rate limits, so a fast piece or a busy moment never floods anything:
'   piano/log   at most MqttLinesPerTick lines a second, from a backlog of MqttBacklog lines
'   the chat    one message every ChatEveryTicks seconds, at most ChatLinesPerMessage lines
'               (Telegram allows about one message a second in a chat, 20 a minute in a group)
'   keys        gathered into one line a second
' What does not fit is counted and reported as one "… N more lines" line.
' A line that repeats the one before it is skipped, as the bridge does. There is no automatic
' off: the log runs until "stop" or /stoplog, and is off again when the app starts.
Public Class LiveLog
    Implements IDisposable

    Public Const MqttLinesPerTick As Integer = 10
    Public Const MqttBacklog As Integer = 50
    Public Const ChatLinesPerMessage As Integer = 25
    Public Const ChatEveryTicks As Integer = 3
    Private Const MaxKeysPerLine As Integer = 24

    ' Where the lines go. Called on a timer thread, outside the lock.
    Public Property PublishLine As Action(Of String)
    Public Property SendChat As Action(Of Long, String)
    ' The "… N more lines" text
    Public Property MoreLines As Func(Of Integer, String) = Function(n) "… " & n.ToString() & " more lines"

    Private ReadOnly gate As New Object()
    Private _on As Boolean
    Private _chat As Long
    Private lastBase As String = ""
    Private ReadOnly mqttLines As New List(Of String)
    Private mqttDropped As Integer
    Private ReadOnly chatLines As New List(Of String)
    Private chatDropped As Integer
    Private ReadOnly keyNames As New List(Of String)
    Private keysDropped As Integer
    Private ticks As Integer
    Private timer As Timer
    ' what the MQTT topics said last, to turn a few of them into one line
    Private lastStatus As String = ""
    Private currentSong As String = ""
    Private lastAlarmStop As String = ""

    Public ReadOnly Property IsOn As Boolean
        Get
            SyncLock gate
                Return _on
            End SyncLock
        End Get
    End Property

    ' The chat that gets the lines (0 = none, piano/log only)
    Public Property ChatId As Long
        Get
            SyncLock gate
                Return _chat
            End SyncLock
        End Get
        Set(value As Long)
            SyncLock gate
                _chat = value
                If value = 0 Then
                    chatLines.Clear()
                    chatDropped = 0
                End If
            End SyncLock
        End Set
    End Property

    Public Sub Start()
        SyncLock gate
            _on = True
            If timer Is Nothing Then timer = New Timer(AddressOf OnTick, Nothing, 1000, 1000)
        End SyncLock
        Add(Lang.T("livelog_r_on"))
    End Sub

    ' The last line still goes out, then the log stops.
    Public Sub [Stop]()
        If Not IsOn Then Return
        Add(Lang.T("livelog_r_off"))
        Flush(True)
        SyncLock gate
            _on = False
            timer?.Dispose()
            timer = Nothing
            mqttLines.Clear() : chatLines.Clear() : keyNames.Clear()
            mqttDropped = 0 : chatDropped = 0 : keysDropped = 0
            lastBase = ""
        End SyncLock
    End Sub

    ' One line, without the time: the time is added here, as the bridge's log() does.
    Public Sub Add(base As String)
        If String.IsNullOrWhiteSpace(base) Then Return
        base = base.Replace(vbCr, " ").Replace(vbLf, " ").Trim()
        SyncLock gate
            If Not _on OrElse base = lastBase Then Return
            lastBase = base
            Queue(base & " · " & DateTime.Now.ToString("HH:mm:ss"))
        End SyncLock
    End Sub

    ' A line of armonico.log. The bot's own lines stay out: a chat message that fails is logged,
    ' and that line would be sent to the chat again.
    Public Sub AddAppLog(text As String)
        If text Is Nothing OrElse text.StartsWith("Telegram: ", StringComparison.Ordinal) Then Return
        Add(text)
    End Sub

    ' A message the app publishes (MqttLink.Publishing), as a line like the bridge's.
    Public Sub AddPublished(topic As String, payload As String)
        Dim p = If(payload, "").Trim()
        Dim line As String = Nothing
        SyncLock gate
            Select Case topic
                Case Topics.Root & "/status"
                    ' re-sent every few minutes and on every reconnect: only a change is a line
                    If p = lastStatus Then Return
                    lastStatus = p
                    Select Case p
                        Case "online" : line = "✅ Keyboard connected"
                        Case "disconnected" : line = "❌ Keyboard disconnected"
                        Case "resetting" : line = "🔄 Full reset starting…"
                        Case "stuck" : line = "🚨 Keyboard stuck, likely needs a power-cycle"
                        Case Else : line = "🔌 Keyboard: " & p
                    End Select
                Case Topics.Root & "/notes"
                    If Not _on Then Return
                    Dim n As Integer
                    If Not Integer.TryParse(p, n) OrElse n < 0 OrElse n > 127 Then Return
                    If keyNames.Count < MaxKeysPerLine Then keyNames.Add(NoteName(n)) Else keysDropped += 1
                    Return
                Case Topics.Root & "/shortcut"
                    line = "✅ Shortcut recognized: " & Display(p)
                Case Topics.Root & "/play/current"
                    currentSong = If(p = "unknown", "", p)
                    Return
                Case Topics.Root & "/play/source"
                    lastAlarmStop = ""
                    If currentSong <> "" Then line = "🎵 Song starting: " & Display(currentSong) & ", started by " & p
                Case Topics.Root & "/play/stopped_by"
                    If p = "" OrElse p = "unknown" OrElse p = lastAlarmStop Then Return
                    line = If(p = "Finished", "✅ Song finished", "⏹ Stopped: " & p)
                Case Topics.Root & "/alarm/status"
                    If p = "on" Then line = "⏰ Alarm starting"
                Case Topics.Root & "/alarm/stopped_by"
                    If p = "" OrElse p = "unknown" Then Return
                    lastAlarmStop = p
                    line = "⏰ Alarm stopped: " & p
                Case Topics.Root & "/alert"
                    line = "🚨 " & p
                Case Topics.Root & "/disconnect/reason"
                    line = "❌ Disconnected | reason: " & p
                Case Topics.Root & "/reconnect/downtime"
                    line = "🔌 Keyboard back after " & p
            End Select
        End SyncLock
        If line IsNot Nothing Then Add(line)
    End Sub

    ' ---- inside ----

    ' Called with the lock held
    Private Sub Queue(text As String)
        If mqttLines.Count < MqttBacklog Then mqttLines.Add(text) Else mqttDropped += 1
        If _chat <> 0 Then
            If chatLines.Count < ChatLinesPerMessage Then chatLines.Add(text) Else chatDropped += 1
        End If
    End Sub

    Private Sub OnTick(state As Object)
        Try
            Flush(False)
        Catch
            ' a log must never break the program
        End Try
    End Sub

    ' Sends what waits: piano/log every second, the chat every ChatEveryTicks seconds (both at once with now).
    Private Sub Flush(now As Boolean)
        Dim toMqtt As List(Of String)
        Dim chatText As String = Nothing
        Dim chat As Long
        SyncLock gate
            If Not _on Then Return
            If keyNames.Count > 0 Then
                ' keys bypass the repeat check: the same key twice is two lines of playing
                Queue("🎹 Keys: " & String.Join(" ", keyNames) & If(keysDropped > 0, " …", "") & " · " & DateTime.Now.ToString("HH:mm:ss"))
                keyNames.Clear()
                keysDropped = 0
            End If
            Dim take = If(now, mqttLines.Count, Math.Min(MqttLinesPerTick, mqttLines.Count))   ' all of it when the log stops
            toMqtt = mqttLines.GetRange(0, take)
            mqttLines.RemoveRange(0, take)
            If mqttLines.Count = 0 AndAlso mqttDropped > 0 Then
                toMqtt.Add(MoreLines(mqttDropped))
                mqttDropped = 0
            End If
            ticks += 1
            If (now OrElse ticks Mod ChatEveryTicks = 0) AndAlso _chat <> 0 AndAlso chatLines.Count > 0 Then
                If chatDropped > 0 Then chatLines.Add(MoreLines(chatDropped))
                chatText = String.Join(vbLf, chatLines)
                chat = _chat
                chatLines.Clear()
                chatDropped = 0
            End If
        End SyncLock
        Dim pub = PublishLine
        If pub IsNot Nothing Then
            For Each l In toMqtt
                pub(l)
            Next
        End If
        If chatText IsNot Nothing Then SendChat?.Invoke(chat, chatText)
    End Sub

    ' "WeAreTheChampions" and "ode_to_joy" become "We Are The Champions" and "ode to joy" (to_display)
    Public Shared Function Display(name As String) As String
        Dim s = Regex.Replace(If(name, ""), "([a-z])([A-Z])", "$1 $2")
        s = Regex.Replace(s, "([A-Z])([A-Z][a-z])", "$1 $2")
        Return s.Replace("_", " ")
    End Function

    Private Shared Function NoteName(note As Integer) As String
        Dim names = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"}
        Return names(note Mod 12) & (note \ 12 - 1).ToString()
    End Function

    Public Sub Dispose() Implements IDisposable.Dispose
        SyncLock gate
            _on = False
            timer?.Dispose()
            timer = Nothing
        End SyncLock
    End Sub

End Class
