Imports System.Net.Http
Imports System.Reflection
Imports System.Text
Imports System.Text.Json.Nodes
Imports System.Threading

' The work behind the Telegram wizard: setup/telegram_setup.py of the Linux version, in VB.
' It talks to the Bot API on its own (not through TelegramBot), because the wizard runs while
' the app's bot is stopped: only one program may read a bot's messages (getUpdates) at a time,
' and a second one gets 409 Conflict.
'
' Bot API methods used (https://core.telegram.org/bots/api):
'   getMe                         checks the token
'   setMyDescription              the text before Start, default and language_code "he"
'   setMyShortDescription         the bot's profile line, the same two languages
'   setMyCommands                 the command menu, the same two languages
'   setMyProfilePhoto             the picture; added in Bot API 9.4 (February 2026). The photo is
'                                 an InputProfilePhotoStatic {"type":"static","photo":"attach://pic"}
'                                 with the JPEG uploaded as the multipart part "pic"
'   deleteWebhook, getUpdates     finding the chat that pressed Start
'   sendMessage                   the test message

Public Class TelegramSetupError
    Inherits Exception

    Public ReadOnly Property Code As Integer

    Public Sub New(code As Integer, message As String)
        MyBase.New(message)
        Me.Code = code
    End Sub
End Class

