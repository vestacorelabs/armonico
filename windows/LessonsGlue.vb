Imports System.Net.Http
Imports System.Text.Json
Imports ArmonicoWin.Lang

' Lessons: the original Armonico lesson engine (lessons/piano_game.py) runs
' inside Armonico (see LessonHost.vb) and its screen opens in a window or in
' the browser, on this PC only. This part connects it to the main window:
' the gold Lessons button, the "Today's lesson" card, Telegram's lesson
' commands, and the rules the Linux bridge followed (the alarm wins, no
' shortcuts while a lesson runs).
Partial Public Class MainForm

    Private WithEvents lessons As New LessonHost()
    Private ReadOnly http As New HttpClient With {.Timeout = TimeSpan.FromSeconds(5)}
    Private WithEvents tmrLessons As New Timer With {.Interval = 20000}
    Private todaysSong As String = ""
    Private lessonWasActive As Boolean

    Private Sub LessonsStart()
        lessons.AdminSecret = AdminSecret()
        bot.AdminSecret = lessons.AdminSecret             ' /pianocode and /pianoprofile carry it, as on Linux
        lessons.AppVersion = Updater.CurrentVersion       ' the lesson screen's footer compares it with the offer
        lessons.Attach(piano)
        lessons.ConnectExternal(mqtt)
        lessons.Start(kb.Lowest, kb.Highest, If(Lang.Hebrew, "he", "en"))
        tmrLessons.Start()
    End Sub

    ' a new keyboard range means the engine has to start again with it
    Private Sub LessonsRestart()
        Task.Run(Sub()
                     lessons.Stop()
                     Post(Sub() lessons.Start(kb.Lowest, kb.Highest, If(Lang.Hebrew, "he", "en")))
                 End Sub)
    End Sub

    ' The engine keeps its own language setting (the lesson screen, its chat answers, pianoWindows/lang).
    ' The window's language goes there too, through the same /settings route the lesson screen uses.
    Private Async Sub LessonsSetLanguage()
        If lessons.State <> LessonEngineState.Running Then Return
        Try
            Dim json = "{""lang"":""" & If(Lang.Hebrew, "he", "en") & """}"
            Using body As New StringContent(json, System.Text.Encoding.UTF8, "application/json")
                Using r = Await http.PostAsync(lessons.Url.TrimEnd("/"c) & "/settings", body)
                    If Not r.IsSuccessStatusCode Then AppLog.Write("Lessons: language not changed (" & CInt(r.StatusCode).ToString() & ")")
                End Using
            End Using
        Catch ex As Exception
            AppLog.Write("Lessons: language not changed: " & ex.Message)
        End Try
    End Sub

    ' Why the lessons cannot open yet: still starting, or they cannot start at all
    Private Function LessonsNotReadyText() As String
        If lessons.State = LessonEngineState.Unavailable Then
            Return If(lessons.MissingVCRuntime, T("lesson_need_vcruntime", LessonHost.VCRedistUrl), T("lesson_unavailable"))
        End If
        Return T("lesson_wait")
    End Function

    Private Sub LessonsOpen(inBrowser As Boolean)
        If lessons.State <> LessonEngineState.Running Then
            Tell(LessonsNotReadyText())
            Return
        End If
        If inBrowser Then
            LessonWindow.OpenInBrowser(lessons.Url)
        Else
            LessonWindow.ShowFor(lessons, Me)
        End If
    End Sub

    Private Sub lessonCard_OpenWithSong()
        ' "Continue fur_elise" starts that song's lesson, then shows the screen
        If todaysSong <> "" AndAlso lessons.State = LessonEngineState.Running AndAlso Not lessons.LessonActive Then
            lessons.SendCommand("lesson", "", todaysSong)
        End If
        LessonsOpen(False)
    End Sub

    Private Sub lessons_StateChanged(state As LessonEngineState) Handles lessons.StateChanged
        Post(Sub()
                        If state = LessonEngineState.Running Then
                            lessons.SetKeyboardStatus(If(piano.IsConnected, PianoStatus.Online, PianoStatus.Disconnected))
                            RefreshLessonData()
                            ' the Jump List asked for a lesson before the engine was up
                            If shellPendingLesson.HasValue AndAlso (DateTime.Now - shellPendingLesson.Value).TotalSeconds < 60 Then
                                shellPendingLesson = Nothing
                                lessonCard_OpenWithSong()
                            End If
                        ElseIf state = LessonEngineState.Unavailable AndAlso shellPendingLesson.HasValue Then
                            shellPendingLesson = Nothing
                            Tell(LessonsNotReadyText())
                        End If
                        LessonsUpdateCard()
                    End Sub)
    End Sub

    Private Sub lessons_LessonChanged(active As Boolean, song As String) Handles lessons.LessonChanged
        Post(Sub()
                        If active Then
                            AddFeed(T("ev_lesson", song), True)
                        ElseIf lessonWasActive Then
                            AddFeed(T("ev_lesson_end"))
                            RefreshLessonData()
                        End If
                        lessonWasActive = active
                    End Sub)
    End Sub

    Private Sub lessons_Reply(chatId As String, text As String) Handles lessons.Reply
        Dim chat As Long
        If Long.TryParse(chatId, chat) Then
            Dim unused = bot.SendMessageAsync(chat, text)
        End If
    End Sub

    Private Sub tmrLessons_Tick(sender As Object, e As EventArgs) Handles tmrLessons.Tick
        If lessons.State = LessonEngineState.Running Then RefreshLessonData()
    End Sub

    ' Reads the same overview the lesson screen shows (/api/overview) and fills
    ' the song rings and the "Today's lesson" card from it.
    Private Async Sub RefreshLessonData()
        If lessons.State <> LessonEngineState.Running Then Return
        Try
            Dim json = Await http.GetStringAsync(lessons.Url.TrimEnd("/"c) & "/api/overview")
            Using doc = JsonDocument.Parse(json)
                Dim root = doc.RootElement
                lessonProgress.Clear()
                Dim best As JsonElement? = Nothing
                Dim bestLast As Double = -1
                For Each s In root.GetProperty("songs").EnumerateArray()
                    Dim name = s.GetProperty("name").GetString()
                    Dim total = s.GetProperty("total").GetInt32()
                    Dim learned = s.GetProperty("learned").GetInt32()
                    Dim last As Double = 0
                    Dim lastEl As JsonElement
                    If s.TryGetProperty("last", lastEl) AndAlso lastEl.ValueKind = JsonValueKind.Number Then last = lastEl.GetDouble()
                    If total > 0 AndAlso (learned > 0 OrElse last > 0) Then lessonProgress(name) = 100.0 * learned / total
                    If last > bestLast AndAlso last > 0 AndAlso total > 0 Then
                        bestLast = last
                        best = s
                    End If
                Next
                lessonCard.Tiles.Clear()
                If best.HasValue Then
                    Dim s = best.Value
                    todaysSong = s.GetProperty("name").GetString()
                    Dim total = s.GetProperty("total").GetInt32(), learned = s.GetProperty("learned").GetInt32()
                    lessonCard.Song = SongTitles.Title(todaysSong)
                    lessonCard.Percent = If(total > 0, 100.0 * learned / total, 0)
                    lessonCard.Detail = T("lesson_detail", learned, total, s.GetProperty("due").GetInt32(), s.GetProperty("new_next").GetInt32())
                    lessonCard.ButtonText = T("lesson_continue", SongTitles.Title(todaysSong))
                    Dim st = root.GetProperty("stats")
                    lessonCard.Tiles.Add(Tuple.Create(st.GetProperty("streak").GetInt32().ToString(), T("tile_streak")))
                    lessonCard.Tiles.Add(Tuple.Create(st.GetProperty("week_minutes").GetInt32().ToString(), T("tile_minutes")))
                    lessonCard.Tiles.Add(Tuple.Create(st.GetProperty("week_pieces").GetInt32().ToString(), T("tile_parts")))
                    Dim score = st.GetProperty("last_score")
                    lessonCard.Tiles.Add(Tuple.Create(If(score.ValueKind = JsonValueKind.Number, CInt(score.GetDouble()).ToString() & "%", "–"), T("tile_score")))
                Else
                    todaysSong = ""
                End If
                LessonsUpdateCard(best.HasValue)
                FillSongs()
            End Using
        Catch
            ' the engine is busy or restarting; the next refresh will try again
        End Try
    End Sub

    Private Sub LessonsUpdateCard(Optional hasLesson As Boolean = False)
        If Not hasLesson AndAlso todaysSong = "" Then
            lessonCard.Song = T("lesson_none_song")
            lessonCard.Percent = -1
            lessonCard.Tiles.Clear()
            lessonCard.Detail = If(lessons.State = LessonEngineState.Running, T("lesson_none_detail"),
                                If(lessons.State = LessonEngineState.Unavailable,
                                   If(lessons.MissingVCRuntime, T("lesson_need_vcruntime", LessonHost.VCRedistUrl), T("lesson_unavailable")),
                                   T("lesson_starting")))
            lessonCard.ButtonText = T("lesson_open")
        End If
        lessonCard.Invalidate()
    End Sub

    ' ---------- Telegram's lesson commands ----------

    Public Function LessonCommand(action As String, chatId As Long, args As String) As String Implements IPianoActions.LessonCommand
        If lessons.State <> LessonEngineState.Running Then Return If(Lang.Hebrew, Lang.ForChat(LessonsNotReadyText() & " ⏳"), "⏳ " & LessonsNotReadyText())
        lessons.SendCommand(action, chatId.ToString(), args)
        Return ""
    End Function

End Class
