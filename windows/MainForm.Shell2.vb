Imports System.IO
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' More of the Windows side (see MainForm.Shell.vb): text size, the computer
' sound's output device, the alarm's song choice, keys of the window itself,
' notification switches, the daily practice reminder, the first-run welcome
' and the note after a crash.
Partial Public Class MainForm

    Private Const ShellDocsUrl As String = "https://github.com/vestacorelabs/armonico/blob/main/docs/windows.md"

    Private ReadOnly shellTips As New ToolTip With {.InitialDelay = 600, .ReshowDelay = 200, .AutoPopDelay = 8000, .OwnerDraw = True}
    Private shellTipsStyled As Boolean

    ' The tips in the app's look (the card color, a hairline, Heebo), not the yellow Windows box
    Private Sub ShellStyleTips()
        If shellTipsStyled Then Return
        shellTipsStyled = True
        AddHandler shellTips.Popup, Sub(s, e)
                                        Using f = UiFont(9)
                                            Dim sz = TextRenderer.MeasureText(shellTips.GetToolTip(e.AssociatedControl), f)
                                            e.ToolTipSize = New Size(sz.Width + Brand.Px(16), sz.Height + Brand.Px(10))
                                        End Using
                                    End Sub
        AddHandler shellTips.Draw, Sub(s, e)
                                       Using b As New SolidBrush(Brand.CardFill) : e.Graphics.FillRectangle(b, e.Bounds) : End Using
                                       Using p As New Pen(Line) : e.Graphics.DrawRectangle(p, 0, 0, e.Bounds.Width - 1, e.Bounds.Height - 1) : End Using
                                       Using f = UiFont(9)
                                           TextRenderer.DrawText(e.Graphics, e.ToolTipText, f, e.Bounds, Ink,
                                                                 TextFormatFlags.HorizontalCenter Or TextFormatFlags.VerticalCenter Or TextFormatFlags.SingleLine Or If(Lang.Hebrew, TextFormatFlags.RightToLeft, TextFormatFlags.Default))
                                       End Using
                                   End Sub
    End Sub
    Private shellWasConnected As Boolean
    Private shellLostSeen As Boolean
    Private shellLastSongKey As String = ""
    Private shellLessonWasActive As Boolean
    Private shellPracticeSentDay As String = ""
    Private shellFirstRunStage As Integer      ' 0 nothing, 1 waiting for the measuring, 2 done
    Private shellWelcomePending As Boolean
    Private ReadOnly shellRandom As New Random()

    ' =====================================================================
    ' Wiring (from ShellEnsureBuilt) and first show
    ' =====================================================================

    Private Sub ShellExtrasBuilt()
        AddHandler kb.KeyPressedByUser, Sub(n) ShellMarkPracticed()
    End Sub

    Private shellRailTipHooked As Boolean

    Private Sub ShellApplyTooltips()
        ShellStyleTips()
        ' the header: each part its own tip (RailView.TipAt), set as the mouse moves
        If Not shellRailTipHooked Then
            shellRailTipHooked = True
            AddHandler rail.MouseMove, Sub(s2, e2)
                                           Dim tip = rail.TipAt(e2.Location)
                                           If shellTips.GetToolTip(rail) <> tip Then shellTips.SetToolTip(rail, tip)
                                       End Sub
        End If
        shellTips.SetToolTip(rail, T("tip_rail"))
        ' Stop: Esc on the banner only while something can be stopped (ShellUpdateStopTip)
        shellTips.SetToolTip(band, If(player.IsPlaying OrElse ShellFallbackRinging, T("tip_stop"), ""))
        shellTips.SetToolTip(btnStop, T("tip_stop"))
        shellTips.SetToolTip(lessonCard, T("tip_lessons"))
        shellTips.SetToolTip(cboSound, T("tip_sound"))      ' what "Computer" covers, and what it does not
        ' the painted parts have no text of their own: screen readers get these names
        rail.AccessibleRole = AccessibleRole.PageTabList : rail.AccessibleName = T("tip_rail")
        band.AccessibleRole = AccessibleRole.StatusBar : band.AccessibleName = "Armonico · " & T("tip_stop")
        kb.AccessibleRole = AccessibleRole.Grouping : kb.AccessibleName = T("set_screenkb")
        homeSongs.AccessibleName = T("songs_title") : allSongs.AccessibleName = T("songs_title")
        lessonCard.AccessibleName = T("lesson_title") & " · " & T("tip_lessons")
        alarmCard.AccessibleName = T("alarm_title")
        shellConnect.AccessibleName = T("connect_title")
        chkAuto.AccessibleName = lblAuto.Text : chkLan.AccessibleName = lblLan.Text   ' switches whose words are in the label beside them
    End Sub

    Private Sub ShellExtrasShown()
        TryCast(computerSound, ComputerSoundAdapter)?.SetOutputDevice(Setting("snd_device"))
        shellWasConnected = piano.IsConnected
        If CrashGuard.Recovered Then
            Notifier.Show(NotifyKind.Errors, T("recovered_t"), T("recovered"), "diagnostics", T("diag_btn"))
        End If
        shellConnectSkipped = Setting("connect_skipped") = "1"    ' "Continue without a keyboard" holds until a keyboard connects
        ' first run: welcome, then the connect screen and the measuring, then Telegram / Home Assistant
        If Setting("first_run_done") <> "1" Then
            If Setting("key_low") <> "" Then
                settings("first_run_done") = "1"         ' an earlier version was already set up
                SaveSettings()
            ElseIf Setting("welcome_seen") = "1" Then
                shellFirstRunStage = 1                   ' welcome once; Telegram and Home Assistant after the measuring
            ElseIf Visible AndAlso Not startHidden Then
                Post(Sub() ShellShowWelcome())
            Else
                shellFirstRunStage = 1
                shellWelcomePending = True               ' started next to the clock: welcome when the window opens
            End If
        End If
    End Sub

    ' =====================================================================
    ' Once a second (from tmrShell_Tick)
    ' =====================================================================

    Private Sub ShellExtrasTick()
        ' "Find my chat" ends by itself after 5 minutes, so a later /start gets no "waiting for approval"
        If bot.PairingMode AndAlso Not pairingDialogOpen AndAlso DateTime.Now > pairingUntil Then
            bot.PairingMode = False
            AddFeed(T("pair_ended"))
        End If
        ' keyboard lost / back as notifications
        If shellWasConnected AndAlso Not piano.IsConnected AndAlso lostAt.HasValue Then shellLostSeen = True
        If Not shellWasConnected AndAlso piano.IsConnected AndAlso shellLostSeen Then
            shellLostSeen = False
            ShellNotify(T("ev_back"), NotifyKind.Keyboard)
        End If
        shellWasConnected = piano.IsConnected

        ' a song started from Home Assistant or Telegram
        If player.IsPlaying Then
            Dim key = player.CurrentSong & "|" & currentSource
            If key <> shellLastSongKey Then
                shellLastSongKey = key
                If Not alarmRinging AndAlso Not currentSourceIsLocal Then
                    Notifier.Show(NotifyKind.RemoteSong, "Armonico", T("nt_remote_text", SongTitles.Title(player.CurrentSong), SourceText(currentSource)))
                End If
            End If
        Else
            shellLastSongKey = ""
        End If

        ' the practice reminder, at its minute
        If Setting("practice_on") = "1" Then
            Dim today = DateTime.Today.ToString("yyyy-MM-dd")
            If DateTime.Now.ToString("HH:mm") = shellDtpPractice.Value.ToString("HH:mm") AndAlso shellPracticeSentDay <> today Then
                shellPracticeSentDay = today
                If Setting("last_practice_day") <> today Then ShellSendPracticeReminder()
            End If
        End If

        ' first run: once the keyboard is measured, offer Telegram and Home Assistant
        If shellFirstRunStage = 1 AndAlso Setting("key_low") <> "" AndAlso measureStep = 0 AndAlso Visible AndAlso Form.ActiveForm Is Me Then
            shellFirstRunStage = 2
            ShellShowExtras()
        End If
    End Sub

    ' =====================================================================
    ' Notifications
    ' =====================================================================

    Private Function ShellNotifyEnabled(kind As NotifyKind) As Boolean
        For Each n In ShellNotifyKeys
            If n.Kind = kind Then
                Dim v = Setting(n.Key)
                Return If(v = "", n.Def, v = "1")
            End If
        Next
        Return True
    End Function

    Private Sub ShellNotifyCheckChanged(sender As Object, e As EventArgs)
        If building Then Return
        Dim c = CType(sender, CheckBox)
        settings(CStr(c.Tag)) = If(c.Checked, "1", "0")
        SaveSettings()
    End Sub

    Private Sub Shell_LessonChanged(active As Boolean, song As String) Handles lessons.LessonChanged
        Post(Sub()
                        If Not active AndAlso shellLessonWasActive Then ShellNotify(T("ev_lesson_end"), NotifyKind.LessonFinished)
                        shellLessonWasActive = active
                    End Sub)
    End Sub

    ' =====================================================================
    ' Practice reminder
    ' =====================================================================

    ' any key on the keyboard (or on the screen) counts as practice for today
    Private Sub ShellMarkPracticed()
        Dim today = DateTime.Today.ToString("yyyy-MM-dd")
        If Setting("last_practice_day") = today Then Return
        settings("last_practice_day") = today
        SaveSettings()
    End Sub

    Private Sub ShellSendPracticeReminder()
        Dim text = T("practice_text")
        If Setting("practice_toast") <> "0" Then Notifier.Show(NotifyKind.Practice, "Armonico", text)
        ' the saved chats, through Armonico's bot or through Home Assistant (SendNotice)
        If Setting("practice_telegram") = "1" Then SendNotice(Lang.ForChat(If(Lang.Hebrew, text & " 🎹", "🎹 " & text)))
        AppLog.Write("Practice reminder sent")
    End Sub

    Private Sub ShellPracticeChanged(sender As Object, e As EventArgs) Handles shellChkPractice.CheckedChanged, shellChkPracticeToast.CheckedChanged, shellChkPracticeTg.CheckedChanged, shellDtpPractice.ValueChanged
        If building Then Return
        settings("practice_on") = If(shellChkPractice.Checked, "1", "0")
        settings("practice_toast") = If(shellChkPracticeToast.Checked, "1", "0")
        settings("practice_telegram") = If(shellChkPracticeTg.Checked, "1", "0")
        settings("practice_time") = shellDtpPractice.Value.ToString("HH:mm")
        SaveSettings()
    End Sub

    ' =====================================================================
    ' Text size
    ' =====================================================================

    Private Sub shellCboTextSize_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboTextSize.SelectedIndexChanged
        If building Then Return
        Dim t = CType(Math.Max(0, shellCboTextSize.SelectedIndex), Brand.TextSizes)
        settings("ui_textsize") = Brand.TextSizeText(t)
        SaveSettings()
        Brand.TextSize = t
        ShellRelayoutText()
    End Sub

    ' fonts of the standard controls are made again at the new size
    Private Sub ShellRelayoutText()
        lastScale = 0
        DoLayoutAll()
        LessonWindow.RefreshOpen()
        LanAccessDialog.RefreshOpen(lessons, Me)
        trayIcon.ContextMenuStrip?.Dispose()
        ShellBuildTrayMenu()
        Invalidate(True)
    End Sub

    ' Windows' own text size changed (WM_SETTINGCHANGE)
    Private Sub ShellWindowsSettingChanged()
        If Brand.RefreshTextScale() Then ShellRelayoutText()
    End Sub

    ' =====================================================================
    ' Computer sound output device
    ' =====================================================================

    Private Sub ShellFillSoundDevices()
        shellSndDevIds.Clear()
        shellCboSndDev.Items.Clear()
        shellCboSndDev.Items.Add(T("snd_default"))
        shellSndDevIds.Add("")
        For Each d In ComputerPiano.OutputDevices()
            shellCboSndDev.Items.Add(d.Value)
            shellSndDevIds.Add(d.Key)
        Next
        Dim i = shellSndDevIds.IndexOf(Setting("snd_device"))
        shellCboSndDev.SelectedIndex = Math.Max(0, i)
    End Sub

    Private Sub shellCboSndDev_DropDown(sender As Object, e As EventArgs) Handles shellCboSndDev.DropDown
        Dim keep = building
        building = True
        ShellFillSoundDevices()       ' a device plugged in since the window opened shows up
        building = keep
    End Sub

    Private Sub shellCboSndDev_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboSndDev.SelectedIndexChanged
        If building OrElse shellCboSndDev.SelectedIndex < 0 Then Return
        Dim id = shellSndDevIds(shellCboSndDev.SelectedIndex)
        settings("snd_device") = id
        SaveSettings()
        TryCast(computerSound, ComputerSoundAdapter)?.SetOutputDevice(id)
    End Sub

    ' =====================================================================
    ' The alarm's song: fixed, random, or today's practice song
    ' =====================================================================

    Private Sub shellCboSongMode_SelectedIndexChanged(sender As Object, e As EventArgs) Handles shellCboSongMode.SelectedIndexChanged
        If building Then Return
        settings("alarm_song_mode") = {"fixed", "random", "today"}(Math.Max(0, shellCboSongMode.SelectedIndex))
        SaveSettings()
    End Sub

    Private Function ShellPickAlarmSong(fixedSong As String) As String
        Select Case Setting("alarm_song_mode").ToLowerInvariant()
            Case "random"
                Dim names = homeSongs.Songs.Select(Function(s) s.Name).ToList()
                If names.Count > 0 Then Return names(shellRandom.Next(names.Count))
            Case "today"
                ' the song of "Today's lesson" (from the lesson engine's overview)
                If todaysSong <> "" AndAlso FindSong(todaysSong) IsNot Nothing Then Return todaysSong
        End Select
        Return fixedSong
    End Function

    ' =====================================================================
    ' Keys of the window itself (never the piano keys: these use Ctrl, Esc, F1)
    ' =====================================================================

    Private Sub Shell_KeyDown(sender As Object, e As KeyEventArgs) Handles Me.KeyDown
        If TypeOf ActiveControl Is TextBoxBase OrElse TypeOf ActiveControl Is ComboBox OrElse TypeOf ActiveControl Is NumericUpDown OrElse
           TypeOf ActiveControl Is TimeBox OrElse TypeOf ActiveControl Is BrandSlider OrElse (ActiveControl IsNot Nothing AndAlso TypeOf ActiveControl.Parent Is NumericUpDown) Then Return
        If e.Alt Then Return
        If Not e.Control AndAlso Not e.Shift Then
            If e.KeyCode = Keys.F1 Then
                Try
                    Process.Start(New ProcessStartInfo(ShellDocsUrl) With {.UseShellExecute = True})
                Catch
                End Try
                e.Handled = True
            ElseIf e.KeyCode = Keys.Escape AndAlso measureStep > 0 Then
                CancelMeasure()
                e.Handled = True
            ElseIf e.KeyCode = Keys.Escape AndAlso (player.IsPlaying OrElse ShellFallbackRinging OrElse shellAlarmWaitUntil.HasValue) Then
                StopPlayback("Window")
                e.Handled = True
            End If
            Return
        End If
        If e.Control AndAlso Not e.Shift Then
            If e.KeyCode = Keys.L Then
                OpenLessons(False)
                e.Handled = True : e.SuppressKeyPress = True
            ElseIf e.KeyCode >= Keys.D1 AndAlso e.KeyCode <= Keys.D6 Then
                ShowPage(e.KeyCode - Keys.D1)
                e.Handled = True : e.SuppressKeyPress = True
            ElseIf e.KeyCode >= Keys.NumPad1 AndAlso e.KeyCode <= Keys.NumPad6 Then
                ShowPage(e.KeyCode - Keys.NumPad1)
                e.Handled = True : e.SuppressKeyPress = True
            End If
        End If
    End Sub

    ' =====================================================================
    ' First run
    ' =====================================================================

    Private Sub ShellShowWelcome()
        Using d As New WelcomeDialog(WelcomeDialog.Pages.Welcome)
            AddHandler d.LanguagePicked, Sub(he) cboLang.SelectedIndex = If(he, 1, 0)   ' the window follows at once
            Brand.ApplyTheme(d)
            d.ShowDialog(Me)
        End Using
        settings("welcome_seen") = "1"
        SaveSettings()
        shellFirstRunStage = 1
        ShellConnectTick()
    End Sub

    Private Sub ShellShowExtras()
        Dim tgNow As Boolean, haNow As Boolean
        Using d As New WelcomeDialog(WelcomeDialog.Pages.Extras)
            Brand.ApplyTheme(d)
            d.ShowDialog(Me)
            tgNow = d.SetUpTelegram : haNow = d.SetUpHomeAssistant
        End Using
        settings("first_run_done") = "1"
        SaveSettings()
        If tgNow Then ShowTelegramWizard()
        If haNow Then ShowHaWizard()
    End Sub

    ' ShowTelegramWizard and ShowHaWizard are in MainForm.Integrations.vb

End Class
