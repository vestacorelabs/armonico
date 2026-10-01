Imports System.IO
Imports System.Threading
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang
Imports Microsoft.Win32

' The Windows side of the window: dark mode, the tray menu, the Jump List and
' commands from a second start, notifications, what X does, the "connect your
' keyboard" screen with automatic device choice, the alarm and sleep, and the
' diagnostics file. Hooked into MainForm.vb at a few marked places (">>> shell").
Partial Public Class MainForm

    ' ---------- state ----------
    Private shellBuilt As Boolean
    Private ReadOnly shellCts As New CancellationTokenSource()
    Private WithEvents tmrShell As New System.Windows.Forms.Timer With {.Interval = 1000}
    Private shellMinute As String = ""
    Private shellShortcutsMuted As Boolean
    Private shellUserDisconnected As Boolean
    Private shellConnectSkipped As Boolean
    Private shellFailedPick As String = ""
    Private shellFailedAt As DateTime
    Private shellLastResume As DateTime?
    Private shellAlarmPendingSong As String = ""
    Private shellAlarmWaitUntil As DateTime?
    Private shellFallback As AlarmComputerPlayer
    Private shellSettingHook As SettingChangeHook

    ' ---------- controls ----------
    Private WithEvents shellConnect As ConnectView
    ' Settings page: "Appearance and behavior" and "Notifications and reminders"
    Private ReadOnly shellCard As New CardPanel(), shellNotifyCard As New CardPanel()
    ' Alarm page: "Alarm options" beside the alarm card
    Private ReadOnly shellAlarmCard As New CardPanel()
    Private ReadOnly shellLblTheme As New FitLabel(), shellLblClose As New FitLabel(), shellLblPower As New FitLabel()
    Private ReadOnly shellLblPowerHint As New FitLabel(), shellLblDiag As New FitLabel(), shellLblDiagResult As New FitLabel()
    Private WithEvents shellCboTheme As New BrandCombo()
    Private WithEvents shellCboClose As New BrandCombo()
    Private WithEvents shellCboPower As New BrandCombo()
    Private WithEvents shellLnkPower As New LinkLabel()
    Private WithEvents shellBtnDiag As New BrandButton()
    Private ReadOnly shellLblStart As New FitLabel(), shellLblBackup As New FitLabel()
    Private WithEvents shellCboStart As New BrandCombo()
    Private WithEvents shellBtnBackup As New BrandButton(), shellBtnRestore As New BrandButton()
    Private ReadOnly shellLblTextSize As New FitLabel(), shellLblSndDev As New FitLabel(), shellLblSongMode As New FitLabel()
    Private WithEvents shellCboTextSize As New BrandCombo()
    Private WithEvents shellCboSndDev As New BrandCombo()
    Private WithEvents shellCboSongMode As New BrandCombo()
    Private ReadOnly shellSndDevIds As New List(Of String)
    ' practice reminder and notification kinds
    Private WithEvents shellChkPractice As New BrandCheck()
    Private WithEvents shellDtpPractice As New TimeBox()
    Private WithEvents shellChkPracticeToast As New BrandCheck(), shellChkPracticeTg As New BrandCheck()
    Private ReadOnly shellLblPracticeHint As New FitLabel(), shellLblNotifyHead As New FitLabel()
    Private ReadOnly shellNotifyChecks As New Dictionary(Of NotifyKind, CheckBox)

    ' notify_* keys and their defaults (all on except songs started from elsewhere)
    Private Shared ReadOnly ShellNotifyKeys As (Kind As NotifyKind, Key As String, Text As String, Def As Boolean)() = {
        (NotifyKind.Alarm, "notify_alarm", "nt_alarm", True),
        (NotifyKind.Keyboard, "notify_keyboard", "nt_keyboard", True),
        (NotifyKind.Update, "notify_update", "nt_update", True),
        (NotifyKind.Practice, "notify_practice", "nt_practice", True),
        (NotifyKind.RemoteSong, "notify_remote_song", "nt_remote", False),
        (NotifyKind.LessonFinished, "notify_lesson", "nt_lesson", True),
        (NotifyKind.Errors, "notify_errors", "nt_errors", True)}

    ' =====================================================================
    ' Building (called from ApplyTexts, so also after a language change)
    ' =====================================================================

    Private Sub ShellEnsureBuilt()
        If shellBuilt Then Return
        shellBuilt = True
        Brand.ThemeSetting = Brand.ParseMode(Setting("ui_theme"))
        AddHandler Brand.ThemeChanged, AddressOf ShellThemeChanged
        Brand.TextSize = Brand.ParseTextSize(Setting("ui_textsize"))
        shellShortcutsMuted = Setting("shortcuts_muted") = "1"
        Notifier.Tray = trayIcon
        Notifier.IsEnabled = AddressOf ShellNotifyEnabled
        AddHandler Notifier.ActionRequested, Sub(cmd) If IsHandleCreated Then Post(Sub() ShellCommand(cmd))

        ' the connect screen covers the home page while there is no keyboard
        shellConnect = New ConnectView With {.Dock = DockStyle.Fill, .Visible = False}
        pages(0).Controls.Add(shellConnect)
        shellConnect.BringToFront()

        ' settings page: two cards under the others; the page scrolls
        shellCard.Controls.AddRange({shellLblTheme, shellCboTheme, shellLblTextSize, shellCboTextSize, shellLblClose, shellCboClose,
                                     shellLblStart, shellCboStart, shellLblSndDev, shellCboSndDev, shellLblBackup, shellBtnBackup, shellBtnRestore,
                                     shellLblDiag, shellBtnDiag, shellLblDiagResult})
        shellNotifyCard.Controls.AddRange({shellChkPractice, shellDtpPractice, shellChkPracticeToast, shellChkPracticeTg, shellLblPracticeHint, shellLblNotifyHead})
        For Each n In ShellNotifyKeys
            Dim c As New BrandCheck With {.Tag = n.Key}
            shellNotifyChecks(n.Kind) = c
            shellNotifyCard.Controls.Add(c)
            AddHandler c.CheckedChanged, AddressOf ShellNotifyCheckChanged
        Next
        ' alarm page: the song choice and what happens when the computer sleeps
        shellAlarmCard.Controls.AddRange({shellLblSongMode, shellCboSongMode, shellLblPower, shellCboPower, shellLblPowerHint, shellLnkPower})

        For Each l In {shellLblTheme, shellLblClose, shellLblPower, shellLblDiag, shellLblStart, shellLblBackup, shellLblTextSize, shellLblSndDev, shellLblSongMode, shellLblNotifyHead}
            l.BackColor = CardFill : l.ForeColor = Ink : l.TextAlign = ContentAlignment.MiddleLeft
            l.Fit = False                          ' the columns are as wide as their longest label
        Next
        For Each l In {shellLblPowerHint, shellLblDiagResult, shellLblPracticeHint}
            l.BackColor = CardFill : l.ForeColor = InkSoft
        Next
        For Each c In shellNotifyCard.Controls.OfType(Of CheckBox)()
            c.BackColor = CardFill : c.ForeColor = Ink
        Next
        shellLnkPower.BackColor = CardFill
        shellLnkPower.LinkColor = LinkInk : shellLnkPower.ActiveLinkColor = Ink : shellLnkPower.VisitedLinkColor = LinkInk
        shellLnkPower.LinkBehavior = LinkBehavior.HoverUnderline
        pages(5).AutoScroll = True
        pages(4).AutoScroll = True              ' the Smart home page scrolls in a low window instead of cutting its cards
        pages(5).Controls.AddRange({shellCard, shellNotifyCard})
        pages(2).Controls.Add(shellAlarmCard)
        ' painted cards leave traces when a page scrolls: a full repaint after each move
        For Each pg In {pages(2), pages(5)}
            Dim target = pg
            AddHandler target.Scroll, Sub() target.Invalidate(True)
        Next
        AddHandler cardKeyboard.LocationChanged, Sub() pages(5).Invalidate(True)
        AddHandler cardAlarm.LocationChanged, Sub() pages(2).Invalidate(True)
        AddHandler cardScreenKb.Resize, Sub() ShellLayoutCard()
        ' A scrolling page moves its cards one by one: laying out in the middle of that would
        ' place a card that is moved again right after. So a move is followed once it is over.
        AddHandler cardScreenKb.Move, Sub() ShellLayoutSoon()
        AddHandler cardAlarm.Resize, Sub() ShellLayoutCard()
        AddHandler cardAlarm.Move, Sub() ShellLayoutSoon()
        AddHandler Resize, Sub()
                               If pages.Count > 5 Then pages(5).AutoScrollPosition = Point.Empty : pages(2).AutoScrollPosition = Point.Empty
                           End Sub

        ' the device choice: "Automatic" in the Keys from / Sound to lists
        AddHandler cboIn.SelectedIndexChanged, AddressOf ShellInputPicked
        AddHandler btnConnect.Click, Sub() shellUserDisconnected = Not piano.IsConnected
        ' the alarm's wake timer follows every change of the alarm
        AddHandler chkAlarm.CheckedChanged, Sub() If Not building Then ShellApplyPower()     ' not while the saved values are put in place
        AddHandler dtpAlarm.ValueChanged, Sub() If Not building Then ShellApplyPower()
        AddHandler SystemEvents.PowerModeChanged, AddressOf ShellPowerModeChanged
        ShellExtrasBuilt()
        ' the window (and the cards above) were built with the light colors before the theme was known
        If Brand.Dark Then Brand.Recolor(Me, Brand.LightPalette, Brand.DarkPalette)
    End Sub

    Private Sub ShellApplyTexts()
        ShellEnsureBuilt()
        Dim he = Lang.Hebrew
        For Each c In {shellCard, shellNotifyCard, shellAlarmCard} : c.Rtl = he : Next
        shellCard.Title = T("shell_card") : shellNotifyCard.Title = T("notify_card") : shellAlarmCard.Title = T("alarm_opts")
        shellLblTheme.Text = T("set_theme") : shellLblClose.Text = T("set_close") : shellLblPower.Text = T("set_power")
        shellLblDiag.Text = T("set_diag") : shellBtnDiag.Text = T("diag_btn")
        shellLblStart.Text = T("set_start") : shellLblBackup.Text = T("set_backup")
        shellBtnBackup.Text = T("backup_btn") : shellBtnRestore.Text = T("restore_btn")
        shellLblPowerHint.Text = T("power_hint") : shellLnkPower.Text = T("power_link")
        shellLblTextSize.Text = T("set_textsize") : shellLblSndDev.Text = T("set_snddev") : shellLblSongMode.Text = T("alarm_songmode")
        shellChkPractice.Text = T("practice_on") : shellChkPracticeToast.Text = T("practice_toast") : shellChkPracticeTg.Text = T("practice_tg")
        shellLblPracticeHint.Text = T("practice_hint") : shellLblNotifyHead.Text = T("notify_head")
        For Each n In ShellNotifyKeys : shellNotifyChecks(n.Kind).Text = T(n.Text) : Next
        For Each l In {shellLblTheme, shellLblClose, shellLblPower, shellLblDiag, shellLblStart, shellLblBackup, shellLblTextSize, shellLblSndDev, shellLblSongMode, shellLblNotifyHead}
            l.TextAlign = If(he, ContentAlignment.MiddleRight, ContentAlignment.MiddleLeft)
        Next
        For Each l In {shellLblPowerHint, shellLblDiagResult, shellLblPracticeHint}
            l.TextAlign = If(he, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        Next
        shellLnkPower.TextAlign = If(he, ContentAlignment.MiddleRight, ContentAlignment.MiddleLeft)

        Dim keep = building
        building = True
        Fill(shellCboTheme, {T("theme_follow"), T("theme_light"), T("theme_dark")}, CInt(Brand.ThemeSetting))
        Fill(shellCboTextSize, {T("ts_normal"), T("ts_large"), T("ts_xlarge")}, CInt(Brand.TextSize))
        Fill(shellCboClose, {T("close_ask"), T("close_keep"), T("close_quit")}, Math.Max(0, Array.IndexOf({"ask", "tray", "exit"}, ShellCloseAction())))
        Fill(shellCboStart, {T("start_tray"), T("start_window")}, If(Setting("start_mode").Equals("window", StringComparison.OrdinalIgnoreCase), 1, 0))
        Fill(shellCboPower, {T("power_wake"), T("power_awake"), T("power_both"), T("power_off")}, CInt(PowerAlarm.Parse(Setting("alarm_power"))))
        Fill(shellCboSongMode, {T("songmode_fixed"), T("songmode_random"), T("songmode_today")}, Math.Max(0, Array.IndexOf({"fixed", "random", "today"}, Setting("alarm_song_mode").ToLowerInvariant())))
        ShellFillSoundDevices()
        shellChkPractice.Checked = Setting("practice_on") = "1"
        shellChkPracticeToast.Checked = Setting("practice_toast") <> "0"
        shellChkPracticeTg.Checked = Setting("practice_telegram") = "1"
        Dim pt As DateTime
        shellDtpPractice.Value = If(DateTime.TryParse(Setting("practice_time"), pt), DateTime.Today.Add(pt.TimeOfDay), DateTime.Today.AddHours(18))
        For Each n In ShellNotifyKeys : shellNotifyChecks(n.Kind).Checked = ShellNotifyEnabled(n.Kind) : Next
        ' "Automatic" follows the language too
        If cboIn.Items.Count > 0 AndAlso Not PianoLink.InputNames().Contains(cboIn.Items(0).ToString()) Then cboIn.Items(0) = T("dev_auto")
        If cboOut.Items.Count > 0 AndAlso Not PianoLink.OutputNames().Contains(cboOut.Items(0).ToString()) Then cboOut.Items(0) = T("dev_auto")
        building = keep

        shellConnect.Rtl = he
        shellConnect.Title = T("connect_title")
        shellConnect.Steps = {T("connect_s1"), T("connect_s2"), T("connect_s3")}
        shellConnect.DevicesTitle = T("connect_devices")
        shellConnect.NoDevicesText = T("connect_none")
        shellConnect.RetryText = T("connect_retry")
        shellConnect.SkipText = T("connect_skip")
        shellConnect.Invalidate()

        ShellBuildTrayMenu()
        ShellApplyTooltips()
        If IsHandleCreated Then JumpList.Update()
    End Sub

    Private Shared Sub Fill(box As ComboBox, items As String(), index As Integer)
        box.Items.Clear()
        box.Items.AddRange(items)
        box.SelectedIndex = Math.Max(0, Math.Min(items.Length - 1, index))
    End Sub

    ' Settings: under the on-screen keyboard card, the same width, two columns
    ' each. Alarm page: beside the alarm card, or under it when there is no room.
    Private shellLayingOut As Boolean

    Private shellLayoutQueued As Boolean

    Private Sub ShellLayoutSoon()
        If shellLayoutQueued OrElse Not IsHandleCreated Then Return
        ' a page that is gliding moves its cards together; nothing to lay out until it rests
        For Each pg In {pages(2), pages(5)}
            Dim sp = TryCast(pg, SmoothScrollPanel)
            If sp IsNot Nothing AndAlso sp.Scrolling Then Return
        Next
        shellLayoutQueued = True
        Post(Sub()
                        shellLayoutQueued = False
                        ShellLayoutCard()
                    End Sub)
    End Sub

    Private Sub ShellLayoutCard()
        If Not shellBuilt OrElse shellLayingOut Then Return
        shellLayingOut = True
        Try
            ShellLayoutCards()
        Finally
            shellLayingOut = False
        End Try
    End Sub

    Private Sub ShellLayoutCards()
        Dim P = Function(n As Double) Brand.Px(n)
        Dim rowH = P(30) + CInt(P(4) * (Brand.TextScale - 1) * 4)
        Dim gap = rowH + P(12)

        ' larger text: the on-screen keyboard card grows until its hint fits
        Dim needKb = lblPcHint.Top + TextRenderer.MeasureText(lblPcHint.Text, lblPcHint.Font, New Size(lblPcHint.Width - P(8), 2000), TextFormatFlags.WordBreak).Height + P(12) + CardPanel.Inset * 2
        ' the credits sit in this card too (right column), below the volume
        If cardScreenKb.Height < needKb Then
            cardScreenKb.Height = needKb
            lblPcHint.Height = needKb - lblPcHint.Top - CardPanel.Inset * 2
        End If

        ' --- appearance and behavior ---
        Dim y0 = P(56)
        Dim cardH = Math.Max(y0 + gap * 4, y0 + gap * 3 + P(4) + rowH * 2) + P(36)
        shellCard.SetBounds(cardScreenKb.Left, cardScreenKb.Bottom, cardScreenKb.Width, cardH)
        Dim half = shellCard.Width \ 2
        ' the label column is as wide as its longest label (bigger text sizes need more)
        Dim lx = P(30)
        ' one column for both halves of the card, so the fields of the two halves line up
        Dim colW = Math.Min(half \ 2, Math.Max(P(150), ShellTextWidth(shellLblTheme, shellLblTextSize, shellLblClose, shellLblStart, shellLblSndDev, shellLblBackup, shellLblDiag) + P(14)))
        Dim fx = lx + colW
        Dim fw = half - fx - P(20), lw = fx - lx - P(8)
        ShellPut(shellCard, shellLblTheme, lx, y0, lw, rowH) : ShellPut(shellCard, shellCboTheme, fx, y0, fw, rowH)
        ShellPut(shellCard, shellLblTextSize, lx, y0 + gap, lw, rowH) : ShellPut(shellCard, shellCboTextSize, fx, y0 + gap, fw, rowH)
        ShellPut(shellCard, shellLblClose, lx, y0 + gap * 2, lw, rowH) : ShellPut(shellCard, shellCboClose, fx, y0 + gap * 2, fw, rowH)
        ShellPut(shellCard, shellLblStart, lx, y0 + gap * 3, lw, rowH) : ShellPut(shellCard, shellCboStart, fx, y0 + gap * 3, fw, rowH)
        Dim colB = half + P(10)
        Dim blw = colW - P(8)
        Dim bx = colB + blw + P(8), bw = shellCard.Width - bx - P(34)
        ShellPut(shellCard, shellLblSndDev, colB, y0, blw, rowH) : ShellPut(shellCard, shellCboSndDev, bx, y0, bw, rowH)
        Dim bh = Math.Max(P(38), rowH + P(6))
        Dim bw2 = Math.Min((bw - P(10)) \ 2, P(160))
        ShellPut(shellCard, shellLblBackup, colB, y0 + gap, blw, rowH)
        ShellPut(shellCard, shellBtnBackup, bx, y0 + gap - P(4), bw2, bh) : ShellPut(shellCard, shellBtnRestore, bx + bw2 + P(10), y0 + gap - P(4), bw2, bh)
        ShellPut(shellCard, shellLblDiag, colB, y0 + gap * 2 + P(4), blw, rowH) : ShellPut(shellCard, shellBtnDiag, bx, y0 + gap * 2, Math.Min(bw, P(240)), bh)
        ShellPut(shellCard, shellLblDiagResult, colB, y0 + gap * 3 + P(4), shellCard.Width - colB - P(34), rowH * 2)

        ' --- notifications and reminders ---
        Dim nH = Math.Max(y0 + gap * 5, y0 + gap * 3 + rowH * 2) + P(36)
        shellNotifyCard.SetBounds(cardScreenKb.Left, shellCard.Bottom, cardScreenKb.Width, nH)
        ShellPut(shellNotifyCard, shellChkPractice, lx, y0, half - lx - P(130), rowH) : ShellPut(shellNotifyCard, shellDtpPractice, half - P(120), y0, P(96), rowH)
        ShellPut(shellNotifyCard, shellChkPracticeToast, lx + P(22), y0 + gap, half - lx - P(40), rowH)
        ShellPut(shellNotifyCard, shellChkPracticeTg, lx + P(22), y0 + gap * 2, half - lx - P(40), rowH)
        ShellPut(shellNotifyCard, shellLblPracticeHint, lx + P(22), y0 + gap * 3, half - lx - P(40), rowH * 2)
        ShellPut(shellNotifyCard, shellLblNotifyHead, colB, y0, shellCard.Width - colB - P(34), rowH)
        ' two columns of switches when their texts fit, otherwise one
        Dim cw = (shellNotifyCard.Width - colB - P(34)) \ 2
        Dim widest = ShellTextWidth(shellNotifyChecks.Values.ToArray()) + P(26)
        Dim cols = If(widest <= cw, 2, 1)
        If cols = 1 Then cw = shellNotifyCard.Width - colB - P(34)
        Dim i = 0
        For Each n In ShellNotifyKeys
            Dim c = shellNotifyChecks(n.Kind)
            ShellPut(shellNotifyCard, c, colB + (i Mod cols) * cw, y0 + gap * (1 + i \ cols), cw - P(6), rowH)
            i += 1
        Next
        Dim rows = (ShellNotifyKeys.Length + cols - 1) \ cols
        shellNotifyCard.Height = Math.Max(shellNotifyCard.Height, y0 + gap * (1 + rows) + P(24))
        ' the shortcut actions card (ActionsGlue.vb) comes last on the Settings page
        ActionsLayout(cardScreenKb.Left, shellNotifyCard.Bottom, cardScreenKb.Width)
        ' --- about: the credits, last on the page ---
        Dim cw2 = cardScreenKb.Width - P(64)
        Dim creditsH = TextRenderer.MeasureText(lblCredits.Text, lblCredits.Font, New Size(Math.Max(10, cw2 - P(8)), 2000), TextFormatFlags.WordBreak).Height + P(8)
        cardAbout.SetBounds(cardScreenKb.Left, cardActions.Bottom, cardScreenKb.Width, P(56) + creditsH + P(30))
        ShellPut(cardAbout, lblCredits, P(30), P(52), cw2, creditsH)

        ' --- alarm options ---
        Dim pg = pages(2)
        Dim m = P(22)
        Dim aH = P(56) + (rowH + P(4)) * 2 + gap * 2 + rowH * 3 + P(40)
        Dim room = pg.ClientSize.Width - (If(Lang.Hebrew, pg.ClientSize.Width - cardAlarm.Left, cardAlarm.Right)) - m
        Dim aw As Integer, ax As Integer, ay As Integer
        If room >= P(330) Then
            aw = room : ax = If(Lang.Hebrew, cardAlarm.Left - room, cardAlarm.Right) : ay = cardAlarm.Top
            pg.AutoScroll = True
        Else
            aw = cardAlarm.Width : ax = cardAlarm.Left : ay = cardAlarm.Bottom
            pg.AutoScroll = True
        End If
        shellAlarmCard.SetBounds(ax, ay, aw, Math.Max(aH, cardAlarm.Height))
        ' label beside its field, as in the alarm card next to it
        Dim ix = P(30), iw = aw - P(64)
        Dim alw = Math.Min(iw \ 2, If(alarmLabelW > 0, alarmLabelW, Math.Max(P(110), ShellTextWidth(shellLblSongMode, shellLblPower) + P(12))))   ' the alarm card's column
        Dim afx = ix + alw + P(8), afw = iw - alw - P(8)
        Dim yy = P(56)
        ShellPut(shellAlarmCard, shellLblSongMode, ix, yy, alw, rowH) : ShellPut(shellAlarmCard, shellCboSongMode, afx, yy, afw, rowH) : yy += gap
        ShellPut(shellAlarmCard, shellLblPower, ix, yy, alw, rowH) : ShellPut(shellAlarmCard, shellCboPower, afx, yy, afw, rowH) : yy += gap
        Dim hintH = Math.Max(rowH * 2, TextRenderer.MeasureText(shellLblPowerHint.Text, shellLblPowerHint.Font, New Size(iw, 2000), TextFormatFlags.WordBreak).Height + P(8))
        ShellPut(shellAlarmCard, shellLblPowerHint, ix, yy, iw, hintH) : yy += hintH
        ShellPut(shellAlarmCard, shellLnkPower, ix, yy, iw, rowH)
        If shellAlarmCard.Height < yy + rowH + P(30) Then shellAlarmCard.Height = yy + rowH + P(30)
        ' side by side, the two cards end on one line
        If shellAlarmCard.Top = cardAlarm.Top Then
            Dim both = Math.Max(shellAlarmCard.Height, cardAlarm.Height)
            shellAlarmCard.Height = both : cardAlarm.Height = both
        End If
    End Sub

    Private Shared Function ShellTextWidth(ParamArray items As Control()) As Integer
        Dim w = 0
        For Each c In items
            w = Math.Max(w, TextRenderer.MeasureText(c.Text, c.Font).Width)
        Next
        Return w
    End Function

    Private Shared Sub ShellPut(card As Control, c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        Dim pw = card.ClientSize.Width
        c.SetBounds(If(Lang.Hebrew, pw - x - w, x), y, Math.Max(10, w), h)
    End Sub

    ' =====================================================================
    ' Start, first show and end
    ' =====================================================================

    Private Sub Shell_HandleCreated(sender As Object, e As EventArgs) Handles Me.HandleCreated
        Brand.ApplyTitleBar(Me)
        shellSettingHook = New SettingChangeHook(Me, AddressOf ShellWindowsSettingChanged)
    End Sub

    Private Sub Shell_Shown(sender As Object, e As EventArgs) Handles Me.Shown
        AppLog.Write($"Armonico {Application.ProductVersion} started ({Environment.OSVersion.VersionString})")
        Brand.ApplyScrollTheme(pages(5)) : Brand.ApplyScrollTheme(pages(4))
        SingleInstance.Listen(Sub(cmd) Post(Sub() ShellCommand(cmd)), shellCts.Token)
        JumpList.Update()
        ShellApplyPower()
        ShellConnectTick()
        tmrShell.Start()
        ' started from a Jump List task while Armonico was not running yet
        Dim first = SingleInstance.CommandFrom(Environment.GetCommandLineArgs().Skip(1))
        If first <> "show" Then Post(Sub() ShellCommand(first))
        Task.Run(Sub()
                     Try
                         Notifier.EnsureRegistered()     ' the toast name and the armonico: links
                     Catch
                     End Try
                 End Sub)
        ShellExtrasShown()
    End Sub

    Private Sub Shell_FormClosed(sender As Object, e As FormClosedEventArgs) Handles Me.FormClosed
        shellCts.Cancel()
        tmrShell.Stop()
        shellFallback?.StopPlaying()
        PowerAlarm.Shutdown()
        RemoveHandler SystemEvents.PowerModeChanged, AddressOf ShellPowerModeChanged
        AppLog.Write("Armonico closed")
    End Sub

    ' The logs of MQTT, Telegram and the lesson host go to armonico.log
    Private Sub Shell_MqttLog(text As String) Handles mqtt.LogMessage
        AppLog.Write(text)
    End Sub

    Private Sub Shell_BotLog(text As String) Handles bot.Log
        AppLog.Write("Telegram: " & text)
    End Sub

    Private Sub Shell_LessonsLog(text As String) Handles lessons.LogMessage
        If Not text.StartsWith("Engine: ") Then AppLog.Write(text)   ' the engine's own lines are in engine.log
    End Sub

    ' =====================================================================
    ' Commands: Jump List tasks and second starts
    ' =====================================================================

    Private Sub ShellCommand(cmd As String)
        AppLog.Write("Command: " & cmd)
        Select Case cmd
            Case "lesson"
                If lessons.State <> LessonEngineState.Running Then
                    ' a cold start from the Jump List: open the lesson once the engine is up
                    ShowWindow()
                    If lessons.State = LessonEngineState.Unavailable Then Tell(LessonsNotReadyText()) Else shellPendingLesson = DateTime.Now
                    Return
                End If
                lessonCard_OpenWithSong()
            Case "stop"
                StopPlayback("Taskbar")
            Case "diagnostics"
                ShowWindow()
                ShowPage(5)
                shellBtnDiag.PerformClick()
            Case "playlast"
                Dim song = Setting("last_song")
                If song = "" OrElse FindSong(song) Is Nothing Then song = homeSongs.Songs.Select(Function(s) s.Name).FirstOrDefault()
                If String.IsNullOrEmpty(song) Then
                    ShellNotify(T("ev_nolast"))
                    Return
                End If
                PlayRequest(song, "Taskbar", False)        ' a song that does not start says why (Tell)
            Case Else
                ShowWindow()
        End Select
    End Sub

    ' a notification only when the window is not the one in front
    Private Sub ShellNotify(text As String, Optional kind As NotifyKind = NotifyKind.General)
        If Visible AndAlso WindowState <> FormWindowState.Minimized AndAlso Form.ActiveForm Is Me Then Return
        Notifier.Show(kind, "Armonico", text)
    End Sub

    ' =====================================================================
    ' Dark mode
    ' =====================================================================

    Private Sub ShellThemeChanged()
        Brand.ApplyScrollTheme(pages(5)) : Brand.ApplyScrollTheme(pages(4))
        ' the tray menu is built with the colors of its time: built again in the new ones
        trayIcon.ContextMenuStrip?.Dispose()
        ShellBuildTrayMenu()
        For Each c As Control In New Control() {rail, band, kb, shellConnect}
            c?.Invalidate()
        Next
    End Sub

    Private Sub shellCboTheme_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboTheme.SelectedIndexChanged
        If building Then Return
        Dim m = CType(shellCboTheme.SelectedIndex, Brand.ThemeModes)
        settings("ui_theme") = Brand.ModeText(m)
        SaveSettings()
        Brand.ThemeSetting = m
    End Sub

    ' WM_SETTINGCHANGE with "ImmersiveColorSet" is the message Windows sends when
    ' the app mode (light / dark) is switched. SystemEvents usually reports it
    ' too; this listens on the window directly, so it is never missed.
    Private Class SettingChangeHook
        Inherits NativeWindow
        Private Const WM_SETTINGCHANGE As Integer = &H1A

        Private ReadOnly onChange As Action

        Public Sub New(f As Form, changed As Action)
            onChange = changed
            AssignHandle(f.Handle)
            AddHandler f.HandleDestroyed, Sub() ReleaseHandle()
        End Sub

        Protected Overrides Sub WndProc(ByRef m As Message)
            MyBase.WndProc(m)
            If m.Msg = WM_SETTINGCHANGE Then onChange?.Invoke()      ' e.g. Windows' text size
            If m.Msg = WM_SETTINGCHANGE AndAlso m.LParam <> IntPtr.Zero Then
                Try
                    If Runtime.InteropServices.Marshal.PtrToStringUni(m.LParam) = "ImmersiveColorSet" AndAlso Brand.ThemeSetting = Brand.ThemeModes.FollowWindows Then Brand.RefreshTheme()
                Catch
                End Try
            End If
        End Sub
    End Class

    ' =====================================================================
    ' Closing with X
    ' =====================================================================

    Private Function ShellCloseAction() As String
        Dim v = Setting("close_action").ToLowerInvariant()
        Return If(v = "tray" OrElse v = "exit", v, "ask")
    End Function

    ' Tray = hide next to the clock, Exit = really close, Cancel = stay open
    Private Function ShellDecideClose() As CloseDialog.Choices
        Select Case ShellCloseAction()
            Case "tray" : Return CloseDialog.Choices.Tray
            Case "exit" : Return CloseDialog.Choices.Exit
        End Select
        If Not Visible OrElse WindowState = FormWindowState.Minimized Then Return CloseDialog.Choices.Tray
        Using d As New CloseDialog()
            Brand.ApplyTheme(d)
            d.ShowDialog(Me)
            If d.Choice <> CloseDialog.Choices.Cancel AndAlso d.Remember Then
                settings("close_action") = If(d.Choice = CloseDialog.Choices.Tray, "tray", "exit")
                SaveSettings()
                building = True
                shellCboClose.SelectedIndex = If(d.Choice = CloseDialog.Choices.Tray, 1, 2)
                building = False
            End If
            Return d.Choice
        End Using
    End Function

    Private Sub shellCboClose_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboClose.SelectedIndexChanged
        If building Then Return
        settings("close_action") = {"ask", "tray", "exit"}(Math.Max(0, shellCboClose.SelectedIndex))
        SaveSettings()
    End Sub

    ' =====================================================================
    ' The tray menu
    ' =====================================================================

    Private shellMenuSongs As ToolStripMenuItem, shellMenuStop As ToolStripMenuItem, shellMenuAlarm As ToolStripMenuItem, shellMenuMute As ToolStripMenuItem

    Private Sub ShellBuildTrayMenu()
        Dim old = trayIcon.ContextMenuStrip
        Dim menu As New ContextMenuStrip With {.Renderer = New BrandMenuRenderer(), .ShowImageMargin = False, .ShowCheckMargin = True}
        menu.RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        menu.Font = UiFont(10)
        menu.Padding = New Padding(Brand.Px(4))
        Dim open = New ToolStripMenuItem(T("tray_open"), Nothing, Sub() ShowWindow()) With {.Font = UiFont(10, FontStyle.Bold)}
        shellMenuSongs = New ToolStripMenuItem(T("tray_songs"))
        shellMenuSongs.DropDown.Renderer = menu.Renderer
        shellMenuSongs.DropDown.Font = menu.Font
        shellMenuSongs.DropDown.RightToLeft = menu.RightToLeft
        shellMenuSongs.DropDownItems.Add("…")
        shellMenuStop = New ToolStripMenuItem(T("btn_stop"), Nothing, Sub() StopPlayback("Tray menu"))
        shellMenuAlarm = New ToolStripMenuItem(T("tray_alarm_off"), Nothing, Sub() chkAlarm.Checked = Not chkAlarm.Checked)
        Dim lessonsItem = New ToolStripMenuItem(T("nav_lessons"), Nothing, Sub() OpenLessons(False))
        shellMenuMute = New ToolStripMenuItem(T("tray_mute"), Nothing, Sub() ShellSetMuted(Not shellShortcutsMuted))
        Dim quit = New ToolStripMenuItem(T("tray_exit"), Nothing, Sub()
                                                                    reallyExit = True : CrashGuard.Closing = True
                                                                    Close()
                                                                End Sub)
        menu.Items.AddRange(New ToolStripItem() {open, New ToolStripSeparator(), shellMenuSongs, shellMenuStop, New ToolStripSeparator(),
                            shellMenuAlarm, lessonsItem, shellMenuMute, New ToolStripSeparator(), quit})
        AddHandler menu.Opening, Sub() ShellRefreshTrayMenu()
        trayIcon.ContextMenuStrip = menu
        old?.Dispose()
    End Sub

    Private Sub ShellRefreshTrayMenu()
        shellMenuSongs.DropDownItems.Clear()
        Dim current = If(player.IsPlaying, player.CurrentSong, "")
        For Each s In homeSongs.Songs
            Dim name = s.Name
            Dim item As New ToolStripMenuItem(SongTitles.Title(name), Nothing, Sub() PlayRequest(name, "Tray menu", False))
            item.Checked = name.Equals(current, StringComparison.OrdinalIgnoreCase)
            shellMenuSongs.DropDownItems.Add(item)
        Next
        If shellMenuSongs.DropDownItems.Count = 0 Then shellMenuSongs.DropDownItems.Add(New ToolStripMenuItem(T("tray_nosongs")) With {.Enabled = False})
        shellMenuStop.Enabled = player.IsPlaying OrElse ShellFallbackRinging
        If chkAlarm.Checked Then
            Dim nextRing = PowerAlarm.NextRing(dtpAlarm.Value.TimeOfDay)
            shellMenuAlarm.Text = T("tray_alarm_next", nextRing.ToString("HH:mm"), If(nextRing.Date = DateTime.Today, T("day_today"), T("day_tomorrow")))
        Else
            shellMenuAlarm.Text = T("tray_alarm_off")
        End If
        shellMenuAlarm.Checked = chkAlarm.Checked
        shellMenuMute.Checked = shellShortcutsMuted
    End Sub

    Private Sub ShellSetMuted(muted As Boolean)
        shellShortcutsMuted = muted
        settings("shortcuts_muted") = If(muted, "1", "0")
        SaveSettings()
        AddFeed(T(If(muted, "ev_muted", "ev_unmuted")))
    End Sub

    ' The menu in the brand's colors: card background, navy text, a soft blue
    ' row under the mouse, gold check marks
    Private Class BrandMenuRenderer
        Inherits ToolStripProfessionalRenderer

        Public Sub New()
            MyBase.New(New BrandMenuColors())
            RoundedEdges = True
        End Sub

        Protected Overrides Sub OnRenderToolStripBackground(e As ToolStripRenderEventArgs)
            Using b As New SolidBrush(CardFill) : e.Graphics.FillRectangle(b, e.AffectedBounds) : End Using
        End Sub

        Protected Overrides Sub OnRenderToolStripBorder(e As ToolStripRenderEventArgs)
            ' rounded like BrandMenu: the corners are cut once per size, then the edge is drawn on the curve
            Dim ts = e.ToolStrip, sz = ts.Size, rad = Brand.Px(8)
            If Not sz.Equals(ts.Tag) Then
                ts.Tag = sz
                Using cut = RoundRect(New RectangleF(0, 0, sz.Width, sz.Height), rad) : Dim old = ts.Region : ts.Region = New Region(cut) : old?.Dispose() : End Using
            End If
            Smooth(e.Graphics)
            Using p As New Pen(Line), edge = RoundRect(New RectangleF(0.5F, 0.5F, sz.Width - 1.5F, sz.Height - 1.5F), rad)
                e.Graphics.DrawPath(p, edge)
            End Using
        End Sub

        Protected Overrides Sub OnRenderImageMargin(e As ToolStripRenderEventArgs)
            Using b As New SolidBrush(CardFill) : e.Graphics.FillRectangle(b, e.AffectedBounds) : End Using
        End Sub

        Protected Overrides Sub OnRenderMenuItemBackground(e As ToolStripItemRenderEventArgs)
            If Not e.Item.Selected OrElse Not e.Item.Enabled Then Return
            Smooth(e.Graphics)
            Dim r As New RectangleF(2, 1, e.Item.Width - 4, e.Item.Height - 2)
            Using b As New SolidBrush(Chip), rr = RoundRect(r, Brand.Px(6)) : e.Graphics.FillPath(b, rr) : End Using
        End Sub

        Protected Overrides Sub OnRenderItemText(e As ToolStripItemTextRenderEventArgs)
            e.TextColor = If(e.Item.Enabled, Ink, Mix(Ink, CardFill, 0.5))
            MyBase.OnRenderItemText(e)
        End Sub

        Protected Overrides Sub OnRenderArrow(e As ToolStripArrowRenderEventArgs)
            e.ArrowColor = Ink
            MyBase.OnRenderArrow(e)
        End Sub

        Protected Overrides Sub OnRenderItemCheck(e As ToolStripItemImageRenderEventArgs)
            Smooth(e.Graphics)
            Dim r = e.ImageRectangle
            Dim d = Math.Min(r.Width, r.Height) - 2
            Dim box As New RectangleF(r.X + (r.Width - d) / 2.0F, r.Y + (r.Height - d) / 2.0F, d, d)
            Using b As New SolidBrush(Gold) : e.Graphics.FillEllipse(b, box) : End Using
            Using p As New Pen(OnGold, Math.Max(1.5F, d / 8.0F)) With {.StartCap = Drawing2D.LineCap.Round, .EndCap = Drawing2D.LineCap.Round}
                e.Graphics.DrawLines(p, {New PointF(box.X + d * 0.28F, box.Y + d * 0.52F), New PointF(box.X + d * 0.44F, box.Y + d * 0.68F), New PointF(box.X + d * 0.72F, box.Y + d * 0.34F)})
            End Using
        End Sub

        Protected Overrides Sub OnRenderSeparator(e As ToolStripSeparatorRenderEventArgs)
            Dim y = e.Item.Height \ 2
            Using p As New Pen(Line) : e.Graphics.DrawLine(p, 8, y, e.Item.Width - 8, y) : End Using
        End Sub
    End Class

    Private Class BrandMenuColors
        Inherits ProfessionalColorTable
        Public Overrides ReadOnly Property ToolStripDropDownBackground As Color
            Get
                Return CardFill
            End Get
        End Property
        Public Overrides ReadOnly Property MenuBorder As Color
            Get
                Return Line
            End Get
        End Property
        Public Overrides ReadOnly Property MenuItemSelected As Color
            Get
                Return Chip
            End Get
        End Property
        Public Overrides ReadOnly Property MenuItemBorder As Color
            Get
                Return Chip
            End Get
        End Property
    End Class

    ' =====================================================================
    ' Connect screen and the automatic device choice
    ' =====================================================================

    ' Windows' own software devices are never a piano
    Public Shared Function IsVirtualDevice(name As String) As Boolean
        Dim n = If(name, "").ToLowerInvariant()
        Return n.Contains("wavetable") OrElse n.Contains("midi through") OrElse n.Contains("midi mapper")
    End Function

    Private Function ShellAutoInput() As Boolean
        Return Setting("input_auto") <> "0"
    End Function

    Private Function ShellAutoOutput() As Boolean
        Return Setting("output_auto") <> "0"
    End Function

    ' Which input to open now: in Automatic, the keyboard used (and measured)
    ' last time if it is there, else the first real device; when chosen by hand, only that one.
    Private Function ShellPickInput(inputs As List(Of String)) As String
        Dim saved = Setting("input")
        If Not ShellAutoInput() Then Return If(saved <> "" AndAlso inputs.Contains(saved), saved, "")
        Dim real = inputs.Where(Function(n) Not IsVirtualDevice(n)).ToList()
        If saved <> "" AndAlso real.Contains(saved) Then Return saved
        Return If(real.FirstOrDefault(), "")
    End Function

    Private Function ShellPickOutput(inName As String) As String
        If Not ShellAutoOutput() AndAlso Setting("output") <> "" AndAlso PianoLink.OutputNames().Contains(Setting("output")) Then Return Setting("output")
        Return MatchingOutput(inName)
    End Function

    ' Called from FillDevices after the lists were filled: "Automatic" is the first entry
    Private Sub ShellSelectAutoItems()
        If cboIn.Items.Count > 0 AndAlso ShellAutoInput() Then cboIn.SelectedIndex = 0
        If cboOut.Items.Count > 0 AndAlso ShellAutoOutput() Then cboOut.SelectedIndex = 0
    End Sub

    Private Sub ShellInputPicked(sender As Object, e As EventArgs)
        If building Then Return
        If cboIn.SelectedIndex = 0 AndAlso cboOut.Items.Count > 0 Then cboOut.SelectedIndex = 0
    End Sub

    ' The Connect button in Settings, with "Automatic" understood
    Private Sub ShellConnectFromSettings()
        If cboIn.SelectedItem Is Nothing Then Return
        settings("input_auto") = If(cboIn.SelectedIndex = 0, "1", "0")
        settings("output_auto") = If(cboOut.SelectedIndex <= 0, "1", "0")
        Dim inputs = PianoLink.InputNames()
        Dim inName = If(cboIn.SelectedIndex = 0, ShellPickInput(inputs), cboIn.SelectedItem.ToString())
        If inName = "" Then
            SaveSettings()
            AddFeed(T("connect_none"))
            Return
        End If
        Dim outName = If(cboOut.SelectedIndex <= 0, MatchingOutput(inName), cboOut.SelectedItem.ToString())
        shellUserDisconnected = False
        ConnectNow(inName, outName)
    End Sub

    Private ReadOnly Property ShellNeedsConnectScreen As Boolean
        Get
            Return Not piano.IsConnected AndAlso Not shellConnectSkipped AndAlso measureStep = 0 AndAlso Not alarmRinging
        End Get
    End Property

    ' Once a second: connect by itself when a keyboard appears, keep the
    ' connect screen's device list live, and show or hide that screen.
    Private Sub ShellConnectTick()
        If Not shellBuilt Then Return
        Dim inputs As List(Of String)
        Try
            inputs = PianoLink.InputNames()
        Catch
            inputs = New List(Of String)
        End Try
        Dim real = inputs.Where(Function(n) Not IsVirtualDevice(n)).ToList()

        If Not piano.IsConnected AndAlso Not shellUserDisconnected AndAlso measureStep = 0 Then
            Dim pick = ShellPickInput(inputs)
            If pick <> "" AndAlso Not (pick = shellFailedPick AndAlso (DateTime.Now - shellFailedAt).TotalSeconds < 10) Then
                ConnectNow(pick, ShellPickOutput(pick))
                If piano.IsConnected Then
                    shellFailedPick = ""
                    FillDevices()
                Else
                    shellFailedPick = pick : shellFailedAt = DateTime.Now
                    shellConnect.Status = T("ev_cantopen", pick)
                End If
            End If
        End If

        Dim show = ShellNeedsConnectScreen AndAlso (real.Count = 0 OrElse Setting("key_low") = "" OrElse shellUserDisconnected)
        If show Then
            If Not shellConnect.Devices.SequenceEqual(real) Then
                shellConnect.Devices.Clear()
                shellConnect.Devices.AddRange(real)
                If real.Count > 0 AndAlso shellFailedPick = "" Then shellConnect.Status = T("connect_found")
                If real.Count = 0 Then shellConnect.Status = ""
            End If
            shellConnect.PerformLayout() : shellConnect.Invalidate()   ' the buttons follow the list
        End If
        If shellConnect.Visible <> show Then
            shellConnect.Visible = show
            If show Then shellConnect.BringToFront()
        End If
    End Sub

    Private Sub shellConnect_RetryClicked() Handles shellConnect.RetryClicked
        shellUserDisconnected = False
        shellFailedPick = ""
        shellConnect.Status = ""
        FillDevices()
        ShellConnectTick()
    End Sub

    Private Sub shellConnect_DeviceClicked(name As String) Handles shellConnect.DeviceClicked
        shellUserDisconnected = False
        ConnectNow(name, ShellPickOutput(name))
        If piano.IsConnected Then FillDevices() Else shellConnect.Status = T("ev_cantopen", name)
        ShellConnectTick()
    End Sub

    Private Sub shellConnect_SkipClicked() Handles shellConnect.SkipClicked
        shellConnectSkipped = True
        settings("connect_skipped") = "1"
        SaveSettings()
        ShellConnectTick()
    End Sub

    ' =====================================================================
    ' Timer: connect screen, last song, the alarm's power and its backup
    ' =====================================================================

    Private Sub tmrShell_Tick(sender As Object, e As EventArgs) Handles tmrShell.Tick
        ShellConnectTick()
        If player.IsPlaying AndAlso Not alarmRinging AndAlso player.CurrentSong <> "" AndAlso Setting("last_song") <> player.CurrentSong Then
            settings("last_song") = player.CurrentSong
            SaveSettings()
        End If
        Dim minute = DateTime.Now.ToString("HH:mm")
        If minute <> shellMinute Then
            shellMinute = minute
            ShellApplyPower()
        End If
        ShellAlarmWaitTick()
        ShellExtrasTick()
    End Sub

    ' =====================================================================
    ' The alarm and sleep
    ' =====================================================================

    Private Sub ShellApplyPower()
        If Not shellBuilt Then Return
        PowerAlarm.Apply(PowerAlarm.Parse(Setting("alarm_power")), chkAlarm.Checked, dtpAlarm.Value.TimeOfDay)
    End Sub

    Private Sub shellCboPower_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboPower.SelectedIndexChanged
        If building Then Return
        settings("alarm_power") = PowerAlarm.Text(CType(Math.Max(0, shellCboPower.SelectedIndex), PowerAlarm.Modes))
        SaveSettings()
        ShellApplyPower()
    End Sub

    Private Sub shellLnkPower_LinkClicked(sender As Object, e As LinkLabelLinkClickedEventArgs) Handles shellLnkPower.LinkClicked
        PowerAlarm.OpenPowerOptions()
    End Sub

    ' After sleep a MIDI port that was open before can be dead while still
    ' looking open, so it is closed and opened again by name.
    Private Sub ShellPowerModeChanged(sender As Object, e As PowerModeChangedEventArgs)
        If e.Mode <> PowerModes.Resume Then Return
        AppLog.Write("Power: the computer woke up")
        If Not IsHandleCreated Then Return
        Post(Sub()
                        shellLastResume = DateTime.Now
                        ShellReopenKeyboard()
                        ShellApplyPower()
                    End Sub)
    End Sub

    Private Sub ShellReopenKeyboard()
        If Not piano.IsConnected OrElse player.IsPlaying Then Return
        Dim i = piano.InputName, o = piano.OutputName
        AddFeed(T("ev_resume"))
        piano.Disconnect()
        ConnectNow(i, o)      ' if it is not back yet, the watchdog keeps trying (wantConnected stays on)
    End Sub

    ' The alarm minute has come (from CheckAlarm)
    Private Sub ShellRingAlarm(song As String, Optional source As String = "Alarm clock")
        If source = "Alarm clock" Then song = ShellPickAlarmSong(song)   ' random or today's song is for the local alarm; Home Assistant names its own
        ' just woken up and the port was not reopened since: reopen it before playing
        If shellLastResume.HasValue AndAlso (DateTime.Now - shellLastResume.Value).TotalMinutes < 10 AndAlso piano.IsConnected AndAlso
           (DateTime.Now - connectedAt).TotalSeconds > (DateTime.Now - shellLastResume.Value).TotalSeconds Then
            ShellReopenKeyboard()
        End If
        If Not piano.IsConnected Then
            Dim pick = ShellPickInput(PianoLink.InputNames())
            If pick <> "" Then ConnectNow(pick, ShellPickOutput(pick))
        End If
        If piano.IsConnected Then
            ShellStartAlarmOnKeyboard(song, source)
            Return
        End If
        ' wait up to 10 seconds for the keyboard, then the computer's speakers
        shellAlarmPendingSong = song
        shellAlarmPendingSource = source
        shellAlarmWaitUntil = DateTime.Now.AddSeconds(10)
        AddFeed(T("ev_alarm_wait"), True)
    End Sub

    Private shellAlarmPendingSource As String = "Alarm clock"
    Private shellPendingLesson As DateTime?     ' Jump List "Lesson" before the engine was running

    ' On the keyboard; when that does not start (no such song, a bad file), the computer's speakers ring instead
    Private Sub ShellStartAlarmOnKeyboard(song As String, source As String)
        Dim r = If(song = "" OrElse FindSong(song) Is Nothing, PlayResult.NotFound, PlayRequest(song, source, True))
        If r = PlayResult.Started Then
            ShellNotify(T("ev_alarm", SongTitles.Title(song)), NotifyKind.Alarm)
        Else
            ShellPlayAlarmOnComputer(song)
        End If
    End Sub

    Private Sub ShellAlarmWaitTick()
        If Not shellAlarmWaitUntil.HasValue Then Return
        If piano.IsConnected Then
            shellAlarmWaitUntil = Nothing
            ShellStartAlarmOnKeyboard(shellAlarmPendingSong, shellAlarmPendingSource)
        ElseIf DateTime.Now >= shellAlarmWaitUntil.Value Then
            shellAlarmWaitUntil = Nothing
            ShellPlayAlarmOnComputer(shellAlarmPendingSong)
        End If
    End Sub

    Private ReadOnly Property ShellFallbackRinging As Boolean
        Get
            Return shellFallback IsNot Nothing AndAlso shellFallback.IsPlaying
        End Get
    End Property

    Private Sub ShellPlayAlarmOnComputer(song As String)
        If computerSound Is Nothing Then
            AddFeed(T("ev_alarm_skip"))
            mqtt.AlarmFailed("Keyboard not connected and no computer sound")
            Return
        End If
        Dim path = If(song = "", Nothing, FindSong(song))
        Try
            If shellFallback Is Nothing Then
                shellFallback = New AlarmComputerPlayer(computerSound)
                AddHandler shellFallback.Finished, Sub(name) Post(Sub() ShellFallbackFinished(name))
            End If
            Dim volume = Math.Max(0.05, trkVolume.Value / 100.0)   ' rises from 15 % to this over a minute
            Dim title As String
            Try
                If path Is Nothing Then Throw New IO.FileNotFoundException()
                shellFallback.Play(path, volume)
                title = SongTitles.Title(shellFallback.CurrentSong)
            Catch
                ' no song to ring with, or the file does not play: the built-in tone, so the alarm still rings
                shellFallback.PlayBuiltIn(volume, "")
                title = T("alarm_tone")
                AddFeed(If(song = "", T("ev_alarm_nosong"), T("ev_alarm_tone", SongTitles.Title(song))), True)
            End Try
            alarmRinging = True
            lessons.SetAlarmActive(True)
            mqtt.AlarmStarted(If(path Is Nothing, "", shellFallback.CurrentSong), "Alarm clock (computer sound)", If(path Is Nothing, TimeSpan.Zero, SongPlayer.LengthOf(path)))
            AddFeed(T("ev_alarm_pc", title), True)
            ShellNotify(T("ev_alarm_pc", title), NotifyKind.Alarm)
            UpdateLcd()
        Catch ex As Exception
            AppLog.Write("Alarm on the computer sound failed: " & ex.Message)
            AddFeed(T("ev_cantplay", song))
            mqtt.AlarmFailed("The computer sound failed: " & ex.Message)
        End Try
    End Sub

    Private shellFallbackReason As String = ""

    ' From StopPlayback: Stop (window, tray, taskbar), MQTT, Telegram all end the backup too
    Private Sub ShellStopFallback(reason As String)
        shellAlarmWaitUntil = Nothing
        If Not ShellFallbackRinging Then Return
        shellFallbackReason = reason
        shellFallback.StopPlaying()
    End Sub

    Private Sub ShellFallbackFinished(name As String)
        If Not player.IsPlaying Then
            alarmRinging = False
            lessons.SetAlarmActive(False)
        End If
        mqtt.AlarmStopped(name, If(shellFallbackReason = "", "Stopped", shellFallbackReason))
        shellFallbackReason = ""
        UpdateLcd()
    End Sub

    ' the stop key on the keyboard (when it came back while the backup rings)
    Private Sub Shell_NoteOn(note As Integer, velocity As Integer) Handles piano.NoteOn
        If Setting("last_practice_day") <> DateTime.Today.ToString("yyyy-MM-dd") Then Post(Sub() ShellMarkPracticed())
        If Not ShellFallbackRinging Then Return
        Post(Sub()
                        If nudStopKey.Value > 0 AndAlso note = CInt(nudStopKey.Value) AndAlso ShellFallbackRinging Then
                            AddFeed(T("ev_stopkey"))
                            ShellStopFallback("Stop key (" & NoteName(note) & ")")
                        End If
                    End Sub)
    End Sub

    ' =====================================================================
    ' Start with Windows: next to the clock or with the window
    ' =====================================================================

    Private Sub shellCboStart_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboStart.SelectedIndexChanged
        If building Then Return
        settings("start_mode") = If(shellCboStart.SelectedIndex = 1, "window", "tray")
        SaveSettings()
    End Sub

    ' =====================================================================
    ' Backup and Restore
    ' =====================================================================

    ' secrets that were left out, in words the user knows from the Smart home page
    Private Shared Function ShellSecretName(key As String) As String
        Select Case key.ToLowerInvariant()
            Case "mqtt_pass" : Return T("smart_mqtt") & ": " & T("f_pass")
            Case "tg_token" : Return T("smart_tg") & ": " & T("f_token")
            Case Else : Return key
        End Select
    End Function

    Private Async Sub shellBtnBackup_Click(sender As Object, e As EventArgs) Handles shellBtnBackup.Click
        Using dlg As New SaveFileDialog With {.Filter = "ZIP (*.zip)|*.zip", .FileName = $"Armonico-backup-{DateTime.Now:yyyy-MM-dd}.zip",
                                               .InitialDirectory = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), .Title = T("backup_btn")}
            If dlg.ShowDialog(Me) <> DialogResult.OK Then Return
            Dim target = dlg.FileName
            SaveSettings()
            shellBtnBackup.Enabled = False
            Try
                Dim left = Await Task.Run(Function() Backup.Create(target))
                Dim note = T("backup_done", Path.GetFileName(target))
                If left.Count > 0 Then note &= " " & T("backup_leftout", String.Join(", ", left.Select(AddressOf ShellSecretName)))
                shellLblDiagResult.Text = note
                Diagnostics.ShowInExplorer(target)
            Catch ex As Exception
                shellLblDiagResult.Text = T("backup_fail", ex.Message)
            Finally
                shellBtnBackup.Enabled = True
            End Try
        End Using
    End Sub

    ' Restore: pick, check, confirm, stop the lesson engine, put the files in
    ' place, then start Armonico again so every part reads the restored settings.
    Private Async Sub shellBtnRestore_Click(sender As Object, e As EventArgs) Handles shellBtnRestore.Click
        Dim zipPath As String
        Using dlg As New OpenFileDialog With {.Filter = "ZIP (*.zip)|*.zip", .Title = T("restore_btn"),
                                               .InitialDirectory = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)}
            If dlg.ShowDialog(Me) <> DialogResult.OK Then Return
            zipPath = dlg.FileName
        End Using
        Dim chk = Backup.Check(zipPath)
        If Not chk.Ok Then
            BrandMessage.Show(Me, chk.Problem, "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            Return
        End If
        If BrandMessage.Show(Me, T("restore_ask", chk.Created), "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2, destructive:=True) <> DialogResult.Yes Then Return
        Cursor = Cursors.WaitCursor
        shellBtnRestore.Enabled = False
        StopPlayback("Window")
        Dim missing As List(Of String)
        Try
            missing = Await Task.Run(Function()
                                         lessons.Stop()          ' the engine's files are about to be replaced
                                         Return Backup.Apply(zipPath, chk)
                                     End Function)
        Catch ex As Exception
            Cursor = Cursors.Default
            shellBtnRestore.Enabled = True
            BrandMessage.Show(Me, T("restore_fail", ex.Message), "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Error)
            lessons.Start(kb.Lowest, kb.Highest, If(Lang.Hebrew, "he", "en"))
            Return
        End Try
        Cursor = Cursors.Default
        Dim msg = T("restore_done")
        If missing.Count > 0 Then msg &= vbLf & vbLf & T("restore_reenter") & vbLf & String.Join(vbLf, missing.Select(Function(k) "• " & ShellSecretName(k)))
        BrandMessage.Show(Me, msg, "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Information)
        ' the window saves its settings when it closes: give it the restored ones
        LoadSettings()
        Try
            AppStart.RestartLater()
        Catch ex As Exception
            AppLog.Write("Restore: could not start again: " & ex.Message)
        End Try
        reallyExit = True : CrashGuard.Closing = True
        Close()
    End Sub

    ' =====================================================================
    ' Diagnostics
    ' =====================================================================

    Private Async Sub shellBtnDiag_Click(sender As Object, e As EventArgs) Handles shellBtnDiag.Click
        shellBtnDiag.Enabled = False
        Dim extra As New List(Of String) From {
            "Keyboard: " & If(piano.IsConnected, "connected (" & piano.InputName & " / " & piano.OutputName & ")", "not connected"),
            $"Range: {kb.Lowest}..{kb.Highest}",
            "Language: " & If(Lang.Hebrew, "he", "en"),
            "Theme: " & Brand.ModeText(Brand.ThemeSetting) & If(Brand.Dark, " (dark)", " (light)"),
            "Windows app mode dark: " & Brand.WindowsAppsDark().ToString(),
            "MQTT: " & mqtt.State.ToString(),
            "Telegram: " & bot.State.ToString(),
            "Lessons: " & lessons.State.ToString(),
            "Alarm: " & If(chkAlarm.Checked, dtpAlarm.Value.ToString("HH:mm"), "off") & ", power " & Setting("alarm_power"),
            "Start with Windows: " & AppPaths.StartWithWindows.ToString()}
        Try
            Dim file = Await Task.Run(Function() Diagnostics.Create(extra))
            shellLblDiagResult.Text = T("diag_done", Path.GetFileName(file))
            Diagnostics.ShowInExplorer(file)
        Catch ex As Exception
            shellLblDiagResult.Text = T("diag_fail", ex.Message)
        Finally
            shellBtnDiag.Enabled = True
        End Try
    End Sub

End Class
