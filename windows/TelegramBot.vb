Imports System.Net
Imports System.Net.Http
Imports System.Text
Imports System.Text.Json
Imports System.Threading

' The Telegram bot of Armonico for Windows.
'
' On Linux the bot lives inside Home Assistant. On Windows there is no Home
' Assistant, so the EXE talks to Telegram's Bot API by itself, with plain HTTPS
' calls (HttpClient + System.Text.Json, no extra packages).
'
' How it receives messages: long polling. The bot asks Telegram "anything new?"
' with getUpdates, and Telegram holds the request open for up to ~25 seconds until
' a message arrives. Because the PC always opens the connection outward, no public
' IP, port forwarding or firewall rule is needed.
'
' Everything runs on background tasks with async/await, so the UI thread is never
' blocked. Events (Log, PairingRequest, StateChanged) are raised on a background
' thread too: a form that handles them must use Invoke/BeginInvoke before touching
' its controls.
Public Class TelegramBot
    Implements IDisposable

    ' ---- Events for the UI ----

    ' A line for the app's log window. The token is never part of it.
    Public Event Log(text As String)

    ' Raised while PairingMode is on, when a chat that is not allowed yet sends /start.
    ' The settings window can then offer "Allow this chat?" instead of making the
    ' user find the chat ID by hand.
    Public Event PairingRequest(chatId As Long, chatName As String)

    ' Lets the UI show a small status light (off, connecting, online, retrying, bad token).
    Public Event StateChanged(state As TelegramBotState)

    ' Telegram answered 409: another program reads this bot too (usually Home Assistant's
    ' Telegram integration with the same token). Raised once per run of the loop.
    Public Event Conflict()

    ' ---- Settings the app can change ----

    ' How long Telegram may hold one getUpdates request open, in seconds.
    ' 25 keeps well under the timeouts of most home routers and proxies.
    Public Property PollTimeoutSeconds As Integer = 25

    ' Commands older than this are skipped. When the PC was off, Telegram keeps the
    ' messages, and without this check a /pianoplay sent hours ago would suddenly
    ' start a song the moment the app opens.
    Public Property MaxMessageAge As TimeSpan = TimeSpan.FromMinutes(2)

    ' While True, a /start from an unknown chat raises PairingRequest and gets a short
    ' answer with its chat ID. Turn it on only while the settings window is open.
    Public Property PairingMode As Boolean

    ' The Telegram API address. Changed only by tests.
    Public Property ApiBase As String = "https://api.telegram.org"

    ' The bot's user name from getMe, for example "my_piano_bot" (Nothing until known).
    Public ReadOnly Property BotUserName As String
        Get
            Return _botUserName
        End Get
    End Property

    Public ReadOnly Property State As TelegramBotState
        Get
            Return _state
        End Get
    End Property

    ' The update_id the next getUpdates asks for. Public so tests can check it advances.
    Public ReadOnly Property NextOffset As Long
        Get
            Return Interlocked.Read(_offset)
        End Get
    End Property

    ' ---- Internal state ----

    Private ReadOnly actions As IPianoActions
    Private ReadOnly http As HttpClient
    Private token As String = ""
    ' Replaced as a whole (never edited in place), so the polling thread can read it
    ' safely while the UI thread applies new settings.
    Private allowed As HashSet(Of Long) = New HashSet(Of Long)
    Private _botUserName As String
    Private _state As TelegramBotState = TelegramBotState.Stopped
    Private _offset As Long
    Private cts As CancellationTokenSource
    Private loopTask As Task = Task.CompletedTask
    Private commandsRegistered As Boolean
    Private conflictRaised As Boolean

    ' The same limit the Linux bridge uses for a shortcut.
    Private Const MaxShortcutKeys As Integer = 70
    ' Shortcuts of up to this many keys wait for a pause (the same rule as Shortcuts.vb).
    Private Const ShortcutShortMax As Integer = 3
    ' Telegram refuses messages longer than 4096 characters; a little margin is kept.
    Private Const MaxMessageLength As Integer = 4000

    ' The commands shown in Telegram's menu (setMyCommands) are TelegramSetup.Commands, in
    ' English and Hebrew: the Linux list in its order, then /run and /help.

    ' The language of the answers and of the default command menu: the app's (Lang.Hebrew).
    ' Hebrew lines start with a right-to-left mark and end with their emoji, as the Linux
    ' package's Hebrew status does, so Telegram shows them right-aligned.
    Public Property Hebrew As Boolean
    Private Shared ReadOnly Rlm As String = ChrW(&H200F)

    ' An answer from Lang's chat texts, with the right-to-left mark on every Hebrew line
    Private Shared Function C(key As String, ParamArray args As Object()) As String
        Return Lang.ForChat(Lang.T(key, args))
    End Function

    ' The admin secret of the guarded commands (/pianocode, /pianoprofile). The lesson engine
    ' answers them only when the arguments start with "secret:<value>", the same way Home
    ' Assistant's Telegram automation sends them on Linux (lessons/piano_game.py, admin_ok).
    ' Set by the window from its own secret, the one it hands to the engine.
    Public Property AdminSecret As String = ""

    ' "handler" is for tests: a fake HttpMessageHandler answers instead of Telegram.
    ' In the app it is left out and a normal HttpClient is used.
    Public Sub New(actions As IPianoActions, Optional handler As HttpMessageHandler = Nothing)
        If actions Is Nothing Then Throw New ArgumentNullException(NameOf(actions))
        Me.actions = actions
        http = If(handler Is Nothing, New HttpClient(), New HttpClient(handler))
        ' Each call sets its own timeout (a long poll needs much more than a sendMessage),
        ' so the client-wide timeout is switched off.
        http.Timeout = Timeout.InfiniteTimeSpan
    End Sub

    ' ---- Starting and stopping ----

    ' Takes the token and the allowed chats. Safe to call while running: the chat
    ' list takes effect on the next message; a new token restarts the connection.
    Public Sub ApplySettings(settings As TelegramSettings)
        allowed = New HashSet(Of Long)(settings.AllowedChats)
        Dim newToken = If(settings.Token, "").Trim()
        If newToken <> token Then
            token = newToken
            _botUserName = Nothing
            commandsRegistered = False
            Interlocked.Exchange(_offset, 0)
        End If
    End Sub

    Public ReadOnly Property IsRunning As Boolean
        Get
            Return Not loopTask.IsCompleted
        End Get
    End Property

    ' Starts polling in the background and returns at once.
    Public Sub Start()
        If IsRunning Then Return
        If token = "" Then
            Say("Telegram: no bot token yet, the bot stays off")
            Return
        End If
        cts?.Dispose() ' left over when the loop ended by itself (bad token)
        cts = New CancellationTokenSource()
        conflictRaised = False
        Dim ct = cts.Token
        ' Task.Run moves the loop off the UI thread right from the first line.
        loopTask = Task.Run(Function() RunAsync(ct))
    End Sub

    ' Stops polling and waits (briefly) for the loop to end.
    Public Async Function StopAsync() As Task
        If cts Is Nothing Then Return
        cts.Cancel()
        Try
            Await loopTask.ConfigureAwait(False)
        Catch
            ' The loop already logged anything worth knowing.
        End Try
        cts.Dispose()
        cts = Nothing
        Await ConfirmOffsetAsync().ConfigureAwait(False)
        SetState(TelegramBotState.Stopped)
    End Function

    ' ---- The polling loop ----

    Private Async Function RunAsync(ct As CancellationToken) As Task
        ' The wait after a failure grows 2, 4, 8 ... up to 60 seconds, so a dead
        ' network is not hammered, and is reset after the first good answer.
        ' Task.Delay with the cancellation token is used for the wait: it does not
        ' hold a thread, and Stop interrupts it at once.
        Dim backoff = 0
        SetState(TelegramBotState.Connecting)
        Do While Not ct.IsCancellationRequested
            Try
                If _botUserName Is Nothing Then
                    _botUserName = Await GetMeAsync(ct).ConfigureAwait(False)
                    Say("Telegram: connected as @" & _botUserName)
                End If
                If Not commandsRegistered Then
                    commandsRegistered = Await RegisterCommandsAsync(ct).ConfigureAwait(False)
                End If

                Dim updates = Await GetUpdatesAsync(ct).ConfigureAwait(False)
                backoff = 0
                SetState(TelegramBotState.Online)

                For Each update In updates.EnumerateArray()
                    ' The offset moves past each update before it is handled. If one
                    ' message makes a command fail, it is not fetched again forever.
                    Dim id = GetLong(update, "update_id")
                    If id >= Interlocked.Read(_offset) Then Interlocked.Exchange(_offset, id + 1)
                    Try
                        Await HandleUpdateAsync(update, ct).ConfigureAwait(False)
                    Catch ex As OperationCanceledException When ct.IsCancellationRequested
                        Throw
                    Catch ex As Exception
                        Say("Telegram: a message could not be handled: " & ex.Message)
                    End Try
                Next
                Continue Do

            Catch ex As OperationCanceledException When ct.IsCancellationRequested
                Exit Do
            Catch ex As TelegramApiException When ex.ErrorCode = 401 OrElse ex.ErrorCode = 404
                ' 401/404 mean the token is wrong or the bot was deleted. Retrying will
                ' not fix that, so the loop ends until a new token is entered.
                Say("Telegram: the bot token was refused. Check it in the settings")
                SetState(TelegramBotState.BadToken)
                Exit Do
            Catch ex As TelegramApiException When ex.ErrorCode = 409
                ' Only one program may poll a bot. 409 means another one does, for
                ' example Home Assistant on the Linux machine with the same token.
                Say("Telegram: another program is reading this bot (for example Home Assistant). Only one can at a time")
                If Not conflictRaised Then
                    conflictRaised = True
                    RaiseEvent Conflict()
                End If
            Catch ex As TelegramApiException When ex.ErrorCode = 429
                Say("Telegram: too many requests, waiting " & ex.RetryAfter & " s")
                backoff = Math.Max(backoff, ex.RetryAfter)
            Catch ex As Exception
                Say("Telegram: connection problem: " & ex.Message)
            End Try

            backoff = If(backoff = 0, 2, Math.Min(backoff * 2, 60))
            SetState(TelegramBotState.Retrying)
            Try
                Await Task.Delay(TimeSpan.FromSeconds(backoff), ct).ConfigureAwait(False)
            Catch ex As OperationCanceledException
                Exit Do
            End Try
        Loop
    End Function

    Private Async Function GetUpdatesAsync(ct As CancellationToken) As Task(Of JsonElement)
        Dim payload As New Dictionary(Of String, Object) From {
            {"offset", Interlocked.Read(_offset)},
            {"timeout", PollTimeoutSeconds},
            {"allowed_updates", New String() {"message"}}
        }
        ' The HTTP wait is a bit longer than the poll itself, so a normal empty
        ' answer after 25 seconds is never mistaken for a dead connection.
        Return Await CallAsync("getUpdates", payload, TimeSpan.FromSeconds(PollTimeoutSeconds + 15), ct).ConfigureAwait(False)
    End Function

    ' Telegram forgets updates only when getUpdates is called with a higher offset.
    ' One quick call on stop confirms the last batch, so it is not handled twice
    ' the next time the app opens.
    Private Async Function ConfirmOffsetAsync() As Task
        If token = "" OrElse Interlocked.Read(_offset) = 0 Then Return
        Try
            Dim payload As New Dictionary(Of String, Object) From {{"offset", Interlocked.Read(_offset)}, {"timeout", 0}}
            Await CallAsync("getUpdates", payload, TimeSpan.FromSeconds(3), CancellationToken.None).ConfigureAwait(False)
        Catch
            ' Not critical: old messages are skipped by MaxMessageAge anyway.
        End Try
    End Function

    ' Checks the token and returns the bot's user name. The settings window can use
    ' it for a "Test" button. Throws TelegramApiException (401) for a wrong token.
    Public Async Function GetMeAsync(Optional ct As CancellationToken = Nothing) As Task(Of String)
        Dim result = Await CallAsync("getMe", Nothing, TimeSpan.FromSeconds(15), ct).ConfigureAwait(False)
        Return GetString(result, "username")
    End Function

    ' Fills Telegram's command menu, so the commands are suggested while typing.
    ' A failure here is only logged: the bot works without the menu.
    Private Async Function RegisterCommandsAsync(ct As CancellationToken) As Task(Of Boolean)
        ' The default list (people with any Telegram language) follows the app's language;
        ' English and Hebrew Telegram users get their own list either way.
        Try
            Await CallAsync("setMyCommands", New Dictionary(Of String, Object) From {{"commands", MenuList(If(Hebrew, 2, 1))}}, TimeSpan.FromSeconds(15), ct).ConfigureAwait(False)
            Await CallAsync("setMyCommands", New Dictionary(Of String, Object) From {{"commands", MenuList(1)}, {"language_code", "en"}}, TimeSpan.FromSeconds(15), ct).ConfigureAwait(False)
            Await CallAsync("setMyCommands", New Dictionary(Of String, Object) From {{"commands", MenuList(2)}, {"language_code", "he"}}, TimeSpan.FromSeconds(15), ct).ConfigureAwait(False)
            Return True
        Catch ex As OperationCanceledException When ct.IsCancellationRequested
            Throw
        Catch ex As TelegramApiException When ex.ErrorCode = 401 OrElse ex.ErrorCode = 404
            Throw
        Catch ex As Exception
            Say("Telegram: the command menu was not set: " & ex.Message)
            Return True ' not worth retrying on every poll
        End Try
    End Function

    Private Shared Function MenuList(column As Integer) As List(Of Dictionary(Of String, String))
        Dim list As New List(Of Dictionary(Of String, String))
        For i = 0 To TelegramSetup.Commands.GetLength(0) - 1
            list.Add(New Dictionary(Of String, String) From {{"command", TelegramSetup.Commands(i, 0)}, {"description", TelegramSetup.Commands(i, column)}})
        Next
        Return list
    End Function

    ' The app's language changed: answers follow at once, and the menu is set again now.
    Public Sub SetLanguage(isHebrew As Boolean)
        If Hebrew = isHebrew Then Return
        Hebrew = isHebrew
        If token = "" OrElse Not IsRunning Then
            commandsRegistered = False
            Return
        End If
        Dim ct = If(cts IsNot Nothing, cts.Token, CancellationToken.None)
        Task.Run(Async Function()
                     Try
                         commandsRegistered = Await RegisterCommandsAsync(ct).ConfigureAwait(False)
                     Catch
                         commandsRegistered = False
                     End Try
                 End Function)
    End Sub

    ' ---- Handling one message ----

    Private Async Function HandleUpdateAsync(update As JsonElement, ct As CancellationToken) As Task
        Dim msg As JsonElement
        If Not update.TryGetProperty("message", msg) Then Return
        Dim chat As JsonElement
        If Not msg.TryGetProperty("chat", chat) Then Return

        Dim chatId = GetLong(chat, "id")
        Dim chatName = ChatDisplayName(chat)
        Dim text = GetString(msg, "text")
        ' >>> songs
        ' a MIDI file from an allowed, recent chat becomes a song (TelegramSongs.vb)
        Dim document As JsonElement
        If String.IsNullOrWhiteSpace(text) AndAlso msg.TryGetProperty("document", document) Then
            If allowed.Contains(chatId) AndAlso DateTimeOffset.UtcNow - DateTimeOffset.FromUnixTimeSeconds(GetLong(msg, "date")) <= MaxMessageAge Then
                Await HandleDocumentAsync(chatId, document, ct).ConfigureAwait(False)
            End If
            Return
        End If
        ' <<< songs
        If String.IsNullOrWhiteSpace(text) Then Return ' photos, stickers and so on

        ' Security first: a chat that is not on the list gets no answer at all, so
        ' strangers who find the bot learn nothing. Its ID is logged so the owner
        ' can add it if it is theirs.
        If Not allowed.Contains(chatId) Then
            Dim isStart = text.Trim().StartsWith("/start", StringComparison.OrdinalIgnoreCase)
            If PairingMode AndAlso isStart Then
                Say("Telegram: pairing request from chat " & chatId & " (" & chatName & ")")
                RaiseEvent PairingRequest(chatId, chatName)
                Await SendMessageAsync(chatId, C("tg_pair_wait", chatId), ct).ConfigureAwait(False)
            Else
                Say("Telegram: ignored a message from chat " & chatId & " (" & chatName & "). Add this ID to the allowed chats to let it use the piano")
            End If
            Return
        End If

        Dim sentAt = DateTimeOffset.FromUnixTimeSeconds(GetLong(msg, "date"))
        If DateTimeOffset.UtcNow - sentAt > MaxMessageAge Then
            Say("Telegram: skipped an old message from chat " & chatId & ": " & text)
            Return
        End If

        Dim command As String = Nothing
        Dim args As String = Nothing
        If Not ParseCommand(text, command, args) Then Return ' plain chat text, not for us
        If Not ForThisPiano(args) Then Return ' /pianoplay device ...: another piano's command

        Say("Telegram: " & command & If(args = "", "", " " & args) & " from chat " & chatId)
        Dim reply As String
        Try
            reply = RunCommand(command, args, chatId)
        Catch ex As Exception
            ' A bug or a busy device in the app must not kill the bot loop.
            Say("Telegram: " & command & " failed: " & ex.Message)
            reply = C("tg_error", ex.Message)
        End Try
        If Not String.IsNullOrEmpty(reply) Then
            Await SendMessageAsync(chatId, reply, ct).ConfigureAwait(False)
        End If
    End Function

    ' Splits "/seqadd@my_piano_bot name 60 62" into "/seqadd" and "name 60 62".
    ' In a group, Telegram adds "@botname" to commands; a command meant for a
    ' different bot in the same group is ignored.
    Private Function ParseCommand(text As String, ByRef command As String, ByRef args As String) As Boolean
        Dim t = text.Trim()
        If Not t.StartsWith("/") Then Return False
        Dim space = t.IndexOfAny({" "c, ControlChars.Lf, ControlChars.Tab})
        Dim head = If(space < 0, t, t.Substring(0, space))
        args = If(space < 0, "", t.Substring(space + 1).Trim())
        Dim at = head.IndexOf("@"c)
        If at >= 0 Then
            Dim target = head.Substring(at + 1)
            If _botUserName IsNot Nothing AndAlso Not target.Equals(_botUserName, StringComparison.OrdinalIgnoreCase) Then Return False
            head = head.Substring(0, at)
        End If
        command = head.ToLowerInvariant()
        Return command.Length > 1
    End Function

    ' One list of commands serves every piano (lessons/piano_topics.py): a first word that names
    ' one sends the command there. "windows" is this app, and the word is taken off; piano,
    ' device or android is another piano, so the command is left to it.
    Private Shared ReadOnly OtherPianos As String() = {"piano", "device", "android"}
    Private Shared Function ForThisPiano(ByRef args As String) As Boolean
        Dim t = If(args, "").Trim()
        Dim space = t.IndexOf(" "c)
        Dim first = If(space < 0, t, t.Substring(0, space)).ToLowerInvariant()
        If first = "windows" Then
            args = If(space < 0, "", t.Substring(space + 1).Trim())
            Return True
        End If
        Return Not OtherPianos.Contains(first)
    End Function

    ' Runs one command and returns the answer. Public so a test, or a future
    ' local console in the app, can run commands without Telegram.
    ' The wording follows the Linux bridge, so both versions answer alike.
    Public Function RunCommand(command As String, args As String, chatId As Long) As String
        args = If(args, "").Trim()
        Select Case command
            Case "/start", "/help"
                Return HelpText()

            Case "/pianostatus"
                Return actions.GetStatusText()

            Case "/pianoplay"
                Return PlayCommand(args)

            Case "/pianosongs"
                Return SongsCommand(args)

            Case "/pianostop"
                actions.StopAll("Telegram")
                Return C("tg_stop_sent")

            Case "/seqlist"
                Return ShortcutListCommand()

            Case "/seqlearn"
                Return LearnCommand(args, chatId)

            Case "/seqadd"
                Return AddCommand(args)

            Case "/seqdel"
                If args = "" Then Return C("tg_need_name_cmd", "/seqdel")
                Dim name = args.Replace(" "c, "_"c)
                If actions.DeleteShortcut(name) Then Return C("sc_m_deleted", name)
                Return C("sc_m_no_such", name)

            ' >>> actions
            Case "/run"
                If args = "" Then Return C("tg_need_name_cmd", "/run")
                Dim runner = TryCast(actions, IShortcutRunner)
                If runner Is Nothing Then Return C("tg_not_here", "/run")
                Return runner.RunShortcutByName(args, "Telegram")
            ' <<< actions

            Case "/seqcancel"
                If actions.CancelLearn() Then Return C("sc_m_cancelled")
                Return C("sc_m_nothing")

            Case "/lesson", "/lessons", "/lessonstop", "/getmidi"
                ' handled by the lesson engine; its answer arrives later through SendMessageAsync
                Return actions.LessonCommand(command.TrimStart("/"c), chatId, args)

            ' guarded: "code|chat|secret:<value>" and "profile|chat|secret:<value> <args>", as on Linux
            Case "/pianocode"
                Return actions.LessonCommand("code", chatId, "secret:" & AdminSecret)

            Case "/pianoprofile"
                Return actions.LessonCommand("profile", chatId, "secret:" & AdminSecret & " " & args)

            Case "/pianoreset", "/showlog", "/stoplog"
                Dim maintenance = TryCast(actions, IPianoMaintenance)
                If maintenance Is Nothing Then Return C("tg_not_here", command)
                If command = "/pianoreset" Then Return maintenance.RequestReset(chatId)
                Return maintenance.SetLiveLog(chatId, command = "/showlog")

            Case Else
                Return C("tg_unknown", command) & vbLf & vbLf & HelpText()
        End Select
    End Function

    Private Function PlayCommand(args As String) As String
        If args = "" Then Return C("tg_play_noname")
        Select Case actions.Play(args, "Telegram")
            Case PlayResult.Started : Return C("tg_playing", SongTitles.Title(args))
            Case PlayResult.NotFound : Return C("tg_play_notfound", args)
            Case PlayResult.AlarmRinging : Return C("tg_play_alarm")
            Case PlayResult.AlreadyPlaying : Return C("tg_play_busy")
            Case PlayResult.LessonRunning : Return C("tg_play_lesson")
            Case PlayResult.NotConnected : Return C("tg_play_noboard")
            Case Else : Return C("tg_play_failed")
        End Select
    End Function

    Private Function SongsCommand(filter As String) As String
        Dim songs = actions.ListSongs(filter)
        If songs.Count = 0 Then
            Return If(filter = "", C("tg_songs_empty"), C("tg_songs_nomatch", filter))
        End If
        Dim sb As New StringBuilder()
        If filter = "" Then
            sb.Append(C("tg_songs_count", songs.Count)).Append(vbLf)
        Else
            sb.Append(C("tg_songs_search", filter)).Append(vbLf)
            sb.Append(C("tg_songs_found", songs.Count)).Append(vbLf)
        End If
        For Each s In songs
            sb.Append(vbLf).Append("🎵 ").Append(s)
        Next
        Return sb.ToString()
    End Function

    Private Function ShortcutListCommand() As String
        Dim list = actions.ListShortcuts()
        If list.Count = 0 Then Return C("tg_sc_none")
        Dim sb As New StringBuilder()
        sb.Append(C("tg_sc_count", list.Count)).Append(vbLf)
        For Each kv In list
            Dim keys = kv.Value.Split(" "c, StringSplitOptions.RemoveEmptyEntries)
            ' Long sequences are cut after 8 keys, like on Linux, to keep the list readable.
            Dim shown = String.Join(" ", keys.Take(8)) & If(keys.Length > 8, " …", "")
            sb.Append(vbLf).Append("🔹 ").Append(kv.Key).Append(vbLf)
            sb.Append(shown).Append(vbLf)
            sb.Append(KeysWord(keys.Length)).Append(" · ").Append(ModeWord(keys.Length)).Append(vbLf)
            ' >>> actions
            Dim actionInfo = TryCast(actions, IShortcutActionInfo)
            If actionInfo IsNot Nothing Then
                Dim what = actionInfo.ShortcutActionSummary(kv.Key)
                If what <> "" Then sb.Append("⚙️ ").Append(what).Append(vbLf)
            End If
            ' <<< actions
        Next
        Return sb.ToString().TrimEnd()
    End Function

    Private Function LearnCommand(args As String, chatId As Long) As String
        ' "/seqlearn name 60 62 64" saves right away, exactly like /seqadd (Linux does the same).
        Dim parts = args.Split(" "c, StringSplitOptions.RemoveEmptyEntries)
        If parts.Length > 1 AndAlso parts.Skip(1).All(Function(p) p.All(AddressOf Char.IsDigit)) Then
            Return AddCommand(args)
        End If
        If args = "" Then Return C("sc_m_need_name")
        Dim name = args.Replace(" "c, "_"c)
        If Not ValidName(name) Then Return C("sc_m_invalid_name")
        Dim problem = actions.StartLearn(name, chatId)
        If Not String.IsNullOrEmpty(problem) Then Return problem
        Return C("sc_m_learn", name)
    End Function

    ' /seqadd name 60 62 64 (commas are accepted too: 60,62,64).
    ' The bot checks the shape of the input; the app checks the rest (duplicates, reserved keys).
    Private Function AddCommand(args As String) As String
        Dim parts = args.Split({" "c, ","c}, StringSplitOptions.RemoveEmptyEntries)
        If parts.Length = 0 Then Return C("tg_sc_need_keys")
        Dim name = parts(0)
        If Not ValidName(name) Then Return C("sc_m_invalid_name")
        Dim notes As New List(Of Integer)
        For Each p In parts.Skip(1)
            Dim n As Integer
            If Not Integer.TryParse(p, n) OrElse n < 0 OrElse n > 127 Then Return C("sc_m_bad_key", p)
            notes.Add(n)
        Next
        If notes.Count < 1 OrElse notes.Count > MaxShortcutKeys Then Return C("sc_m_count", MaxShortcutKeys)
        Dim problem = actions.AddShortcut(name, notes)
        If Not String.IsNullOrEmpty(problem) Then Return problem
        Return C("sc_m_saved", name) & vbLf & String.Join(" ", notes) & vbLf &
               KeysWord(notes.Count) & " · " & ModeWord(notes.Count)
    End Function

    ' "|" separates keys from the name in shortcuts.conf, so it may not be in a name.
    Private Shared Function ValidName(name As String) As Boolean
        Return name <> "" AndAlso Not name.Contains("|"c) AndAlso name.Length <= 64
    End Function

    Private Shared Function KeysWord(n As Integer) As String
        Return If(n = 1, Lang.T("sc_m_one_key"), Lang.T("sc_m_keys", n))
    End Function

    Private Shared Function ModeWord(n As Integer) As String
        Return If(n <= ShortcutShortMax, Lang.T("sc_m_after_pause"), Lang.T("sc_m_instant"))
    End Function

    ' The same list as the command menu (TelegramSetup.Commands), so the two cannot drift
    Public Function HelpText() As String
        Dim col = If(Hebrew, 2, 1)
        Dim lines As New List(Of String) From {C("tg_help_title"), ""}
        For i = 0 To TelegramSetup.Commands.GetLength(0) - 1
            If TelegramSetup.Commands(i, 0) = "help" Then Continue For
            lines.Add(If(Hebrew, Rlm, "") & "/" & TelegramSetup.Commands(i, 0) & " - " & TelegramSetup.Commands(i, col))
        Next
        Return String.Join(vbLf, lines)
    End Function
    ' <<< actions

    ' ---- Sending ----

    ' Sends a message to a chat. The app uses it too, for answers that come later,
    ' such as "shortcut learned". Long texts are split into several messages.
    ' Returns False when Telegram could not be reached; it never throws, so a
    ' caller in the UI does not need its own Try.
    Public Async Function SendMessageAsync(chatId As Long, text As String, Optional ct As CancellationToken = Nothing) As Task(Of Boolean)
        If token = "" OrElse String.IsNullOrEmpty(text) Then Return False
        Dim allSent = True
        For Each part In SplitMessage(text)
            ' No parse_mode: the text is sent as plain text, so song names with
            ' underscores or stars are shown as they are and never break formatting.
            Dim payload As New Dictionary(Of String, Object) From {
                {"chat_id", chatId},
                {"text", part},
                {"disable_web_page_preview", True}
            }
            Try
                Await CallAsync("sendMessage", payload, TimeSpan.FromSeconds(20), ct).ConfigureAwait(False)
            Catch ex As OperationCanceledException When ct.IsCancellationRequested
                Return False
            Catch ex As Exception
                Say("Telegram: the answer to chat " & chatId & " was not sent: " & ex.Message)
                allSent = False
            End Try
        Next
        Return allSent
    End Function

    ' Cuts a long text at line breaks into pieces Telegram accepts.
    Private Shared Function SplitMessage(text As String) As List(Of String)
        Dim parts As New List(Of String)
        Dim rest = text
        Do While rest.Length > MaxMessageLength
            Dim cut = rest.LastIndexOf(ControlChars.Lf, MaxMessageLength)
            If cut <= 0 Then cut = MaxMessageLength
            parts.Add(rest.Substring(0, cut))
            rest = rest.Substring(cut).TrimStart(ControlChars.Lf)
        Loop
        If rest.Length > 0 Then parts.Add(rest)
        Return parts
    End Function

    ' ---- The HTTP layer ----

    ' One Bot API call: POST https://api.telegram.org/bot<token>/<method> with a JSON
    ' body. Telegram always answers {"ok":true,"result":...} or
    ' {"ok":false,"error_code":...,"description":...}; the second becomes a TelegramApiException.
    Private Async Function CallAsync(method As String, payload As Object, timeout As TimeSpan, ct As CancellationToken) As Task(Of JsonElement)
        Using timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct)
            timeoutCts.CancelAfter(timeout)
            Dim url = ApiBase.TrimEnd("/"c) & "/bot" & token & "/" & method
            Dim json = If(payload Is Nothing, "{}", JsonSerializer.Serialize(payload))
            Using content As New StringContent(json, Encoding.UTF8, "application/json")
                Dim response As HttpResponseMessage
                Try
                    response = Await http.PostAsync(url, content, timeoutCts.Token).ConfigureAwait(False)
                Catch ex As OperationCanceledException When Not ct.IsCancellationRequested
                    ' Our own timeout fired, not a Stop: report it as a network problem.
                    Throw New TimeoutException(method & " timed out")
                End Try
                Using response
                    Dim body = Await response.Content.ReadAsStringAsync(timeoutCts.Token).ConfigureAwait(False)
                    Dim doc As JsonDocument
                    Try
                        doc = JsonDocument.Parse(body)
                    Catch ex As JsonException
                        Throw New TelegramApiException(CInt(response.StatusCode), "unexpected answer (HTTP " & CInt(response.StatusCode) & ")", 0)
                    End Try
                    Using doc
                        Dim root = doc.RootElement
                        Dim okEl As JsonElement
                        If root.TryGetProperty("ok", okEl) AndAlso okEl.ValueKind = JsonValueKind.True Then
                            Dim result As JsonElement
                            ' Clone, because the element must outlive the JsonDocument.
                            If root.TryGetProperty("result", result) Then Return result.Clone()
                            Return Nothing
                        End If
                        Dim code = CInt(GetLong(root, "error_code"))
                        If code = 0 Then code = CInt(response.StatusCode)
                        Dim retryAfter = 0
                        Dim prm As JsonElement
                        If root.TryGetProperty("parameters", prm) Then retryAfter = CInt(GetLong(prm, "retry_after"))
                        Throw New TelegramApiException(code, GetString(root, "description"), retryAfter)
                    End Using
                End Using
            End Using
        End Using
    End Function

    ' ---- Small helpers ----

    Private Shared Function GetLong(el As JsonElement, name As String) As Long
        Dim v As JsonElement
        If el.ValueKind = JsonValueKind.Object AndAlso el.TryGetProperty(name, v) AndAlso v.ValueKind = JsonValueKind.Number Then Return v.GetInt64()
        Return 0
    End Function

    Private Shared Function GetString(el As JsonElement, name As String) As String
        Dim v As JsonElement
        If el.ValueKind = JsonValueKind.Object AndAlso el.TryGetProperty(name, v) AndAlso v.ValueKind = JsonValueKind.String Then Return v.GetString()
        Return ""
    End Function

    ' A readable name for the log: a group's title, or a person's name and @user name.
    Private Shared Function ChatDisplayName(chat As JsonElement) As String
        Dim title = GetString(chat, "title")
        If title <> "" Then Return title
        Dim name = (GetString(chat, "first_name") & " " & GetString(chat, "last_name")).Trim()
        Dim user = GetString(chat, "username")
        If user <> "" Then name = (name & " @" & user).Trim()
        Return If(name = "", "unknown", name)
    End Function

    ' Every log line goes through here, so the token can be removed from it.
    ' An exception message could contain the request URL, and the token is part of it.
    Private Sub Say(text As String)
        If token <> "" Then text = text.Replace(token, "<token>")
        RaiseEvent Log(text)
    End Sub

    Private Sub SetState(value As TelegramBotState)
        If _state = value Then Return
        _state = value
        RaiseEvent StateChanged(value)
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        cts?.Cancel()
        http.Dispose()
    End Sub

End Class

Public Enum TelegramBotState
    Stopped
    Connecting
    Online
    Retrying
    BadToken
End Enum

' An error answer from the Bot API, with Telegram's own error code
' (401 bad token, 409 another poller, 429 too many requests, 400 bad request).
Public Class TelegramApiException
    Inherits Exception

    Public ReadOnly Property ErrorCode As Integer
    Public ReadOnly Property RetryAfter As Integer

    Public Sub New(code As Integer, description As String, retryAfter As Integer)
        MyBase.New("Telegram error " & code & ": " & description)
        ErrorCode = code
        Me.RetryAfter = retryAfter
    End Sub
End Class
