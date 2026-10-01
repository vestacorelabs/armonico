Imports System.IO
Imports System.Net.Http
Imports System.Text
Imports System.Text.Json
Imports System.Text.Json.Nodes
Imports System.Text.Json.Serialization
Imports System.Threading
Imports ArmonicoWin.Lang

' What a shortcut does on this computer, besides (or instead of) telling Home
' Assistant. Each shortcut has a list of actions that run in order.
'
' The list lives in its own file, shortcut-actions.json, next to shortcuts.conf.
' shortcuts.conf itself is never touched, so it stays the same file Armonico on
' Linux reads, and copying it between the two keeps working.
'
' Each action type is a small class with its own settings, its own short
' description for the list, the fields the editor shows, and ExecuteAsync.
' ExecuteAsync always runs off the window's thread (see ActionRunner.vb).

Public Enum ActionKind
    PlaySong
    StopPlayback
    StartLesson
    OpenLessons
    Telegram
    OpenTarget
    RunCommand
    MediaKey
    SendKeys
    LockPc
    SleepPc
    ShowDesktop
    Webhook
    MqttPublish
    Notify
    Wait
End Enum

' Who is saving a list. Only the window may save a "Run a command" action:
' nobody should be able to make this computer run a command from a chat.
Public Enum ActionOrigin
    LocalUi
    Telegram
    Mqtt
End Enum

' ---------------------------------------------------------------------------
' What the editor needs to know to show one setting of an action.
Public Enum FieldType
    Text
    MultiLine
    Number
    Check
    Choice
    Song
    Path
End Enum

Public Class ActionField
    Public Property LabelKey As String = ""
    Public Property HintKey As String = ""
    Public Property Type As FieldType
    ' URLs, paths, commands and key names read left to right even in Hebrew
    Public Property LeftToRight As Boolean
    Public Property Choices As String() = {}       ' text keys for Lang.T
    Public Property Min As Integer
    Public Property Max As Integer = 100000
    Public Property GetText As Func(Of String)
    Public Property SetText As Action(Of String)

    Public Shared Function Make(label As String, type As FieldType, getter As Func(Of String), setter As Action(Of String),
                                Optional ltr As Boolean = False, Optional hint As String = "") As ActionField
        Return New ActionField With {.LabelKey = label, .Type = type, .GetText = getter, .SetText = setter, .LeftToRight = ltr, .HintKey = hint}
    End Function
End Class

