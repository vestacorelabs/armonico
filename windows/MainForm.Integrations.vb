Imports System.IO
Imports System.Security.Cryptography
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' The window's side of the things that came with 1.0:
'   the Home Assistant wizard and the Telegram wizard (buttons on the Smart home page),
'   the stuck keyboard (StuckGuard, fed by the watchdog, carried out here) and /pianoreset,
'   piano/shortcut/cmd, which Home Assistant's Telegram automation sends when Home Assistant
'   runs the bot instead of the app (tg_mode=ha in armonico.ini),
'   the live log (piano/log/control, piano/log, /showlog and /stoplog).
' Kept in its own file so MainForm.vb only gets a few one-line hooks.
Partial Public Class MainForm
    Implements IStuckActions, IPianoMaintenance

    Private WithEvents btnHaWizard As New BrandButton With {.Kind = BrandButton.Kinds.Navy}   ' a ghost button: the wizard is the secondary action here
    Private WithEvents btnTgWizard As New BrandButton With {.Kind = BrandButton.Kinds.Navy}
    Private WithEvents chkAutoUac As New BrandCheck()
    Private WithEvents chkLanBroker As New BrandCheck()
    Private ReadOnly lanBroker As New LanBroker()
    ' Telegram's automatic messages, chosen on the Smart home page (tg_notify_*)
    Private ReadOnly lblNotify As New FitLabel()
    Private ReadOnly chkNotifyAlerts As New BrandCheck(), chkNotifyLesson As New BrandCheck(), chkNotifyKeyboard As New BrandCheck(), chkNotifyWeekly As New BrandCheck()
    Private notifyLessonSong As String = ""
    Private notifyLessonStart As DateTime?
    Private stuck As StuckGuard
    Private stuckConflictShown As Boolean
    Private ReadOnly keyboardLog As String = Path.Combine(AppPaths.DataDir, "keyboard.log")
    ' piano/log and /showlog (LiveLog.vb)
    Private ReadOnly liveLog As New LiveLog()
    Private resetRunning As Boolean

    ' ---------------------------------------------------------------- building (hooks in BuildUi, ApplyTexts, DoLayoutAll)

    Private Sub IntegrationsBuild()
        cardMqtt.Controls.Add(btnHaWizard)
        cardTg.Controls.Add(btnTgWizard)
        cardKeyboard.Controls.Add(chkAutoUac)
        cardMqtt.Controls.Add(chkLanBroker)
        cardTg.Controls.AddRange({lblNotify, chkNotifyAlerts, chkNotifyLesson, chkNotifyKeyboard, chkNotifyWeekly})
        lblNotify.BackColor = CardFill : lblNotify.ForeColor = Ink : lblNotify.TextAlign = ContentAlignment.MiddleLeft
        For Each c In {chkNotifyAlerts, chkNotifyLesson, chkNotifyKeyboard, chkNotifyWeekly}
            AddHandler c.CheckedChanged, AddressOf NotifyChoiceChanged
        Next
        AddHandler lessons.LessonChanged, AddressOf NotifyLessonChanged
        For Each c In {chkAutoUac, chkLanBroker, chkNotifyAlerts, chkNotifyLesson, chkNotifyKeyboard, chkNotifyWeekly}
            c.BackColor = CardFill
            c.ForeColor = Ink
        Next
        AddHandler FormClosed, Sub() lanBroker.Dispose()
        AddHandler mqtt.ShortcutCommand, AddressOf mqtt_ShortcutCommand
        AddHandler bot.Conflict, AddressOf bot_Conflict
        LiveLogBuild()
    End Sub

    Private Sub IntegrationsTexts()
        btnHaWizard.Text = T("ha_wizard_button")
        btnTgWizard.Text = T("tg_wizard_button")
        chkAutoUac.Text = T("set_auto_uac")
        chkLanBroker.Text = T("lan_broker_switch")
        lblNotify.Text = T("tg_notify_title")
        chkNotifyAlerts.Text = T("tg_notify_alerts")
        chkNotifyLesson.Text = T("tg_notify_lesson")
        chkNotifyKeyboard.Text = T("tg_notify_keyboard")
        chkNotifyWeekly.Text = T("tg_notify_weekly")
        bot.SetLanguage(Lang.Hebrew)          ' Telegram answers and the command menu follow the app
    End Sub

    Private Sub IntegrationsLayout(half As Integer, smartH As Integer, setH1 As Integer, extra As Integer)
        PutPx(btnHaWizard, Brand.Px(30), smartH - Brand.Px(64), Brand.Px(260), Brand.Px(38))
        PutPx(btnTgWizard, Brand.Px(30), smartH - Brand.Px(64), Brand.Px(260), Brand.Px(38))
        PutPx(chkLanBroker, Brand.Px(30), Brand.Px(296) + extra, half - Brand.Px(64), Brand.Px(30))
        Dim colW = (half - Brand.Px(64)) \ 2
        PutPx(lblNotify, Brand.Px(30), Brand.Px(262) + extra, half - Brand.Px(64), Brand.Px(28))
        PutPx(chkNotifyAlerts, Brand.Px(30), Brand.Px(292) + extra, colW, Brand.Px(30))
        PutPx(chkNotifyLesson, Brand.Px(30) + colW, Brand.Px(292) + extra, colW, Brand.Px(30))
        PutPx(chkNotifyKeyboard, Brand.Px(30), Brand.Px(324) + extra, colW, Brand.Px(30))
        PutPx(chkNotifyWeekly, Brand.Px(30) + colW, Brand.Px(324) + extra, colW, Brand.Px(30))
        ' one line, or two at larger text sizes: right under "ask to measure again", kept above the card's bottom edge
        Dim uacW = half - Brand.Px(64)
        Dim uacH = Math.Max(Brand.Px(28), TextRenderer.MeasureText(chkAutoUac.Text, chkAutoUac.Font, New Size(uacW - Brand.Px(24), 2000), TextFormatFlags.WordBreak).Height + Brand.Px(6))
        PutPx(chkAutoUac, Brand.Px(30), Math.Min(Brand.Px(272), setH1 - Brand.Px(18) - uacH), uacW, uacH)
    End Sub

    ' ---------------------------------------------------------------- the wizards

    ' Entry points for other parts of the app (a first-run flow, for one): the same as the
    ' buttons on the Smart home page.
    Public Sub ShowHaWizard()
        btnHaWizard_Click(btnHaWizard, EventArgs.Empty)
    End Sub

    Public Sub ShowTelegramWizard()
        btnTgWizard_Click(btnTgWizard, EventArgs.Empty)
    End Sub

    Private Sub btnHaWizard_Click(sender As Object, e As EventArgs) Handles btnHaWizard.Click
        Dim tg = TelegramSettings.LoadFrom(settings)
        Using w As New HaWizard(MqttSettings.Load(settings), tg, AdminSecret()) With {.BuiltInBroker = AddressOf EnsureLanBrokerAsync}
            w.ShowDialog(Me)
            If w.ResultMqtt IsNot Nothing Then
                txtHost.Text = w.ResultMqtt.Host
                nudPort.Value = Math.Max(1, Math.Min(65535, w.ResultMqtt.Port))
                txtUser.Text = w.ResultMqtt.Username
                txtPass.Text = w.ResultMqtt.Password
                chkMqtt.Checked = True
                btnMqttSave.PerformClick()          ' saves and connects
            End If
            If w.TelegramByHa Then
                settings("tg_mode") = "ha"
                If w.TurnOffAppBot Then
                    chkTg.Checked = False
                    btnTgSave.PerformClick()        ' saves tg_on=0 and stops the app's bot
                    bot.ApplySettings(New TelegramSettings())   ' and no answers from the app either: Home Assistant answers
                End If
                AddFeed(T("ev_tg_by_ha"))
            ElseIf w.DialogResult = DialogResult.OK Then
                settings("tg_mode") = "app"
            End If
            SaveSettings()
            If w.BackupFolder <> "" Then AddFeed(T("ev_ha_backup"))
        End Using
    End Sub

    Private Async Sub btnTgWizard_Click(sender As Object, e As EventArgs) Handles btnTgWizard.Click
        ' one wizard at a time: a quick second click waits for the first
        If Not btnTgWizard.Enabled Then Return
        btnTgWizard.Enabled = False
        Try
            ' one reader per bot: the app's own bot pauses while the wizard looks for chats
            Await bot.StopAsync()
            Dim current = TelegramSettings.LoadFrom(settings)
            If txtToken.Text.Trim() <> "" Then current.Token = txtToken.Text.Trim()
            Using w As New TelegramWizard(current)
                If w.ShowDialog(Me) = DialogResult.OK AndAlso w.Result IsNot Nothing Then
                    If Setting("tg_mode") = "ha" Then AddFeed(T("ev_tg_mode_app"), True)
                    settings("tg_mode") = "app"
                    txtToken.Text = w.Result.Token
                    txtChats.Text = w.Result.ChatListText()
                    chkTg.Checked = True
                    btnTgSave.PerformClick()            ' saves, applies and starts the bot
                    Return
                End If
            End Using
            ' cancelled: back as it was
            Dim s = TelegramSettings.LoadFrom(settings)
            If Setting("tg_mode") <> "ha" Then bot.ApplySettings(s)
            If s.Enabled AndAlso s.Token <> "" AndAlso Setting("tg_mode") <> "ha" Then bot.Start()
            RefreshStatusViews()
        Finally
            btnTgWizard.Enabled = True
        End Try
    End Sub

    ' The admin secret of the guarded commands (/pianocode, /pianoprofile): made once, kept
    ' encrypted in armonico.ini, handed to the lesson engine and written into Home Assistant's
    ' Telegram automation by the wizard (Linux: MQTT_ADMIN_SECRET / armonico_admin_secret).
    Friend Function AdminSecret() As String
        Dim s = SecretStore.Unprotect(Setting("admin_secret"))
        If s = "" Then
            s = RandomNumberGenerator.GetHexString(32, True)
            settings("admin_secret") = SecretStore.Protect(s)
            SaveSettings()
        End If
        Return s
    End Function

    ' Who gets an answer that comes later (a shortcut learned): Home Assistant through
    ' piano/shortcut/reply when it runs the bot, the app's own bot otherwise.
    Private Function RepliesThroughHa() As Boolean
        Return Setting("tg_mode") = "ha"
    End Function

    ' ---------------------------------------------------------------- piano/shortcut/cmd

    ' "action|chat_id|args" from Home Assistant's Telegram automation. The app's own command code
    ' (TelegramBot.RunCommand) answers, and the answer goes back on piano/shortcut/reply, which the
    ' package's forward automation sends to the chat.
    Private Sub mqtt_ShortcutCommand(payload As String)
        Dim parts = payload.Split("|"c, 3)
        If parts.Length < 2 Then Return
        Dim action = parts(0).Trim().ToLowerInvariant()
        Dim chatText = parts(1).Trim()
        Dim args = If(parts.Length > 2, parts(2), "")
        Dim chat As Long
        Long.TryParse(chatText, chat)
        If action = "run" Then
            ActionsShortcutRun(chatText, args.Trim())     ' a shortcut by name: the shortcut actions answer it
            Return
        End If
        Post(Async Sub()
                        Dim answer As String
                        If action = "reset" Then
                            ' the first answer now, the result when the recovery ends
                            answer = StartReset(chatText, Sub(text) Reply(chatText, text))
                        Else
                            Dim command = ShortcutAction(action)
                            If command = "" Then Return
                            ' RunCommand calls back into the window with Invoke, so it runs off this thread
                            answer = Await Task.Run(Function() bot.RunCommand(command, args, chat))
                        End If
                        Reply(chatText, answer)
                    End Sub)
    End Sub

    ' ---------------------------------------------------------------- /pianoreset

    ' Telegram's /pianoreset through the app's own bot (called from the bot's thread).
    Public Function RequestReset(chatId As Long) As String Implements IPianoMaintenance.RequestReset
        Return OnUi(Function() StartReset(chatId.ToString(),
                                          Sub(text)
                                              Dim unused = bot.SendMessageAsync(chatId, text)
                                          End Sub))
    End Function

    ' The full recovery on Windows: StuckGuard's silent step (close the port, reopen it, send the
    ' unstick messages). A request from far away never brings up a UAC prompt, because nobody may
    ' be at the PC to answer it. Returns the first answer; answerLater gets the result.
    ' On the window's thread.
    Private Function StartReset(chat As String, answerLater As Action(Of String)) As String
        If stuck Is Nothing OrElse resetRunning Then Return Lang.ForChat(T("reset_r_busy"))
        AppLog.Write("🔄 Full reset requested from chat " & chat)
        resetRunning = True
        Dim unused = RunResetAsync(answerLater)
        Return Lang.ForChat(T("reset_r_started"))
    End Function

    Private Async Function RunResetAsync(answerLater As Action(Of String)) As Task
        Try
            Await Task.Delay(300)          ' the first answer goes out before the result
            If Not Await stuck.RequestResetAsync(DateTime.Now) Then
                answerLater(Lang.ForChat(T("reset_r_busy")))       ' the watchdog's own recovery runs
                Return
            End If
            answerLater(Lang.ForChat(T(If(piano.IsConnected, "reset_r_done", "reset_r_failed"))))
        Catch ex As Exception
            AppLog.Write("Reset failed: " & ex.Message)
            answerLater(Lang.ForChat(T("reset_r_failed")))
        Finally
            resetRunning = False
        End Try
    End Function

    ' ---------------------------------------------------------------- the live log

    Private Sub LiveLogBuild()
        liveLog.PublishLine = Sub(line) mqtt.PublishLog(line)
        liveLog.SendChat = Sub(id, text)
                               Dim unused = bot.SendMessageAsync(id, text)
                           End Sub
        liveLog.MoreLines = Function(n) T("livelog_more", n)
        AddHandler AppLog.Written, AddressOf liveLog.AddAppLog
        AddHandler mqtt.Publishing, AddressOf LiveLogPublished
        AddHandler mqtt.LogControl, AddressOf mqtt_LogControl
        AddHandler FormClosed, Sub()
                                   RemoveHandler AppLog.Written, AddressOf liveLog.AddAppLog
                                   liveLog.Dispose()
                               End Sub
    End Sub

    Private Sub LiveLogPublished(topic As String, payload As String, retain As Boolean)
        liveLog.AddPublished(topic, payload)
    End Sub

    ' piano/log/control from Home Assistant (its /showlog and /stoplog when it runs the bot,
    ' or any MQTT client). The chat, if the app's own bot set one, is kept, as Linux keeps
    ' input_text.piano_log_chat_id.
    Private Sub mqtt_LogControl(isOn As Boolean)
        If isOn Then liveLog.Start() Else liveLog.Stop()
    End Sub

    ' /showlog and /stoplog through the app's own bot (called from the bot's thread).
    Public Function SetLiveLog(chatId As Long, isOn As Boolean) As String Implements IPianoMaintenance.SetLiveLog
        If isOn Then
            liveLog.ChatId = chatId
            liveLog.Start()
            Return Lang.ForChat(T("livelog_r_on"))
        End If
        liveLog.ChatId = 0
        liveLog.Stop()
        Return Lang.ForChat(T("livelog_r_off"))
    End Function

    Private Shared Function ShortcutAction(action As String) As String
        Select Case action
            Case "list" : Return "/seqlist"
            Case "add" : Return "/seqadd"
            Case "del" : Return "/seqdel"
            Case "learn" : Return "/seqlearn"
            Case "cancel" : Return "/seqcancel"
            Case "songs" : Return "/pianosongs"
            Case "play" : Return "/pianoplay"
            Case "help" : Return "/help"          ' /help and /start through Home Assistant: the same answer as Armonico's own bot
            Case Else : Return ""
        End Select
    End Function

    Private Sub Reply(chatId As String, text As String)
        If String.IsNullOrEmpty(text) Then Return
        mqtt.PublishRaw(Topics.Root & "/shortcut/reply", chatId & "|" & text, False)
    End Sub

    Private Sub bot_Conflict()
        Post(Sub()
                        AddFeed(T("ev_tg_conflict"), True)
                        If Not stuckConflictShown Then
                            stuckConflictShown = True
                            ShowNotice("conflict", "Armonico", T("ev_tg_conflict"))
                        End If
                    End Sub)
    End Sub

    ' ---------------------------------------------------------------- Telegram's automatic messages

    ' What Linux sends by itself (keyboard stuck / back) is on by default; the rest is off until chosen.
    Private Sub NotifyChoiceChanged(sender As Object, e As EventArgs)
        If building Then Return
        settings("tg_notify_alerts") = If(chkNotifyAlerts.Checked, "1", "0")
        settings("tg_notify_lesson") = If(chkNotifyLesson.Checked, "1", "0")
        settings("tg_notify_keyboard") = If(chkNotifyKeyboard.Checked, "1", "0")
        settings("tg_notify_weekly") = If(chkNotifyWeekly.Checked, "1", "0")
        SaveSettings()
    End Sub

    ' A message in the app's language: Hebrew starts with a right-to-left mark and ends with its emoji.
    ' To every allowed chat: through the app's bot, or through Home Assistant (piano/shortcut/reply,
    ' which the package forwards to that chat) when Home Assistant runs the bot.
    Private Sub SendNotice(text As String)
        For Each id In TelegramSettings.LoadFrom(settings).AllowedChats
            If RepliesThroughHa() Then
                Reply(id.ToString(), text)
            Else
                Dim unused = bot.SendMessageAsync(id, text)
            End If
        Next
    End Sub

    ' From the watchdog (lost) and ConnectNow (back after a loss).
    Private Sub NotifyKeyboard(back As Boolean, away As TimeSpan?)
        If Not chkNotifyKeyboard.Checked Then Return
        If back Then
            SendNotice(Lang.ForChat(T("tg_kb_back", DurationText(If(away, TimeSpan.Zero)))))
        Else
            SendNotice(Lang.ForChat(T("tg_kb_lost")))
        End If
    End Sub

    ' "2 minutes and 5 seconds" in the window's language (MqttLink.DescribeDowntime stays English for MQTT)
    Private Shared Function DurationText(length As TimeSpan) As String
        Dim secs = Math.Max(0, CInt(Math.Floor(length.TotalSeconds)))
        Dim min = secs \ 60, sec = secs Mod 60
        Dim sw = If(sec = 1, T("dur_1s"), T("dur_s", sec))
        If min = 0 Then Return sw
        Dim mw = If(min = 1, T("dur_1m"), T("dur_m", min))
        Return If(sec = 0, mw, T("dur_join", mw, sw))
    End Function

    ' The lesson summary: the song, how long, and the last full run's score from the engine.
    Private Sub NotifyLessonChanged(active As Boolean, song As String)
        Post(Async Sub()
                        If active Then
                            notifyLessonSong = song
                            notifyLessonStart = DateTime.Now
                            Return
                        End If
                        If Not notifyLessonStart.HasValue Then Return
                        Dim minutes = Math.Max(1, CInt(Math.Round((DateTime.Now - notifyLessonStart.Value).TotalMinutes)))
                        Dim name = SongTitles.Title(notifyLessonSong)
                        notifyLessonStart = Nothing
                        If Not chkNotifyLesson.Checked Then Return
                        Dim stats = Await LessonStatsAsync()
                        Dim score = If(stats IsNot Nothing, HaClient.Num(stats, "last_score"), -1)
                        Dim hasScore = stats IsNot Nothing AndAlso TryCast(stats("last_score"), System.Text.Json.Nodes.JsonValue) IsNot Nothing
                        SendNotice(Lang.ForChat(T("tg_lesson_done", name, minutes) & If(hasScore, vbLf & T("tg_lesson_score", score), "")))
                    End Sub)
    End Sub

    ' The engine's numbers (/api/overview "stats"), or Nothing when it does not run.
    Private Async Function LessonStatsAsync() As Task(Of System.Text.Json.Nodes.JsonNode)
        If lessons.State <> LessonEngineState.Running Then Return Nothing
        Try
            Return System.Text.Json.Nodes.JsonNode.Parse(Await http.GetStringAsync(lessons.Url.TrimEnd("/"c) & "/api/overview"))?("stats")
        Catch
            Return Nothing
        End Try
    End Function

    ' Saturday evening (the end of the Israeli week), once a week, when the engine has the numbers.
    Private weeklyBusy As Boolean
    Private Async Sub WeeklyCheck()
        If weeklyBusy OrElse Not chkNotifyWeekly.Checked Then Return
        Dim now = DateTime.Now
        If now.DayOfWeek <> DayOfWeek.Saturday OrElse now.Hour < 20 Then Return
        Dim key = now.ToString("yyyy-MM-dd")
        If Setting("tg_notify_weekly_last") = key Then Return
        weeklyBusy = True
        Try
            Dim st = Await LessonStatsAsync()
            If st Is Nothing Then Return            ' tried again on the next tick
            settings("tg_notify_weekly_last") = key
            SaveSettings()
            SendNotice(Lang.ForChat(T("tg_weekly", HaClient.Num(st, "week_minutes"), HaClient.Num(st, "week_pieces"), HaClient.Num(st, "streak"))))
        Finally
            weeklyBusy = False
        End Try
    End Sub

    ' ---------------------------------------------------------------- the stuck keyboard (hooks in OnLoad, ConnectNow, the watchdog)

    Private Sub IntegrationsStart()
        building = True
        chkLanBroker.Checked = Setting("lan_broker_on") = "1"
        chkNotifyAlerts.Checked = Setting("tg_notify_alerts") <> "0"      ' the Linux default: on
        chkNotifyLesson.Checked = Setting("tg_notify_lesson") = "1"
        chkNotifyKeyboard.Checked = Setting("tg_notify_keyboard") = "1"
        chkNotifyWeekly.Checked = Setting("tg_notify_weekly") = "1"
        building = False
        If chkLanBroker.Checked Then
            Dim unused = StartLanBrokerAsync()
        End If
        StuckStart()
    End Sub

    ' ---------------------------------------------------------------- the built-in broker for the home network

    Private Async Function StartLanBrokerAsync() As Task(Of String)
        lanBroker.Username = "armonico"
        Dim pass = SecretStore.Unprotect(Setting("lan_broker_pass"))
        If pass = "" Then
            pass = LanBroker.NewPassword()
            settings("lan_broker_pass") = SecretStore.Protect(pass)
            SaveSettings()
        End If
        lanBroker.Password = pass
        Try
            Await lanBroker.StartAsync()
            Return ""
        Catch ex As Exception
            AddFeed(T("ev_lan_broker_failed"), True)
            Return ex.Message
        End Try
    End Function

    ' For the Home Assistant wizard: the broker running, its firewall rule (one UAC prompt, the
    ' Private profile only), and how Home Assistant reaches it.
    Private Async Function EnsureLanBrokerAsync() As Task(Of HaBrokerResult)
        Dim problem = Await StartLanBrokerAsync()
        If problem <> "" Then Return New HaBrokerResult With {.Reason = problem}
        settings("lan_broker_on") = "1"
        SaveSettings()
        building = True
        chkLanBroker.Checked = True
        building = False
        Dim r As New HaBrokerResult With {.Host = LanBroker.LanAddress(), .Port = lanBroker.Port, .User = lanBroker.Username, .Pass = lanBroker.Password, .Ok = True}
        If Not Await Task.Run(Function() FirewallRule.Exists()) Then
            Dim outcome = Await FirewallRule.AddElevatedAsync(lanBroker.Port)
            If outcome <> ElevationOutcome.Done Then r.Note = T("lan_firewall_missing", "netsh " & FirewallRule.AddArguments(lanBroker.Port))
        End If
        Return r
    End Function

    Private Async Sub chkLanBroker_CheckedChanged(sender As Object, e As EventArgs) Handles chkLanBroker.CheckedChanged
        If building Then Return
        If chkLanBroker.Checked Then
            Dim r = Await EnsureLanBrokerAsync()
            AddFeed(If(r.Ok, T("ev_lan_broker_on", r.Host), T("ev_lan_broker_failed")), Not r.Ok)
            If r.Note <> "" Then AddFeed(r.Note, True)
        Else
            settings("lan_broker_on") = "0"
            SaveSettings()
            Await lanBroker.StopAsync()
            AddFeed(T("ev_lan_broker_off"))
        End If
    End Sub

    Private Sub StuckStart()
        stuck = New StuckGuard(Me) With {.AutoElevate = Setting("stuck_auto_uac") <> "0"}
        Dim t As DateTime
        If DateTime.TryParse(Setting("stuck_last_uac"), Globalization.CultureInfo.InvariantCulture, Globalization.DateTimeStyles.RoundtripKind, t) Then stuck.LastElevation = t
        If DateTime.TryParse(Setting("stuck_declined_until"), Globalization.CultureInfo.InvariantCulture, Globalization.DateTimeStyles.RoundtripKind, t) Then stuck.DeclinedUntil = t
        building = True
        chkAutoUac.Checked = stuck.AutoElevate
        building = False
        If PnpDevice.MidiServicesPresent() Then
            StuckLog("Windows MIDI Services is active (midisrv, wdmaud2.drv): MIDI ports are multi-client here")
        End If
    End Sub

    Private Sub chkAutoUac_CheckedChanged(sender As Object, e As EventArgs) Handles chkAutoUac.CheckedChanged
        If building OrElse stuck Is Nothing Then Return
        stuck.AutoElevate = chkAutoUac.Checked
        settings("stuck_auto_uac") = If(chkAutoUac.Checked, "1", "0")
        SaveSettings()
    End Sub

    Private stuckTicking As Boolean
    Private lastPnpCheck As DateTime
    Private lastPnpPresent As Boolean?

    ' Once a second, from the watchdog.
    Private Async Sub StuckTick()
        WeeklyCheck()
        If stuck Is Nothing OrElse stuckTicking Then Return
        stuckTicking = True
        Try
            Dim inName = Setting("input")
            Dim listed = inName <> "" AndAlso PianoLink.InputNames().Contains(inName)
            ' SetupAPI only when the port is missing, and at most every 3 seconds
            If listed Then
                lastPnpPresent = Nothing
            ElseIf DateTime.Now - lastPnpCheck > TimeSpan.FromSeconds(3) Then
                lastPnpCheck = DateTime.Now
                lastPnpPresent = Await Task.Run(Function() CType(PnpDevice.FindForMidiName(inName) IsNot Nothing, Boolean?))
            End If
            Dim before = (stuck.LastElevation, stuck.DeclinedUntil)
            Await stuck.TickAsync(DateTime.Now, New StuckSnapshot With {
                .Wanted = wantConnected, .Connected = piano.IsConnected, .Listed = listed, .PnpPresent = lastPnpPresent,
                .Silent = piano.IsSilent(TimeSpan.FromSeconds(3)), .Busy = piano.LastOpenBusy})
            If Not Nullable.Equals(before.LastElevation, stuck.LastElevation) OrElse Not Nullable.Equals(before.DeclinedUntil, stuck.DeclinedUntil) Then
                settings("stuck_last_uac") = If(stuck.LastElevation?.ToString("o"), "")
                settings("stuck_declined_until") = If(stuck.DeclinedUntil?.ToString("o"), "")
                SaveSettings()
            End If
        Finally
            stuckTicking = False
        End Try
    End Sub

    Private Async Function SilentRecoveryAsync() As Task(Of Boolean) Implements IStuckActions.SilentRecoveryAsync
        Dim inName = Setting("input"), outName = Setting("output")
        If player.IsPlaying Then StopPlayback("Reset: keyboard stuck")
        piano.Disconnect()
        lessons.SetKeyboardStatus(PianoStatus.Disconnected)   ' a running lesson stops while the port is closed
        Await Task.Delay(800)           ' the driver lets go of the port
        FillDevices()
        If PianoLink.InputNames().Contains(inName) Then
            ConnectNow(inName, If(PianoLink.OutputNames().Contains(outName), outName, MatchingOutput(inName)))
        End If
        If piano.IsConnected Then SendUnstick()
        Return piano.IsConnected
    End Function

    ' piano_unstick.sh: close an open SysEx, GM System On, then on all 16 channels reset the
    ' controllers, volume 100, full expression, sustain off and all notes off.
    Private Sub SendUnstick()
        piano.SendBytes({&HF7})
        piano.SendBytes({&HF0, &H7E, &H7F, &H9, &H1, &HF7})
        For ch = 0 To 15
            For Each cc In {(121, 0), (7, 100), (11, 127), (64, 0), (123, 0)}
                piano.Send((&HB0 Or ch) Or (cc.Item1 << 8) Or (cc.Item2 << 16))
            Next
        Next
    End Sub

    Private Async Function RestartDeviceElevatedAsync() As Task(Of ElevationOutcome) Implements IStuckActions.RestartDeviceElevatedAsync
        Dim inName = Setting("input")
        Dim match = Await Task.Run(Function() PnpDevice.FindForMidiName(inName))
        If match Is Nothing Then
            StuckLog("Keyboard: no Plug and Play device matches """ & inName & """")
            Return ElevationOutcome.NoDevice
        End If
        StuckLog($"Keyboard: {PnpDevice.PnpUtilPath()} {PnpDevice.RestartArguments(match.RestartId)}  (matched {match.Name}, {match.InstanceId})")
        AddFeed(T("ev_stuck_uac"), True)
        piano.Disconnect()
        Dim outcome = Await PnpDevice.RestartElevatedAsync(match.RestartId)
        FillDevices()
        Return outcome
    End Function

    Private Sub PublishStuckStatus(status As PianoStatus) Implements IStuckActions.PublishStatus
        mqtt.PublishStatus(status)
        If status = PianoStatus.Resetting Then AddFeed(T("ev_stuck_recovering"))
    End Sub

    Private Sub PublishStuckAlert(text As String) Implements IStuckActions.PublishAlert
        mqtt.PublishAlert(text)
        If text.StartsWith("The keyboard is back") Then AddFeed(T("ev_stuck_back"), True)
        ' Home Assistant forwards piano/alert to Telegram itself (piano_alert_forward); the app's own
        ' bot does it here, unless the user turned these messages off
        If Not RepliesThroughHa() AndAlso chkNotifyAlerts.Checked Then
            ' the MQTT alert stays English, as on Linux; the chat gets it in the window's language
            Dim back = text.StartsWith("The keyboard is back")
            Dim tries = System.Text.RegularExpressions.Regex.Match(text, "after (\d+) tries")
            SendNotice(Lang.ForChat(If(back, T("tg_stuck_back"), If(tries.Success, T("tg_stuck", tries.Groups(1).Value), T("tg_stuck_short")))))
        End If
    End Sub

    Private Sub ShowPortBusy() Implements IStuckActions.ShowPortBusy
        AddFeed(T("ev_port_busy"), True)
        ShellNotify(T("ev_port_busy"), NotifyKind.Keyboard)
    End Sub

    Private Sub ShowStuckMessage(reason As StuckReason) Implements IStuckActions.ShowStuckMessage
        AddFeed(T("ev_stuck_power"), True)
        ShowNotice("stuck", T("stuck_title"), T("stuck_power"))
        RefreshStatusViews()
    End Sub

    Private Sub StuckLog(text As String) Implements IStuckActions.Log
        Try
            If File.Exists(keyboardLog) AndAlso New FileInfo(keyboardLog).Length > 512 * 1024 Then File.Delete(keyboardLog)
            File.AppendAllText(keyboardLog, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") & "  " & text & Environment.NewLine)
        Catch
        End Try
    End Sub

End Class
