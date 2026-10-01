Imports System.Buffers
Imports System.Text
Imports System.Threading
Imports System.Threading.Channels
Imports MQTTnet
Imports MQTTnet.Formatter
Imports MQTTnet.Protocol

' ============================================================================
' MqttLink: Armonico's connection to an MQTT broker (usually the Mosquitto
' app inside Home Assistant).
'
' It speaks exactly the same "language" as the Linux bridge (piano_bridge.sh):
' the same topics, the same payloads and the same retained flags, all listed in
' docs/mqtt.md. Because of that, the Home Assistant automations and blueprints
' that were written for the Linux version keep working without any change, and
' Home Assistant cannot tell which of the two is running.
'
' Threading, in short:
'   - Nothing here ever blocks the caller. Connecting, reconnecting and sending
'     all happen on background tasks.
'   - Every event (PlayRequested, ConnectionChanged, LogMessage...) is raised on
'     a BACKGROUND thread. A WinForms form must not touch its controls from such
'     a thread, so the handler has to hop to the UI thread first, for example:
'         Me.BeginInvoke(Sub() StartSong(song, source))
' ============================================================================

' The three states the UI can show for the broker connection.
Public Enum MqttConnectionState
    Disconnected
    Connecting
    Connected
End Enum

' The values of piano/status, as listed in docs/mqtt.md. An Enum instead of free
' text means a typo becomes a compile error instead of a silently broken automation.
Public Enum PianoStatus
    Online
    Offline
    Starting
    Reconnecting
    Resetting
    Disconnected
    Timeout
    Stuck
End Enum

' The values of piano/pedal.
Public Enum PedalState
    Down
    Hold
    Up
End Enum

' The fixed texts the bridge writes to piano/play/stopped_by and
' piano/alarm/stopped_by. Home Assistant automations may compare against these
' exact words, so they live in one place instead of being retyped by callers.
' A reason that arrived on piano/stop is passed through as-is.
Public NotInheritable Class StoppedBy
    Public Const Finished As String = "Finished"
    Public Const StopKey As String = "Stop key (C2)"
    Public Const Telegram As String = "Telegram"
    Public Const PlaybackError As String = "Playback error"
    Public Const KeyboardDisconnected As String = "Keyboard disconnected"
    Public Const Alarm As String = "Alarm"
    Private Sub New()
    End Sub
End Class

' The broker settings, plus the code that reads and writes them in the settings
' file. The settings file is handled elsewhere as a simple key/value dictionary;
' this class only knows its own five keys.
Public Class MqttSettings
    Public Property Enabled As Boolean = False
    Public Property Host As String = ""
    Public Property Port As Integer = 1883     ' the standard unencrypted MQTT port
    Public Property Username As String = ""
    Public Property Password As String = ""

    ' Reads the settings. Missing or broken values fall back to the defaults, so
    ' a hand-edited or old settings file never stops the app from starting.
    Public Shared Function Load(values As Dictionary(Of String, String)) As MqttSettings
        Dim s As New MqttSettings()
        If values Is Nothing Then Return s
        Dim v As String = Nothing
        If values.TryGetValue("mqtt_on", v) Then
            s.Enabled = (v.Trim() = "1" OrElse v.Trim().Equals("true", StringComparison.OrdinalIgnoreCase))
        End If
        If values.TryGetValue("mqtt_host", v) Then s.Host = v.Trim()
        If values.TryGetValue("mqtt_port", v) Then
            Dim p As Integer
            If Integer.TryParse(v.Trim(), p) AndAlso p > 0 AndAlso p <= 65535 Then s.Port = p
        End If
        If values.TryGetValue("mqtt_user", v) Then s.Username = v
        ' The password is stored encrypted with Windows DPAPI (see SecretStore),
        ' so it never sits in the file as plain text.
        If values.TryGetValue("mqtt_pass", v) Then s.Password = SecretStore.Unprotect(v)
        Return s
    End Function

    ' Writes the settings back into the dictionary (the caller saves the file).
    Public Shared Sub Save(settings As MqttSettings, values As Dictionary(Of String, String))
        If settings Is Nothing OrElse values Is Nothing Then Return
        values("mqtt_on") = If(settings.Enabled, "1", "0")
        values("mqtt_host") = If(settings.Host, "")
        values("mqtt_port") = settings.Port.ToString()
        values("mqtt_user") = If(settings.Username, "")
        values("mqtt_pass") = SecretStore.Protect(If(settings.Password, ""))
    End Sub

    ' A copy, so changing the form's settings never changes a running connection.
    Public Function Clone() As MqttSettings
        Return DirectCast(Me.MemberwiseClone(), MqttSettings)
    End Function
End Class

Public Class MqttLink
    Implements IDisposable

    ' ---- Events (all raised on a background thread, see the note at the top) ----

    ' A song was asked for on piano/play. source is the "who" part, or "MQTT".
    Public Event PlayRequested(song As String, source As String)
    ' A looping alarm was asked for on piano/alarm/set. source defaults to "Alarm".
    Public Event AlarmRequested(song As String, source As String)
    ' piano/stop arrived. The reason should end up in piano/play/stopped_by.
    Public Event StopRequested(reason As String)
    ' piano/pause: pause, resume or toggle (a song only, never the alarm)
    Public Event PauseRequested(command As String)
    ' The broker connection changed state.
    Public Event ConnectionChanged(state As MqttConnectionState)
    ' A human-readable line for the log box in the UI.
    Public Event LogMessage(text As String)
    ' piano/game/cmd arrived (a lesson command from Home Assistant). LessonHost
    ' passes it on to the lesson engine.
    Public Event GameCommand(payload As String)
    ' Every message the app publishes (or would publish while Home Assistant is away), before
    ' it is queued. LessonHost copies the app's own state from it into the lesson broker for
    ' the status screen. Raised on the caller's thread; a handler must not block.
    Public Event Publishing(topic As String, payload As String, retain As Boolean)
    ' piano/shortcut/cmd "action|chat_id|args": what Home Assistant's Telegram automation sends
    ' when Home Assistant runs the bot (list, add, del, learn, cancel, songs, play, reset, run).
    ' One subscription and one event: MainForm.Integrations hands "run" to the shortcut actions.
    Public Event ShortcutCommand(payload As String)
    ' piano/log/control "start" or "stop": the live log on piano/log on or off (docs/mqtt.md).
    Public Event LogControl(isOn As Boolean)

    ' ---- Topics, copied from docs/mqtt.md ----
    Private Const TopicStatus As String = Topics.Root & "/status"
    Private Const TopicPlay As String = Topics.Root & "/play"
    Private Const TopicAlarmSet As String = Topics.Root & "/alarm/set"
    Private Const TopicStop As String = Topics.Root & "/stop"
    Private Const TopicPause As String = Topics.Root & "/pause"
    Private Const TopicGameCmd As String = Topics.Root & "/game/cmd"
    Private Const TopicShortcutCmd As String = Topics.Root & "/shortcut/cmd"
    Private Const TopicLogControl As String = Topics.Root & "/log/control"

    ' How often piano/status is published again while connected. The bridge does
    ' the same every 5 minutes: if an old connection's last will ("offline")
    ' reaches the broker late, it would overwrite "online"; the refresh repairs it.
    Private Shared ReadOnly StatusRefresh As TimeSpan = TimeSpan.FromMinutes(5)
    ' Waits between reconnect attempts: quick at first, then calmer, never more
    ' than 30 seconds. A broker that is down for an hour is not hammered, and one
    ' that blinked comes back almost at once.
    Private Const MaxBackoffSeconds As Integer = 30

    Private ReadOnly stateLock As New Object()
    Private settings As New MqttSettings()
    Private client As IMqttClient
    Private cts As CancellationTokenSource
    Private supervisorTask As Task
    Private senderTask As Task
    Private outbox As Channel(Of MqttApplicationMessage)
    Private currentState As MqttConnectionState = MqttConnectionState.Disconnected
    ' The keyboard's status as last reported by the app. It is re-sent after every
    ' (re)connect so the broker always holds the truth, not a stale will message.
    Private lastStatus As PianoStatus = PianoStatus.Disconnected

    Public ReadOnly Property State As MqttConnectionState
        Get
            Return currentState
        End Get
    End Property

    Public ReadOnly Property IsConnected As Boolean
        Get
            Dim c = client
            Return c IsNot Nothing AndAlso c.IsConnected
        End Get
    End Property

    ' ========================================================================
    ' Starting and stopping
    ' ========================================================================

    ' Starts connecting in the background and returns at once. If the broker is
    ' unreachable, it keeps retrying on its own until StopAsync is called.
    ' To apply new settings: Await StopAsync(), then Start(newSettings).
    Public Sub Start(newSettings As MqttSettings)
        If newSettings Is Nothing Then Throw New ArgumentNullException(NameOf(newSettings))
        SyncLock stateLock
            If supervisorTask IsNot Nothing Then Return   ' already running
            settings = newSettings.Clone()
            If Not settings.Enabled Then
                Log("MQTT: turned off in the settings, not connecting")
                Return
            End If
            If String.IsNullOrWhiteSpace(settings.Host) Then
                Log("MQTT: no broker address set, not connecting")
                Return
            End If
            cts = New CancellationTokenSource()
            ' A bounded queue: if the network stalls, the oldest unsent messages are
            ' dropped instead of memory growing forever while keys keep being pressed.
            outbox = Channel.CreateBounded(Of MqttApplicationMessage)(
                New BoundedChannelOptions(1000) With {
                    .FullMode = BoundedChannelFullMode.DropOldest,
                    .SingleReader = True})
            Dim token = cts.Token
            supervisorTask = Task.Run(Function() SuperviseAsync(token))
            senderTask = Task.Run(Function() SendLoopAsync(token))
        End SyncLock
    End Sub

    ' A clean goodbye. Like the bridge's cleanup, it first tells the broker the
    ' piano is offline and nothing is playing, then closes the connection.
    ' After a clean close the broker does NOT send the last will, which is why
    ' "offline" has to be published by hand here.
    Public Async Function StopAsync() As Task
        Dim oldCts As CancellationTokenSource
        Dim tasks As Task()
        SyncLock stateLock
            If supervisorTask Is Nothing Then Return
            oldCts = cts
            tasks = {supervisorTask, senderTask}
            supervisorTask = Nothing
            senderTask = Nothing
        End SyncLock

        oldCts.Cancel()
        ' Wait a moment for the background loops to notice. They only ever wait on
        ' cancellable delays, so this is quick.
        Await Task.WhenAny(Task.WhenAll(tasks), Task.Delay(2000)).ConfigureAwait(False)

        Dim c = client
        If c IsNot Nothing AndAlso c.IsConnected Then
            Try
                Using timeout As New CancellationTokenSource(2000)
                    Await c.PublishAsync(Build(TopicStatus, "offline", True), timeout.Token).ConfigureAwait(False)
                    Await c.PublishAsync(Build(Topics.Root & "/play/status", "idle", True), timeout.Token).ConfigureAwait(False)
                    Await c.PublishAsync(Build(Topics.Root & "/play/current", "unknown", True), timeout.Token).ConfigureAwait(False)
                    Await c.DisconnectAsync(New MqttClientDisconnectOptionsBuilder().Build(), timeout.Token).ConfigureAwait(False)
                End Using
            Catch ex As Exception
                ' The broker may already be gone; the last will covers that case.
            End Try
        End If
        If c IsNot Nothing Then c.Dispose()
        client = Nothing
        oldCts.Dispose()
        SetState(MqttConnectionState.Disconnected)
        Log("MQTT: disconnected")
    End Function

    Public Sub Dispose() Implements IDisposable.Dispose
        ' Dispose is synchronous, so wait a bounded time for the goodbye. Every
        ' await inside StopAsync uses ConfigureAwait(False), so this cannot
        ' deadlock against the UI thread.
        Try
            StopAsync().Wait(3000)
        Catch
        End Try
        GC.SuppressFinalize(Me)
    End Sub

    ' ========================================================================
    ' The connection loop
    ' ========================================================================

    ' Runs for the whole life of the link: connect, wait until the connection
    ' drops, wait a little, connect again. All waits are Task.Delay, which costs
    ' no thread while waiting and ends immediately when StopAsync cancels it.
    Private Async Function SuperviseAsync(token As CancellationToken) As Task
        Dim backoff = 1
        Do While Not token.IsCancellationRequested
            SetState(MqttConnectionState.Connecting)
            Try
                ' A fresh client for every attempt keeps things simple: no leftover
                ' state from a half-finished previous connection.
                Dim old = client
                client = Nothing
                If old IsNot Nothing Then old.Dispose()

                Dim c = New MqttClientFactory().CreateMqttClient()
                Dim lost = New TaskCompletionSource(Of Boolean)(TaskCreationOptions.RunContinuationsAsynchronously)
                AddHandler c.ApplicationMessageReceivedAsync, AddressOf OnMessageAsync
                AddHandler c.DisconnectedAsync,
                    Function(e)
                        lost.TrySetResult(True)
                        Return Task.CompletedTask
                    End Function
                client = c

                Log($"MQTT: connecting to {settings.Host}:{settings.Port}...")
                Await c.ConnectAsync(BuildOptions(), token).ConfigureAwait(False)

                ' The same three command topics the bridge listens to. QoS 0, like
                ' mosquitto_sub's default: a resent duplicate could start a song twice.
                Dim subscribe = New MqttClientSubscribeOptionsBuilder() _
                    .WithTopicFilter(TopicPlay, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicAlarmSet, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicStop, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicPause, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicGameCmd, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicShortcutCmd, MqttQualityOfServiceLevel.AtMostOnce) _
                    .WithTopicFilter(TopicLogControl, MqttQualityOfServiceLevel.AtMostOnce) _
                    .Build()
                Await c.SubscribeAsync(subscribe, token).ConfigureAwait(False)

                backoff = 1
                SetState(MqttConnectionState.Connected)
                Log("MQTT: connected")
                ' Replace the "offline" left by the last will with the real status.
                PublishStatus(lastStatus)

                ' Now just wait: either the connection drops, or it is time to
                ' refresh the status.
                Do
                    Dim tick = Task.Delay(StatusRefresh, token)
                    Dim finished = Await Task.WhenAny(lost.Task, tick).ConfigureAwait(False)
                    If finished Is lost.Task OrElse token.IsCancellationRequested Then Exit Do
                    PublishStatus(lastStatus)
                Loop
                If Not token.IsCancellationRequested Then Log("MQTT: connection to the broker lost")
            Catch ex As OperationCanceledException When token.IsCancellationRequested
                Exit Do
            Catch ex As Exception
                Log("MQTT: could not connect: " & ex.Message)
            End Try

            If token.IsCancellationRequested Then Exit Do
            SetState(MqttConnectionState.Disconnected)
            Log($"MQTT: trying again in {backoff} s")
            Try
                Await Task.Delay(TimeSpan.FromSeconds(backoff), token).ConfigureAwait(False)
            Catch ex As OperationCanceledException
                Exit Do
            End Try
            backoff = Math.Min(backoff * 2, MaxBackoffSeconds)
        Loop
    End Function

    Private Function BuildOptions() As MqttClientOptions
        ' A client ID unique to this computer and process, so it never kicks the
        ' Linux bridge (or a second copy of Armonico) off the broker. Brokers
        ' disconnect the older client when two use the same ID.
        Dim clientId = $"armonico-win-{Environment.MachineName}-{Environment.ProcessId}"
        Dim b = New MqttClientOptionsBuilder() _
            .WithTcpServer(settings.Host, settings.Port) _
            .WithClientId(clientId) _
            .WithProtocolVersion(MqttProtocolVersion.V311) _
            .WithCleanSession(True) _
            .WithKeepAlivePeriod(TimeSpan.FromSeconds(60)) _
            .WithTimeout(TimeSpan.FromSeconds(5)) _
            .WithWillTopic(TopicStatus) _
            .WithWillPayload(Encoding.UTF8.GetBytes("offline")) _
            .WithWillRetain(True)
        ' The last will above is a message the broker keeps on our behalf and
        ' publishes by itself if we vanish without saying goodbye (crash, sleep,
        ' pulled cable). That way Home Assistant never shows a stale "online".
        ' The keepalive (60 s, as in the bridge) is how the broker notices.
        If Not String.IsNullOrEmpty(settings.Username) Then
            b = b.WithCredentials(settings.Username, settings.Password)
        End If
        Return b.Build()
    End Function

    ' ========================================================================
    ' Incoming commands
    ' ========================================================================

    Private Function OnMessageAsync(e As MqttApplicationMessageReceivedEventArgs) As Task
        Try
            Dim topic = e.ApplicationMessage.Topic
            Dim raw = Encoding.UTF8.GetString(e.ApplicationMessage.Payload.ToArray())
            ' Only the first line counts, and a stray Windows line ending is removed,
            ' just like the bridge reads it.
            Dim nl = raw.IndexOf(ControlChars.Lf)
            If nl >= 0 Then raw = raw.Substring(0, nl)
            raw = raw.Replace(ControlChars.Cr, "")
            ' Empty payloads also arrive here: they are the "retained delete" we
            ' send ourselves below. They and other junk are ignored.
            If Not IsValidCommand(raw) Then Return Task.CompletedTask

            Select Case topic
                Case TopicPlay
                    ' A command sent with the retain flag would stay on the broker and
                    ' replay at every reconnect, so it is deleted once received.
                    ClearRetained(TopicPlay)
                    Dim req = SplitRequest(raw, "MQTT")
                    Log($"MQTT: play {req.Song} (from {req.Source})")
                    RaiseEvent PlayRequested(req.Song, req.Source)
                Case TopicAlarmSet
                    ClearRetained(TopicAlarmSet)
                    Dim req = SplitRequest(raw, "Alarm")
                    Log($"MQTT: alarm {req.Song} (from {req.Source})")
                    RaiseEvent AlarmRequested(req.Song, req.Source)
                Case TopicStop
                    ClearRetained(TopicStop)
                    Log($"MQTT: stop ({raw})")
                    RaiseEvent StopRequested(raw)
                Case TopicPause
                    ClearRetained(TopicPause)
                    Dim cmd = raw.Trim().ToLowerInvariant()
                    If cmd = "pause" OrElse cmd = "resume" OrElse cmd = "toggle" Then RaiseEvent PauseRequested(cmd)
                Case TopicGameCmd
                    RaiseEvent GameCommand(raw)
                Case TopicShortcutCmd
                    RaiseEvent ShortcutCommand(raw)
                Case TopicLogControl
                    ' the bridge: start or stop (spaces trimmed), anything else is ignored
                    Dim cmd = raw.Trim()
                    If cmd = "start" OrElse cmd = "stop" Then
                        ClearRetained(TopicLogControl)
                        RaiseEvent LogControl(cmd = "start")
                    End If
            End Select
        Catch ex As Exception
            ' A bug in an event handler must not kill the MQTT client.
            Log("MQTT: error handling a message: " & ex.Message)
        End Try
        Return Task.CompletedTask
    End Function

    ' The bridge's is_valid_cmd: nothing, "null", "(null)" or only spaces is not a command.
    Private Shared Function IsValidCommand(raw As String) As Boolean
        If String.IsNullOrWhiteSpace(raw) Then Return False
        If raw = "null" OrElse raw = "(null)" Then Return False
        Return True
    End Function

    ' The bridge's split_request: "song|who" becomes the song and who asked.
    ' Without a "|" (or with nothing after it) the default source is used.
    ' Trailing spaces are trimmed from the song name, as in the bridge.
    Public Shared Function SplitRequest(raw As String, defaultSource As String) As (Song As String, Source As String)
        Dim song As String = raw
        Dim source As String = ""
        Dim bar = raw.IndexOf("|"c)
        If bar >= 0 Then
            song = raw.Substring(0, bar)
            source = raw.Substring(bar + 1)
        End If
        song = song.TrimEnd()
        If source = "" Then source = defaultSource
        Return (song, source)
    End Function

    ' ========================================================================
    ' Publishing: one typed method per topic. Retained flags match docs/mqtt.md.
    ' None of these wait or throw: when the broker is not connected they do
    ' nothing, the same way a failed mosquitto_pub is simply ignored by the bridge.
    ' ========================================================================

    ' piano/status (retained). Also remembered, and re-sent after every reconnect.
    Public Sub PublishStatus(status As PianoStatus)
        lastStatus = status
        Enqueue(TopicStatus, status.ToString().ToLowerInvariant(), True)
    End Sub

    ' piano/alert (not retained): a message meant for a notification.
    Public Sub PublishAlert(text As String)
        Enqueue(Topics.Root & "/alert", text, False)
    End Sub

    ' piano/notes (not retained): every key pressed, as a MIDI note number.
    Public Sub PublishNote(note As Integer)
        Enqueue(Topics.Root & "/notes", note.ToString(), False)
    End Sub

    ' piano/pedal (not retained): down, hold (held 2 seconds) or up.
    Public Sub PublishPedal(pedal As PedalState)
        Enqueue(Topics.Root & "/pedal", pedal.ToString().ToLowerInvariant(), False)
    End Sub

    ' piano/log (not retained): one line of the live log, while it is on.
    Public Sub PublishLog(line As String)
        Enqueue(Topics.Root & "/log", line, False)
    End Sub

    ' piano/shortcut (not retained): the name of a shortcut just played.
    Public Sub PublishShortcut(name As String)
        Enqueue(Topics.Root & "/shortcut", name, False)
    End Sub

    ' piano/play/status (retained): playing or idle.
    ' piano/play/paused (retained): on while a song is paused, otherwise off
    Public Sub PublishPlayPaused(isPaused As Boolean)
        Enqueue(Topics.Root & "/play/paused", If(isPaused, "on", "off"), True)
    End Sub

    Public Sub PublishPlayStatus(isPlaying As Boolean)
        Enqueue(Topics.Root & "/play/status", If(isPlaying, "playing", "idle"), True)
    End Sub

    ' piano/play/current (retained): the song now playing, or "unknown".
    Public Sub PublishPlayCurrent(song As String)
        Enqueue(Topics.Root & "/play/current", If(String.IsNullOrEmpty(song), "unknown", song), True)
    End Sub

    ' piano/play/source (retained): who started the song.
    Public Sub PublishPlaySource(source As String)
        Enqueue(Topics.Root & "/play/source", source, True)
    End Sub

    ' piano/play/duration (not retained), worded like the bridge: "2 minutes 5 seconds".
    Public Sub PublishPlayDuration(length As TimeSpan)
        Enqueue(Topics.Root & "/play/duration", DescribeSongLength(length), False)
    End Sub

    ' piano/play/last_finished (retained): the last song that ended.
    Public Sub PublishLastFinished(song As String)
        Enqueue(Topics.Root & "/play/last_finished", song, True)
    End Sub

    ' piano/play/stopped_by (retained): see the StoppedBy constants.
    Public Sub PublishPlayStoppedBy(reason As String)
        Enqueue(Topics.Root & "/play/stopped_by", reason, True)
    End Sub

    ' piano/alarm/status (retained): on or off.
    Public Sub PublishAlarmStatus(isOn As Boolean)
        Enqueue(Topics.Root & "/alarm/status", If(isOn, "on", "off"), True)
    End Sub

    ' piano/alarm/stopped_by (retained): what stopped the alarm.
    Public Sub PublishAlarmStoppedBy(reason As String)
        Enqueue(Topics.Root & "/alarm/stopped_by", reason, True)
    End Sub

    ' piano/alarm/last_song (retained): the last song the alarm played.
    Public Sub PublishAlarmLastSong(song As String)
        Enqueue(Topics.Root & "/alarm/last_song", song, True)
    End Sub

    ' piano/disconnect/* (all retained): details of the keyboard's last
    ' disconnect. The time is filled in here, as HH:mm:ss like the bridge.
    ' activity is "idle", "playing: <song>" or "alarm: <song>".
    Public Sub PublishDisconnect(reason As String, source As String, connectedFor As TimeSpan, activity As String)
        Enqueue(Topics.Root & "/disconnect/reason", reason, True)
        Enqueue(Topics.Root & "/disconnect/source", source, True)
        Enqueue(Topics.Root & "/disconnect/uptime", DescribeSongLength(connectedFor), True)
        Enqueue(Topics.Root & "/disconnect/activity", If(String.IsNullOrEmpty(activity), "idle", activity), True)
        Enqueue(Topics.Root & "/disconnect/time", DateTime.Now.ToString("HH:mm:ss"), True)
    End Sub

    ' piano/reconnect/time and /downtime (retained): when the keyboard came back
    ' and how long it was away.
    Public Sub PublishReconnect(downtime As TimeSpan)
        Enqueue(Topics.Root & "/reconnect/time", DateTime.Now.ToString("HH:mm:ss"), True)
        Enqueue(Topics.Root & "/reconnect/downtime", DescribeDowntime(downtime), True)
    End Sub

    ' ---- Ready-made sequences, in the same order the bridge sends them ----
    ' They save the form from remembering which five topics go together.

    ' A song started (bridge: start_song).
    Public Sub SongStarted(song As String, source As String, length As TimeSpan)
        PublishPlayStatus(True)
        PublishPlayCurrent(song)
        PublishPlaySource(source)
        PublishPlayDuration(length)
    End Sub

    ' A song ended or was cut. Use StoppedBy.Finished for a normal ending.
    Public Sub SongEnded(song As String, reason As String)
        PublishLastFinished(song)
        PublishPlayStoppedBy(reason)
        PublishPlayStatus(False)
        PublishPlayCurrent(Nothing)
    End Sub

    ' The alarm started (bridge: the alarm loop's first round).
    Public Sub AlarmStarted(song As String, source As String, length As TimeSpan)
        Enqueue(Topics.Root & "/alarm/error", "", True)
        PublishAlarmStatus(True)
        PublishAlarmStoppedBy("unknown")
        PublishPlayStatus(True)
        PublishPlayCurrent(song)
        PublishPlaySource(source)
        PublishPlayDuration(length)
    End Sub

    ' An alarm from Home Assistant could not start: piano/alarm/error, then piano/alarm/status
    ' = failed, both retained (docs/mqtt.md). The alarm blueprint stops resending on failed.
    Public Sub AlarmFailed(reason As String)
        Enqueue(Topics.Root & "/alarm/error", reason, True)
        Enqueue(Topics.Root & "/alarm/status", "failed", True)
    End Sub

    ' The alarm was stopped (bridge: reset_alarm).
    Public Sub AlarmStopped(song As String, reason As String)
        PublishAlarmStatus(False)
        PublishAlarmStoppedBy(reason)
        PublishPlayStatus(False)
        PublishPlayCurrent(Nothing)
        If Not String.IsNullOrEmpty(song) Then
            PublishLastFinished(song)
            PublishPlayStoppedBy(reason)
            PublishAlarmLastSong(song)
        End If
    End Sub

    ' The keyboard went away: the details, then the state that follows.
    Public Sub KeyboardLost(reason As String, source As String, connectedFor As TimeSpan, activity As String)
        PublishDisconnect(reason, source, connectedFor, activity)
        PublishStatus(PianoStatus.Disconnected)
        PublishPlayStatus(False)
        PublishPlayCurrent(Nothing)
    End Sub

    ' The keyboard is back. Pass the time it was away, or Nothing on a first
    ' connect (then no reconnect details are sent, like the bridge).
    Public Sub KeyboardBack(downtime As TimeSpan?)
        PublishStatus(PianoStatus.Online)
        If downtime.HasValue Then PublishReconnect(downtime.Value)
    End Sub

    ' ========================================================================
    ' Sending
    ' ========================================================================

    ' Any topic, for what LessonHost relays from the lesson engine (piano/game/* and
    ' the others listed in LessonHost.IsRelayedOut).
    Public Sub PublishRaw(topic As String, payload As String, retain As Boolean)
        Enqueue(topic, payload, retain)
    End Sub

    ' Puts a message in the queue. Callers return at once; a single background
    ' loop sends the queue in order, which matters: "playing" must not overtake
    ' the "idle" sent just before it.
    Private Sub Enqueue(topic As String, payload As String, retain As Boolean)
        Try
            RaiseEvent Publishing(topic, payload, retain)
        Catch
            ' a copy that fails must not stop the message itself
        End Try
        If Not IsConnected Then Return
        Dim box = outbox
        If box Is Nothing Then Return
        box.Writer.TryWrite(Build(topic, If(payload, ""), retain))
    End Sub

    ' An empty retained message tells the broker to forget the retained value of
    ' a topic (the bridge's clear_retained).
    Private Sub ClearRetained(topic As String)
        Enqueue(topic, "", True)
    End Sub

    Private Async Function SendLoopAsync(token As CancellationToken) As Task
        Try
            Dim reader = outbox.Reader
            Do While Await reader.WaitToReadAsync(token).ConfigureAwait(False)
                Dim msg As MqttApplicationMessage = Nothing
                Do While reader.TryRead(msg)
                    Dim c = client
                    If c Is Nothing OrElse Not c.IsConnected Then Continue Do   ' dropped, like a failed mosquitto_pub
                    Try
                        Await c.PublishAsync(msg, token).ConfigureAwait(False)
                    Catch ex As OperationCanceledException When token.IsCancellationRequested
                        Return
                    Catch ex As Exception
                        ' The connection broke mid-send; the supervisor reconnects.
                    End Try
                Loop
            Loop
        Catch ex As OperationCanceledException
        End Try
    End Function

    Private Shared Function Build(topic As String, payload As String, retain As Boolean) As MqttApplicationMessage
        ' QoS 0, the same as mosquitto_pub's default in the bridge.
        Return New MqttApplicationMessageBuilder() _
            .WithTopic(topic) _
            .WithPayload(Encoding.UTF8.GetBytes(payload)) _
            .WithQualityOfServiceLevel(MqttQualityOfServiceLevel.AtMostOnce) _
            .WithRetainFlag(retain) _
            .Build()
    End Function

    ' ========================================================================
    ' Small helpers
    ' ========================================================================

    ' The bridge's get_duration / uptime wording: "45 seconds", "1 minute",
    ' "3 minutes 12 seconds". A zero length is "unknown".
    Public Shared Function DescribeSongLength(length As TimeSpan) As String
        Dim secs = CInt(Math.Floor(length.TotalSeconds))
        If secs <= 0 Then Return "unknown"
        If secs < 60 Then Return $"{secs} seconds"
        Dim min = secs \ 60, sec = secs Mod 60
        Dim mw = If(min = 1, "1 minute", $"{min} minutes")
        Return If(sec = 0, mw, $"{mw} {sec} seconds")
    End Function

    ' The bridge's duration_words, used for downtime: like the above, but with
    ' "1 second" in the singular.
    Public Shared Function DescribeDowntime(length As TimeSpan) As String
        Dim secs = Math.Max(0, CInt(Math.Floor(length.TotalSeconds)))
        If secs < 60 Then Return If(secs = 1, "1 second", $"{secs} seconds")
        Dim min = secs \ 60, sec = secs Mod 60
        Dim mw = If(min = 1, "1 minute", $"{min} minutes")
        If sec = 0 Then Return mw
        Return If(sec = 1, $"{mw} 1 second", $"{mw} {sec} seconds")
    End Function

    Private Sub SetState(newState As MqttConnectionState)
        If currentState = newState Then Return
        currentState = newState
        Try
            RaiseEvent ConnectionChanged(newState)
        Catch
        End Try
    End Sub

    Private Sub Log(text As String)
        Try
            RaiseEvent LogMessage(text)
        Catch
        End Try
    End Sub

End Class