' ---------------------------------------------------------------------------
' The base of every action. The "type" property in the file says which class it is.
<JsonPolymorphic(TypeDiscriminatorPropertyName:="type")>
<JsonDerivedType(GetType(PlaySongAction), "play_song")>
<JsonDerivedType(GetType(StopPlaybackAction), "stop_playback")>
<JsonDerivedType(GetType(StartLessonAction), "start_lesson")>
<JsonDerivedType(GetType(OpenLessonsAction), "open_lessons")>
<JsonDerivedType(GetType(TelegramAction), "telegram")>
<JsonDerivedType(GetType(OpenTargetAction), "open")>
<JsonDerivedType(GetType(RunCommandAction), "run_command")>
<JsonDerivedType(GetType(MediaKeyAction), "media_key")>
<JsonDerivedType(GetType(SendKeysAction), "send_keys")>
<JsonDerivedType(GetType(LockAction), "lock")>
<JsonDerivedType(GetType(SleepAction), "sleep")>
<JsonDerivedType(GetType(ShowDesktopAction), "show_desktop")>
<JsonDerivedType(GetType(WebhookAction), "webhook")>
<JsonDerivedType(GetType(MqttPublishAction), "mqtt_publish")>
<JsonDerivedType(GetType(NotifyAction), "notify")>
<JsonDerivedType(GetType(WaitAction), "wait")>
Public MustInherit Class ShortcutAction

    ' Not in the file: the "type" there already says it
    <JsonIgnore>
    Public ReadOnly Property Kind As ActionKind
        Get
            Return KindOf()
        End Get
    End Property

    Protected MustOverride Function KindOf() As ActionKind

    ' How long the action may take before it is given up (and logged)
    Public Overridable Function TimeoutMs() As Integer
        Return 10000
    End Function

    ' A few words for the shortcut row and the list in the editor
    Public MustOverride Function Summary() As String

    Public Overridable Function Fields() As List(Of ActionField)
        Return New List(Of ActionField)
    End Function

    Public MustOverride Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task

    Public Function Clone() As ShortcutAction
        Return JsonSerializer.Deserialize(Of ShortcutAction)(JsonSerializer.Serialize(Me, ActionJson.Options), ActionJson.Options)
    End Function

    ' The name of the type, as the editor's "Add" menu shows it
    Public Shared Function KindName(k As ActionKind) As String
        Return T("act_k_" & k.ToString().ToLowerInvariant())
    End Function

    ' The order of the "Add" menu: the piano first, then the computer, then the outside world
    Public Shared ReadOnly MenuOrder As ActionKind() = {
        ActionKind.PlaySong, ActionKind.StopPlayback, ActionKind.StartLesson, ActionKind.OpenLessons,
        ActionKind.OpenTarget, ActionKind.MediaKey, ActionKind.SendKeys, ActionKind.ShowDesktop, ActionKind.LockPc, ActionKind.SleepPc,
        ActionKind.Notify, ActionKind.Wait, ActionKind.Telegram, ActionKind.Webhook, ActionKind.MqttPublish, ActionKind.RunCommand}

    Public Shared Function Create(k As ActionKind) As ShortcutAction
        Select Case k
            Case ActionKind.PlaySong : Return New PlaySongAction()
            Case ActionKind.StopPlayback : Return New StopPlaybackAction()
            Case ActionKind.StartLesson : Return New StartLessonAction()
            Case ActionKind.OpenLessons : Return New OpenLessonsAction()
            Case ActionKind.Telegram : Return New TelegramAction()
            Case ActionKind.OpenTarget : Return New OpenTargetAction()
            Case ActionKind.RunCommand : Return New RunCommandAction()
            Case ActionKind.MediaKey : Return New MediaKeyAction()
            Case ActionKind.SendKeys : Return New SendKeysAction()
            Case ActionKind.LockPc : Return New LockAction()
            Case ActionKind.SleepPc : Return New SleepAction()
            Case ActionKind.ShowDesktop : Return New ShowDesktopAction()
            Case ActionKind.Webhook : Return New WebhookAction()
            Case ActionKind.MqttPublish : Return New MqttPublishAction()
            Case ActionKind.Notify : Return New NotifyAction()
            Case Else : Return New WaitAction()
        End Select
    End Function

    Protected Shared Function Cut(s As String, n As Integer) As String
        s = If(s, "").Replace(vbCr, " ").Replace(vbLf, " ").Trim()
        Return If(s.Length > n, s.Substring(0, n - 1) & "…", s)
    End Function

    Protected Shared Function Bool(s As String) As Boolean
        Return s = "1"
    End Function

    Protected Shared Function BoolText(b As Boolean) As String
        Return If(b, "1", "0")
    End Function

    Protected Shared Function Num(s As String, fallback As Integer) As Integer
        Dim n As Integer
        Return If(Integer.TryParse(s, n), n, fallback)
    End Function

End Class

' ---------------------------------------------------------------------------
' The piano itself

