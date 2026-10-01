Imports System.IO
Imports System.IO.Compression
Imports System.Net.Http
Imports System.Runtime.InteropServices
Imports System.Security.Cryptography
Imports System.Text
Imports System.Threading

' ============================================================================
' LessonHost: runs the lesson engine of the Linux version inside Armonico.
'
' The engine is lessons/piano_game.py, the same file as on Linux (unchanged: the
' Windows switches are part of it, off unless this class sets them), plus a private copy
' of Python. Both travel inside Armonico.exe as one zip (engine/armonico-engine.zip,
' made by tools/build-engine/build-engine.sh). Nothing is installed, no admin is
' needed, and nothing is downloaded at run time.
'
' What it does:
'   1. Extracts the zip to %LOCALAPPDATA%\Armonico\engine the first time, and again
'      only when the zip inside the EXE changes (its SHA-256 is the stamp).
'   2. Starts the in-process broker (LocalBroker) and then python.exe with no window,
'      inside a Windows Job Object, so Python can never outlive Armonico.exe, even
'      when the app crashes or is killed from Task Manager.
'   3. Restarts the engine if it dies (1 s, 2 s, 4 s... at most 30 s between tries).
'   4. Carries MIDI both ways: the app owns the keyboard (a Windows MIDI input opens
'      in one program only), so every key goes to the engine on piano/midi/in, and
'      everything the engine plays comes back on piano/midi/out to be sent to the
'      keyboard (event MidiOut, or wired automatically by Attach).
'   5. Keeps the flag files the Linux bridge and the engine share in RUN_DIR, and
'      answers the questions the app must ask before acting on a key or a song.
'   6. Opens the lesson screen's one door (ScreenGateway): this PC always, phones and
'      tablets on the home network only while LanAccess is on, with the 6-digit code.
'   7. Hands the engine's update button to the app (UpdateCheckRequested, UpdateRequested,
'      SetUpdateOffer, SetUpdateStatus), and the status screen's stop button (StopRequested).
'
' Threading: every event is raised on a background thread. A form must hop to the
' UI thread (BeginInvoke) before touching controls. All public methods are thread safe.
' ============================================================================

Public Enum LessonEngineState
    Stopped         ' not started, or stopped with the app
    Preparing       ' extracting the engine (first run or new version)
    Starting        ' python.exe started, the page does not answer yet
    Running         ' the lesson page answers at Url
    Restarting      ' the engine stopped by itself and is being started again
    Unavailable     ' this build has no engine inside, or it could not be prepared
End Enum

Public Class LessonHost
    Implements IDisposable

    ' ---- Events (background thread) ----
    Public Event StateChanged(state As LessonEngineState)
    ' Raw MIDI bytes for the keyboard. One call may hold several messages (and SysEx).
    ' Attach(piano) already sends them; the event is for a monitor or for use without Attach.
    Public Event MidiOut(data As Byte())
    ' piano/game/status: a lesson started or ended. song is "" when it ended.
    Public Event LessonChanged(active As Boolean, song As String)
    ' piano/shortcut/reply from the engine: "chat_id|text". Lets the app's own
    ' Telegram bot answer a command it passed in with SendCommand.
    Public Event Reply(chatId As String, text As String)
    Public Event LogMessage(text As String)
    ' The status screen's stop button (piano/stop): stop the alarm or the song, like the
    ' stop key. The payload is who asked, as on Linux.
    Public Event StopRequested(reason As String)
    ' The lesson screen's "Check for updates": the app checks and answers with SetUpdateOffer.
    Public Event UpdateCheckRequested()
    ' The lesson screen's "Install {v}" was confirmed: the app installs that version and
    ' reports through SetUpdateStatus. Raised once per request.
    Public Event UpdateRequested(version As String)

    ' ---- Topics (docs/mqtt.md plus the two of MIDI_TRANSPORT=mqtt) ----
    Public Const TopicMidiIn As String = Topics.Root & "/midi/in"
    Public Const TopicMidiOut As String = Topics.Root & "/midi/out"
    Private Const TopicGameCmd As String = Topics.Root & "/game/cmd"
    Private Const TopicGameEvent As String = Topics.Root & "/game/event"
    Private Const TopicGameStatus As String = Topics.Root & "/game/status"
    Private Const TopicGameSong As String = Topics.Root & "/game/song"
    Private Const TopicReply As String = Topics.Root & "/shortcut/reply"

    ' ---- Places ----
    Public ReadOnly EngineDir As String = Path.Combine(AppPaths.DataDir, "engine")
    ' The admin secret of the guarded commands (code, profile, editmode); "" refuses them, as on Linux.
    Public Property AdminSecret As String = ""
    Public ReadOnly RunDir As String = Path.Combine(AppPaths.DataDir, "run")
    Private ReadOnly logFile As String = Path.Combine(AppPaths.DataDir, "engine.log")
    Private ReadOnly Property PythonExe As String
        Get
            Return Path.Combine(EngineDir, "python", "python.exe")
        End Get
    End Property

    ' ---- The flag files (the same names as piano_bridge.sh and piano_game.py) ----
    Private ReadOnly flagGame As String = Path.Combine(RunDir, "piano_game_active")
    Private ReadOnly flagAlarm As String = Path.Combine(RunDir, "piano_alarm_active")
    Private ReadOnly flagSong As String = Path.Combine(RunDir, "piano_song_active")
    Private ReadOnly flagScreen As String = Path.Combine(RunDir, "piano_screen_keys")
    Private ReadOnly flagPage As String = Path.Combine(RunDir, "piano_page_open")
    Private Const ScreenQuietSeconds As Integer = 3     ' SCREEN_QUIET in the bridge
    Private Const PageQuietSeconds As Integer = 15      ' PAGE_QUIET in the bridge

    Private Const MaxBackoffSeconds As Integer = 30
    Private Const HealthyAfterSeconds As Integer = 60   ' a run this long resets the backoff
    Private Const ReadyTimeoutSeconds As Integer = 40   ' first start on a slow PC compiles .pyc files

    Private ReadOnly gate As New Object()
    Private ReadOnly broker As New LocalBroker()
    Private ReadOnly gateway As New ScreenGateway()
    Private lanOn As Boolean
    Private watchTimer As Threading.Timer
    Private updateAsked As Boolean, checkAsked As Boolean
    Private ReadOnly job As New KillOnCloseJob()
    Private ReadOnly http As New HttpClient() With {.Timeout = TimeSpan.FromSeconds(2)}
    Private cts As CancellationTokenSource
    Private supervisor As Task
    Private proc As Process
    Private logWriter As StreamWriter
    Private uiPort As Integer
    Private currentState As LessonEngineState = LessonEngineState.Stopped
    Private keyLow As Integer = 36, keyHigh As Integer = 96, language As String = "en"

    ' Relaying to the user's own broker (Home Assistant), when there is one.
    Private external As MqttLink
    Private ReadOnly retainedOut As New Dictionary(Of String, String)   ' last retained value of each relayed topic
    Private ReadOnly localChats As New HashSet(Of String)               ' chats whose replies stay in the app
    Private keyboard As PianoLink
    Private alarmOn As Boolean
    Private songOn As Boolean
    Private keyboardStatus As PianoStatus? = Nothing    ' re-sent when the broker (re)starts

    Public Sub New()
        AddHandler gateway.LogMessage, AddressOf Log
    End Sub

    ' ========================================================================
    ' Public state
    ' ========================================================================

    ' The lesson page on this PC, for LessonWindow or a browser. Empty until the engine runs.
    ' It is the door's address (ScreenGateway), not python.exe's own, so the status screen's
    ' websocket works from it too.
    Public ReadOnly Property Url As String
        Get
            Return If(currentState = LessonEngineState.Running AndAlso gateway.IsRunning, $"http://127.0.0.1:{gateway.Port}/", "")
        End Get
    End Property

    ' The touch status screen (screen/piano-status.html), on this PC. Empty until the engine runs.
    Public ReadOnly Property StatusUrl As String
        Get
            Dim u = Url
            Return If(u = "", "", u & "status")
        End Get
    End Property

    ' The address a phone or tablet opens, e.g. http://192.168.1.20:8099/. Empty while
    ' LanAccess is off, before the engine runs, or when this PC has no network address.
    Public ReadOnly Property LanUrl As String
        Get
            If Not gateway.LanOpen OrElse currentState <> LessonEngineState.Running Then Return ""
            Dim ip = LanNetwork.BestAddress()
            Return If(ip = "", "", $"http://{ip}:{gateway.Port}/")
        End Get
    End Property

    ' Phones and tablets on the home network may open the lesson screen (off by default).
    ' On: the door listens on every IPv4 address of this PC and a device needs the 6-digit
    ' code once. Off: 127.0.0.1 only, no code. Safe to set before Start and at any time;
    ' the engine is not restarted. Returns False when the network listener could not open.
    ' Opening the network may raise the Windows Firewall question (see LanNetwork).
    Public Function SetLanAccess(enabled As Boolean) As Boolean
        Dim ok As Boolean
        SyncLock gate
            lanOn = enabled
            WriteCodeState()
            ok = gateway.SetLan(enabled)
            If Not ok Then
                lanOn = Not enabled
                WriteCodeState()
            End If
        End SyncLock
        Return ok
    End Function

    Public ReadOnly Property LanAccess As Boolean
        Get
            Return lanOn
        End Get
    End Property

    ' The 6-digit code a phone or tablet enters once (the same file the engine reads).
    Public ReadOnly Property ScreenCode As String
        Get
            Return ReadOrMakeCode(False)
        End Get
    End Property

    ' Draws a new code. Devices already signed in stay in, as on Linux ("code new").
    Public Function NewScreenCode() As String
        Return ReadOrMakeCode(True)
    End Function

    ' The app's version, shown in the lesson screen's footer and compared with the one on
    ' offer. Set before Start (e.g. Updater.CurrentVersion); the default is this build's.
    Public Property AppVersion As String = DefaultVersion()

    Public ReadOnly Property State As LessonEngineState
        Get
            Return currentState
        End Get
    End Property

    ' True when this build carries the engine (tools/build-engine was run before building).
    Public Shared ReadOnly Property IsBundled As Boolean
        Get
            Using s = OpenBundle()
                Return s IsNot Nothing
            End Using
        End Get
    End Property

    ' ---- The questions the app must ask (the bridge asked them of the same files) ----

    ' A lesson is running: no shortcuts, no learning, and no song or Telegram play.
    ' The alarm still starts (and the engine then stops the lesson by itself).
    Public ReadOnly Property LessonActive As Boolean
        Get
            Return File.Exists(flagGame)
        End Get
    End Property

    ' The lesson screen is sounding notes on the keyboard (its own keys or a replay).
    ' A keyboard that echoes what it receives would hand them back as if played, so
    ' keys count for nothing now, not even the stop key.
    Public ReadOnly Property ScreenKeysActive As Boolean
        Get
            Return FreshFlag(flagScreen, ScreenQuietSeconds)
        End Get
    End Property

    ' A lesson page is open and in view: keys trigger no shortcuts and no learning.
    ' The stop key still stops the alarm or a song.
    Public ReadOnly Property PageOpen As Boolean
        Get
            Return FreshFlag(flagPage, PageQuietSeconds)
        End Get
    End Property

    ' The one check for the shortcut matcher and learning mode.
    Public ReadOnly Property KeysMuted As Boolean
        Get
            Return LessonActive OrElse ScreenKeysActive OrElse PageOpen
        End Get
    End Property

    ' ========================================================================
    ' Starting and stopping
    ' ========================================================================

    ' Starts everything in the background and returns at once. keyLowest/keyHighest
    ' are the keyboard's range (MIDI notes), uiLanguage "en" or "he".
    Public Sub Start(keyLowest As Integer, keyHighest As Integer, uiLanguage As String)
        SyncLock gate
            If supervisor IsNot Nothing Then Return
            keyLow = keyLowest
            keyHigh = keyHighest
            ' flags left by a crash of an earlier run would block lessons; the app's own
            ' two are written again from what it reported so far
            ClearEngineFlags()
            SetFlag(flagAlarm, alarmOn)
            SetFlag(flagSong, songOn)
            ClearUpdateFiles()
            updateAsked = False
            checkAsked = False
            watchTimer = New Threading.Timer(AddressOf WatchFiles, Nothing, 1000, 1000)
            language = If(String.IsNullOrWhiteSpace(uiLanguage), "en", uiLanguage.Trim().ToLowerInvariant())
            cts = New CancellationTokenSource()
            Dim token = cts.Token
            supervisor = Task.Run(Function() SuperviseAsync(token))
        End SyncLock
    End Sub

    ' Stops the engine and the broker. Bounded: never waits more than about 3 seconds.
    Public Sub [Stop]()
        Dim t As Task
        SyncLock gate
            If supervisor Is Nothing Then Return
            cts.Cancel()
            t = supervisor
            supervisor = Nothing
        End SyncLock
        KillEngine()
        Try
            t.Wait(2000)
        Catch
        End Try
        watchTimer?.Dispose()
        watchTimer = Nothing
        gateway.Stop()
        gateway.EnginePort = 0
        Try
            broker.StopAsync().Wait(1000)
        Catch
        End Try
        ClearEngineFlags()
        SetState(LessonEngineState.Stopped)
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        [Stop]()
        gateway.Dispose()
        CloseLog()
        http.Dispose()
        job.Dispose()      ' closing the job kills anything still in it
        GC.SuppressFinalize(Me)
    End Sub

    ' ========================================================================
    ' Wiring to the rest of the app
    ' ========================================================================

    ' Connects the keyboard both ways: its keys go to the engine, and what the engine
    ' plays goes to the keyboard. Call once; the PianoLink object stays the same when
    ' the keyboard is reconnected.
    Public Sub Attach(piano As PianoLink)
        If piano Is Nothing OrElse keyboard IsNot Nothing Then Return
        keyboard = piano
        AddHandler piano.RawMessage, AddressOf MidiIn
    End Sub

    ' Connects the user's own broker. Lesson commands that arrive there (Home Assistant's
    ' Telegram automation) reach the engine, and what the engine reports (piano/game/*,
    ' piano/lang, piano/profile, piano/practice and replies) is published there.
    Public Sub ConnectExternal(link As MqttLink)
        If link Is Nothing OrElse external IsNot Nothing Then Return
        external = link
        AddHandler link.GameCommand, Sub(payload) broker.Inject(TopicGameCmd, payload, False)
        AddHandler link.Publishing, AddressOf Mirror
        AddHandler link.ConnectionChanged,
            Sub(s)
                If s <> MqttConnectionState.Connected Then Return
                ' the retained state the engine published while the link was down
                Dim copy As KeyValuePair(Of String, String)()
                SyncLock retainedOut
                    copy = retainedOut.ToArray()
                End SyncLock
                For Each kv In copy
                    link.PublishRaw(kv.Key, kv.Value, True)
                Next
            End Sub
    End Sub

    ' One MIDI message from the keyboard, packed as PianoLink/WinMM pack it
    ' (status + data1 << 8 + data2 << 16). Called on the MIDI thread; never blocks.
    ' Besides piano/midi/in it also feeds piano/notes and piano/pedal, which the
    ' engine's live screen reads, exactly as the bridge published them on Linux.
    Public Sub MidiIn(status As Integer, data1 As Integer, data2 As Integer)
        If status < &H80 OrElse status >= &HF0 Then Return      ' clock, active sensing, SysEx
        Dim kind = status And &HF0
        Dim hex As String
        If kind = &HC0 OrElse kind = &HD0 Then
            hex = $"{status:x2} {data1:x2}"
        Else
            hex = $"{status:x2} {data1:x2} {data2:x2}"
        End If
        broker.Inject(TopicMidiIn, hex, False)
        If kind = &H90 AndAlso data2 > 0 Then
            broker.Inject(Topics.Root & "/notes", data1.ToString(), False)
        ElseIf kind = &HB0 AndAlso data1 = 64 Then
            broker.Inject(Topics.Root & "/pedal", If(data2 >= 64, "down", "up"), False)
        End If
    End Sub

    ' The keyboard's state, the same value the app publishes on piano/status. The
    ' engine reads it to know whether a lesson can start, and a lost keyboard stops a
    ' running lesson at once (piano/game/event, as the bridge sends it).
    Public Sub SetKeyboardStatus(status As PianoStatus)
        keyboardStatus = status
        Dim online = (status = PianoStatus.Online)
        broker.Inject(Topics.Root & "/status", status.ToString().ToLowerInvariant(), True)
        broker.Inject(TopicGameEvent, If(online, "connected", "disconnected"), False)
    End Sub

    ' The app's alarm and song player must report themselves here: the engine refuses
    ' to start a lesson over them, the lesson screen does not sound keys over them, and
    ' the alarm stops a running lesson (the alarm always wins).
    Public Sub SetAlarmActive(active As Boolean)
        alarmOn = active
        SetFlag(flagAlarm, active)
    End Sub

    Public Sub SetSongActive(active As Boolean)
        songOn = active
        SetFlag(flagSong, active)
    End Sub

    ' A lesson command from inside the app (its Telegram bot, a button): the same
    ' actions as piano/game/cmd, e.g. SendCommand("lesson", chatId, "fur_elise").
    ' Replies to this chat come back as the Reply event and are not relayed outward.
    Public Sub SendCommand(action As String, chatId As String, args As String)
        Dim chat = If(chatId, "")
        If chat <> "" Then
            SyncLock localChats
                localChats.Add(chat)
            End SyncLock
        End If
        broker.Inject(TopicGameCmd, $"{action}|{chat}|{args}", False)
    End Sub

    ' What the app itself reports (the song player, the alarm, shortcuts, disconnects), as
    ' it publishes it to Home Assistant, copied into the lesson broker so the status screen
    ' shows it too, with or without Home Assistant. Wired by ConnectExternal; call it
    ' directly when there is no MqttLink. Topics the engine or LessonHost already publish
    ' here are not copied twice.
    Public Sub Mirror(topic As String, payload As String, retain As Boolean)
        If IsMirrored(topic) Then broker.Inject(topic, payload, retain)
    End Sub

    Friend Shared Function IsMirrored(topic As String) As Boolean
        If topic Is Nothing Then Return False
        For Each prefix In {Topics.Root & "/play/", Topics.Root & "/alarm/", Topics.Root & "/disconnect/", Topics.Root & "/reconnect/"}
            If topic.StartsWith(prefix, StringComparison.Ordinal) Then Return topic <> Topics.Root & "/alarm/set"
        Next
        Return topic = Topics.Root & "/shortcut" OrElse topic = Topics.Root & "/alert"
    End Function

    ' ========================================================================
    ' Updates through the app (the engine runs with UPDATE_VIA=app)
    ' ========================================================================

    ' The answer to UpdateCheckRequested, and also whenever the app checked by itself, so the
    ' lesson screen's footer offers the new version. latest: the newest version there is
    ' ("1.1"); problem: why the check failed, in English ("" when it did not).
    Public Sub SetUpdateOffer(latest As String, problem As String)
        Try
            Directory.CreateDirectory(AppPaths.DataDir)
            Dim json = Text.Json.JsonSerializer.Serialize(New Dictionary(Of String, String) From {
                {"latest", If(String.IsNullOrWhiteSpace(latest), Nothing, latest.Trim())},
                {"error", If(String.IsNullOrWhiteSpace(problem), Nothing, problem.Trim())}})
            WriteAtomic(updateOffer, json)
        Catch ex As Exception
            Log("Lessons: the update offer was not saved: " & ex.Message)
        End Try
        DeleteQuietly(updateCheck)                 ' the engine waits for this to go
        checkAsked = False
    End Sub

    ' What the app's updater is doing, for the footer of the lesson screen. state: "running"
    ' (message e.g. "Downloading 1.1" or "Installing 1.1"), "failed" (message: why), or ""
    ' when it is over (the request is then removed and the screen can ask again). The
    ' screen translates the sentences it knows: "Downloading {x}", "Installing {x}",
    ' "The download of {x} failed", "The installer stopped. Details: {x}",
    ' "No valid version to install", "The download was damaged", "The release has no installer".
    Public Sub SetUpdateStatus(state As String, message As String)
        Try
            If String.IsNullOrEmpty(state) Then
                DeleteQuietly(updateStatus)
            Else
                Dim json = Text.Json.JsonSerializer.Serialize(New Dictionary(Of String, String) From {
                    {"state", state}, {"message", If(message, "")}})
                WriteAtomic(updateStatus, json)
            End If
        Catch ex As Exception
            Log("Lessons: the update state was not saved: " & ex.Message)
        End Try
        If state <> "running" Then
            DeleteQuietly(updateRequest)
            updateAsked = False
        End If
    End Sub

    Private ReadOnly updateRequest As String = Path.Combine(AppPaths.DataDir, "update-request")
    Private ReadOnly updateStatus As String = Path.Combine(AppPaths.DataDir, "update-status.json")
    Private ReadOnly updateOffer As String = Path.Combine(AppPaths.DataDir, "update-offer.json")
    Private ReadOnly updateCheck As String = Path.Combine(AppPaths.DataDir, "update-check")

    ' Once a second: has the engine asked for a check or an install?
    Private Sub WatchFiles(state As Object)
        Try
            If Not checkAsked AndAlso File.Exists(updateCheck) Then
                checkAsked = True
                RaiseEvent UpdateCheckRequested()
            End If
            If Not updateAsked AndAlso File.Exists(updateRequest) Then
                updateAsked = True
                Dim version = ""
                Try
                    version = File.ReadAllText(updateRequest).Trim()
                Catch
                End Try
                RaiseEvent UpdateRequested(version)
            End If
        Catch ex As Exception
            Log("Lessons: " & ex.Message)
        End Try
    End Sub

    ' A request or check left by a run that ended in the middle, and a "running" state left by
    ' an update that replaced this program (it restarted, so that update is over).
    Private Sub ClearUpdateFiles()
        DeleteQuietly(updateRequest)
        DeleteQuietly(updateCheck)
        Try
            If Not File.Exists(updateStatus) Then Return
            Using doc = Text.Json.JsonDocument.Parse(File.ReadAllText(updateStatus))
                Dim st As Text.Json.JsonElement
                If doc.RootElement.TryGetProperty("state", st) AndAlso st.ValueKind = Text.Json.JsonValueKind.String AndAlso
                   st.GetString() = "running" Then DeleteQuietly(updateStatus)
            End Using
        Catch
            DeleteQuietly(updateStatus)
        End Try
    End Sub

    ' ========================================================================
    ' The supervisor: prepare, start, watch, restart
    ' ========================================================================

    Private Async Function SuperviseAsync(token As CancellationToken) As Task
        OpenLog()
        SetState(LessonEngineState.Preparing)
        Dim ready As Boolean
        Try
            ready = Await Task.Run(Function() EnsureExtracted(), token).ConfigureAwait(False)
        Catch ex As Exception
            Log("Lessons: the engine could not be prepared: " & ex.Message)
            ready = False
        End Try
        If Not ready Then
            SetState(LessonEngineState.Unavailable)
            Return
        End If
        If Not VCRuntimePresent() Then
            _missingVCRuntime = True
            Log("Lessons: the Microsoft Visual C++ runtime is missing (vcruntime140.dll), so Python cannot start. Microsoft's installer: " & VCRedistUrl)
            SetState(LessonEngineState.Unavailable)
            Return
        End If

        Try
            Directory.CreateDirectory(RunDir)
            Await broker.StartAsync().ConfigureAwait(False)
            AddHandler broker.MessagePublished, AddressOf OnEngineMessage
            Log($"Lessons: broker on 127.0.0.1:{broker.Port}")
            If keyboardStatus.HasValue Then SetKeyboardStatus(keyboardStatus.Value)
            gateway.BrokerPort = broker.Port
            WriteCodeState()
            gateway.Start(lanOn)
        Catch ex As Exception
            Log("Lessons: " & ex.Message & If(ex.InnerException IsNot Nothing, " (" & ex.InnerException.Message & ")", ""))
            SetState(LessonEngineState.Unavailable)
            Return
        End Try

        Dim backoff = 1
        Do While Not token.IsCancellationRequested
            Dim started = DateTime.UtcNow
            Dim exited As Task = Nothing
            Try
                exited = StartEngine()
                SetState(LessonEngineState.Starting)
                If Await WaitReadyAsync(exited, token).ConfigureAwait(False) Then
                    gateway.EnginePort = uiPort
                    SetState(LessonEngineState.Running)
                    Log($"Lessons: the lesson screen is at {Url}")
                End If
                Await Task.WhenAny(exited, Task.Delay(Timeout.Infinite, token)).ConfigureAwait(False)
            Catch ex As OperationCanceledException
                Exit Do
            Catch ex As Exception
                Log("Lessons: the engine did not start: " & ex.Message)
            End Try
            If token.IsCancellationRequested Then Exit Do

            ' It stopped by itself. Whatever it left sounding is silenced, and its flags
            ' go, like the bridge removes a lesson flag whose process is gone.
            gateway.EnginePort = 0
            Log("Lessons: the engine stopped, starting it again")
            Emit(PanicBytes())
            ClearEngineFlags()
            SetState(LessonEngineState.Restarting)
            If (DateTime.UtcNow - started).TotalSeconds > HealthyAfterSeconds Then backoff = 1
            Try
                Await Task.Delay(TimeSpan.FromSeconds(backoff), token).ConfigureAwait(False)
            Catch ex As OperationCanceledException
                Exit Do
            End Try
            backoff = Math.Min(backoff * 2, MaxBackoffSeconds)
        Loop
    End Function

    ' ---- The Microsoft Visual C++ runtime ----
    ' Python needs vcruntime140.dll (and vcruntime140_1.dll on x64). The engine does not carry
    ' them: they come from Windows, where the installer puts Microsoft's own package when it is
    ' missing (installer\armonico.iss, EnsureVCRuntime). An engine built before that still has
    ' them beside python.exe, which works too.
    Private _missingVCRuntime As Boolean

    ' True when the lessons cannot start because the runtime is missing (the cards say so).
    Public ReadOnly Property MissingVCRuntime As Boolean
        Get
            Return _missingVCRuntime
        End Get
    End Property

    Public Shared ReadOnly Property VCRedistUrl As String
        Get
            Dim arch = If(Runtime.InteropServices.RuntimeInformation.ProcessArchitecture = Runtime.InteropServices.Architecture.Arm64, "arm64", "x64")
            Return "https://aka.ms/vs/17/release/vc_redist." & arch & ".exe"
        End Get
    End Property

    Private Function VCRuntimePresent() As Boolean
        Dim needed As New List(Of String) From {"vcruntime140.dll"}
        If Runtime.InteropServices.RuntimeInformation.ProcessArchitecture = Runtime.InteropServices.Architecture.X64 Then needed.Add("vcruntime140_1.dll")
        Dim pythonDir = Path.GetDirectoryName(PythonExe)
        Return needed.All(Function(f) File.Exists(Path.Combine(Environment.SystemDirectory, f)) OrElse File.Exists(Path.Combine(pythonDir, f)))
    End Function

    ' Starts python.exe and returns a task that completes when it exits.
    Private Function StartEngine() As Task
        uiPort = FreePort()
        Dim lessons = Path.Combine(EngineDir, "lessons")
        Dim psi As New ProcessStartInfo(PythonExe) With {
            .WorkingDirectory = lessons,
            .UseShellExecute = False,
            .CreateNoWindow = True,
            .RedirectStandardOutput = True,
            .RedirectStandardError = True,
            .StandardOutputEncoding = Encoding.UTF8,
            .StandardErrorEncoding = Encoding.UTF8}
        ' -X utf8: files, logs and pipes in UTF-8 (Hebrew text and emoji), whatever the
        ' Windows code page. -u: unbuffered, so the log arrives line by line.
        psi.ArgumentList.Add("-X")
        psi.ArgumentList.Add("utf8")
        psi.ArgumentList.Add("-u")
        psi.ArgumentList.Add(Path.Combine(lessons, "piano_game.py"))

        ' A Python the user installed must not leak in (its ._pth file already ignores these).
        For Each k In psi.Environment.Keys.ToList()
            If k.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase) Then psi.Environment.Remove(k)
        Next
        Dim env = psi.Environment
        env("DATA_DIR") = AppPaths.DataDir
        env("SONGS_DIR") = AppPaths.SongsDir
        env("RUN_DIR") = RunDir
        env("KEY_LOWEST") = keyLow.ToString()
        env("KEY_HIGHEST") = keyHigh.ToString()
        env("UI_LANG") = language
        ' python.exe listens on this PC only. Phones and tablets come in through the door
        ' (ScreenGateway), which names each one in X-Forwarded-For; this PC needs no code.
        env("LESSON_BIND") = "127.0.0.1"
        env("LESSON_UI_PORT") = uiPort.ToString()
        env("LESSON_PROXIED") = "1"
        env("LESSON_LOCAL_OPEN") = "1"
        env("SCREEN_CODE") = "off"                ' the first answer only: code_enabled decides (WriteCodeState)
        env("UPDATE_VIA") = "app"                 ' the update button asks this app (UpdateRequested)
        env("ARMONICO_VERSION") = AppVersion
        ' No admin secret inherited from the environment, and no edit-mode flag from a restored
        ' Linux backup. The app's own secret (AdminSecret, below, made once and kept protected
        ' in the settings) is the one the Home Assistant wizard writes into the Telegram
        ' automation: the engine guards /pianocode, /pianoprofile and editmode with it
        ' (lessons/piano_game.py, admin_ok).
        env.Remove("MQTT_ADMIN_SECRET")
        DeleteQuietly(Path.Combine(AppPaths.DataDir, "edit-mode"))
        env("MQTT_HOST") = "127.0.0.1"
        env("MQTT_PORT") = broker.Port.ToString()
        env("MQTT_USER") = broker.Username
        env("MQTT_PASS") = broker.Password
        env("MIDI_TRANSPORT") = "mqtt"            ' the app owns the keyboard; see the patch
        env("ARMONICO_WINDOWS") = "yes"           ' the topics' root: pianoWindows/ (lessons/piano_topics.py)
        env("MIDI_DEVICE") = ""
        If AdminSecret <> "" Then env("MQTT_ADMIN_SECRET") = AdminSecret

        OpenLog()
        Dim p As New Process() With {.StartInfo = psi, .EnableRaisingEvents = True}
        Dim done As New TaskCompletionSource(Of Boolean)(TaskCreationOptions.RunContinuationsAsynchronously)
        AddHandler p.Exited, Sub() done.TrySetResult(True)
        AddHandler p.OutputDataReceived, Sub(s, e) EngineLine(e.Data)
        AddHandler p.ErrorDataReceived, Sub(s, e) EngineLine(e.Data)
        p.Start()
        job.Add(p)
        p.BeginOutputReadLine()
        p.BeginErrorReadLine()
        SyncLock gate
            proc = p
        End SyncLock
        Log($"Lessons: engine started (pid {p.Id})")
        Return done.Task
    End Function

    ' Polls the page until it answers, the engine exits, or the time is up.
    Private Async Function WaitReadyAsync(exited As Task, token As CancellationToken) As Task(Of Boolean)
        Dim until = DateTime.UtcNow.AddSeconds(ReadyTimeoutSeconds)
        Do While DateTime.UtcNow < until AndAlso Not exited.IsCompleted
            Try
                Using r = Await http.GetAsync($"http://127.0.0.1:{uiPort}/state", token).ConfigureAwait(False)
                    If r.IsSuccessStatusCode Then Return True
                End Using
            Catch ex As OperationCanceledException When token.IsCancellationRequested
                Throw
            Catch
                ' not listening yet
            End Try
            Await Task.Delay(250, token).ConfigureAwait(False)
        Loop
        If Not exited.IsCompleted Then Log("Lessons: the lesson screen did not answer in time")
        Return False
    End Function

    Private Sub KillEngine()
        Dim p As Process
        SyncLock gate
            p = proc
            proc = Nothing
        End SyncLock
        If p Is Nothing Then Return
        Try
            If Not p.HasExited Then
                p.Kill(True)
                p.WaitForExit(1500)
            End If
        Catch
        End Try
        p.Dispose()
        Emit(PanicBytes())
    End Sub

    ' ========================================================================
    ' What the engine publishes
    ' ========================================================================

    Private Sub OnEngineMessage(topic As String, payload As Byte(), retain As Boolean)
        If topic = TopicMidiOut Then
            Dim data = ParseHex(payload)
            If data.Length > 0 Then Emit(data)
            Return
        End If

        Dim text = Encoding.UTF8.GetString(payload)
        Select Case topic
            Case Topics.Root & "/stop"
                RaiseEvent StopRequested(If(text.Trim() = "", "Status screen", text.Trim()))
                Return
            Case TopicGameStatus
                ' the engine sends the status first and the song right after it, so a
                ' starting lesson is reported again once its song is known
                lessonOn = text.Trim() = "lesson"
                RaiseEvent LessonChanged(lessonOn, If(lessonOn, CurrentSong(), ""))
            Case TopicGameSong
                SyncLock retainedOut
                    lastSong = text
                End SyncLock
                If lessonOn AndAlso text <> "" Then RaiseEvent LessonChanged(True, text)
            Case TopicReply
                Dim bar = text.IndexOf("|"c)
                Dim chat = If(bar >= 0, text.Substring(0, bar), "")
                Dim isLocal As Boolean
                SyncLock localChats
                    isLocal = localChats.Contains(chat)
                End SyncLock
                ' a chat that asked through Armonico's own bot gets the answer from it; any other chat
                ' asked through Home Assistant, which forwards the relayed reply (sending both doubled it)
                If isLocal Then
                    RaiseEvent Reply(chat, If(bar >= 0, text.Substring(bar + 1), text))
                    Return
                End If
        End Select

        If Not IsRelayedOut(topic) Then Return
        If retain Then
            SyncLock retainedOut
                retainedOut(topic) = text
            End SyncLock
        End If
        Dim link = external
        If link IsNot Nothing Then link.PublishRaw(topic, text, retain)
    End Sub

    Private lastSong As String = ""
    Private lessonOn As Boolean
    Private Function CurrentSong() As String
        SyncLock retainedOut
            Return lastSong
        End SyncLock
    End Function

    ' What Home Assistant saw from the engine on Linux. Inputs (cmd, event) and the
    ' MIDI stream stay local.
    Private Shared Function IsRelayedOut(topic As String) As Boolean
        If topic = TopicGameCmd OrElse topic = TopicGameEvent Then Return False
        If topic.StartsWith(Topics.Root & "/game/", StringComparison.Ordinal) Then Return True
        Select Case topic
            Case Topics.Root & "/lang", Topics.Root & "/profile", Topics.Root & "/practice", TopicReply
                Return True
        End Select
        Return False
    End Function

    ' ========================================================================
    ' MIDI bytes
    ' ========================================================================

    ' "90 3c 64" -> {&H90, &H3C, &H64}. Junk gives an empty array.
    Public Shared Function ParseHex(payload As Byte()) As Byte()
        Dim text = Encoding.ASCII.GetString(payload).Replace(" ", "")
        If text.Length = 0 OrElse text.Length Mod 2 <> 0 Then Return Array.Empty(Of Byte)()
        Try
            Return Convert.FromHexString(text)
        Catch ex As FormatException
            Return Array.Empty(Of Byte)()
        End Try
    End Function

    ' Sends a byte stream (several messages, running status, SysEx) to the keyboard.
    Public Shared Sub SendToKeyboard(piano As PianoLink, data As Byte())
        Dim i = 0
        Dim running = 0
        Do While i < data.Length
            Dim b = CInt(data(i))
            If b = &HF0 Then
                Dim stopAt = Array.IndexOf(data, CByte(&HF7), i)
                If stopAt < 0 Then Return                         ' a cut SysEx is not sent
                piano.SendBytes(data.AsSpan(i, stopAt - i + 1).ToArray())
                i = stopAt + 1
                Continue Do
            End If
            Dim status As Integer
            If b >= &H80 Then
                status = b
                i += 1
                If b < &HF0 Then running = b
            ElseIf running <> 0 Then
                status = running                                    ' running status
            Else
                i += 1                                              ' a stray data byte
                Continue Do
            End If
            Dim size = MessageDataLength(status)
            If i + size > data.Length Then Return
            Dim d1 = If(size >= 1, CInt(data(i)), 0)
            Dim d2 = If(size >= 2, CInt(data(i + 1)), 0)
            i += size
            piano.Send(status Or (d1 << 8) Or (d2 << 16))
        Loop
    End Sub

    Private Shared Function MessageDataLength(status As Integer) As Integer
        Select Case status And &HF0
            Case &HC0, &HD0 : Return 1
            Case &HF0
                Select Case status
                    Case &HF1, &HF3 : Return 1
                    Case &HF2 : Return 2
                    Case Else : Return 0
                End Select
            Case Else : Return 2
        End Select
    End Function

    ' Bytes for the keyboard: to the attached PianoLink, and to the MidiOut event.
    ' While the alarm rings no new note starts (releases and controllers still pass),
    ' so the few notes the engine plays before it notices the alarm are not heard.
    Private Sub Emit(data As Byte())
        If alarmOn AndAlso data.Length >= 3 AndAlso (data(0) And &HF0) = &H90 AndAlso data(2) > 0 Then Return
        Dim k = keyboard
        If k IsNot Nothing Then SendToKeyboard(k, data)
        RaiseEvent MidiOut(data)
    End Sub

    ' Sustain off and all notes off on every channel.
    Private Shared Function PanicBytes() As Byte()
        Dim b As New List(Of Byte)
        For ch = 0 To 15
            b.AddRange({CByte(&HB0 Or ch), CByte(64), CByte(0), CByte(&HB0 Or ch), CByte(123), CByte(0)})
        Next
        Return b.ToArray()
    End Function

    ' ========================================================================
    ' Extracting the engine
    ' ========================================================================

    ' The engine zip: inside the EXE, or (developer builds) engine\armonico-engine.zip
    ' next to it. Nothing when this build has no engine.
    Private Shared Function OpenBundle() As Stream
        Dim s = GetType(LessonHost).Assembly.GetManifestResourceStream("Armonico.engine.zip")
        If s IsNot Nothing Then Return s
        Dim beside = Path.Combine(AppContext.BaseDirectory, "engine", "armonico-engine.zip")
        Return If(File.Exists(beside), File.OpenRead(beside), Nothing)
    End Function

    Private Function EnsureExtracted() As Boolean
        Using bundle = OpenBundle()
            If bundle Is Nothing Then
                Log("Lessons: this build has no lesson engine (run tools/build-engine first)")
                Return False
            End If
            Dim stamp = Convert.ToHexString(SHA256.HashData(bundle))
            Dim stampFile = Path.Combine(EngineDir, "engine.stamp")
            If File.Exists(PythonExe) AndAlso File.Exists(stampFile) AndAlso
               File.ReadAllText(stampFile).Trim() = stamp Then Return True

            Log("Lessons: preparing the lesson engine (first run or a new version)")
            bundle.Position = 0
            Dim fresh = EngineDir & ".new"
            If Directory.Exists(fresh) Then Directory.Delete(fresh, True)
            ZipFile.ExtractToDirectory(bundle, fresh)
            File.WriteAllText(Path.Combine(fresh, "engine.stamp"), stamp)
            If Directory.Exists(EngineDir) Then RemoveOldEngine()
            Directory.Move(fresh, EngineDir)
            Return True
        End Using
    End Function

    ' The old version may still be held by a python.exe left from an earlier run of a
    ' version without the Job Object, or a debugger. Those are ended, then it is removed.
    Private Sub RemoveOldEngine()
        Try
            Directory.Delete(EngineDir, True)
            Return
        Catch ex As IOException
        Catch ex As UnauthorizedAccessException
        End Try
        For Each p In Process.GetProcessesByName("python")
            Try
                If p.MainModule.FileName.StartsWith(EngineDir, StringComparison.OrdinalIgnoreCase) Then p.Kill(True) : p.WaitForExit(1500)
            Catch
            End Try
            p.Dispose()
        Next
        Directory.Delete(EngineDir, True)
    End Sub

    ' ========================================================================
    ' Small helpers
    ' ========================================================================

    Private Shared Function FreshFlag(file As String, seconds As Integer) As Boolean
        Try
            Dim info As New FileInfo(file)
            Return info.Exists AndAlso (DateTime.UtcNow - info.LastWriteTimeUtc).TotalSeconds < seconds
        Catch
            Return False
        End Try
    End Function

    Private Sub SetFlag(file As String, isOn As Boolean)
        Try
            If isOn Then
                Directory.CreateDirectory(RunDir)
                IO.File.WriteAllText(file, Environment.ProcessId.ToString())
            Else
                IO.File.Delete(file)
            End If
        Catch
        End Try
    End Sub

    ' code_enabled in the data folder decides whether a device is asked for the code (the
    ' engine reads it on every request). On with LanAccess, off without: this PC itself never
    ' needs it (LESSON_LOCAL_OPEN), and with the door closed nothing else can reach the screen.
    Private Sub WriteCodeState()
        Try
            Directory.CreateDirectory(AppPaths.DataDir)
            WriteAtomic(Path.Combine(AppPaths.DataDir, "code_enabled"), If(lanOn, "on", "off") & vbLf)
        Catch ex As Exception
            Log("Lessons: the code switch was not saved: " & ex.Message)
        End Try
    End Sub

    ' The engine's screen_code file: 6 digits and a new line, made the same way it makes it.
    Private Function ReadOrMakeCode(fresh As Boolean) As String
        Dim f = Path.Combine(AppPaths.DataDir, "screen_code")
        SyncLock gate
            If Not fresh Then
                Try
                    Dim code = File.ReadAllText(f).Trim()
                    If code.Length = 6 AndAlso code.All(AddressOf Char.IsAsciiDigit) Then Return code
                Catch
                End Try
            End If
            Dim made = RandomNumberGenerator.GetInt32(0, 1_000_000).ToString("000000")
            Try
                Directory.CreateDirectory(AppPaths.DataDir)
                WriteAtomic(f, made & vbLf)
            Catch ex As Exception
                Log("Lessons: the screen code was not saved: " & ex.Message)
            End Try
            Return made
        End SyncLock
    End Function

    Private Shared Sub WriteAtomic(target As String, text As String)
        Dim tmp = target & ".tmp"
        File.WriteAllText(tmp, text, New UTF8Encoding(False))
        File.Move(tmp, target, True)
    End Sub

    Private Shared Sub DeleteQuietly(target As String)
        Try
            File.Delete(target)
        Catch
        End Try
    End Sub

    Private Shared Function DefaultVersion() As String
        Dim info = Reflection.CustomAttributeExtensions.GetCustomAttribute(Of Reflection.AssemblyInformationalVersionAttribute)(GetType(LessonHost).Assembly)
        Dim v = If(info?.InformationalVersion, "")
        Dim plus = v.IndexOf("+"c)
        If plus >= 0 Then v = v.Substring(0, plus)
        Return If(v = "", "0.0", v)
    End Function

    ' The flags only the engine writes. The app's own (alarm, song) stay as they are.
    Private Sub ClearEngineFlags()
        For Each f In {flagGame, flagScreen, flagPage}
            Try
                File.Delete(f)
            Catch
            End Try
        Next
    End Sub

    Private Shared Function FreePort() As Integer
        Dim l As New Net.Sockets.TcpListener(Net.IPAddress.Loopback, 0)
        l.Start()
        Try
            Return DirectCast(l.LocalEndpoint, Net.IPEndPoint).Port
        Finally
            l.Stop()
        End Try
    End Function

    Private Sub SetState(s As LessonEngineState)
        If currentState = s Then Return
        currentState = s
        RaiseEvent StateChanged(s)
    End Sub

    Private Sub OpenLog()
        SyncLock gate
            If logWriter IsNot Nothing Then Return
            Try
                Directory.CreateDirectory(AppPaths.DataDir)
                Dim info As New FileInfo(logFile)
                If info.Exists AndAlso info.Length > 1_000_000 Then File.Move(logFile, logFile & ".1", True)
                logWriter = New StreamWriter(logFile, True, New UTF8Encoding(False)) With {.AutoFlush = True}
            Catch
            End Try
        End SyncLock
    End Sub

    Private Sub CloseLog()
        SyncLock gate
            logWriter?.Dispose()
            logWriter = Nothing
        End SyncLock
    End Sub

    Private Sub EngineLine(line As String)
        If line Is Nothing Then Return
        SyncLock gate
            Try
                logWriter?.WriteLine($"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {line}")
            Catch
            End Try
        End SyncLock
        RaiseEvent LogMessage("Engine: " & line)
    End Sub

    Private Sub Log(text As String)
        SyncLock gate
            Try
                logWriter?.WriteLine($"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {text}")
            Catch
            End Try
        End SyncLock
        RaiseEvent LogMessage(text)
    End Sub

End Class

' ============================================================================
' KillOnCloseJob: a Windows Job Object with "kill on job close". Every process
' added to it dies when the job's handle closes, and Windows closes that handle
' itself when Armonico.exe ends for any reason, a crash or Task Manager included.
' ============================================================================
Friend NotInheritable Class KillOnCloseJob
    Implements IDisposable

    Private handle As IntPtr

    Public Sub New()
        handle = CreateJobObject(IntPtr.Zero, Nothing)
        If handle = IntPtr.Zero Then Return
        Dim info As New JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        Dim size = Marshal.SizeOf(info)
        Dim ptr = Marshal.AllocHGlobal(size)
        Try
            Marshal.StructureToPtr(info, ptr, False)
            SetInformationJobObject(handle, JobObjectExtendedLimitInformation, ptr, CUInt(size))
        Finally
            Marshal.FreeHGlobal(ptr)
        End Try
    End Sub

    Public Sub Add(p As Process)
        If handle <> IntPtr.Zero Then AssignProcessToJobObject(handle, p.Handle)
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        If handle <> IntPtr.Zero Then
            CloseHandle(handle)
            handle = IntPtr.Zero
        End If
    End Sub

    Private Const JobObjectExtendedLimitInformation As Integer = 9
    Private Const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE As UInteger = &H2000UI

    <StructLayout(LayoutKind.Sequential)>
    Private Structure JOBOBJECT_BASIC_LIMIT_INFORMATION
        Public PerProcessUserTimeLimit As Long
        Public PerJobUserTimeLimit As Long
        Public LimitFlags As UInteger
        Public MinimumWorkingSetSize As UIntPtr
        Public MaximumWorkingSetSize As UIntPtr
        Public ActiveProcessLimit As UInteger
        Public Affinity As UIntPtr
        Public PriorityClass As UInteger
        Public SchedulingClass As UInteger
    End Structure

    <StructLayout(LayoutKind.Sequential)>
    Private Structure IO_COUNTERS
        Public ReadOperationCount As ULong
        Public WriteOperationCount As ULong
        Public OtherOperationCount As ULong
        Public ReadTransferCount As ULong
        Public WriteTransferCount As ULong
        Public OtherTransferCount As ULong
    End Structure

    <StructLayout(LayoutKind.Sequential)>
    Private Structure JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        Public BasicLimitInformation As JOBOBJECT_BASIC_LIMIT_INFORMATION
        Public IoInfo As IO_COUNTERS
        Public ProcessMemoryLimit As UIntPtr
        Public JobMemoryLimit As UIntPtr
        Public PeakProcessMemoryUsed As UIntPtr
        Public PeakJobMemoryUsed As UIntPtr
    End Structure

    <DllImport("kernel32.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function CreateJobObject(attributes As IntPtr, name As String) As IntPtr
    End Function

    <DllImport("kernel32.dll", SetLastError:=True)>
    Private Shared Function SetInformationJobObject(job As IntPtr, infoClass As Integer, info As IntPtr, length As UInteger) As Boolean
    End Function

    <DllImport("kernel32.dll", SetLastError:=True)>
    Private Shared Function AssignProcessToJobObject(job As IntPtr, process As IntPtr) As Boolean
    End Function

    <DllImport("kernel32.dll", SetLastError:=True)>
    Private Shared Function CloseHandle(h As IntPtr) As Boolean
    End Function

End Class
