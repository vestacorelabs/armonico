Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang
Imports System.IO

' The window and the glue between the parts. It does what the main loop of
' piano_bridge.sh does on Linux: keys in -> shortcuts / stop key, songs and the
' alarm out, a watchdog for the USB cable, and now also MQTT and Telegram.
' Everything visible is built here in code (see BuildUi), because the painted
' look and the Hebrew mirror layout are easier to control from code than from
' the designer.
Partial Public Class MainForm
    Inherits Form
    Implements IPianoActions

    ' ---------- the working parts ----------
    Private WithEvents piano As New PianoLink()
    Private WithEvents player As SongPlayer
    Private WithEvents shortcuts As Shortcuts
    Private WithEvents mqtt As New MqttLink()
    Private WithEvents bot As TelegramBot
    Private ReadOnly settings As New Dictionary(Of String, String)

    ' ---------- state ----------
    Private ReadOnly startHidden As Boolean
    Private wantConnected As Boolean
    Private alarmRinging As Boolean
    Private nextAlarmAt As DateTime?       ' the next alarm moment (Nothing: work it out again)
    Private reallyExit As Boolean

    ' Work from another thread (the player, MQTT, the bot, the keyboard) onto the window's thread.
    ' After closing there is no window left to run it on, and a late event is dropped instead of
    ' throwing on its own thread (CrashGuard would then start Armonico again).
    Private Sub Post(a As Action)
        If IsDisposed OrElse Not IsHandleCreated OrElse CrashGuard.Closing Then Return
        Try
            BeginInvoke(a)
        Catch ex As InvalidOperationException
        End Try
    End Sub
    Private trayHintShown As Boolean
    Private building As Boolean
    Private measureStep As Integer          ' 0 = not measuring, 1 = waiting for the lowest key, 2 = the highest
    Private measuredLow As Integer
    Private connectedAt As DateTime
    Private lostAt As DateTime?
    Private pedalDownAt As DateTime?
    Private pedalHoldSent As Boolean
    Private lastShortcut As String = ""
    Private pendingStopReason As String = ""
    Private ReadOnly songLengths As New Dictionary(Of String, TimeSpan)(StringComparer.OrdinalIgnoreCase)
    ' One record per started song, taken out again when that song's Finished
    ' arrives. A queue keeps them in order even when a new song replaces an old one.
    Private ReadOnly startedSongs As New Queue(Of (Song As String, IsAlarm As Boolean, Source As String))
    Private currentSource As String = ""      ' who started the song, in fixed English words (MQTT gets them as they are)
    Private currentSourceIsLocal As Boolean   ' started from this window, the tray or the taskbar

    Private Shared Function IsLocalSource(source As String) As Boolean
        Return source = "Window" OrElse source = "Tray menu" OrElse source = "Taskbar"
    End Function

    ' A source or stop reason in the window's language (the feed, the banner, chat answers)
    Private Shared Function SourceText(source As String) As String
        Select Case source
            Case "Window" : Return T("src_window")
            Case "Tray menu" : Return T("src_tray")
            Case "Taskbar" : Return T("src_taskbar")
            Case "Shortcut" : Return T("act_src")
            Case "Telegram" : Return T("src_telegram")
            Case "MQTT" : Return T("src_mqtt")
            Case "Alarm clock" : Return T("src_alarm")
            Case "Alarm clock (computer sound)" : Return T("src_alarm_pc")
            Case Else : Return source
        End Select
    End Function

    ' ---------- controls ----------
    Private ReadOnly rail As New RailView()
    Private WithEvents band As New BandView()
    Private WithEvents kb As New KeyboardView()
    Private ReadOnly pages As New List(Of Panel)
    Private ReadOnly trayIcon As New NotifyIcon()
    Private WithEvents tmrWatchdog As New Timer With {.Interval = 1000}
    Private WithEvents tmrTick As New Timer With {.Interval = 200}

    ' home
    Private WithEvents homeSongs As New SongsCard()
    Private WithEvents lessonCard As New LessonCard()
    Private WithEvents alarmCard As New AlarmFeedCard()
    ' songs
    Private WithEvents allSongs As New SongsCard()
    Private WithEvents btnStop As New BrandButton With {.Kind = BrandButton.Kinds.Navy}
    Private WithEvents btnFolder As New BrandButton()
    ' alarm
    Private ReadOnly cardAlarm As New CardPanel()
    Private WithEvents chkAlarm As New BrandCheck()
    Private ReadOnly lblAlarmTime As New FitLabel(), lblAlarmSong As New FitLabel(), lblStopKey As New FitLabel()
    Private WithEvents dtpAlarm As New TimeBox()
    Private WithEvents cboAlarmSong As New BrandCombo()
    Private WithEvents nudStopKey As New BrandNumber With {.Maximum = 127}       ' 0: no key stops the alarm (as STOP_KEY=0 on Linux)
    Private WithEvents chkStopPedal As New BrandCheck With {.IsSwitch = True}    ' the sustain pedal stops it (STOP_PEDAL=yes)
    Private ReadOnly lblStopKeyName As New FitLabel()
    Private ReadOnly lblAlarmNote As New FitLabel()
    ' shortcuts
    Private ReadOnly cardShortcuts As New CardPanel()
    ' >>> actions
    Private WithEvents scList As New ShortcutListView()
    ' <<< actions
    Private ReadOnly lblScName As New FitLabel()
    Private ReadOnly txtScName As New BrandInput()
    Private WithEvents btnLearn As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private WithEvents btnLearnCancel As New BrandButton()
    Private WithEvents btnScDelete As New BrandButton()
    Private ReadOnly lblScInfo As New FitLabel()
    ' smart home
    Private ReadOnly cardMqtt As New CardPanel(), cardTg As New CardPanel()
    Private ReadOnly chkMqtt As New BrandCheck(), chkTg As New BrandCheck()
    Private ReadOnly lblHost As New FitLabel(), lblPort As New FitLabel(), lblUser As New FitLabel(), lblPass As New FitLabel()
    Private ReadOnly txtHost As New BrandInput(), txtUser As New BrandInput(), txtPass As New BrandInput With {.UseSystemPasswordChar = True}
    Private ReadOnly nudPort As New BrandNumber With {.Minimum = 1, .Maximum = 65535, .Value = 1883}
    Private WithEvents btnMqttSave As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly lblToken As New FitLabel(), lblChats As New FitLabel()
    Private ReadOnly txtToken As New BrandInput With {.UseSystemPasswordChar = True}, txtChats As New BrandInput()
    Private WithEvents btnPair As New BrandButton()
    Private WithEvents btnTgSave As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    ' settings
    Private ReadOnly cardKeyboard As New CardPanel(), cardGeneral As New CardPanel()
    Private ReadOnly lblIn As New FitLabel(), lblOut As New FitLabel(), lblRange As New FitLabel(), lblRangeValue As New FitLabel()
    Private WithEvents cboIn As New BrandCombo()
    Private ReadOnly cboOut As New BrandCombo()
    Private WithEvents btnRefresh As New BrandButton(), btnConnect As New BrandButton With {.Kind = BrandButton.Kinds.Navy}
    Private WithEvents btnMeasure As New BrandButton()
    Private ReadOnly lblLang As New FitLabel(), lblAuto As New FitLabel(), lblFolderSet As New FitLabel(), lblLan As New FitLabel()
    Private WithEvents cboLang As New BrandCombo()
    Private WithEvents chkAuto As New BrandCheck()
    ' Settings > Keyboard: ask on each start whether to measure the keyboard again (measure_ask)
    Private WithEvents chkMeasureAsk As New BrandCheck()
    Private measureAskPending As Boolean
    Private measureAskedThisRun As Boolean
    Private WithEvents btnFolder2 As New BrandButton()
    Private ReadOnly cardScreenKb As New CardPanel()
    Private ReadOnly lblCredits As New FitLabel()
    Private ReadOnly cardAbout As New CardPanel()       ' the last card of Settings: the credits
    Private ReadOnly lblLabels As New FitLabel(), lblSound As New FitLabel(), lblVolume As New FitLabel(), lblPcHint As New FitLabel()
    Private WithEvents cboLabels As New BrandCombo()
    Private WithEvents chkPcKeys As New BrandCheck()
    Private WithEvents cboSound As New BrandCombo()
    Private WithEvents trkVolume As New BrandSlider With {.Minimum = 0, .Maximum = 100, .Value = 80}
    ' ---- updates (Updater.vb) ----
    Private WithEvents updater As Updater
    Private ReadOnly lblUpdate As New FitLabel(), lblUpdateState As New FitLabel()
    Private WithEvents btnCheckUpdate As New BrandButton(), btnUpdate As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private updateBusy As Boolean
    ' ---- end updates ----

    ' notes played from the screen (mouse or computer keys), so they are released correctly
    Private ReadOnly screenHeld As New Dictionary(Of Integer, Integer)   ' scan code (or -1 for the mouse) -> note
    Private pedalFromScreen As Boolean

    Public Sub New(Optional hidden As Boolean = False)
        startHidden = hidden
        ' started next to the clock: the first show (which runs the Shown work) is invisible, then hidden
        If hidden Then Opacity = 0
        AppPaths.Prepare()
        LoadSettings()
        ' ---- first-run language: the installer writes ui_lang; a portable copy follows Windows ----
        Dim uiLang = Setting("ui_lang")
        If uiLang = "" Then uiLang = If(Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName = "he", "he", "en")
        Lang.Hebrew = uiLang = "he"
        ' ---- end first-run language ----
        player = New SongPlayer(piano)
        shortcuts = New Shortcuts(AppPaths.ShortcutsFile)
        bot = New TelegramBot(Me)
        BuildUi()
        updater = New Updater(AddressOf Setting, AddressOf SaveSetting)     ' updates (Updater.vb)
        RefreshUpdateViews()
    End Sub

    ' =====================================================================
    ' Building the window
    ' =====================================================================

    Private Sub BuildUi()
        building = True
        SuspendLayout()
        Brand.LoadFonts()
        Text = "Armonico"
        Icon = Brand.LoadIcon()
        BackColor = Page
        Font = UiFont(10)
        AutoScaleMode = AutoScaleMode.None      ' the layout scales itself (see DoLayoutAll)
        MinimumSize = New Size(1100, 700)
        ClientSize = New Size(1280, 780)
        StartPosition = FormStartPosition.CenterScreen
        DoubleBuffered = True
        KeyPreview = True

        rail.Logo = Brand.LoadImage("icon-light.png")
        rail.LogoDark = Brand.LoadImage("icon-dark.png")
        band.Logo = Brand.LoadImage("logo-dark.png")
        AddHandler rail.PageSelected, AddressOf ShowPage
        AddHandler rail.LessonsClicked, Sub() OpenLessons(False)
        ' the header's theme button switches between light and dark, its language button between
        ' English and Hebrew, through the same settings as the Settings page
        AddHandler rail.ThemeClicked, Sub() shellCboTheme.SelectedIndex = If(Brand.Dark, CInt(Brand.ThemeModes.Light), CInt(Brand.ThemeModes.Dark))
        AddHandler rail.LangClicked, Sub() cboLang.SelectedIndex = If(Lang.Hebrew, 0, 1)
        Controls.Add(rail)
        Controls.Add(band)
        Controls.Add(kb)

        For i = 0 To 5
            Dim p As New SmoothScrollPanel With {.BackColor = Page, .Visible = (i = 0)}
            pages.Add(p)
            Controls.Add(p)
        Next

        pages(0).Controls.AddRange({homeSongs, lessonCard, alarmCard})
        ' the folder opens from the "Open folder" link in the songs card; btnFolder stays for Settings' wiring only
        btnFolder.Visible = False
        pages(1).Controls.AddRange({allSongs, btnFolder})
        cardAlarm.Controls.AddRange({chkAlarm, lblAlarmTime, dtpAlarm, lblAlarmSong, cboAlarmSong, lblStopKey, nudStopKey, lblStopKeyName, chkStopPedal, lblAlarmNote})
        ' the list keeps the file names (saved as alarm_song) and shows the songs' titles
        cboAlarmSong.FormattingEnabled = True
        AddHandler scList.MouseClick, Sub() Post(Sub() UpdateShortcutButtons())
        AddHandler cboAlarmSong.Format, Sub(o, fe) fe.Value = SongTitles.Title(CStr(fe.ListItem))
        pages(2).Controls.Add(cardAlarm)
        cardShortcuts.Controls.AddRange({scList, lblScName, txtScName, btnLearn, btnLearnCancel, btnScDelete, lblScInfo})
        pages(3).Controls.Add(cardShortcuts)
        cardMqtt.Controls.AddRange({chkMqtt, lblHost, txtHost, lblPort, nudPort, lblUser, txtUser, lblPass, txtPass, btnMqttSave})
        cardTg.Controls.AddRange({chkTg, lblToken, txtToken, lblChats, txtChats, btnPair, btnTgSave})
        pages(4).Controls.AddRange({cardMqtt, cardTg})
        IntegrationsBuild()
        cardKeyboard.Controls.AddRange({lblIn, cboIn, lblOut, cboOut, btnRefresh, btnConnect, lblRange, lblRangeValue, btnMeasure, chkMeasureAsk})
        cardGeneral.Controls.AddRange({lblLang, cboLang, lblAuto, chkAuto, lblFolderSet, btnFolder2, lblLan, chkLan, btnLan})
        cardGeneral.Controls.AddRange({lblUpdate, btnCheckUpdate, btnUpdate, lblUpdateState})       ' updates
        cardScreenKb.Controls.AddRange({lblLabels, cboLabels, chkPcKeys, lblPcHint, lblSound, cboSound, lblVolume, trkVolume})
        cardAbout.Controls.Add(lblCredits)
        pages(5).Controls.Add(cardAbout)
        pages(5).Controls.AddRange({cardKeyboard, cardGeneral, cardScreenKb})

        For Each l In {lblAlarmTime, lblAlarmSong, lblStopKey, lblStopKeyName, lblScName, lblHost, lblPort, lblUser, lblPass,
                       lblToken, lblChats, lblIn, lblOut, lblRange, lblRangeValue, lblLang, lblAuto, lblFolderSet, lblLan, lblLabels, lblSound, lblVolume, lblUpdate}
            ' >>> shell
            l.BackColor = CardFill : l.ForeColor = Ink : l.TextAlign = ContentAlignment.MiddleLeft
            If l IsNot lblStopKeyName AndAlso l IsNot lblRangeValue Then l.Fit = False   ' the columns are as wide as their longest label
            ' <<< shell
        Next
        For Each l In {lblAlarmNote, lblScInfo, lblPcHint, lblCredits, lblUpdateState}
            ' >>> shell
            l.BackColor = CardFill : l.ForeColor = InkSoft
            ' <<< shell
        Next
        For Each c In {chkAlarm, chkStopPedal, chkMqtt, chkTg, chkAuto, chkPcKeys, chkMeasureAsk}
            ' >>> shell
            c.BackColor = CardFill : c.ForeColor = Ink
            ' <<< shell
        Next
        ' >>> shell
        trkVolume.BackColor = CardFill
        ' <<< shell
        lblStopKeyName.ForeColor = InkSoft
        cboLang.Items.AddRange({"English", "עברית"})

        trayIcon.Icon = Icon
        trayIcon.Text = "Armonico"
        trayIcon.Visible = True
        AddHandler trayIcon.DoubleClick, Sub() ShowWindow()

        ' the computer keys play the on-screen keyboard (see PreFilterMessage)
        Application.AddMessageFilter(New PcKeysFilter(Me))

        ' >>> actions
        ActionsBuildUi()
        ' <<< actions
        ' >>> songs
        SongsBuildUi()
        ' <<< songs
        ApplyTexts()
        ResumeLayout()
        building = False
    End Sub

    ' All texts, in the chosen language. Called at start and when the language changes.
    Private Sub ApplyTexts()
        nudStopKey.Mirror(Lang.Hebrew) : nudPort.Mirror(Lang.Hebrew)
        Dim he = Lang.Hebrew
        RightToLeft = If(he, RightToLeft.Yes, RightToLeft.No)
        For Each v As PaintedControl In New PaintedControl() {rail, band, homeSongs, allSongs, lessonCard, alarmCard, scList}
            v.Rtl = he
        Next
        For Each c In {cardAlarm, cardShortcuts, cardMqtt, cardTg, cardKeyboard, cardGeneral, cardScreenKb}
            c.Rtl = he
        Next
        kb.RightToLeft = RightToLeft.No      ' the piano itself is never mirrored
        rail.Items.Clear()
        rail.Items.AddRange({T("nav_home"), T("nav_songs"), T("nav_alarm"), T("nav_shortcuts"), T("nav_smart"), T("nav_settings")})
        rail.LessonsText = T("nav_lessons")
        rail.LangText = If(Lang.Hebrew, "EN", "HE")
        band.StopText = T("btn_stop")
        For Each s In {homeSongs, allSongs}
            s.Title = T("songs_title") : s.AllText = T("songs_all") : s.LearningText = T("songs_learning") : s.EmptyText = T("songs_empty_learning")
        Next
        alarmCard.AlarmTitle = T("nav_alarm") : alarmCard.TodayTitle = T("today") : alarmCard.EmptyText = T("today_empty")
        lessonCard.Title = T("lesson_title") : lessonCard.EmptyHint = T("lesson_first_hint") : lessonCard.LinkText = T("lesson_browser")
        btnStop.Text = T("btn_stop")
        btnFolder.Text = T("set_folder") : btnFolder2.Text = T("set_open")
        ' >>> songs
        SongsApplyTexts()
        ' <<< songs
        cardAlarm.Title = T("alarm_title")
        chkAlarm.Text = T("alarm_on") : lblAlarmTime.Text = T("alarm_time") : lblAlarmSong.Text = T("alarm_song")
        lblStopKey.Text = T("alarm_stop") : lblAlarmNote.Text = T("alarm_note") : chkStopPedal.Text = T("alarm_stop_pedal")
        cardShortcuts.Title = T("sc_title") : cardShortcuts.Hint = T("sc_hint")
        lblScName.Text = T("sc_name") : btnLearn.Text = T("sc_learn") : btnLearnCancel.Text = T("sc_cancel") : btnScDelete.Text = T("sc_delete")
        scList.EmptyText = T("sc_empty")
        ' >>> actions
        ActionsApplyTexts()
        ' <<< actions
        cardMqtt.Title = T("smart_mqtt") : cardMqtt.Hint = T("smart_mqtt_hint")
        cardTg.Title = T("smart_tg") : cardTg.Hint = T("smart_tg_hint")
        ' a switch says what it does (not "On" next to an off switch)
        chkMqtt.Text = T("smart_mqtt_switch") : chkTg.Text = T("smart_tg_switch")
        lblHost.Text = T("f_host") : lblPort.Text = T("f_port") : lblUser.Text = T("f_user") : lblPass.Text = T("f_pass")
        lblToken.Text = T("f_token") : lblChats.Text = T("f_chats") : btnPair.Text = T("f_pair")
        btnMqttSave.Text = T("f_save") : btnTgSave.Text = T("f_save")
        IntegrationsTexts()
        cardKeyboard.Title = T("set_keyboard") : cardGeneral.Title = T("set_general") : cardScreenKb.Title = T("set_screenkb")
        lblIn.Text = T("set_in") : lblOut.Text = T("set_out") : btnRefresh.Text = T("set_refresh")
        lblRange.Text = T("set_range") : btnMeasure.Text = T("set_measure") : chkMeasureAsk.Text = T("set_measure_ask")
        lblLang.Text = T("set_lang") : lblAuto.Text = T("set_autostart") : chkAuto.Text = "" : lblFolderSet.Text = T("set_folder")
        lblLabels.Text = T("set_labels") : chkPcKeys.Text = T("set_pckeys") : lblPcHint.Text = T("set_pckeys_hint")
        lblSound.Text = T("set_sound") : lblVolume.Text = T("set_volume")
        lblCredits.Text = T("credits")
        cardAbout.Title = T("about_title") : cardAbout.Rtl = Lang.Hebrew
        lblUpdate.Text = T("set_updates") : btnCheckUpdate.Text = T("upd_check_btn") : btnUpdate.Text = T("upd_install_btn")   ' updates
        RefreshUpdateViews()
        LanApplyTexts()
        Dim keepLabels = cboLabels.SelectedIndex, keepSound = cboSound.SelectedIndex
        cboLabels.Items.Clear() : cboLabels.Items.AddRange({T("lbl_numbers"), T("lbl_letters"), T("lbl_doremi"), T("lbl_pc"), T("lbl_none")})
        cboSound.Items.Clear() : cboSound.Items.AddRange({T("snd_keyboard"), T("snd_computer"), T("snd_both")})
        building = True
        cboLabels.SelectedIndex = Math.Max(0, keepLabels) : cboSound.SelectedIndex = Math.Max(0, keepSound)
        building = False
        kb.PedalLabel = T("pedal")
        ' >>> shell
        ' the tray menu, the shell settings card, the connect screen and the Jump List (MainForm.Shell.vb)
        ShellApplyTexts()
        ' <<< shell
        UpdateConnectButton()
        RefreshShortcutList()
        RefreshStatusViews()
        UpdateLessonCard()
        DoLayoutAll()
        Invalidate(True)
    End Sub

    ' ---------- layout ----------

    Protected Overrides Sub OnResize(e As EventArgs)
        MyBase.OnResize(e)
        If Not building AndAlso pages.Count > 0 AndAlso WindowState <> FormWindowState.Minimized Then DoLayoutAll()
    End Sub

    ' x measured from the left in English and from the right in Hebrew; all numbers
    ' are at the 1280 x 780 design size and get multiplied by the window's scale
    Private Sub Put(c As Control, x As Double, y As Double, w As Double, h As Double)
        PutPx(c, Brand.Px(x), Brand.Px(y), Brand.Px(w), Brand.Px(h))
    End Sub

    ' A field (30) or a button (38) grows with the text size, around the same middle, so larger
    ' text does not touch its edges; other heights (labels, lists, cards) are set by their callers
    Private Shared Function GrowForText(c As Control, ByRef y As Integer, h As Integer) As Integer
        If Brand.TextScale <= 1.01F OrElse Not (TypeOf c Is TextBoxBase OrElse TypeOf c Is ComboBox OrElse TypeOf c Is BrandButton OrElse
                                                 TypeOf c Is NumericUpDown OrElse TypeOf c Is TimeBox OrElse TypeOf c Is BrandInput) Then Return h
        If h <> Brand.Px(30) AndAlso h <> Brand.Px(38) AndAlso h <> Brand.Px(40) Then Return h
        Dim grown = CInt(h * Math.Min(1.25F, Brand.TextScale))
        y -= (grown - h) \ 2
        Return grown
    End Function

    ' Same, but in real pixels (for things sized from the window itself)
    ' The width of a label column: the default, or the longest label in it
    Private alarmLabelW As Integer

    Private Shared Function LabelColumn(min As Integer, ParamArray labels As Control()) As Integer
        Dim w = min
        For Each l In labels
            w = Math.Max(w, TextRenderer.MeasureText(l.Text, l.Font).Width + Brand.Px(8))
        Next
        Return w
    End Function

    Private Sub PutPx(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        h = GrowForText(c, y, h)
        Dim pw = If(c.Parent IsNot Nothing, c.Parent.ClientSize.Width, ClientSize.Width)
        c.SetBounds(If(Lang.Hebrew, pw - x - w, x), y, w, h)
    End Sub

    Private lastScale As Single = 0

    Private Sub DoLayoutAll()
        ' how much bigger than the design size the window is (1 = 1280 x 780)
        Brand.Scale = CSng(Math.Max(0.86, Math.Min(1.8, Math.Min(ClientSize.Width / 1280.0, ClientSize.Height / 780.0))))
        If Math.Abs(Brand.Scale - lastScale) > 0.01 Then
            lastScale = Brand.Scale
            ScaleFonts(Me)
        End If
        ' >>> actions
        If pages.Count > 5 Then pages(5).AutoScrollPosition = Point.Empty
        ' <<< actions
        SuspendLayout()
        ' the header across the top, the band under it, the page, and the live keyboard at the bottom
        Dim headH = Brand.Px(62)
        Dim cw = ClientSize.Width
        Dim ch = ClientSize.Height
        Dim bandH = Brand.Px(124)
        Dim kbH = Math.Max(Brand.Px(150), CInt(ch * 0.22))
        PutPx(rail, 0, 0, cw, headH)
        PutPx(band, 0, headH, cw, bandH)
        PutPx(kb, 0, ch - kbH, cw, kbH)
        For Each p In pages
            PutPx(p, 0, headH + bandH, cw, ch - kbH - bandH - headH)
        Next
        Dim pw = cw, ph = ch - kbH - bandH - headH
        Dim m = Brand.Px(22)
        Dim top = Brand.Px(10)

        ' home: three cards side by side, as on the lesson screen
        Dim usable = pw - m * 2
        Dim w1 = CInt(usable * 0.39), w2 = CInt(usable * 0.32)
        Dim w3 = usable - w1 - w2
        Dim cardH = ph - top - Brand.Px(4)
        PutPx(homeSongs, m, top, w1, cardH)
        PutPx(lessonCard, m + w1, top, w2, cardH)
        PutPx(alarmCard, m + w1 + w2, top, w3, cardH)

        ' songs page: the list card and, beside it, a card with the actions
        Dim side = Brand.Px(240)
        PutPx(allSongs, m, top, pw - m * 2 - side, cardH)
        ' >>> songs
        SongsLayout(pw - m - side, top, side, cardH)
        ' <<< songs

        ' card helpers: fields inside a card start below its title
        Dim half = (pw - m * 2) \ 2
        Dim cardTop = top

        ' alarm page
        PutPx(cardAlarm, m, cardTop, Math.Min(Brand.Px(640), pw - m * 2), Math.Min(ph - top * 2, Brand.Px(400)))
        ' one label column for the alarm row: this card and "Alarm options" beside it (ShellLayoutAlarm)
        alarmLabelW = LabelColumn(Brand.Px(140), lblAlarmTime, lblAlarmSong, lblStopKey, shellLblSongMode, shellLblPower)
        Dim ax0 = Brand.Px(30), afx = ax0 + alarmLabelW + Brand.Px(8), afw = cardAlarm.Width - afx - Brand.Px(40)
        Put(chkAlarm, 30, 56, 300, 28)
        PutPx(lblAlarmTime, ax0, Brand.Px(96), alarmLabelW, Brand.Px(30)) : PutPx(dtpAlarm, afx, Brand.Px(96), Brand.Px(110), Brand.Px(30))
        PutPx(lblAlarmSong, ax0, Brand.Px(138), alarmLabelW, Brand.Px(30)) : PutPx(cboAlarmSong, afx, Brand.Px(138), afw, Brand.Px(30))
        PutPx(lblStopKey, ax0, Brand.Px(180), alarmLabelW, Brand.Px(30)) : PutPx(nudStopKey, afx, Brand.Px(180), Brand.Px(110), Brand.Px(30)) : PutPx(lblStopKeyName, afx + Brand.Px(122), Brand.Px(180), Math.Max(Brand.Px(60), afw - Brand.Px(122)), Brand.Px(30))
        Put(chkStopPedal, 30, 222, 580, 30)
        Put(lblAlarmNote, 30, 262, 580, 110)

        ' shortcuts page
        ' the whole width, as the other pages; the list fills the card down to the edit row
        Dim scW = pw - m * 2
        PutPx(cardShortcuts, m, cardTop, scW, ph - top * 2)
        Dim scH = cardShortcuts.Height
        Dim sx = Brand.Px(30)
        PutPx(scList, sx, Brand.Px(96), scW - sx * 2, Math.Max(Brand.Px(60), scH - Brand.Px(96) - Brand.Px(140)))
        Dim by = scH - Brand.Px(124)
        PutPx(lblScName, sx, by, Brand.Px(80), Brand.Px(34)) : PutPx(txtScName, sx + Brand.Px(84), by + Brand.Px(3), Brand.Px(220), Brand.Px(30))
        PutPx(btnLearn, sx + Brand.Px(316), by, Brand.Px(180), Brand.Px(38)) : PutPx(btnLearnCancel, sx + Brand.Px(506), by, Brand.Px(110), Brand.Px(38))
        PutPx(btnScDelete, scW - sx - Brand.Px(110), by, Brand.Px(110), Brand.Px(38))
        PutPx(lblScInfo, sx, by + Brand.Px(46), scW - sx * 2, Brand.Px(60))

        ' smart home page
        ' the cards are as tall as their rows and buttons; a low window scrolls the page instead of cutting them
        Dim smartH = Brand.Px(460)
        pages(4).AutoScrollPosition = Point.Empty
        pages(4).AutoScrollMargin = New Size(0, Brand.Px(16))
        PutPx(cardMqtt, m, cardTop, half, smartH)
        PutPx(cardTg, m + half, cardTop, half, smartH)
        ' the label column is as wide as its longest label, so no label is shrunk to fit (large text sizes)
        Dim lx = Brand.Px(30), lw = LabelColumn(Brand.Px(130), lblHost, lblPort, lblUser, lblPass, lblToken, lblChats)
        Dim tx = lx + lw + Brand.Px(10), tw = half - tx - Brand.Px(34)
        ' the rows start under the longer of the two hints
        Dim r0 = Math.Max(Brand.Px(96), Math.Max(cardMqtt.HintBottom(), cardTg.HintBottom()) + Brand.Px(8))
        Dim extra = r0 - Brand.Px(96)
        Dim rows = {r0, r0 + Brand.Px(40), r0 + Brand.Px(80), r0 + Brand.Px(120), r0 + Brand.Px(160)}
        If extra > 0 Then smartH += extra : cardMqtt.Height = smartH : cardTg.Height = smartH
        PutPx(chkMqtt, lx, rows(0), half - lx - Brand.Px(34), Brand.Px(30))
        PutPx(lblHost, lx, rows(1), lw, Brand.Px(30)) : PutPx(txtHost, tx, rows(1), tw, Brand.Px(30))
        PutPx(lblPort, lx, rows(2), lw, Brand.Px(30)) : PutPx(nudPort, tx, rows(2), Brand.Px(100), Brand.Px(30))
        PutPx(lblUser, lx, rows(3), lw, Brand.Px(30)) : PutPx(txtUser, tx, rows(3), tw, Brand.Px(30))
        PutPx(lblPass, lx, rows(4), lw, Brand.Px(30)) : PutPx(txtPass, tx, rows(4), tw, Brand.Px(30))
        PutPx(btnMqttSave, half - Brand.Px(34) - Brand.Px(120), smartH - Brand.Px(64), Brand.Px(120), Brand.Px(38))
        PutPx(chkTg, lx, rows(0), half - lx - Brand.Px(34), Brand.Px(30))
        PutPx(lblToken, lx, rows(1), lw, Brand.Px(30)) : PutPx(txtToken, tx, rows(1), tw, Brand.Px(30))
        PutPx(lblChats, lx, rows(2), lw, Brand.Px(30)) : PutPx(txtChats, tx, rows(2), tw, Brand.Px(30))
        PutPx(btnPair, tx, rows(3), Brand.Px(200), Brand.Px(38))
        PutPx(btnTgSave, half - Brand.Px(34) - Brand.Px(120), smartH - Brand.Px(64), Brand.Px(120), Brand.Px(38))

        ' settings page: keyboard and general on top, the on-screen keyboard below
        ' as tall as the last row needs: the update message (two lines or more) and the UAC switch grow with the text size
        Dim updH = Math.Max(Brand.Px(46), TextRenderer.MeasureText(lblUpdateState.Text, lblUpdateState.Font, New Size(Math.Max(10, half - lx * 2 - Brand.Px(8)), 2000), TextFormatFlags.WordBreak).Height + Brand.Px(6))
        Dim uacNeed = TextRenderer.MeasureText(chkAutoUac.Text, chkAutoUac.Font, New Size(Math.Max(10, half - Brand.Px(88)), 2000), TextFormatFlags.WordBreak).Height + Brand.Px(6)
        Dim setH1 = Math.Max(Brand.Px(364), Math.Max(Brand.Px(262) + updH, Brand.Px(272) + uacNeed) + Brand.Px(34))
        PutPx(cardKeyboard, m, cardTop, half, setH1)
        PutPx(cardGeneral, m + half, cardTop, half, setH1)
        PutPx(cardScreenKb, m, cardTop + setH1, half * 2, Math.Max(Brand.Px(150), Math.Min(ph - cardTop - setH1 - top, Brand.Px(230))))
        ' one label column for the whole row of cards (Keyboard and General), so their fields line up
        Dim klw = LabelColumn(Brand.Px(130), lblIn, lblOut, lblRange, lblLang, lblAuto, lblFolderSet, lblLan, lblUpdate)
        Dim kx = lx + klw + Brand.Px(8), kw = half - kx - Brand.Px(34)
        PutPx(lblIn, lx, Brand.Px(56), klw, Brand.Px(30)) : PutPx(cboIn, kx, Brand.Px(56), kw, Brand.Px(30))
        PutPx(lblOut, lx, Brand.Px(94), klw, Brand.Px(30)) : PutPx(cboOut, kx, Brand.Px(94), kw, Brand.Px(30))
        PutPx(btnRefresh, kx, Brand.Px(134), Brand.Px(120), Brand.Px(38)) : PutPx(btnConnect, kx + Brand.Px(130), Brand.Px(134), Brand.Px(140), Brand.Px(38))
        PutPx(lblRange, lx, Brand.Px(186), klw, Brand.Px(30)) : PutPx(lblRangeValue, kx, Brand.Px(186), kw - Brand.Px(150), Brand.Px(30))
        PutPx(btnMeasure, half - Brand.Px(34) - Brand.Px(140), Brand.Px(182), Brand.Px(140), Brand.Px(38))
        PutPx(chkMeasureAsk, lx, Brand.Px(228), half - lx - Brand.Px(34), Brand.Px(40))
        Dim glw = klw, gx = lx + glw + Brand.Px(8)
        PutPx(lblLang, lx, Brand.Px(56), glw, Brand.Px(30)) : PutPx(cboLang, gx, Brand.Px(56), half - gx - Brand.Px(34), Brand.Px(30))   ' the column's width, as the other fields
        PutPx(lblAuto, lx, Brand.Px(98), glw, Brand.Px(30)) : PutPx(chkAuto, gx, Brand.Px(98), Brand.Px(160), Brand.Px(30))
        PutPx(lblFolderSet, lx, Brand.Px(140), glw, Brand.Px(30)) : PutPx(btnFolder2, gx, Brand.Px(136), Brand.Px(120), Brand.Px(38))
        ' the same grid as the rows above: the label, then the switch, then a normal-width button
        PutPx(lblLan, lx, Brand.Px(184), glw, Brand.Px(30)) : PutPx(chkLan, gx, Brand.Px(184), Brand.Px(60), Brand.Px(30))
        PutPx(btnLan, (gx + Brand.Px(68)), Brand.Px(180), Math.Min(Brand.Px(170), half - (gx + Brand.Px(68)) - Brand.Px(34)), Brand.Px(38))
        ' ---- updates row (below the LAN row) ----
        PutPx(lblUpdate, lx, Brand.Px(226), glw, Brand.Px(30)) : PutPx(btnCheckUpdate, gx, Brand.Px(222), Brand.Px(130), Brand.Px(38))
        PutPx(btnUpdate, (gx + Brand.Px(140)), Brand.Px(222), Brand.Px(110), Brand.Px(38))
        PutPx(lblUpdateState, lx, Brand.Px(262), half - lx * 2, updH)   ' a GitHub message can be long
        ' ---- end updates row ----
        Dim colB = half
        ' the on-screen keyboard card: one label column for its two halves (labels, sound and volume)
        Dim slw = LabelColumn(Brand.Px(100), lblLabels, lblSound, lblVolume)
        PutPx(lblLabels, lx, Brand.Px(56), slw, Brand.Px(30)) : PutPx(cboLabels, lx + slw + Brand.Px(10), Brand.Px(56), Brand.Px(220), Brand.Px(30))
        PutPx(chkPcKeys, lx, Brand.Px(98), half - lx, Brand.Px(30))
        PutPx(lblPcHint, lx + Brand.Px(22), Brand.Px(130), half - lx - Brand.Px(40), Brand.Px(70))
        PutPx(lblSound, colB, Brand.Px(56), slw, Brand.Px(30)) : PutPx(cboSound, colB + slw + Brand.Px(10), Brand.Px(56), Brand.Px(200), Brand.Px(30))
        PutPx(lblVolume, colB, Brand.Px(98), slw, Brand.Px(30)) : PutPx(trkVolume, colB + slw + Brand.Px(10), Brand.Px(98), Brand.Px(240), Brand.Px(30))
        IntegrationsLayout(half, smartH, setH1, extra)
        ' the cards under the on-screen keyboard (appearance, notifications, shortcut actions) are
        ' placed by ShellLayoutCards, always after this layout, so the two never fight over them
        ShellLayoutSoon()
        ResumeLayout()
        Invalidate(True)
    End Sub

    ' standard controls (text boxes, lists) get the brand font at the window's scale
    Private Sub ScaleFonts(parent As Control)
        For Each c As Control In parent.Controls
            If TypeOf c Is PaintedControl OrElse TypeOf c Is KeyboardView OrElse TypeOf c Is BrandButton Then Continue For
            If TypeOf c Is Panel Then
                ScaleFonts(c)
                Continue For
            End If
            c.Font = UiFont(10.5F)
        Next
    End Sub

    Private Sub ShowPage(index As Integer)
        For i = 0 To pages.Count - 1
            pages(i).Visible = (i = index)
        Next
        rail.Selected = index
        rail.Invalidate()
        If index = 3 Then RefreshShortcutList()
    End Sub

    ' =====================================================================
    ' Start and stop
    ' =====================================================================

    Protected Overrides Sub OnLoad(e As EventArgs)
        MyBase.OnLoad(e)
        ' "Find my chat" needs the token first
        AddHandler txtToken.TextChanged, Sub() btnPair.Enabled = txtToken.Text.Trim() <> ""
        building = True
        kb.Lowest = SettingInt("key_low", 36)
        kb.Highest = SettingInt("key_high", 96)
        FillDevices()
        FillSongs()
        chkAlarm.Checked = Setting("alarm_on") = "1"
        Dim alarmAt As DateTime
        If DateTime.TryParse(Setting("alarm_time"), alarmAt) Then dtpAlarm.Value = DateTime.Today.Add(alarmAt.TimeOfDay) Else dtpAlarm.Value = DateTime.Today.AddHours(7)
        SelectByText(cboAlarmSong, Setting("alarm_song"))
        nudStopKey.Value = Math.Max(0, Math.Min(127, SettingInt("stop_key", kb.Lowest)))
        chkStopPedal.Checked = Setting("alarm_stop_pedal") = "1"
        shortcuts.StopKey = CInt(nudStopKey.Value)
        cboLang.SelectedIndex = If(Lang.Hebrew, 1, 0)
        chkAuto.Checked = AppPaths.StartWithWindows
        chkMeasureAsk.Checked = Setting("measure_ask") = "1"       ' off unless turned on: the measuring is kept between runs
        ' the window comes back the size it was left
        If SettingInt("win_w", 0) >= MinimumSize.Width AndAlso SettingInt("win_h", 0) >= MinimumSize.Height Then
            Size = New Size(SettingInt("win_w", Width), SettingInt("win_h", Height))
        End If
        If Setting("win_max") = "1" Then WindowState = FormWindowState.Maximized
        ' >>> shell
        ' the screen keyboard shows the computer keys unless the user chose otherwise
        cboLabels.SelectedIndex = Math.Max(0, Math.Min(4, SettingInt("kb_labels", CInt(KeyboardView.LabelModes.ComputerKeys))))
        ' <<< shell
        chkPcKeys.Checked = Setting("kb_pckeys") <> "0"
        cboSound.SelectedIndex = Math.Max(0, Math.Min(2, SettingInt("kb_sound", 0)))
        trkVolume.Value = Math.Max(0, Math.Min(100, SettingInt("kb_volume", 80)))
        computerSound = New ComputerSoundAdapter()
        computerSound.Volume = trkVolume.Value / 100.0
        kb.Labels = CType(cboLabels.SelectedIndex, KeyboardView.LabelModes)
        kb.PcBase = Math.Max(kb.PcBaseMin, Math.Min(kb.PcBaseMax, 48))
        Dim ms = MqttSettings.Load(settings)
        chkMqtt.Checked = ms.Enabled : txtHost.Text = ms.Host : nudPort.Value = Math.Max(1, Math.Min(65535, ms.Port))
        txtUser.Text = ms.Username : txtPass.Text = ms.Password
        Dim ts = TelegramSettings.LoadFrom(settings)
        chkTg.Checked = ts.Enabled : txtToken.Text = ts.Token : txtChats.Text = ts.ChatListText() : btnPair.Enabled = ts.Token.Trim() <> ""
        building = False
        ' >>> actions
        ActionsLoad()
        ' <<< actions
        UpdateRangeLabel()
        UpdateKeyboardInfo()
        UpdateAlarmViews()
        DoLayoutAll()
        shortcuts.Reload()
        AddFeed(T("ev_started"))

        If ms.Enabled Then mqtt.Start(ms)
        If ts.Enabled AndAlso ts.Token <> "" Then
            bot.ApplySettings(ts)
            bot.Start()
        End If

        ' connect by itself to the keyboard used last time, or to the only one there is
        Dim inputs = PianoLink.InputNames()
        If Setting("input") <> "" AndAlso inputs.Contains(Setting("input")) Then
            ConnectNow(Setting("input"), Setting("output"))
        ElseIf Setting("input") = "" AndAlso inputs.Count = 1 Then
            ConnectNow(inputs(0), MatchingOutput(inputs(0)))
        ' >>> shell
        ' with no device the home page shows the connect screen; with several, Automatic picks one
        ElseIf Setting("input") = "" AndAlso inputs.Count > 1 AndAlso Not ShellAutoInput() Then
        ' <<< shell
            ShowPage(5)       ' first run with several MIDI devices: let the user pick
        End If
        IntegrationsStart()
        tmrWatchdog.Start()
        tmrTick.Start()
        LanLoad()
        updater.Start()            ' updates: a quiet daily check, never an install by itself
        LessonsStart()
    End Sub

    Protected Overrides Sub OnShown(e As EventArgs)
        MyBase.OnShown(e)
        If startHidden Then
            Hide()
            Opacity = 1
        End If
        If measureAskPending AndAlso Not startHidden Then Post(Sub() AskMeasureAgain())
    End Sub

    ' The X button hides the window, because the alarm and the shortcuts only
    ' work while the program runs. "Exit" in the tray menu really closes it.
    Protected Overrides Sub OnFormClosing(e As FormClosingEventArgs)
        ' >>> shell
        ' close_action: ask (first time, a branded dialog) / tray / exit
        Dim shellChoice = CloseDialog.Choices.Tray
        If Not reallyExit AndAlso e.CloseReason = CloseReason.UserClosing Then shellChoice = ShellDecideClose()
        If shellChoice = CloseDialog.Choices.Cancel Then
            e.Cancel = True
            Return
        End If
        If shellChoice = CloseDialog.Choices.Exit Then reallyExit = True : CrashGuard.Closing = True
        ' <<< shell
        If Not reallyExit AndAlso e.CloseReason = CloseReason.UserClosing Then
            e.Cancel = True
            If WindowState <> FormWindowState.Minimized Then settings("win_max") = If(WindowState = FormWindowState.Maximized, "1", "0") : SaveSettings()
            Hide()
            If Not trayHintShown Then
                ShowNotice("tray", T("tray_hint_t"), T("tray_hint"))
                trayHintShown = True
            End If
            Return
        End If
        settings("win_max") = If(WindowState = FormWindowState.Maximized, "1", "0")
        If WindowState = FormWindowState.Normal Then
            settings("win_w") = Width.ToString()
            settings("win_h") = Height.ToString()
        End If
        SaveSettings()
        player.StopPlaying()
        ' say goodbye on MQTT and stop Telegram, but never hang the closing window
        Task.WaitAll({mqtt.StopAsync(), bot.StopAsync()}, 3000)
        lessons.Dispose()
        piano.Dispose()
        TryCast(computerSound, IDisposable)?.Dispose()
        updater.Dispose()          ' updates
        trayIcon.Visible = False
        MyBase.OnFormClosing(e)
    End Sub

    Private Sub ShowWindow()
        Show()
        ' a hidden window keeps its state; only a minimized one comes back, as it was before (maximized or not)
        If WindowState = FormWindowState.Minimized Then WindowState = If(Setting("win_max") = "1", FormWindowState.Maximized, FormWindowState.Normal)
        Activate()
        If measureAskPending Then Post(Sub() AskMeasureAgain())
        If shellWelcomePending Then shellWelcomePending = False : Post(Sub() ShellShowWelcome())
    End Sub

    ' =====================================================================
    ' Keyboard connection
    ' =====================================================================

    Private Sub FillDevices()
        cboIn.Items.Clear() : cboOut.Items.Clear()
        ' >>> shell
        cboIn.Items.Add(T("dev_auto")) : cboOut.Items.Add(T("dev_auto"))
        ' <<< shell
        For Each n In PianoLink.InputNames() : cboIn.Items.Add(n) : Next
        For Each n In PianoLink.OutputNames() : cboOut.Items.Add(n) : Next
        If Not SelectByText(cboIn, Setting("input")) AndAlso cboIn.Items.Count > 0 Then cboIn.SelectedIndex = 0
        If Not SelectByText(cboOut, Setting("output")) AndAlso cboIn.SelectedItem IsNot Nothing Then
            SelectByText(cboOut, MatchingOutput(cboIn.SelectedItem.ToString()))
        End If
        ' >>> shell
        ShellSelectAutoItems()
        ' <<< shell
    End Sub

    ' Most keyboards show up with the same name for keys in and sound out
    Private Shared Function MatchingOutput(inName As String) As String
        Dim outs = PianoLink.OutputNames()
        If outs.Contains(inName) Then Return inName
        Return If(outs.FirstOrDefault(Function(o) Not o.StartsWith("Microsoft GS")), If(outs.FirstOrDefault(), ""))
    End Function

    Private Sub cboIn_SelectedIndexChanged(sender As Object, e As EventArgs) Handles cboIn.SelectedIndexChanged
        If Not building AndAlso cboIn.SelectedItem IsNot Nothing Then SelectByText(cboOut, MatchingOutput(cboIn.SelectedItem.ToString()))
    End Sub

    Private Sub btnRefresh_Click(sender As Object, e As EventArgs) Handles btnRefresh.Click
        FillDevices()
    End Sub

    Private Sub btnConnect_Click(sender As Object, e As EventArgs) Handles btnConnect.Click
        If piano.IsConnected Then
            wantConnected = False
            StopPlayback(StoppedBy.KeyboardDisconnected)
            piano.Disconnect()
            mqtt.PublishStatus(PianoStatus.Disconnected)
            lessons.SetKeyboardStatus(PianoStatus.Disconnected)
            RefreshStatusViews()
        ElseIf cboIn.SelectedItem IsNot Nothing Then
            ' >>> shell
            ShellConnectFromSettings()      ' understands "Automatic"
            ' <<< shell
        End If
        UpdateConnectButton()
    End Sub

    Private Sub UpdateConnectButton()
        btnConnect.Text = If(piano.IsConnected, T("set_disconnect"), T("set_connect"))
    End Sub

    Private lastCantOpen As String = ""

    Private Sub ConnectNow(inName As String, outName As String)
        If piano.Connect(inName, outName) Then
            lastCantOpen = ""
            If Setting("connect_skipped") = "1" Then settings.Remove("connect_skipped") : shellConnectSkipped = False
            wantConnected = True
            connectedAt = DateTime.Now
            settings("input") = inName
            settings("output") = outName
            SaveSettings()
            AddFeed(If(lostAt.HasValue, T("ev_back"), T("ev_connected")))
            If piano.OutputFailed Then
                AppLog.Write("Keyboard: the output " & outName & " could not be opened (busy), keys only until it connects again")
                AddFeed(T("ev_out_busy", outName), True)
            End If
            mqtt.KeyboardBack(If(lostAt.HasValue, DateTime.Now - lostAt.Value, CType(Nothing, TimeSpan?)))
            lessons.SetKeyboardStatus(PianoStatus.Online)
            If lostAt.HasValue Then NotifyKeyboard(True, DateTime.Now - lostAt.Value)
            lostAt = Nothing
            stuck?.NoteConnected(DateTime.Now)
            ' first time with this keyboard: measure it, the same way the Linux installer does
            If Setting("key_low") = "" Then StartMeasure() Else QueueMeasureAsk()
        Else
            stuck?.NoteOpenFailed(DateTime.Now)
            ' the watchdog tries again every 10 seconds; the feed says it once per device
            shellFailedPick = inName : shellFailedAt = DateTime.Now
            If lastCantOpen <> inName Then
                lastCantOpen = inName
                AddFeed(T("ev_cantopen", inName))
            End If
        End If
        UpdateConnectButton()
        RefreshStatusViews()
    End Sub

    ' The watchdog: once a second, is the keyboard still there? Back again?
    Private Sub tmrWatchdog_Tick(sender As Object, e As EventArgs) Handles tmrWatchdog.Tick
        If piano.IsConnected AndAlso Not piano.StillPresent() Then
            Dim activity = If(player.IsPlaying, If(alarmRinging, "alarm: ", "playing: ") & player.CurrentSong, "idle")
            StopPlayback(StoppedBy.KeyboardDisconnected)
            piano.Disconnect()
            CancelMeasure()
            lostAt = DateTime.Now
            mqtt.KeyboardLost("USB device removed", "watchdog", DateTime.Now - connectedAt, activity)
            stuck?.NoteLost(DateTime.Now)
            NotifyKeyboard(False, Nothing)
            lessons.SetKeyboardStatus(PianoStatus.Disconnected)
            AddFeed(T("ev_lost"))
            ' >>> shell
            ShellNotify(T("ev_lost"), NotifyKind.Keyboard)
            ' <<< shell
            RefreshStatusViews()
        ElseIf Not piano.IsConnected AndAlso wantConnected AndAlso PianoLink.InputNames().Contains(Setting("input")) AndAlso
               Not (Setting("input") = shellFailedPick AndAlso (DateTime.Now - shellFailedAt).TotalSeconds < 10) Then
            ConnectNow(Setting("input"), Setting("output"))
            FillDevices()
        End If
        StuckTick()
        UpdateLcd()
    End Sub

    ' =====================================================================
    ' Keys
    ' =====================================================================

    ' MIDI events come on a background thread; BeginInvoke moves them to the
    ' window's own thread, the only one allowed to touch the controls.
    Private Sub piano_NoteOn(note As Integer, velocity As Integer) Handles piano.NoteOn
        Post(Sub() OnKey(note, velocity))
    End Sub

    Private Sub piano_NoteOff(note As Integer) Handles piano.NoteOff
        Post(Sub() kb.Release(note))
    End Sub

    Private Sub piano_PedalChanged(isDown As Boolean) Handles piano.PedalChanged
        Post(Sub()
                        kb.PedalDown = isDown
                        kb.Invalidate()
                        mqtt.PublishPedal(If(isDown, PedalState.Down, PedalState.Up))
                        pedalDownAt = If(isDown, DateTime.Now, CType(Nothing, DateTime?))
                        pedalHoldSent = False
                        ' "Stop with the sustain pedal": the alarm and anything playing, as STOP_PEDAL=yes on Linux
                        ' (not a song of the lesson screen, unless the alarm rings: as the stop key, and as on Linux)
                        If isDown AndAlso chkStopPedal.Checked AndAlso (player.IsPlaying OrElse ShellFallbackRinging) AndAlso
                           (alarmRinging OrElse ShellFallbackRinging OrElse Not lessons.ScreenKeysActive) Then
                            AddFeed(T("ev_stoppedal"))
                            StopPlayback("Sustain pedal")
                        End If
                    End Sub)
    End Sub

    Private Sub OnKey(note As Integer, velocity As Integer)
        kb.Press(note)
        kb.HeaderText = T("last_key")
        kb.HeaderValue = $"{NoteName(note)} · {note}   " & T("velocity", velocity)
        mqtt.PublishNote(note)

        If measureStep > 0 Then
            MeasureKey(note)
            Return
        End If
        If nudStopKey.Value > 0 AndAlso note = CInt(nudStopKey.Value) AndAlso player.IsPlaying AndAlso (alarmRinging OrElse Not lessons.ScreenKeysActive) Then
            AddFeed(T("ev_stopkey"))
            StopPlayback("Stop key (" & NoteName(note) & ")")
            Return
        End If
        If player.IsPlaying Then Return        ' keys during a song are not shortcuts
        If lessons.KeysMuted Then Return       ' nor during a lesson, or while the lesson screen is open
        ' >>> actions
        If ActionsIsScreenEcho(note) Then Return   ' a screen note the keyboard echoed back is not played by hand
        ' <<< actions
        ' >>> shell
        If shellShortcutsMuted Then Return     ' muted from the tray menu
        ' <<< shell
        shortcuts.OnKey(note)
    End Sub

    ' ---------- measuring the keyboard ----------

    Private Sub StartMeasure()
        measureStep = 1
        kb.PromptText = T("measure_low")
        kb.Invalidate()
        UpdateLcd()
    End Sub

    ' Measure pressed by mistake, Esc, or the keyboard went away while measuring
    Private Sub CancelMeasure()
        If measureStep = 0 Then Return
        measureStep = 0
        kb.PromptText = ""
        kb.Invalidate()
        UpdateLcd()
    End Sub

    Private Sub MeasureKey(note As Integer)
        If measureStep = 1 Then
            measuredLow = note
            measureStep = 2
            kb.PromptText = T("measure_high")
        ElseIf note <= measuredLow Then
            kb.PromptText = T("measure_again")
        Else
            measureStep = 0
            kb.PromptText = ""
            kb.Lowest = measuredLow
            kb.Highest = note
            settings("key_low") = measuredLow.ToString()
            settings("key_high") = note.ToString()
            ' the lowest key becomes the stop key, as on Linux (install.sh:822); "no key" (0) stays as it was chosen
            If nudStopKey.Value <> 0 Then nudStopKey.Value = measuredLow
            SaveSettings()
            UpdateRangeLabel()
            PublishRange()
            AddFeed(T("ev_measured", note - measuredLow + 1), True)
            LessonsRestart()
            AskAutostartOnce()
        End If
        kb.Invalidate()
        UpdateLcd()
    End Sub

    Private Sub btnMeasure_Click(sender As Object, e As EventArgs) Handles btnMeasure.Click
        If Not piano.IsConnected Then
            Tell(T("ev_noboard"))
            Return
        End If
        StartMeasure()
    End Sub

    ' ---------- asking whether the saved measurement still fits ----------
    ' The range measured last time is kept between runs. With "ask on every start" on (off by
    ' default), the first time the keyboard connects in a run, and the window is in front,
    ' Armonico asks whether to keep that range or measure again (another keyboard, a new cable).

    Private Sub QueueMeasureAsk()
        If measureAskedThisRun OrElse Setting("measure_ask") <> "1" Then Return
        measureAskPending = True
        If IsHandleCreated AndAlso Visible AndAlso WindowState <> FormWindowState.Minimized Then Post(Sub() AskMeasureAgain())
    End Sub

    Private Sub AskMeasureAgain()
        If Not measureAskPending OrElse measureAskedThisRun OrElse building Then Return
        If Not piano.IsConnected OrElse measureStep > 0 OrElse Not Visible OrElse WindowState = FormWindowState.Minimized Then Return
        measureAskPending = False
        measureAskedThisRun = True
        Dim question = T("measure_ask_q", kb.Highest - kb.Lowest + 1, NoteName(kb.Lowest), NoteName(kb.Highest))
        If BrandMessage.Ask(Me, question, T("measure_ask_again"), T("measure_ask_keep")) Then StartMeasure()
    End Sub

    Private Sub chkMeasureAsk_CheckedChanged(sender As Object, e As EventArgs) Handles chkMeasureAsk.CheckedChanged
        If building Then Return
        settings("measure_ask") = If(chkMeasureAsk.Checked, "1", "0")
        SaveSettings()
    End Sub

    ' piano/range (retained): "36 96", the keyboard the status page draws (docs/mqtt.md)
    Private Sub PublishRange()
        If mqtt.IsConnected Then mqtt.PublishRaw(Topics.Root & "/range", $"{kb.Lowest} {kb.Highest}", True)
    End Sub

    Private Sub UpdateRangeLabel()
        lblRangeValue.Text = T("measured", kb.Highest - kb.Lowest + 1, NoteName(kb.Lowest), NoteName(kb.Highest))
    End Sub

    Private Sub AskAutostartOnce()
        If Setting("autostart_asked") = "1" Then Return
        ' >>> shell
        ' the installer already decided (it set the Run entry, or wrote installer_autostart)
        If AppPaths.StartWithWindows OrElse Setting("installer_autostart") <> "" Then
            settings("autostart_asked") = "1"
            SaveSettings()
            Return
        End If
        ' <<< shell
        settings("autostart_asked") = "1"
        Dim yes = BrandMessage.Show(Me, T("autostart_ask"), "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question) = DialogResult.Yes
        Try
            AppPaths.StartWithWindows = yes
        Catch ex As Exception
            AppLog.Write("Start with Windows: " & ex.Message)
            AddFeed(T("ev_autostart_failed"), True)
        End Try
        building = True : chkAuto.Checked = AppPaths.StartWithWindows : building = False
        SaveSettings()
    End Sub

    ' =====================================================================
    ' Timer: shortcuts, alarm, pedal hold, screen
    ' =====================================================================

    Private Sub tmrTick_Tick(sender As Object, e As EventArgs) Handles tmrTick.Tick
        shortcuts.OnIdle()
        CheckAlarm()
        If pedalDownAt.HasValue AndAlso Not pedalHoldSent AndAlso (DateTime.Now - pedalDownAt.Value).TotalSeconds >= 2 Then
            pedalHoldSent = True
            mqtt.PublishPedal(PedalState.Hold)
        End If
        If player.IsPlaying OrElse bandNotice <> "" Then UpdateLcd()
    End Sub

    Private Sub UpdateLcd()
        band.ClockText = DateTime.Now.ToString("HH:mm")
        band.ClockSub = If(chkAlarm.Checked, T("clock_alarm", dtpAlarm.Value.ToString("HH:mm"), SongTitles.Title(cboAlarmSong.SelectedItem?.ToString())), T("lcd_alarm_off"))
        ' >>> shell
        band.ShowStop = player.IsPlaying OrElse ShellFallbackRinging OrElse measureStep > 0
        band.StopText = If(measureStep > 0, T("sc_cancel"), T("btn_stop"))
        btnStop.Enabled = player.IsPlaying OrElse ShellFallbackRinging
        Dim stopTip = If(btnStop.Enabled, T("tip_stop"), "")
        If shellTips.GetToolTip(band) <> stopTip Then shellTips.SetToolTip(band, stopTip)
        ' <<< shell
        band.ShowLogo = measureStep = 0 AndAlso Not band.ShowStop
        If measureStep > 0 Then
            band.Caption = T("band_measure") : band.Title = kb.PromptText : band.Subtitle = "" : band.Progress = -1
        ElseIf player.IsPlaying Then
            band.Caption = If(alarmRinging, T("band_alarm"), T("band_playing"))
            band.Title = SongTitles.Title(player.CurrentSong)
            Dim d = player.Duration, el = player.Elapsed
            band.Subtitle = $"{Clock(el)} / {Clock(d)} · " & If(player.IsPaused, T("band_paused"), T("lcd_from", SourceText(currentSource)))
            band.Progress = If(d.TotalMilliseconds > 0, el.TotalMilliseconds / d.TotalMilliseconds, 0)
        ElseIf ShellFallbackRinging Then
            band.Caption = T("band_alarm")
            band.Title = If(shellFallback.CurrentSong = "", T("alarm_tone"), SongTitles.Title(shellFallback.CurrentSong))
            band.Subtitle = T("lcd_from", T("src_alarm_pc")) : band.Progress = -1
        ElseIf piano.IsConnected Then
            band.Caption = T("band_state") : band.Title = T("band_ready") : band.Subtitle = T("band_ready_sub") : band.Progress = -1
        Else
            band.Caption = T("band_state") : band.Title = T("band_noboard") : band.Subtitle = T("band_noboard_sub") : band.Progress = -1
        End If
        If bandNotice <> "" Then
            If DateTime.Now < bandNoticeUntil Then
                band.ShowLogo = False
                band.Subtitle = bandNotice
            Else
                bandNotice = ""
            End If
        End If
        band.Invalidate()
    End Sub

    Private Shared Function Clock(t As TimeSpan) As String
        Return $"{CInt(Math.Floor(t.TotalMinutes))}:{t.Seconds:00}"
    End Function

    ' =====================================================================
    ' Shortcuts
    ' =====================================================================

    Private Sub shortcuts_Fired(name As String, keys As String) Handles shortcuts.Fired
        lastShortcut = name
        AddFeed(T("ev_shortcut", name) & "  (" & keys & ")", True)
        ' >>> actions
        ' the shortcut's own actions run first; Home Assistant hears about it unless switched off
        If ActionsOnFired(name, keys) Then mqtt.PublishShortcut(name)
        ' <<< actions
    End Sub

    Private Sub RefreshShortcutList()
        scList.Rows.Clear()
        For Each s In shortcuts.List()
            scList.Rows.Add(New RowListView.Row With {.Key = s.Name, .Title = SongTitles.Title(s.Name) & "   ·   " & NoteNames(s.Keys),
                .Side = If(s.Mode = Shortcuts.ShortcutMode.Instant, T("sc_instant"), T("sc_pause"))})
        Next
        ' >>> actions
        ActionsDecorateList()
        ' <<< actions
        scList.Invalidate()
        UpdateShortcutButtons()
    End Sub

    ' Cancel only while learning, Delete only with a shortcut chosen
    Private Sub UpdateShortcutButtons()
        btnLearnCancel.Enabled = shortcuts.IsLearning
        btnScDelete.Enabled = scList.SelectedKey <> ""
        ' while listening the button says so and the card is framed in --sel
        btnLearn.Text = If(shortcuts.IsLearning, T("sc_listening"), T("sc_learn"))
        btnLearn.Enabled = Not shortcuts.IsLearning
        If cardShortcuts.Highlight <> shortcuts.IsLearning Then cardShortcuts.Highlight = shortcuts.IsLearning : cardShortcuts.Invalidate()
    End Sub

    Private Sub btnLearn_Click(sender As Object, e As EventArgs) Handles btnLearn.Click
        ' during a lesson the keys go to the lesson, so learning would only time out
        If lessons.KeysMuted Then lblScInfo.Text = T("sc_lesson_busy") : Return
        ' the chat's answer for a missing name names /seqlearn, which means nothing in this window
        If txtScName.Text.Trim() = "" Then lblScInfo.Text = T("sc_need_name") : txtScName.Focus() : Return
        Dim r = shortcuts.StartLearn(txtScName.Text.Trim(), "ui")
        lblScInfo.Text = If(r.Success AndAlso shortcuts.IsLearning, T("sc_learning"), Plain(r.Message))
        RefreshShortcutList()
    End Sub

    Private Sub btnLearnCancel_Click(sender As Object, e As EventArgs) Handles btnLearnCancel.Click
        lblScInfo.Text = Plain(shortcuts.CancelLearn().Message)
        UpdateShortcutButtons()
    End Sub

    Private Sub btnScDelete_Click(sender As Object, e As EventArgs) Handles btnScDelete.Click
        If scList.SelectedKey = "" Then Return
        If BrandMessage.Show(Me, T("sc_delete_ask", SongTitles.Title(scList.SelectedKey)), "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2, destructive:=True) <> DialogResult.Yes Then Return
        lblScInfo.Text = Plain(shortcuts.Delete(scList.SelectedKey).Message)
        RefreshShortcutList()
    End Sub

    ' The end of learning goes back to whoever asked: this window or a Telegram chat
    Private Sub shortcuts_LearnFinished(name As String, keys As String, message As String, requesterId As String) Handles shortcuts.LearnFinished
        ReplyTo(requesterId, message)
        RefreshShortcutList()
    End Sub

    Private Sub shortcuts_LearnCancelled(message As String, requesterId As String) Handles shortcuts.LearnCancelled
        ReplyTo(requesterId, message)
        If IsHandleCreated Then Post(Sub() UpdateShortcutButtons())
    End Sub

    Private Sub ReplyTo(requesterId As String, message As String)
        Dim chat As Long
        If Long.TryParse(requesterId, chat) AndAlso RepliesThroughHa() Then
            Reply(requesterId, message)
        ElseIf Long.TryParse(requesterId, chat) Then
            Dim unused = bot.SendMessageAsync(chat, message)
        Else
            lblScInfo.Text = Plain(message)
        End If
        AddFeed(message)
    End Sub

    ' =====================================================================
    ' Songs and the alarm
    ' =====================================================================

    Private Sub FillSongs()
        Dim files = Directory.GetFiles(AppPaths.SongsDir, "*.mid").Concat(Directory.GetFiles(AppPaths.SongsDir, "*.midi")).OrderBy(Function(f) Path.GetFileName(f)).ToList()
        ' the saved choice wins; refilling the list never rewrites it (this runs on every activation)
        Dim keep = If(Setting("alarm_song") <> "", Setting("alarm_song"), cboAlarmSong.SelectedItem?.ToString())
        Dim wasBuilding = building
        building = True
        cboAlarmSong.Items.Clear()
        homeSongs.Songs.Clear() : allSongs.Songs.Clear()
        For Each f In files
            Dim name = Path.GetFileNameWithoutExtension(f)
            If Not songLengths.ContainsKey(name) Then songLengths(name) = SongPlayer.LengthOf(f)
            Dim pct As Double = -1
            lessonProgress.TryGetValue(name, pct)
            If Not lessonProgress.ContainsKey(name) Then pct = -1
            homeSongs.Songs.Add(New SongsCard.Song With {.Name = name, .Length = Clock(songLengths(name)), .Percent = pct})
            allSongs.Songs.Add(New SongsCard.Song With {.Name = name, .Length = Clock(songLengths(name)), .Percent = pct})
            cboAlarmSong.Items.Add(name)
        Next
        alarmSongMissing = ""
        If Not SelectByText(cboAlarmSong, keep) AndAlso cboAlarmSong.Items.Count > 0 Then
            cboAlarmSong.SelectedIndex = 0
            If keep <> "" Then alarmSongMissing = keep     ' shown on the Alarm page too (UpdateAlarmViews)
            ' said once per missing song
            If keep <> "" AndAlso keep <> alarmSongMissingSaid Then
                alarmSongMissingSaid = keep
                AddFeed(T("ev_alarm_song_missing", SongTitles.Title(keep), SongTitles.Title(cboAlarmSong.Items(0).ToString())), True)
            End If
        End If
        building = wasBuilding
        allSongs.Title = T("songs_title_n", allSongs.Songs.Count)     ' the Songs page: not the tab's name again
        UpdateAlarmViews()
        MarkPlaying()
    End Sub

    Private alarmSongMissingSaid As String = ""
    Private alarmSongMissing As String = ""

    ' song name -> lesson progress in percent, filled from the lesson engine
    Private ReadOnly lessonProgress As New Dictionary(Of String, Double)(StringComparer.OrdinalIgnoreCase)

    Private Sub MarkPlaying()
        Dim current = If(player.IsPlaying, player.CurrentSong, "")
        For Each card In {homeSongs, allSongs}
            For Each s In card.Songs : s.Active = s.Name.Equals(current, StringComparison.OrdinalIgnoreCase) : Next
            card.Invalidate()
        Next
    End Sub

    Private Function FindSong(name As String) As String
        For Each ext In {".mid", ".midi"}
            Dim p = Path.Combine(AppPaths.SongsDir, name.Trim() & ext)
            If File.Exists(p) Then Return p
        Next
        ' case does not matter, as on Linux
        Return Directory.GetFiles(AppPaths.SongsDir).FirstOrDefault(
            Function(f) Path.GetFileNameWithoutExtension(f).Equals(name.Trim(), StringComparison.OrdinalIgnoreCase))
    End Function

    Private Sub SongRowActivated(key As String) Handles homeSongs.PlayClicked, allSongs.PlayClicked
        If player.IsPlaying AndAlso player.CurrentSong.Equals(key, StringComparison.OrdinalIgnoreCase) Then
            StopPlayback("Window")
        Else
            PlayRequest(key, "Window", False)
        End If
    End Sub

    ' One door for every way a song can start: the window, MQTT, Telegram, the alarm.
    Private Function PlayRequest(song As String, source As String, asAlarm As Boolean) As PlayResult
        Dim path = FindSong(song)
        If path Is Nothing Then
            TellFor(source, T("ev_notfound", song))
            Return PlayResult.NotFound
        End If
        ' a song with no keyboard plays through the computer's sound; the alarm has its own fallback (ShellRingAlarm)
        If Not piano.IsConnected AndAlso (asAlarm OrElse computerSound Is Nothing) Then
            TellFor(source, If(asAlarm, T("ev_alarm_skip"), T("ev_noboard")))
            Return PlayResult.NotConnected
        End If
        If alarmRinging AndAlso Not asAlarm Then TellFor(source, T("ev_alarm_busy")) : Return PlayResult.AlarmRinging   ' the alarm wins over everything
        If lessons.LessonActive AndAlso Not asAlarm Then TellFor(source, T("act_e_lesson_busy")) : Return PlayResult.LessonRunning   ' a lesson is using the keyboard
        Try
            pendingStopReason = If(asAlarm, StoppedBy.Alarm, "New song")
            ' Settings, Sound: the keyboard, the computer or both; with no keyboard, the computer
            Dim onKeyboard = piano.IsConnected AndAlso (asAlarm OrElse cboSound.SelectedIndex <> 1)
            Dim onComputer = Not asAlarm AndAlso computerSound IsNot Nothing AndAlso (Not piano.IsConnected OrElse cboSound.SelectedIndex <> 0)
            player.Play(path, asAlarm, If(onComputer, computerSound, Nothing), onKeyboard)
            Dim name = player.CurrentSong
            startedSongs.Enqueue((name, asAlarm, source))
            alarmRinging = asAlarm
            currentSource = source
            currentSourceIsLocal = IsLocalSource(source)
            lessons.SetAlarmActive(asAlarm)
            lessons.SetSongActive(Not asAlarm)
            If asAlarm Then
                mqtt.AlarmStarted(name, source, player.Duration)
                AddFeed(T("ev_alarm", SongTitles.Title(name)), True)
            Else
                mqtt.SongStarted(name, source, player.Duration)
                AddFeed(T("ev_playing", SongTitles.Title(name)))
            End If
            MarkPlaying()
            UpdateLcd()
            Return PlayResult.Started
        Catch ex As Exception
            AppLog.Write("Play " & song & ": " & ex.Message)
            TellFor(source, T("ev_cantplay", song))
            mqtt.PublishPlayStoppedBy(StoppedBy.PlaybackError)
            Return PlayResult.Failed
        End Try
    End Function

    ' A message about something the user just asked for. It goes to the Home feed, and when the
    ' feed is out of sight, also to the banner for a few seconds (or a Windows notification
    ' when the window is hidden), so the click never seems to do nothing.
    Private bandNotice As String = ""
    Private bandNoticeUntil As DateTime
    ' A request from the chat, MQTT or a shortcut gets its answer there; the PC only notes it in the feed
    Private Sub TellFor(source As String, text As String)
        If IsLocalSource(source) OrElse source.StartsWith("Alarm clock", StringComparison.Ordinal) Then Tell(text) Else AddFeed(text)
    End Sub

    Private Sub Tell(text As String)
        AddFeed(text)
        Dim feedSeen = Visible AndAlso WindowState <> FormWindowState.Minimized AndAlso pages.Count > 0 AndAlso pages(0).Visible AndAlso Not shellConnect.Visible
        If feedSeen Then Return
        If Visible AndAlso WindowState <> FormWindowState.Minimized Then
            bandNotice = text : bandNoticeUntil = DateTime.Now.AddSeconds(5)
            UpdateLcd()
        Else
            Notifier.Show(NotifyKind.General, "Armonico", text)
        End If
    End Sub

    Private Sub StopPlayback(reason As String)
        ' >>> shell
        ShellStopFallback(reason)            ' the alarm's computer-sound backup, if it rings
        ' <<< shell
        If Not player.IsPlaying Then Return
        pendingStopReason = reason
        player.StopPlaying()
    End Sub

    Private Sub player_Finished(songName As String, wasStopped As Boolean) Handles player.Finished
        Post(Sub()
                        Dim rec As (Song As String, IsAlarm As Boolean, Source As String) = (songName, False, "")
                        If startedSongs.Count > 0 Then rec = startedSongs.Dequeue()
                        Dim reason = If(wasStopped, If(pendingStopReason = "", "Stopped", pendingStopReason), StoppedBy.Finished)
                        If rec.IsAlarm Then mqtt.AlarmStopped(rec.Song, reason) Else mqtt.SongEnded(rec.Song, reason)
                        If Not rec.IsAlarm Then mqtt.PublishPlayPaused(False)
                        If Not wasStopped Then AddFeed(T("ev_finished", rec.Song))
                        If Not player.IsPlaying Then
                            alarmRinging = False
                            lessons.SetAlarmActive(False)
                            lessons.SetSongActive(False)
                        End If
                        MarkPlaying()
                        UpdateLcd()
                    End Sub)
    End Sub

    Private Sub btnStop_Click(sender As Object, e As EventArgs) Handles btnStop.Click
        StopPlayback("Window")
    End Sub

    Private Sub OpenSongsFolder(sender As Object, e As EventArgs) Handles btnFolder.Click, btnFolder2.Click
        Process.Start("explorer.exe", AppPaths.SongsDir)
    End Sub

    Protected Overrides Sub OnActivated(e As EventArgs)
        MyBase.OnActivated(e)
        If Not building AndAlso pages.Count > 0 Then FillSongs()   ' new files dropped into the folder show up
    End Sub

    ' The alarm wins over everything: it stops any song and plays its own in a
    ' loop until the stop key (or Stop) is pressed.
    Private alarmFirstCheck As Boolean = True

    Private Sub CheckAlarm()
        ' the catch-up below is for the first check after Armonico starts only, whatever the switch says then
        Dim firstCheck = alarmFirstCheck
        alarmFirstCheck = False
        Dim ringing = alarmRinging OrElse shellAlarmWaitUntil.HasValue
        If Not chkAlarm.Checked OrElse ringing Then
            nextAlarmAt = Nothing
            PowerAlarm.HoldAwake(ringing)
            Return
        End If
        If Not nextAlarmAt.HasValue Then
            nextAlarmAt = PowerAlarm.NextRing(dtpAlarm.Value.TimeOfDay)
            ' started (a login, a restart after a crash) within 15 minutes after today's alarm that did
            ' not ring yet: it rings now, as when the computer wakes late
            If firstCheck Then
                Dim t = dtpAlarm.Value.TimeOfDay
                Dim today = DateTime.Today.Add(New TimeSpan(t.Hours, t.Minutes, 0))
                If today <= DateTime.Now AndAlso (DateTime.Now - today).TotalMinutes <= 15 AndAlso
                   Setting("alarm_last_ring") <> today.ToString("yyyy-MM-dd HH:mm") Then nextAlarmAt = today
            End If
        End If
        Dim late = DateTime.Now - nextAlarmAt.Value
        ' from 3 minutes before, the computer is held awake (after a wake timer Windows sleeps again on its own)
        PowerAlarm.HoldAwake(late.TotalMinutes > -3)
        If late < TimeSpan.Zero Then Return
        ' due and not rung yet: also when the exact minute was missed (asleep, waking, a busy window)
        Dim due = nextAlarmAt.Value
        nextAlarmAt = PowerAlarm.NextRing(dtpAlarm.Value.TimeOfDay)
        If late.TotalMinutes > 15 Then
            AddFeed(T("ev_alarm_missed", due.ToString("HH:mm")), True)
            ShellNotify(T("ev_alarm_missed", due.ToString("HH:mm")), NotifyKind.Alarm)
            Return
        End If
        settings("alarm_last_ring") = due.ToString("yyyy-MM-dd HH:mm")   ' a restart in the next minutes does not ring it again
        SaveSettings()
        ' >>> shell
        ' reopens the keyboard after sleep, waits for it, or falls back to the computer sound
        ShellRingAlarm(If(cboAlarmSong.SelectedItem?.ToString(), ""))
        ' <<< shell
    End Sub

    Private Sub AlarmSettingsChanged(sender As Object, e As EventArgs) Handles chkAlarm.CheckedChanged, dtpAlarm.ValueChanged, cboAlarmSong.SelectedIndexChanged, nudStopKey.ValueChanged, chkStopPedal.CheckedChanged
        shortcuts.StopKey = CInt(nudStopKey.Value)
        If Not building AndAlso sender Is cboAlarmSong Then alarmSongMissing = ""   ' a song chosen by hand ends the warning
        UpdateAlarmViews()
        If building Then Return
        ' a new time or the switch: work out the next ring again (refilling the song list must not drop a late alarm)
        If sender Is chkAlarm OrElse sender Is dtpAlarm Then nextAlarmAt = Nothing
        settings("alarm_on") = If(chkAlarm.Checked, "1", "0")
        settings("alarm_time") = dtpAlarm.Value.ToString("HH:mm")
        settings("alarm_song") = If(cboAlarmSong.SelectedItem?.ToString(), "")
        settings("stop_key") = CInt(nudStopKey.Value).ToString()
        settings("alarm_stop_pedal") = If(chkStopPedal.Checked, "1", "0")
        SaveSettings()
    End Sub

    Private Sub alarmCard_Toggled(isOn As Boolean) Handles alarmCard.Toggled
        chkAlarm.Checked = isOn
    End Sub

    Private Sub UpdateAlarmViews()
        lblStopKeyName.Text = StopKeyText(CInt(nudStopKey.Value))
        ' the saved alarm song is gone: said on the Alarm page, above the note, until it is back or another is chosen
        If alarmSongMissing <> "" AndAlso cboAlarmSong.Items.Count > 0 Then
            lblAlarmNote.Text = T("ev_alarm_song_missing", SongTitles.Title(alarmSongMissing), SongTitles.Title(cboAlarmSong.Items(0).ToString())) & vbLf & T("alarm_note")
            lblAlarmNote.ForeColor = ProblemInk
        Else
            lblAlarmNote.Text = T("alarm_note") : lblAlarmNote.ForeColor = InkSoft
        End If
        alarmCard.IsOn = chkAlarm.Checked
        alarmCard.TimeText = dtpAlarm.Value.ToString("HH:mm")
        alarmCard.Line1 = SongTitles.Title(cboAlarmSong.SelectedItem?.ToString())
        ' what stops it: the key, the pedal, both, or neither (then Stop in the window, the tray or /pianostop)
        Dim byKey = nudStopKey.Value > 0
        alarmCard.Line2 = If(byKey AndAlso chkStopPedal.Checked, T("stops_on_both", NoteName(CInt(nudStopKey.Value))),
                          If(byKey, T("stops_on", NoteName(CInt(nudStopKey.Value))), If(chkStopPedal.Checked, T("stops_pedal"), "")))
        alarmCard.Invalidate()
        UpdateLcd()
    End Sub

    ' =====================================================================
    ' Smart home: MQTT and Telegram
    ' =====================================================================

    Private Sub btnMqttSave_Click(sender As Object, e As EventArgs) Handles btnMqttSave.Click
        Dim s As New MqttSettings With {.Enabled = chkMqtt.Checked, .Host = txtHost.Text.Trim(), .Port = CInt(nudPort.Value),
                                        .Username = txtUser.Text.Trim(), .Password = txtPass.Text}
        MqttSettings.Save(s, settings)
        SaveSettings()
        AddFeed(T("ev_saved"))
        ' a fresh start with the new settings, off the window's thread
        Task.Run(Async Function()
                     Await mqtt.StopAsync()
                     mqtt.Start(s)
                     If piano.IsConnected Then mqtt.PublishStatus(PianoStatus.Online)
                 End Function)
    End Sub

    Private Sub btnTgSave_Click(sender As Object, e As EventArgs) Handles btnTgSave.Click
        Dim s As New TelegramSettings With {.Enabled = chkTg.Checked, .Token = txtToken.Text.Trim()}
        For Each id In TelegramSettings.ParseChatList(txtChats.Text) : s.AllowedChats.Add(id) : Next
        s.SaveTo(settings)
        SaveSettings()
        AddFeed(T("ev_saved"))
        bot.ApplySettings(s)
        If s.Enabled AndAlso s.Token <> "" Then
            If Not bot.IsRunning Then bot.Start()
        Else
            Dim unused = bot.StopAsync()
        End If
        RefreshStatusViews()
    End Sub

    ' "Find my chat": the next /start that reaches the bot asks to be allowed
    Private Sub btnPair_Click(sender As Object, e As EventArgs) Handles btnPair.Click
        If txtToken.Text.Trim() = "" Then Return
        bot.PairingMode = True
        pairingUntil = DateTime.Now.AddMinutes(5)      ' pairing ends after one request, or after 5 minutes
        If Not bot.IsRunning Then
            Dim s As New TelegramSettings With {.Enabled = True, .Token = txtToken.Text.Trim()}
            bot.ApplySettings(s)
            bot.Start()
        End If
        AddFeed(T("pair_wait"))
        BrandMessage.Show(Me, T("pair_wait"), "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Information)
    End Sub

    Private pairingUntil As DateTime
    Private pairingDialogOpen As Boolean

    Private Sub bot_PairingRequest(chatId As Long, chatName As String) Handles bot.PairingRequest
        Post(Sub()
                 ' one question per "Find my chat": later /start messages open nothing on the PC
                 If pairingDialogOpen OrElse Not bot.PairingMode Then Return
                 bot.PairingMode = False
                 If DateTime.Now > pairingUntil Then Return
                 pairingDialogOpen = True
                 Try
                     If BrandMessage.Show(Me, T("pair_ask", chatName, chatId), "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question) = DialogResult.Yes Then
                         Dim ids = TelegramSettings.ParseChatList(txtChats.Text)
                         If Not ids.Contains(chatId) Then ids.Add(chatId)
                         txtChats.Text = String.Join(", ", ids)
                         chkTg.Checked = True
                         btnTgSave.PerformClick()
                     End If
                 Finally
                     pairingDialogOpen = False
                 End Try
             End Sub)
    End Sub

    Private Sub mqtt_PlayRequested(song As String, source As String) Handles mqtt.PlayRequested
        Post(Sub() PlayRequest(song, source, False))
    End Sub

    Private Sub mqtt_AlarmRequested(song As String, source As String) Handles mqtt.AlarmRequested
        Post(Sub()
                        If player.IsPlaying AndAlso Not alarmRinging Then StopPlayback(StoppedBy.Alarm)
                        If FindSong(song) Is Nothing Then
                            AddFeed(T("ev_notfound", song))
                            mqtt.AlarmFailed("Song not found: " & song)   ' the blueprint stops resending
                            Return
                        End If
                        ' as the local alarm: wait for the keyboard, then the computer's speakers
                        If Not piano.IsConnected Then ShellRingAlarm(song, source) : Return
                        If PlayRequest(song, source, True) = PlayResult.Failed Then mqtt.AlarmFailed("The song could not be played: " & song)
                    End Sub)
    End Sub

    ' piano/pause: a song stops where it is and goes on from there; the alarm is never paused
    Private Sub mqtt_PauseRequested(command As String) Handles mqtt.PauseRequested
        Post(Sub()
                 If Not player.IsPlaying OrElse alarmRinging Then Return
                 Dim want = If(command = "toggle", Not player.IsPaused, command = "pause")
                 If player.SetPaused(want) Then
                     mqtt.PublishPlayPaused(want)
                     AddFeed(If(want, T("ev_paused", SongTitles.Title(player.CurrentSong)), T("ev_resumed", SongTitles.Title(player.CurrentSong))))
                     UpdateLcd()
                 End If
             End Sub)
    End Sub

    Private Sub mqtt_StopRequested(reason As String) Handles mqtt.StopRequested
        Post(Sub() StopPlayback(reason))
    End Sub

    Private Sub mqtt_ConnectionChanged(state As MqttConnectionState) Handles mqtt.ConnectionChanged
        Post(Sub()
                        If state = MqttConnectionState.Connected AndAlso piano.IsConnected Then mqtt.PublishStatus(PianoStatus.Online)
                        If state = MqttConnectionState.Connected Then PublishRange()
                        RefreshStatusViews()
                    End Sub)
    End Sub

    Private Sub bot_StateChanged(state As TelegramBotState) Handles bot.StateChanged
        Post(Sub() RefreshStatusViews())
    End Sub

    ' ---------- IPianoActions: what the Telegram bot may ask for ----------
    ' The bot calls these from its own thread; Invoke runs them on the window's
    ' thread and waits for the answer, so the bot gets a reply it can send back.

    ' Chat answers carry an emoji at one end; the window shows the words only
    Private Shared Function Plain(s As String) As String
        If String.IsNullOrEmpty(s) Then Return s
        Return System.Text.RegularExpressions.Regex.Replace(s, "[\u2190-\u21FF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]|[\uD83C-\uD83E][\uDC00-\uDFFF]", "").Trim()
    End Function

    Private Function OnUi(Of TResult)(f As Func(Of TResult)) As TResult
        If InvokeRequired Then Return CType(Invoke(f), TResult)
        Return f()
    End Function

    Public Function GetStatusText() As String Implements IPianoActions.GetStatusText
        Return OnUi(Function()
                        Dim lines As New List(Of String)
                        lines.Add(If(piano.IsConnected, T("st_kb_on", piano.InputName), T("st_kb_off")))
                        lines.Add(If(player.IsPlaying, T("st_playing", SongTitles.Title(player.CurrentSong), Clock(player.Elapsed), Clock(player.Duration)), T("st_idle")))
                        If player.IsPlaying AndAlso currentSource <> "" Then lines.Add(T("st_source", SourceText(currentSource)))
                        lines.Add(If(chkAlarm.Checked, T("st_alarm", dtpAlarm.Value.ToString("HH:mm"), If(cboAlarmSong.SelectedItem Is Nothing, "?", SongTitles.Title(cboAlarmSong.SelectedItem.ToString()))), T("st_alarm_off")))
                        If alarmRinging Then lines.Add(T("st_ringing"))
                        If lastShortcut <> "" Then lines.Add(T("st_last_sc", lastShortcut))
                        ' Hebrew: a right-to-left mark on every line, emoji last, like the Linux package's status
                        Return Lang.ForChat(String.Join(vbLf, lines))
                    End Function)
    End Function

    Public Function ListSongs(filter As String) As IReadOnlyList(Of String) Implements IPianoActions.ListSongs
        Return OnUi(Function() CType(homeSongs.Songs.Select(Function(r) r.Name).Where(Function(n) filter = "" OrElse n.IndexOf(filter, StringComparison.OrdinalIgnoreCase) >= 0).ToList(), IReadOnlyList(Of String)))
    End Function

    Public Function Play(song As String, source As String) As PlayResult Implements IPianoActions.Play
        Return OnUi(Function() PlayRequest(song, source, False))
    End Function

    Public Sub StopAll(reason As String) Implements IPianoActions.StopAll
        OnUi(Function()
                 StopPlayback(reason)
                 Return True
             End Function)
    End Sub

    Public Function ListShortcuts() As IReadOnlyDictionary(Of String, String) Implements IPianoActions.ListShortcuts
        ' a hand-edited file can name a shortcut twice; the first one wins instead of ToDictionary throwing
        Dim result As New Dictionary(Of String, String)
        For Each s In shortcuts.List()
            If Not result.ContainsKey(s.Name) Then result(s.Name) = s.Keys
        Next
        Return result
    End Function

    Public Function StartLearn(name As String, chatId As Long) As String Implements IPianoActions.StartLearn
        Return OnUi(Function()
                        If lessons.KeysMuted Then Return Lang.ForChat(T("sc_m_lesson_busy"))
                        Dim r = shortcuts.StartLearn(name, chatId.ToString())
                        Return If(r.Success, "", r.Message)
                    End Function)
    End Function

    Public Function AddShortcut(name As String, notes As IReadOnlyList(Of Integer)) As String Implements IPianoActions.AddShortcut
        Return OnUi(Function()
                        Dim r = shortcuts.Add(name, String.Join(" ", notes))
                        RefreshShortcutList()
                        Return If(r.Success, "", r.Message)
                    End Function)
    End Function

    Public Function DeleteShortcut(name As String) As Boolean Implements IPianoActions.DeleteShortcut
        Return OnUi(Function()
                        Dim r = shortcuts.Delete(name)
                        RefreshShortcutList()
                        Return r.Success
                    End Function)
    End Function

    Public Function CancelLearn() As Boolean Implements IPianoActions.CancelLearn
        Return OnUi(Function() shortcuts.CancelLearn().Success)
    End Function

    ' =====================================================================
    ' Settings page and status lights
    ' =====================================================================

    Private Sub cboLang_SelectedIndexChanged(sender As Object, e As EventArgs) Handles cboLang.SelectedIndexChanged
        If building Then Return
        Lang.Hebrew = cboLang.SelectedIndex = 1
        settings("ui_lang") = If(Lang.Hebrew, "he", "en")
        SaveSettings()
        ApplyTexts()
        UpdateRangeLabel()
        UpdateAlarmViews()
        FillSongs()
        LessonsSetLanguage()                 ' the lesson screen and its chat answers follow the window
        LessonWindow.RefreshOpen()           ' and the windows that stay open
        LanAccessDialog.RefreshOpen(lessons, Me)
    End Sub

    Private Sub chkAuto_CheckedChanged(sender As Object, e As EventArgs) Handles chkAuto.CheckedChanged
        If building Then Return
        Try
            AppPaths.StartWithWindows = chkAuto.Checked
        Catch ex As Exception
            AppLog.Write("Start with Windows: " & ex.Message)
            AddFeed(T("ev_autostart_failed"), True)
        End Try
        ' the switch shows what Windows has, also when the change did not go through
        building = True : chkAuto.Checked = AppPaths.StartWithWindows : building = False
    End Sub

    Private Sub RefreshStatusViews()
        rail.Lights.Clear()
        If piano.IsConnected Then
            rail.Lights.Add(Tuple.Create(Green, T("kb_connected"), piano.InputName))
        ElseIf wantConnected Then
            rail.Lights.Add(Tuple.Create(Gold, T("kb_waiting"), Setting("input")))
        Else
            rail.Lights.Add(Tuple.Create(Red, T("kb_none"), ""))
        End If
        Select Case mqtt.State
            Case MqttConnectionState.Connected : rail.Lights.Add(Tuple.Create(Green, T("mqtt_on"), ""))
            Case MqttConnectionState.Connecting : rail.Lights.Add(Tuple.Create(Gold, T("mqtt_connecting"), ""))
            Case Else : rail.Lights.Add(Tuple.Create(Color.FromArgb(90, 110, 140), T("mqtt_off"), ""))
        End Select
        Select Case bot.State
            Case TelegramBotState.Online : rail.Lights.Add(Tuple.Create(Green, T("tg_on"), If(bot.BotUserName <> "", "@" & bot.BotUserName, "")))
            Case TelegramBotState.BadToken : rail.Lights.Add(Tuple.Create(Red, T("tg_problem"), ""))
            Case TelegramBotState.Connecting, TelegramBotState.Retrying : rail.Lights.Add(Tuple.Create(Gold, T("tg_connecting"), ""))
            Case Else : rail.Lights.Add(Tuple.Create(Color.FromArgb(90, 110, 140), T("tg_off"), ""))
        End Select
        rail.Invalidate()
        UpdateLcd()
    End Sub

    ' =====================================================================
    ' Playing from the screen: mouse and computer keys
    ' =====================================================================

    ' A note played on the screen sounds where the settings say (the keyboard,
    ' the computer or both) and lights the key. It is not a shortcut and is not
    ' sent to MQTT as a played key, the same as the lesson screen on Linux.
    Private Sub ScreenNoteOn(note As Integer, Optional source As Integer = -1)
        If note < kb.Lowest OrElse note > kb.Highest Then Return
        ShellMarkPracticed()          ' the computer keys count for the practice reminder too
        If screenHeld.ContainsKey(source) Then ScreenNoteOff(source)
        screenHeld(source) = note
        ' >>> actions
        ActionsNoteFromScreen(note)
        ' <<< actions
        kb.Press(note)
        kb.HeaderText = T("last_key")
        kb.HeaderValue = $"{NoteName(note)} · {note}"
        Dim vel = CInt(40 + trkVolume.Value * 0.8)
        If SoundToKeyboard() Then piano.Send(&H90 Or (note << 8) Or (vel << 16))
        If SoundToComputer() Then ComputerNoteOn(note, vel)
    End Sub

    Private Sub ScreenNoteOff(source As Integer)
        Dim note As Integer
        If Not screenHeld.TryGetValue(source, note) Then Return
        screenHeld.Remove(source)
        kb.Release(note)
        If SoundToKeyboard() Then piano.Send(&H80 Or (note << 8))
        If SoundToComputer() Then ComputerNoteOff(note)
    End Sub

    Private Sub ScreenPedal(down As Boolean)
        If down = pedalFromScreen Then Return
        pedalFromScreen = down
        kb.PedalDown = down
        kb.Invalidate()
        If SoundToKeyboard() Then piano.Send(&HB0 Or (64 << 8) Or (If(down, 127, 0) << 16))
        If SoundToComputer() Then ComputerPedal(down)
    End Sub

    Private Function SoundToKeyboard() As Boolean
        Return cboSound.SelectedIndex <> 1 AndAlso piano.IsConnected
    End Function

    Private Function SoundToComputer() As Boolean
        Return cboSound.SelectedIndex = 1 OrElse cboSound.SelectedIndex = 2 OrElse Not piano.IsConnected
    End Function

    Private Sub kb_KeyPressedByUser(note As Integer) Handles kb.KeyPressedByUser
        ScreenNoteOn(note)
    End Sub

    Private Sub kb_KeyReleasedByUser(note As Integer) Handles kb.KeyReleasedByUser
        ScreenNoteOff(-1)
    End Sub

    ' Called by PcKeysFilter for every key press in the window. Returns True when
    ' the key was used as a piano key, so it does not also type or click anything.
    Friend Function HandlePcKey(scanCode As Integer, isDown As Boolean, isRepeat As Boolean) As Boolean
        If Not chkPcKeys.Checked OrElse measureStep > 0 OrElse Not ContainsFocus Then Return False
        ' >>> shell
        ' Ctrl / Alt combinations are the window's own keys (Ctrl+L, Ctrl+1..6), never piano keys
        If (Control.ModifierKeys And (Keys.Control Or Keys.Alt)) <> Keys.None Then Return False
        ' <<< shell
        If TypeOf ActiveControl Is TextBox OrElse TypeOf ActiveControl Is ComboBox OrElse TypeOf ActiveControl Is NumericUpDown OrElse
           TypeOf ActiveControl Is TimeBox OrElse TypeOf ActiveControl Is BrandSlider OrElse (ActiveControl IsNot Nothing AndAlso TypeOf ActiveControl.Parent Is NumericUpDown) Then Return False
        Const SpaceKey = &H39, LeftKey = &H4B, RightKey = &H4D
        If scanCode = SpaceKey Then
            ScreenPedal(isDown)
            Return True
        End If
        If scanCode = LeftKey OrElse scanCode = RightKey Then
            If isDown AndAlso Not isRepeat Then
                For Each k In screenHeld.Keys.Where(Function(x) x >= 0).ToList() : ScreenNoteOff(k) : Next
                kb.PcBase = Math.Max(kb.PcBaseMin, Math.Min(kb.PcBaseMax, kb.PcBase + If(scanCode = LeftKey, -12, 12)))
                UpdateKeyboardInfo()
            End If
            Return True
        End If
        Dim offset As Integer
        If Not KeyboardView.PcRows.TryGetValue(scanCode, offset) Then Return False
        If isDown Then
            If Not isRepeat AndAlso Not screenHeld.ContainsKey(scanCode) Then ScreenNoteOn(kb.PcBase + offset, scanCode)
        Else
            ScreenNoteOff(scanCode)
        End If
        Return True
    End Function

    Protected Overrides Sub OnDeactivate(e As EventArgs)
        MyBase.OnDeactivate(e)
        ' a key held while the window lost focus would sound forever otherwise
        For Each k In screenHeld.Keys.ToList() : ScreenNoteOff(k) : Next
        ScreenPedal(False)
    End Sub

    Private Sub UpdateKeyboardInfo()
        Dim count = kb.Highest - kb.Lowest + 1
        kb.InfoText = If(chkPcKeys.Checked, T("keys_info_pc", count, NoteName(kb.PcBase + 12)), T("keys_info", count))
        kb.Invalidate()
    End Sub

    Private Sub ScreenKbSettingsChanged(sender As Object, e As EventArgs) Handles cboLabels.SelectedIndexChanged, chkPcKeys.CheckedChanged, cboSound.SelectedIndexChanged, trkVolume.ValueChanged
        kb.Labels = CType(Math.Max(0, cboLabels.SelectedIndex), KeyboardView.LabelModes)
        UpdateKeyboardInfo()
        ComputerVolume(trkVolume.Value / 100.0)
        If building Then Return
        settings("kb_labels") = cboLabels.SelectedIndex.ToString()
        settings("kb_pckeys") = If(chkPcKeys.Checked, "1", "0")
        settings("kb_sound") = cboSound.SelectedIndex.ToString()
        settings("kb_volume") = trkVolume.Value.ToString()
        SaveSettings()
    End Sub

    ' ---------- the computer's own piano sound ----------
    ' (played through the computer sampler, ComputerSoundAdapter)
    Private computerSound As IComputerSound

    Private Sub ComputerNoteOn(note As Integer, velocity As Integer)
        computerSound?.NoteOn(note, velocity)
    End Sub

    Private Sub ComputerNoteOff(note As Integer)
        computerSound?.NoteOff(note)
    End Sub

    Private Sub ComputerPedal(down As Boolean)
        computerSound?.Pedal(down)
    End Sub

    Private Sub ComputerVolume(v As Double)
        If computerSound IsNot Nothing Then computerSound.Volume = v
    End Sub

    ' =====================================================================
    ' Lessons
    ' =====================================================================

    Private Sub band_StopClicked() Handles band.StopClicked
        If measureStep > 0 Then CancelMeasure() : Return
        StopPlayback("Window")
    End Sub

    Private Sub lessonCard_OpenClicked() Handles lessonCard.OpenClicked
        lessonCard_OpenWithSong()
    End Sub

    Private Sub lessonCard_AllClicked() Handles lessonCard.AllClicked
        OpenLessons(True)
    End Sub

    Private Sub OpenLessons(inBrowser As Boolean)
        LessonsOpen(inBrowser)
    End Sub

    Private Sub UpdateLessonCard()
        LessonsUpdateCard(todaysSong <> "")
    End Sub

    ' =====================================================================
    ' Small helpers
    ' =====================================================================

    Private Sub AddFeed(text As String, Optional highlight As Boolean = False)
        alarmCard.Add(Plain(text), highlight)   ' the feed is the desktop: no emoji, as the band and the notices
    End Sub

    ' The stop key as the lesson screen numbers the keys (1 is the lowest), with its note: "1 · C2"
    Private Function StopKeyText(note As Integer) As String
        If note = 0 Then Return T("stop_key_none")
        Dim n = note - kb.Lowest + 1
        Return If(n >= 1 AndAlso note <= kb.Highest, n.ToString() & " · " & NoteName(note), NoteName(note))
    End Function

    ' "60 62 64" as "C4 D4 E4" (a shortcut's keys, shown to people)
    Public Shared Function NoteNames(keys As String) As String
        Return String.Join(" ", If(keys, "").Split(" "c, StringSplitOptions.RemoveEmptyEntries).Select(Function(k)
                                                                                                    Dim n As Integer
                                                                                                    Return If(Integer.TryParse(k, n), NoteName(n), k)
                                                                                                End Function))
    End Function

    ' 60 -> "C4" (middle C), the naming the Linux bridge uses too
    Public Shared Function NoteName(note As Integer) As String
        Dim names = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"}
        Return names(note Mod 12) & (note \ 12 - 1).ToString()
    End Function

    Private Shared Function SelectByText(box As ComboBox, text As String) As Boolean
        If String.IsNullOrEmpty(text) Then Return False
        Dim i = box.Items.IndexOf(text)
        If i < 0 Then Return False
        box.SelectedIndex = i
        Return True
    End Function

    Private Function Setting(key As String) As String
        Dim v As String = Nothing
        Return If(settings.TryGetValue(key, v), v, "")
    End Function

    Private Function SettingInt(key As String, fallback As Integer) As Integer
        Dim n As Integer
        Return If(Integer.TryParse(Setting(key), n), n, fallback)
    End Function

    ' =====================================================================
    ' Updates (Updater.vb). A newer version only shows a gold dot on Settings
    ' and one tray balloon per version; installing always takes the user's click.
    ' =====================================================================

    Private Sub SaveSetting(key As String, value As String)
        settings(key) = value
        SaveSettings()
    End Sub

    Private Sub RefreshUpdateViews()
        If updater Is Nothing Then btnUpdate.Visible = False : Return
        Dim avail = updater.Available
        btnUpdate.Visible = avail IsNot Nothing
        btnCheckUpdate.Enabled = Not updateBusy
        btnUpdate.Enabled = Not updateBusy
        If avail IsNot Nothing Then rail.Dots.Add(5) Else rail.Dots.Remove(5)
        rail.Invalidate()
        If Not updateBusy Then
            Dim last = updater.LastCheck
            lblUpdateState.Text = If(avail IsNot Nothing, T("upd_available", avail.LatestVersion),
                                  If(last.HasValue, T("upd_last", Updater.CurrentVersion, last.Value.ToLocalTime().ToString("g")),
                                     T("upd_never", Updater.CurrentVersion)))
        End If
    End Sub

    Private Async Sub btnCheckUpdate_Click(sender As Object, e As EventArgs) Handles btnCheckUpdate.Click
        updateBusy = True : RefreshUpdateViews()
        Dim info = Await updater.CheckAsync()
        updateBusy = False : RefreshUpdateViews()
        If info.Problem <> "" OrElse Not info.IsNewer Then lblUpdateState.Text = If(info.Problem <> "", info.Problem, T("upd_newest"))
    End Sub

    Private Async Sub btnUpdate_Click(sender As Object, e As EventArgs) Handles btnUpdate.Click
        Await InstallUpdateAsync(True)
    End Sub

    ' Also the entry point for the lesson engine's update button (it asks first on its own page,
    ' so it passes confirm:=False). Returns False when nothing was installed.
    Public Async Function InstallUpdateAsync(confirm As Boolean) As Task(Of Boolean)
        Dim info = updater.Available
        If info Is Nothing OrElse updateBusy Then Return False
        If confirm Then
            ' the update closes Armonico for a moment: say what that stops
            Dim busy = If(alarmRinging, T("upd_stops_alarm"), If(lessons.LessonActive, T("upd_stops_lesson"), If(player.IsPlaying, T("upd_stops_song"), "")))
            Using dlg As New UpdateDialog(info, busy)
                If dlg.ShowDialog(Me) <> DialogResult.OK Then Return False
            End Using
        End If
        updateBusy = True : RefreshUpdateViews()
        Dim restart = Await updater.ApplyAsync(info)
        updateBusy = False : RefreshUpdateViews()
        If restart Then CrashGuard.Closing = True : Application.Exit()        ' saves settings and stops everything, like Exit in the tray
        Return restart
    End Function

    Private Sub updater_StateChanged(state As UpdateState, message As String) Handles updater.StateChanged
        If updateBusy OrElse state = UpdateState.Failed Then lblUpdateState.Text = message
        If state = UpdateState.Failed Then lastUpdateProblem = message
        If lessonUpdateRunning AndAlso state = UpdateState.Installing AndAlso updater.Available IsNot Nothing Then
            lessons.SetUpdateStatus("running", "Installing " & updater.Available.LatestVersion)
        End If
    End Sub

    ' ---- the lesson screen's update button (LessonHost raises these off the UI thread) ----
    Private lastUpdateProblem As String = ""
    Private lessonUpdateRunning As Boolean

    Private Sub updater_Checked(info As UpdateInfo) Handles updater.Checked
        lessons.SetUpdateOffer(info.LatestVersion, info.Problem)
    End Sub

    Private Sub lessons_UpdateCheckRequested() Handles lessons.UpdateCheckRequested
        ' the answer comes through updater_Checked
        Post(Async Sub()
                        Await updater.CheckAsync()
                    End Sub)
    End Sub

    Private Sub lessons_UpdateRequested(version As String) Handles lessons.UpdateRequested
        Post(Async Sub()
                        lastUpdateProblem = ""
                        If updateBusy Then
                            ' already downloading (from Settings or a second press): say so, not "failed"
                            lessons.SetUpdateStatus("running", T("upd_downloading", If(updater.Available?.AssetName, "")))
                            Return
                        End If
                        If updater.Available Is Nothing Then Await updater.CheckAsync()
                        Dim info = updater.Available
                        If info Is Nothing Then
                            lessons.SetUpdateStatus("failed", If(lastUpdateProblem <> "", lastUpdateProblem, T("upd_nothing")))
                            Return
                        End If
                        lessons.SetUpdateStatus("running", T("upd_downloading", info.AssetName))
                        lessonUpdateRunning = True
                        Dim restarting As Boolean
                        Try
                            restarting = Await InstallUpdateAsync(False)     ' the lesson screen already asked
                        Finally
                            lessonUpdateRunning = False
                        End Try
                        If Not restarting Then
                            lessons.SetUpdateStatus("failed", If(lastUpdateProblem <> "", lastUpdateProblem, T("upd_dlfailed", info.LatestVersion)))
                        End If
                    End Sub)
    End Sub

    Private Sub updater_ProgressChanged(percent As Integer) Handles updater.ProgressChanged
        If updater.Available IsNot Nothing Then lblUpdateState.Text = T("upd_downloading", updater.Available.AssetName) & $" · {percent}%"
    End Sub

    Private Sub updater_UpdateAvailable(info As UpdateInfo, firstNotice As Boolean) Handles updater.UpdateAvailable
        RefreshUpdateViews()
        If firstNotice Then ShowNotice("update", T("upd_balloon_t", info.LatestVersion), T("upd_balloon"))
    End Sub

    ' The one place the app's own notices go (UI thread). kind: "update", "action" (a shortcut's
    ' Windows notification), "tray" (the first close), "conflict" (a second bot with the same
    ' token), "stuck" (the keyboard needs power cycling). Notifier shows a Windows notification,
    ' or a tray balloon where there are none, and skips kinds switched off in Settings.
    Public Sub ShowNotice(kind As String, title As String, text As String)
        Dim k As NotifyKind
        Select Case kind
            Case "update" : k = NotifyKind.Update
            Case "stuck" : k = NotifyKind.Keyboard
            Case "conflict" : k = NotifyKind.Errors
            Case Else : k = NotifyKind.General          ' "tray", "action": asked for, always shown
        End Select
        Notifier.Show(k, If(String.IsNullOrWhiteSpace(title), "Armonico", title), text)
    End Sub

    ' armonico.ini: one "key=value" per line, readable in Notepad
    ' (passwords and the bot token are stored encrypted, see SecretStore.vb)
    Private Sub LoadSettings()
        settings.Clear()
        If Not File.Exists(AppPaths.SettingsFile) Then Return
        For Each row In File.ReadAllLines(AppPaths.SettingsFile)
            Dim eq = row.IndexOf("="c)
            If eq > 0 Then settings(row.Substring(0, eq).Trim()) = row.Substring(eq + 1).Trim()
        Next
    End Sub

    Private Sub SaveSettings()
        Try
            Dim tmp = AppPaths.SettingsFile & ".tmp"
            File.WriteAllLines(tmp, settings.Select(Function(kv) kv.Key & "=" & kv.Value))
            File.Move(tmp, AppPaths.SettingsFile, True)
            settingsSaveFailed = False
        Catch ex As Exception
            ' said once, until a save works again
            If Not settingsSaveFailed Then
                settingsSaveFailed = True
                AppLog.Write("Settings: " & ex.Message)
                If IsHandleCreated Then Post(Sub() AddFeed(T("ev_save_failed"), True))
            End If
        End Try
    End Sub
    Private settingsSaveFailed As Boolean

End Class
