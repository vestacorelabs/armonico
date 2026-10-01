' The three Telegram settings, and how they are kept in armonico.ini.
'
' The app stores its settings as a Dictionary(Of String, String). These helpers
' read and write only the Telegram keys, so the bot settings can be loaded and
' saved together with everything else:
'   tg_on     1 or 0
'   tg_token  the bot token, encrypted with SecretStore (DPAPI)
'   tg_chats  allowed chat IDs, comma separated, for example 123456789,-1001234
Public Class TelegramSettings

    Public Property Enabled As Boolean
    Public Property Token As String = ""

    ' A HashSet because the bot checks every incoming message against it,
    ' and a set answers "is this chat allowed?" without scanning a list.
    Public ReadOnly Property AllowedChats As New HashSet(Of Long)

    Public Shared Function LoadFrom(values As IDictionary(Of String, String)) As TelegramSettings
        Dim s As New TelegramSettings()
        Dim v As String = Nothing
        If values.TryGetValue("tg_on", v) Then s.Enabled = (v.Trim() = "1" OrElse v.Trim().Equals("true", StringComparison.OrdinalIgnoreCase))
        ' Unprotect returns "" when the token was encrypted by another Windows user
        ' or on another PC. The bot then simply stays off until a new token is entered.
        If values.TryGetValue("tg_token", v) Then s.Token = SecretStore.Unprotect(v).Trim()
        If values.TryGetValue("tg_chats", v) Then
            For Each id In ParseChatList(v)
                s.AllowedChats.Add(id)
            Next
        End If
        Return s
    End Function

    Public Sub SaveTo(values As IDictionary(Of String, String))
        values("tg_on") = If(Enabled, "1", "0")
        values("tg_token") = SecretStore.Protect(Token)
        values("tg_chats") = ChatListText()
    End Sub

    ' The allowed chats as text, the same format the user types in the settings box.
    Public Function ChatListText() As String
        Return String.Join(",", AllowedChats)
    End Function

    ' Accepts commas, spaces or semicolons, and skips anything that is not a number,
    ' so a stray space or a trailing comma in the settings box does no harm.
    ' Group IDs are negative, so the minus sign is kept.
    Public Shared Function ParseChatList(text As String) As List(Of Long)
        Dim result As New List(Of Long)
        If String.IsNullOrWhiteSpace(text) Then Return result
        For Each part In text.Split({","c, ";"c, " "c, ControlChars.Tab}, StringSplitOptions.RemoveEmptyEntries)
            Dim id As Long
            If Long.TryParse(part.Trim(), id) AndAlso id <> 0 AndAlso Not result.Contains(id) Then result.Add(id)
        Next
        Return result
    End Function

    ' A token from BotFather looks like 123456789:AAH... (digits, a colon, then letters).
    ' This is only a quick shape check before trying it with Telegram.
    Public Shared Function LooksLikeToken(token As String) As Boolean
        If String.IsNullOrWhiteSpace(token) Then Return False
        Dim colon = token.IndexOf(":"c)
        If colon <= 0 OrElse colon > token.Length - 20 Then Return False
        Return token.Substring(0, colon).All(AddressOf Char.IsDigit)
    End Function

End Class
