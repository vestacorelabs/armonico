Imports System.Text.Json
Imports System.Threading

' What lets the bot hand a received MIDI file to the app without knowing where songs live.
Public Interface ISongImport
    ' Returns the text to answer the chat with ("Added: ..." or why not)
    Function ImportSong(fileName As String, data As Byte()) As String
End Interface

' A MIDI file sent to the bot by an allowed chat goes into the songs folder,
' with the same naming rules as the lesson screen's upload (SongLibrary.vb).
' The second half of TelegramBot: the polling and commands stay in TelegramBot.vb.
Partial Public Class TelegramBot

    ' Telegram's own download limit for bots is 20 MB; ours is the engine's 4 MB
    Private Async Function HandleDocumentAsync(chatId As Long, document As JsonElement, ct As CancellationToken) As Task
        Dim fileName = GetString(document, "file_name")
        Dim importer = TryCast(actions, ISongImport)
        If importer Is Nothing Then Return
        If Not SongLibrary.IsMidiName(fileName) Then
            Await SendMessageAsync(chatId, C("tg_song_notmidi"), ct).ConfigureAwait(False)
            Return
        End If
        If GetLong(document, "file_size") > SongLibrary.MaxBytes Then
            Await SendMessageAsync(chatId, C("tg_song_toolarge", SongLibrary.MaxBytes \ (1024 * 1024)), ct).ConfigureAwait(False)
            Return
        End If
        Say("Telegram: song file " & fileName & " from chat " & chatId)
        Dim reply As String
        Try
            Dim info = Await CallAsync("getFile", New With {.file_id = GetString(document, "file_id")}, TimeSpan.FromSeconds(20), ct).ConfigureAwait(False)
            Dim filePath = GetString(info, "file_path")
            If filePath = "" Then Throw New InvalidOperationException("Telegram did not give the file")
            Dim url = ApiBase.TrimEnd("/"c) & "/file/bot" & token & "/" & filePath
            Using timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct)
                timeoutCts.CancelAfter(TimeSpan.FromSeconds(30))
                Dim data = Await http.GetByteArrayAsync(url, timeoutCts.Token).ConfigureAwait(False)
                reply = importer.ImportSong(fileName, data)
            End Using
        Catch ex As OperationCanceledException When ct.IsCancellationRequested
            Return
        Catch ex As Exception
            Say("Telegram: could not get " & fileName & ": " & ex.Message)
            reply = C("tg_song_getfailed", ex.Message)
        End Try
        Await SendMessageAsync(chatId, reply, ct).ConfigureAwait(False)
    End Function

End Class