Public Class PlaySongAction
    Inherits ShortcutAction
    Public Property Song As String = ""
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.PlaySong
    End Function
    Public Overrides Function Summary() As String
        Return T("act_s_song", If(Song = "", T("act_s_nosong"), SongTitles.Title(Song)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {ActionField.Make("act_f_song", FieldType.Song, Function() Song, Sub(v) Song = v.Trim())}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        If Song.Trim() = "" Then Throw New InvalidOperationException(T("act_e_nosong"))
        Dim problem = ctx.Host.ActPlaySong(Song.Trim())
        If problem <> "" Then Throw New InvalidOperationException(problem)
        Return Task.CompletedTask
    End Function
End Class

Public Class StopPlaybackAction
    Inherits ShortcutAction
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.StopPlayback
    End Function
    Public Overrides Function Summary() As String
        Return T("act_k_stopplayback")
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        ctx.Host.ActStopPlayback()
        Return Task.CompletedTask
    End Function
End Class

Public Class StartLessonAction
    Inherits ShortcutAction
    Public Property Song As String = ""
    Public Property OpenWindow As Boolean = True
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.StartLesson
    End Function
    Public Overrides Function Summary() As String
        Return If(Song = "", T("act_s_lesson_today"), T("act_s_lesson", SongTitles.Title(Song)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            ActionField.Make("act_f_song", FieldType.Song, Function() Song, Sub(v) Song = v.Trim(), hint:="act_h_lesson_song"),
            ActionField.Make("act_f_openwin", FieldType.Check, Function() BoolText(OpenWindow), Sub(v) OpenWindow = Bool(v))}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim problem = ctx.Host.ActStartLesson(Song.Trim(), OpenWindow)
        If problem <> "" Then Throw New InvalidOperationException(problem)
        Return Task.CompletedTask
    End Function
End Class

Public Class OpenLessonsAction
    Inherits ShortcutAction
    Public Property InBrowser As Boolean
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.OpenLessons
    End Function
    Public Overrides Function Summary() As String
        Return T("act_k_openlessons")
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {ActionField.Make("act_f_browser", FieldType.Check, Function() BoolText(InBrowser), Sub(v) InBrowser = Bool(v))}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim problem = ctx.Host.ActOpenLessons(InBrowser)
        If problem <> "" Then Throw New InvalidOperationException(problem)
        Return Task.CompletedTask
    End Function
End Class

' ---------------------------------------------------------------------------
' Messages

Public Class TelegramAction
    Inherits ShortcutAction
    Public Property Text As String = "🎹 {shortcut}"
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.Telegram
    End Function
    Public Overrides Function TimeoutMs() As Integer
        Return 20000
    End Function
    Public Overrides Function Summary() As String
        Return T("act_s_telegram", Cut(Text, 24))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {ActionField.Make("act_f_message", FieldType.MultiLine, Function() Text, Sub(v) Text = v, hint:="act_h_placeholders")}
    End Function
    Public Overrides Async Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim problem = Await ctx.Host.ActSendTelegramAsync(ctx.Expand(Text)).ConfigureAwait(False)
        If problem <> "" Then Throw New InvalidOperationException(problem)
    End Function
End Class

Public Class NotifyAction
    Inherits ShortcutAction
    Public Property Title As String = "Armonico"
    Public Property Text As String = "{shortcut}"
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.Notify
    End Function
    Public Overrides Function Summary() As String
        Return T("act_s_notify", Cut(Text, 24))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            ActionField.Make("act_f_title", FieldType.Text, Function() Title, Sub(v) Title = v),
            ActionField.Make("act_f_message", FieldType.MultiLine, Function() Text, Sub(v) Text = v, hint:="act_h_placeholders")}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        ctx.Host.ActNotify(ctx.Expand(Title), ctx.Expand(Text))
        Return Task.CompletedTask
    End Function
End Class

' ---------------------------------------------------------------------------
' Programs

Public Class OpenTargetAction
    Inherits ShortcutAction
    Public Property Target As String = ""
    Public Property Arguments As String = ""
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.OpenTarget
    End Function
    Public Overrides Function Summary() As String
        Dim whole = If(Target, "").Trim()
        Dim shown = whole
        ' a path shows only its last part; a web address stays whole
        If Not whole.Contains("://") Then
            Try
                Dim n = Path.GetFileName(whole.TrimEnd("\"c, "/"c))
                If n <> "" Then shown = n
            Catch
            End Try
        End If
        Return T("act_s_open", If(shown = "", T("act_s_noaddress"), Cut(shown, 28)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            ActionField.Make("act_f_target", FieldType.Path, Function() Target, Sub(v) Target = v.Trim(), ltr:=True, hint:="act_h_target"),
            ActionField.Make("act_f_args", FieldType.Text, Function() Arguments, Sub(v) Arguments = v, ltr:=True)}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim what = Environment.ExpandEnvironmentVariables(If(Target, "").Trim().Trim(""""c))
        If what = "" Then Throw New InvalidOperationException(T("act_e_notarget"))
        ' ShellExecute: Windows picks the right program for a file, a folder or a link
        Dim psi As New ProcessStartInfo(what) With {.UseShellExecute = True}
        If Arguments.Trim() <> "" Then psi.Arguments = ctx.Expand(Arguments)
        If Directory.Exists(what) Then psi.Verb = "open"
        Dim p = Process.Start(psi)
        p?.Dispose()
        Return Task.CompletedTask
    End Function
End Class

Public Class RunCommandAction
    Inherits ShortcutAction
    Public Property Command As String = ""
    Public Property Hidden As Boolean = True
    Public Property WaitForExit As Boolean
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.RunCommand
    End Function
    Public Overrides Function TimeoutMs() As Integer
        Return If(WaitForExit, 120000, 10000)
    End Function
    Public Overrides Function Summary() As String
        Return T("act_s_command", If(Command = "", T("act_s_notset"), Cut(Command, 26)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            ActionField.Make("act_f_command", FieldType.MultiLine, Function() Command, Sub(v) Command = v, ltr:=True, hint:="act_h_command"),
            ActionField.Make("act_f_hidden", FieldType.Check, Function() BoolText(Hidden), Sub(v) Hidden = Bool(v)),
            ActionField.Make("act_f_waitexit", FieldType.Check, Function() BoolText(WaitForExit), Sub(v) WaitForExit = Bool(v))}
    End Function
    Public Overrides Async Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        ' checked here as well as in the store: a hand-edited file must not get around the switch
        If Not ctx.Host.ActAllowCommands Then Throw New InvalidOperationException(T("act_e_cmd_off"))
        Dim cmd = If(Command, "").Replace(vbCr, " ").Replace(vbLf, " & ").Trim()
        If cmd = "" Then Throw New InvalidOperationException(T("act_e_nocommand"))
        Dim psi As New ProcessStartInfo("cmd.exe", "/c " & ctx.Expand(cmd)) With {
            .UseShellExecute = Not Hidden,
            .CreateNoWindow = Hidden,
            .WindowStyle = If(Hidden, ProcessWindowStyle.Hidden, ProcessWindowStyle.Normal),
            .WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)}
        Using p = Process.Start(psi)
            If WaitForExit AndAlso p IsNot Nothing Then
                Await p.WaitForExitAsync(ct).ConfigureAwait(False)
                If p.ExitCode <> 0 Then Throw New InvalidOperationException(T("act_e_exitcode", p.ExitCode))
            End If
        End Using
    End Function
End Class

' ---------------------------------------------------------------------------
' Keys

Public Enum MediaKeyKind
    PlayPause
    NextTrack
    PreviousTrack
    StopMedia
    VolumeUp
    VolumeDown
    Mute
End Enum

Public Class MediaKeyAction
    Inherits ShortcutAction
    Public Property Key As MediaKeyKind = MediaKeyKind.PlayPause
    Public Property Times As Integer = 1
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.MediaKey
    End Function
    Private Shared ReadOnly KeyTexts As String() = {"act_m_playpause", "act_m_next", "act_m_prev", "act_m_stop", "act_m_volup", "act_m_voldown", "act_m_mute"}
    Public Overrides Function Summary() As String
        Dim s = T(KeyTexts(CInt(Key)))
        Return If(Times > 1, s & " ×" & Times.ToString(), s)
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            New ActionField With {.LabelKey = "act_f_mediakey", .Type = FieldType.Choice, .Choices = KeyTexts,
                .GetText = Function() CInt(Key).ToString(), .SetText = Sub(v) Key = CType(Math.Max(0, Math.Min(6, Num(v, 0))), MediaKeyKind)},
            New ActionField With {.LabelKey = "act_f_times", .Type = FieldType.Number, .Min = 1, .Max = 50, .HintKey = "act_h_times",
                .GetText = Function() Times.ToString(), .SetText = Sub(v) Times = Math.Max(1, Math.Min(50, Num(v, 1)))}}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim vk As UShort
        Select Case Key
            Case MediaKeyKind.NextTrack : vk = NativeInput.VK_MEDIA_NEXT_TRACK
            Case MediaKeyKind.PreviousTrack : vk = NativeInput.VK_MEDIA_PREV_TRACK
            Case MediaKeyKind.StopMedia : vk = NativeInput.VK_MEDIA_STOP
            Case MediaKeyKind.VolumeUp : vk = NativeInput.VK_VOLUME_UP
            Case MediaKeyKind.VolumeDown : vk = NativeInput.VK_VOLUME_DOWN
            Case MediaKeyKind.Mute : vk = NativeInput.VK_VOLUME_MUTE
            Case Else : vk = NativeInput.VK_MEDIA_PLAY_PAUSE
        End Select
        NativeInput.PressKey(vk, Times)
        Return Task.CompletedTask
    End Function
End Class

Public Enum KeysMode
    Combination
    TypeText
End Enum

Public Class SendKeysAction
    Inherits ShortcutAction
    Public Property Mode As KeysMode = KeysMode.Combination
    Public Property Keys As String = ""
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.SendKeys
    End Function
    Public Overrides Function TimeoutMs() As Integer
        Return 15000
    End Function
    Public Overrides Function Summary() As String
        If Mode = KeysMode.TypeText Then Return T("act_s_type", Cut(Keys, 22))
        Return T("act_s_keys", If(Keys = "", T("act_s_notset"), Cut(Keys, 26)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            New ActionField With {.LabelKey = "act_f_keysmode", .Type = FieldType.Choice, .Choices = {"act_c_combo", "act_c_type"},
                .GetText = Function() CInt(Mode).ToString(), .SetText = Sub(v) Mode = If(Num(v, 0) = 1, KeysMode.TypeText, KeysMode.Combination)},
            ActionField.Make("act_f_keys", FieldType.MultiLine, Function() Keys, Sub(v) Keys = v, ltr:=True, hint:="act_h_keys")}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        If Mode = KeysMode.TypeText Then
            NativeInput.TypeText(ctx.Expand(Keys))
        Else
            Dim bad = NativeInput.PressSequence(Keys)
            If bad <> "" Then Throw New InvalidOperationException(T("act_e_badkey", bad))
        End If
        Return Task.CompletedTask
    End Function
End Class

Public Class LockAction
    Inherits ShortcutAction
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.LockPc
    End Function
    Public Overrides Function Summary() As String
        Return T("act_k_lockpc")
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        NativeInput.LockComputer()
        Return Task.CompletedTask
    End Function
End Class

Public Class SleepAction
    Inherits ShortcutAction
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.SleepPc
    End Function
    Public Overrides Function Summary() As String
        Return T("act_k_sleeppc")
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        NativeInput.SleepComputer()
        Return Task.CompletedTask
    End Function
End Class

Public Class ShowDesktopAction
    Inherits ShortcutAction
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.ShowDesktop
    End Function
    Public Overrides Function Summary() As String
        Return T("act_k_showdesktop")
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        NativeInput.ShowDesktop()
        Return Task.CompletedTask
    End Function
End Class

' ---------------------------------------------------------------------------
' The outside world

Public Enum WebMethod
    [GET]
    POST
    PUT
End Enum

Public Enum WebBody
    Json
    Text
    Form
End Enum

Public Class WebhookAction
    Inherits ShortcutAction
    Public Property Method As WebMethod = WebMethod.POST
    Public Property Url As String = ""
    Public Property BodyType As WebBody = WebBody.Json
    Public Property Body As String = "{""shortcut"": ""{shortcut}""}"
    Public Property Headers As String = ""
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.Webhook
    End Function

    Private Shared ReadOnly client As New HttpClient With {.Timeout = Timeout.InfiniteTimeSpan}

    Public Overrides Function TimeoutMs() As Integer
        Return 20000
    End Function
    Public Overrides Function Summary() As String
        Dim host = Url
        Dim u As Uri = Nothing
        If Uri.TryCreate(Url, UriKind.Absolute, u) Then host = u.Host
        Return T("act_s_webhook", Method.ToString(), If(host = "", T("act_s_noaddress"), Cut(host, 26)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            New ActionField With {.LabelKey = "act_f_method", .Type = FieldType.Choice, .Choices = {"act_c_get", "act_c_post", "act_c_put"}, .LeftToRight = True,
                .GetText = Function() CInt(Method).ToString(), .SetText = Sub(v) Method = CType(Math.Max(0, Math.Min(2, Num(v, 1))), WebMethod)},
            ActionField.Make("act_f_url", FieldType.Text, Function() Url, Sub(v) Url = v.Trim(), ltr:=True, hint:="act_h_url"),
            New ActionField With {.LabelKey = "act_f_bodytype", .Type = FieldType.Choice, .Choices = {"act_c_json", "act_c_text", "act_c_form"},
                .GetText = Function() CInt(BodyType).ToString(), .SetText = Sub(v) BodyType = CType(Math.Max(0, Math.Min(2, Num(v, 0))), WebBody)},
            ActionField.Make("act_f_body", FieldType.MultiLine, Function() Body, Sub(v) Body = v, ltr:=True, hint:="act_h_placeholders"),
            ActionField.Make("act_f_headers", FieldType.MultiLine, Function() Headers, Sub(v) Headers = v, ltr:=True, hint:="act_h_headers")}
    End Function
    Public Overrides Async Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim address As Uri = Nothing
        If Not Uri.TryCreate(ctx.Expand(Url).Trim(), UriKind.Absolute, address) OrElse (address.Scheme <> "http" AndAlso address.Scheme <> "https") Then
            Throw New InvalidOperationException(T("act_e_badurl"))
        End If
        Dim verb = If(Method = WebMethod.GET, HttpMethod.Get, If(Method = WebMethod.PUT, HttpMethod.Put, HttpMethod.Post))
        Using req As New HttpRequestMessage(verb, address)
            If Method <> WebMethod.GET Then
                Dim mime = If(BodyType = WebBody.Json, "application/json", If(BodyType = WebBody.Form, "application/x-www-form-urlencoded", "text/plain"))
                req.Content = New StringContent(ctx.Expand(If(Body, "")), Encoding.UTF8, mime)
            End If
            For Each line In If(Headers, "").Split({vbCr, vbLf}, StringSplitOptions.RemoveEmptyEntries)
                Dim colon = line.IndexOf(":"c)
                If colon <= 0 Then Continue For
                Dim name = line.Substring(0, colon).Trim(), value = ctx.Expand(line.Substring(colon + 1).Trim())
                If Not req.Headers.TryAddWithoutValidation(name, value) Then req.Content?.Headers.TryAddWithoutValidation(name, value)
            Next
            Using resp = Await client.SendAsync(req, ct).ConfigureAwait(False)
                If Not resp.IsSuccessStatusCode Then
                    Throw New InvalidOperationException(T("act_e_http", CInt(resp.StatusCode), resp.ReasonPhrase))
                End If
            End Using
        End Using
    End Function
End Class

Public Class MqttPublishAction
    Inherits ShortcutAction
    Public Property Topic As String = "armonico/shortcut/{shortcut}"
    Public Property Payload As String = "ON"
    Public Property Retain As Boolean
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.MqttPublish
    End Function
    Public Overrides Function Summary() As String
        Return T("act_s_mqtt", If(Topic = "", T("act_s_notset"), Cut(Topic, 28)))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            ActionField.Make("act_f_topic", FieldType.Text, Function() Topic, Sub(v) Topic = v.Trim(), ltr:=True),
            ActionField.Make("act_f_payload", FieldType.MultiLine, Function() Payload, Sub(v) Payload = v, ltr:=True, hint:="act_h_placeholders"),
            ActionField.Make("act_f_retain", FieldType.Check, Function() BoolText(Retain), Sub(v) Retain = Bool(v))}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Dim tp = ctx.Expand(If(Topic, "")).Trim()
        If tp = "" OrElse tp.Contains("#"c) OrElse tp.Contains("+"c) Then Throw New InvalidOperationException(T("act_e_badtopic"))
        Dim problem = ctx.Host.ActPublishMqtt(tp, ctx.Expand(If(Payload, "")), Retain)
        If problem <> "" Then Throw New InvalidOperationException(problem)
        Return Task.CompletedTask
    End Function
End Class

Public Class WaitAction
    Inherits ShortcutAction
    Public Property Milliseconds As Integer = 1000
    Protected Overrides Function KindOf() As ActionKind
        Return ActionKind.Wait
    End Function
    Public Overrides Function TimeoutMs() As Integer
        Return Milliseconds + 2000
    End Function
    Public Overrides Function Summary() As String
        Return If(Milliseconds Mod 1000 = 0, T("act_s_wait_s", Milliseconds \ 1000), T("act_s_wait_ms", Milliseconds))
    End Function
    Public Overrides Function Fields() As List(Of ActionField)
        Return New List(Of ActionField) From {
            New ActionField With {.LabelKey = "act_f_ms", .Type = FieldType.Number, .Min = 0, .Max = 600000, .HintKey = "act_h_ms",
                .GetText = Function() Milliseconds.ToString(), .SetText = Sub(v) Milliseconds = Math.Max(0, Math.Min(600000, Num(v, 1000)))}}
    End Function
    Public Overrides Function ExecuteAsync(ctx As ActionContext, ct As CancellationToken) As Task
        Return Task.Delay(Math.Max(0, Milliseconds), ct)
    End Function
End Class

' ---------------------------------------------------------------------------
' The list of one shortcut, and the file that keeps all of them.

Public Class ShortcutActionSet
    ' "Also send to Home Assistant": on unless switched off, so a shortcut
    ' without an entry in the file behaves exactly as before.
    Public Property Mqtt As Boolean = True
    Public Property Actions As New List(Of ShortcutAction)

    Public ReadOnly Property IsDefault As Boolean
        Get
            Return Mqtt AndAlso Actions.Count = 0
        End Get
    End Property

    Public Function Clone() As ShortcutActionSet
        Return New ShortcutActionSet With {.Mqtt = Mqtt, .Actions = Actions.Select(Function(a) a.Clone()).ToList()}
    End Function

    ' "Song: Für Elise + Lock the computer"
    Public Function Summary() As String
        Return String.Join(" + ", Actions.Select(Function(a) a.Summary()))
    End Function
End Class

Friend NotInheritable Class ActionJson
    Public Shared ReadOnly Options As JsonSerializerOptions = MakeOptions()

    Private Shared Function MakeOptions() As JsonSerializerOptions
        Dim o As New JsonSerializerOptions With {
            .PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            .WriteIndented = True,
            .AllowOutOfOrderMetadataProperties = True,
            .Encoder = Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping}
        o.Converters.Add(New JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower))
        Return o
    End Function
End Class

Public Class ShortcutActionStore

    Private ReadOnly filePath As String
    Private ReadOnly gate As New Object()
    Private ReadOnly sets As New Dictionary(Of String, ShortcutActionSet)(StringComparer.Ordinal)
    Private fileStamp As String = ""

    ' A line for the log when something in the file could not be read
    Public Event Problem(text As String)

    Public Sub New(path As String)
        filePath = path
    End Sub

    ' Reads the file again only when it changed (an edit in Notepad counts too)
    Public Sub ReloadIfChanged()
        SyncLock gate
            Dim stamp = ""
            If File.Exists(filePath) Then
                Dim info As New FileInfo(filePath)
                stamp = info.LastWriteTimeUtc.Ticks.ToString() & ":" & info.Length.ToString()
            End If
            If stamp = fileStamp Then Return
            fileStamp = stamp
            sets.Clear()
            If stamp = "" Then Return
            Try
                Dim root = JsonNode.Parse(File.ReadAllText(filePath))
                Dim all = TryCast(root?("shortcuts"), JsonObject)
                If all Is Nothing Then Return
                For Each kv In all
                    Dim entry = TryCast(kv.Value, JsonObject)
                    If entry Is Nothing Then Continue For
                    Dim s As New ShortcutActionSet()
                    Dim m = entry("mqtt")
                    If m IsNot Nothing AndAlso m.GetValueKind() = JsonValueKind.False Then s.Mqtt = False
                    Dim list = TryCast(entry("actions"), JsonArray)
                    If list IsNot Nothing Then
                        For Each item In list
                            ' one unreadable action (a typo, or a type from a newer version)
                            ' is skipped; the rest of the list still works
                            Try
                                Dim a = item.Deserialize(Of ShortcutAction)(ActionJson.Options)
                                If a IsNot Nothing Then s.Actions.Add(a)
                            Catch ex As Exception
                                RaiseEvent Problem($"shortcut-actions.json: {kv.Key}: {ex.Message}")
                            End Try
                        Next
                    End If
                    sets(kv.Key) = s
                Next
            Catch ex As Exception
                RaiseEvent Problem("shortcut-actions.json: " & ex.Message)
            End Try
        End SyncLock
    End Sub

    ' A copy, so the editor can change it freely. A shortcut that is not in
    ' the file gets the default: no actions, Home Assistant on.
    Public Function GetSet(name As String) As ShortcutActionSet
        ReloadIfChanged()
        SyncLock gate
            Dim s As ShortcutActionSet = Nothing
            If sets.TryGetValue(If(name, ""), s) Then Return s.Clone()
        End SyncLock
        Return New ShortcutActionSet()
    End Function

    ' Returns "" when saved, otherwise the reason it was refused.
    Public Function SetActions(name As String, value As ShortcutActionSet, origin As ActionOrigin) As String
        If String.IsNullOrEmpty(name) Then Return T("act_e_noname")
        If origin <> ActionOrigin.LocalUi AndAlso value.Actions.Any(Function(a) a.Kind = ActionKind.RunCommand) Then
            Return T("act_e_cmd_remote")
        End If
        ReloadIfChanged()
        SyncLock gate
            If value.IsDefault Then
                sets.Remove(name)
            Else
                sets(name) = value.Clone()
            End If
            Save()
        End SyncLock
        Return ""
    End Function

    Public Sub Rename(oldName As String, newName As String)
        If oldName = newName Then Return
        ReloadIfChanged()
        SyncLock gate
            Dim s As ShortcutActionSet = Nothing
            If Not sets.TryGetValue(oldName, s) Then Return
            sets.Remove(oldName)
            sets(newName) = s
            Save()
        End SyncLock
    End Sub

    Public Sub Remove(name As String)
        ReloadIfChanged()
        SyncLock gate
            If sets.Remove(If(name, "")) Then Save()
        End SyncLock
    End Sub

    ' Written to a temporary file and swapped in, like shortcuts.conf, so a
    ' crash halfway never leaves half a file.
    Private Sub Save()
        Try
            Dim all As New JsonObject()
            For Each kv In sets.OrderBy(Function(x) x.Key, StringComparer.OrdinalIgnoreCase)
                Dim arr As New JsonArray()
                For Each a In kv.Value.Actions
                    arr.Add(JsonSerializer.SerializeToNode(a, ActionJson.Options))
                Next
                all(kv.Key) = New JsonObject From {{"mqtt", kv.Value.Mqtt}, {"actions", arr}}
            Next
            Dim root As New JsonObject From {{"version", 1}, {"shortcuts", all}}
            Directory.CreateDirectory(Path.GetDirectoryName(filePath))
            Dim tmp = filePath & ".tmp"
            File.WriteAllText(tmp, root.ToJsonString(ActionJson.Options), New UTF8Encoding(False))
            File.Move(tmp, filePath, True)
            Dim info As New FileInfo(filePath)
            fileStamp = info.LastWriteTimeUtc.Ticks.ToString() & ":" & info.Length.ToString()
        Catch ex As Exception
            RaiseEvent Problem("shortcut-actions.json: " & ex.Message)
        End Try
    End Sub

End Class