Public Class TelegramSetup
    Implements IDisposable

    Public Const Description As String = "Your piano on Telegram: the keyboard's status, songs, lessons, shortcuts and the live log."
    Public Const ShortDescription As String = "Armonico: your piano on Telegram"
    Public Const DescriptionHe As String = "הפסנתר שלך בטלגרם: מצב המקלדת, שירים, שיעורים, קיצורים והלוג החי."
    Public Const ShortDescriptionHe As String = "הפסנתר שלך בטלגרם, Armonico"

    ' The command menu, the one list for the wizard and for TelegramBot (which sets it on every
    ' start and when the app's language changes), and for /help. Hebrew as in telegram_setup.py, in the
    ' Linux order; /pianoreset says what it does on Windows (no USB reset, no services to restart).
    ' /run and /help are Windows only and come last.
    Public Shared ReadOnly Commands As String(,) = {
        {"pianostatus", "Keyboard, player and alarm status", "מצב המקלדת, הנגן והשעון המעורר"},
        {"pianoplay", "Play a song: /pianoplay ode_to_joy", "ניגון שיר: /pianoplay ode_to_joy"},
        {"pianosongs", "List the songs, optionally filtered", "רשימת השירים, אפשר לסנן"},
        {"pianostop", "Stop the alarm or the song", "עצירת השעון המעורר או השיר"},
        {"pianoreset", "Full reset: unstick and reconnect the keyboard", "איפוס מלא: שחרור וחיבור מחדש של המקלדת"},
        {"seqlist", "List the shortcuts", "רשימת הקיצורים"},
        {"seqlearn", "Learn a shortcut by playing it: /seqlearn name", "לימוד קיצור בנגינה: /seqlearn name"},
        {"seqadd", "Add a shortcut by numbers: /seqadd name 60 62 64", "הוספת קיצור במספרים: /seqadd name 60 62 64"},
        {"seqdel", "Delete a shortcut: /seqdel name", "מחיקת קיצור: /seqdel name"},
        {"seqcancel", "Cancel learning", "ביטול הלמידה"},
        {"lesson", "Today's lesson: /lesson ode_to_joy", "השיעור של היום: /lesson ode_to_joy"},
        {"lessons", "Songs and progress", "שירים והתקדמות"},
        {"lessonstop", "Stop the lesson and save", "עצירת השיעור ושמירה"},
        {"getmidi", "Search and download a song: /getmidi bella ciao", "חיפוש והורדה של שיר: /getmidi bella ciao"},
        {"pianoprofile", "Profiles, or switch: /pianoprofile Noa", "פרופילים או החלפה: /pianoprofile Noa"},
        {"pianocode", "The lesson screen code", "קוד מסך השיעור"},
        {"showlog", "Live log in this chat", "לוג חי בצ'אט הזה"},
        {"stoplog", "Stop the live log", "עצירת הלוג החי"},
        {"run", "Run a shortcut by its name, without playing: /run name", "הפעלת קיצור לפי השם, בלי לנגן: /run name"},
        {"help", "What this bot can do", "מה הבוט הזה יודע לעשות"}
    }

    Public Property ApiBase As String = "https://api.telegram.org"
    Public Property Token As String = ""
    Private ReadOnly http As HttpClient
    Private offset As Long

    Public Sub New(Optional handler As HttpMessageHandler = Nothing)
        http = If(handler Is Nothing, New HttpClient(), New HttpClient(handler))
        http.Timeout = Timeout.InfiniteTimeSpan
    End Sub

    ' ---------------------------------------------------------------- the steps

    ' Returns (user name, first name). Throws TelegramSetupError (401/404 for a wrong token).
    Public Async Function GetMeAsync(Optional ct As CancellationToken = Nothing) As Task(Of (UserName As String, FirstName As String))
        Dim me1 = Await CallAsync("getMe", Nothing, 15, ct).ConfigureAwait(False)
        Return (HaClient.Str(me1, "username"), HaClient.Str(me1, "first_name"))
    End Function

    ' Every text three times: the default (anyone, in the app's language), "en" and "he".
    ' TelegramBot sets the command lists the same way, again when the app's language changes.
    Public Property Hebrew As Boolean

    Public Async Function SetDescriptionsAsync(Optional ct As CancellationToken = Nothing) As Task
        Await CallAsync("setMyDescription", New JsonObject From {{"description", If(Hebrew, DescriptionHe, Description)}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyDescription", New JsonObject From {{"description", Description}, {"language_code", "en"}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyDescription", New JsonObject From {{"description", DescriptionHe}, {"language_code", "he"}}, 20, ct).ConfigureAwait(False)
    End Function

    Public Async Function SetShortDescriptionsAsync(Optional ct As CancellationToken = Nothing) As Task
        Await CallAsync("setMyShortDescription", New JsonObject From {{"short_description", If(Hebrew, ShortDescriptionHe, ShortDescription)}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyShortDescription", New JsonObject From {{"short_description", ShortDescription}, {"language_code", "en"}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyShortDescription", New JsonObject From {{"short_description", ShortDescriptionHe}, {"language_code", "he"}}, 20, ct).ConfigureAwait(False)
    End Function

    Public Async Function SetCommandsAsync(Optional ct As CancellationToken = Nothing) As Task
        Await CallAsync("setMyCommands", New JsonObject From {{"commands", CommandList(If(Hebrew, 2, 1))}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyCommands", New JsonObject From {{"commands", CommandList(1)}, {"language_code", "en"}}, 20, ct).ConfigureAwait(False)
        Await CallAsync("setMyCommands", New JsonObject From {{"commands", CommandList(2)}, {"language_code", "he"}}, 20, ct).ConfigureAwait(False)
    End Function

    Private Shared Function CommandList(column As Integer) As JsonArray
        Dim list As New JsonArray()
        For i = 0 To Commands.GetLength(0) - 1
            list.Add(New JsonObject From {{"command", Commands(i, 0)}, {"description", Commands(i, column)}})
        Next
        Return list
    End Function

    ' The commands in BotFather's /setcommands format, for doing it by hand.
    Public Shared Function CommandsForBotFather() As String
        Dim lines As New List(Of String)
        For i = 0 To Commands.GetLength(0) - 1
            lines.Add(Commands(i, 0) & " - " & Commands(i, 1))
        Next
        Return String.Join(vbCrLf, lines)
    End Function

    Public Shared Function PhotoBytes() As Byte()
        Using s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Armonico.bot-photo.jpg")
            If s Is Nothing Then Return Nothing
            Using m As New IO.MemoryStream()
                s.CopyTo(m)
                Return m.ToArray()
            End Using
        End Using
    End Function

    ' setMyProfilePhoto with the Armonico logo. A Bot API that does not know the method answers
    ' 404 "Not Found"; the wizard then shows the /setuserpic way.
    Public Async Function SetPhotoAsync(Optional ct As CancellationToken = Nothing) As Task
        Dim bytes = PhotoBytes()
        If bytes Is Nothing Then Throw New TelegramSetupError(0, "the picture is missing from this build")
        Using form As New MultipartFormDataContent()
            form.Add(New StringContent("{""type"":""static"",""photo"":""attach://pic""}", Encoding.UTF8), "photo")
            Dim file As New ByteArrayContent(bytes)
            file.Headers.ContentType = New Headers.MediaTypeHeaderValue("image/jpeg")
            form.Add(file, "pic", "armonico.jpg")
            Await SendAsync("setMyProfilePhoto", form, 60, ct).ConfigureAwait(False)
        End Using
    End Function

    ' A webhook keeps getUpdates empty, so it is removed before looking for chats.
    Public Async Function DeleteWebhookAsync(Optional ct As CancellationToken = Nothing) As Task
        Try
            Await CallAsync("deleteWebhook", Nothing, 15, ct).ConfigureAwait(False)
        Catch ex As TelegramSetupError When ex.Code <> 401 AndAlso ex.Code <> 404
        End Try
    End Function

    ' One getUpdates round: the chats that wrote to the bot, as (id, name). 409 means another
    ' program reads this bot (Home Assistant, or the app itself) and is thrown to the wizard.
    Public Async Function PollChatsAsync(waitSeconds As Integer, Optional ct As CancellationToken = Nothing) As Task(Of List(Of (Id As Long, Name As String)))
        Dim payload As New JsonObject From {{"timeout", waitSeconds}, {"allowed_updates", New JsonArray("message")}}
        If offset > 0 Then payload("offset") = offset
        Dim found As New List(Of (Id As Long, Name As String))
        For Each u In HaClient.Items(Await CallAsync("getUpdates", payload, waitSeconds + 15, ct).ConfigureAwait(False))
            offset = Math.Max(offset, HaClient.Num(u, "update_id") + 1)
            Dim chat = u("message")?("chat")
            If chat Is Nothing OrElse TryCast(chat, JsonObject)?.ContainsKey("id") <> True Then Continue For
            Dim id = HaClient.Num(chat, "id")
            Dim name = HaClient.Str(chat, "title")
            If name = "" Then name = (HaClient.Str(chat, "first_name") & " " & HaClient.Str(chat, "last_name")).Trim()
            If HaClient.Str(chat, "username") <> "" Then name = (name & " @" & HaClient.Str(chat, "username")).Trim()
            If name = "" Then name = id.ToString()
            If Not found.Any(Function(f) f.Id = id) Then found.Add((id, name))
        Next
        Return found
    End Function

    ' Tells Telegram the updates read here are handled, so the app's bot does not answer
    ' the wizard's /start again when it starts.
    Public Async Function ConfirmAsync(Optional ct As CancellationToken = Nothing) As Task
        If offset = 0 Then Return
        Try
            Await CallAsync("getUpdates", New JsonObject From {{"offset", offset}, {"timeout", 0}}, 10, ct).ConfigureAwait(False)
        Catch ex As Exception When Not TypeOf ex Is OperationCanceledException
        End Try
    End Function

    Public Function SendMessageAsync(chatId As Long, text As String, Optional ct As CancellationToken = Nothing) As Task(Of JsonNode)
        Return CallAsync("sendMessage", New JsonObject From {{"chat_id", chatId}, {"text", text}}, 20, ct)
    End Function

    ' ---------------------------------------------------------------- HTTP

    Private Function CallAsync(method As String, payload As JsonObject, timeoutSeconds As Integer, ct As CancellationToken) As Task(Of JsonNode)
        Return SendAsync(method, New StringContent(If(payload, New JsonObject()).ToJsonString(), Encoding.UTF8, "application/json"), timeoutSeconds, ct)
    End Function

    Private Async Function SendAsync(method As String, content As HttpContent, timeoutSeconds As Integer, ct As CancellationToken) As Task(Of JsonNode)
        If String.IsNullOrWhiteSpace(Token) Then Throw New TelegramSetupError(401, "no token")
        Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
            cts.CancelAfter(TimeSpan.FromSeconds(timeoutSeconds))
            Dim resp As HttpResponseMessage
            Try
                resp = Await http.PostAsync(ApiBase.TrimEnd("/"c) & "/bot" & Token.Trim() & "/" & method, content, cts.Token).ConfigureAwait(False)
            Catch ex As OperationCanceledException When Not ct.IsCancellationRequested
                Throw New TelegramSetupError(0, "no answer from Telegram")
            Catch ex As HttpRequestException
                Throw New TelegramSetupError(0, "no answer from Telegram: " & ex.Message.Replace(Token, "<token>"))
            End Try
            Using resp
                Dim text = Await resp.Content.ReadAsStringAsync(cts.Token).ConfigureAwait(False)
                Dim root As JsonNode = Nothing
                Try
                    root = JsonNode.Parse(text)
                Catch
                End Try
                If root IsNot Nothing AndAlso HaClient.Bool(root, "ok") Then Return root("result")
                Dim code = CInt(HaClient.Num(root, "error_code"))
                If code = 0 Then code = CInt(resp.StatusCode)
                Dim description = HaClient.Str(root, "description")
                Throw New TelegramSetupError(code, If(description = "", "Telegram answered " & code, description))
            End Using
        End Using
    End Function

    Public Sub Dispose() Implements IDisposable.Dispose
        http.Dispose()
    End Sub

End Class
