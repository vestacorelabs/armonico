Imports System.Threading
Imports ArmonicoWin.Brand

' The Home Assistant wizard of the Smart home page: what "Set Home Assistant up now?" does in the
' Linux installer, step by step, with every result shown as it happens.
'
'   1 Find      looks for Home Assistant on the network (mDNS, this PC, homeassistant.local)
'   2 Token     a long-lived access token, checked against /api/config
'   3 Broker    the Mosquitto app and the piano's login (Home Assistant OS / Supervised), or the
'               user's own broker on Container and Core; the package and the blueprints
'   4 Telegram  who reads the bot: the app (the default on Windows) or Home Assistant. One bot
'               token can be read by one program only (Telegram answers 409 Conflict to the other)
'   5 Setting up   runs it all (HaSetup), with a copy of anything it replaces in ha-backup
'   6 Done      the app's MQTT settings are filled in and connected by the window afterwards
'
' The window reads the results (ResultMqtt, TelegramByHa, TurnOffAppBot) after ShowDialog.

Public Class HaWizard
    Inherits WizardForm

    ' ---- results for the window ----
    Public Property ResultMqtt As MqttSettings
    Public Property TelegramByHa As Boolean
    Public Property TurnOffAppBot As Boolean
    Public Property BackupFolder As String = ""

    ' ---- inputs ----
    Private ReadOnly appMqtt As MqttSettings
    Private ReadOnly appTg As TelegramSettings
    Private ReadOnly adminSecret As String
    Private ReadOnly handler As Net.Http.HttpMessageHandler
    Public Property BackupRoot As String = IO.Path.Combine(AppPaths.DataDir, "ha-backup")
    ' Starts Armonico's own broker for the home network (LanBroker), with its firewall rule, and
    ' returns how Home Assistant reaches it (this PC's address). Set by the window.
    Public Property BuiltInBroker As Func(Of Task(Of HaBrokerResult))
    Public Property UsedBuiltInBroker As Boolean
    ' tests replace the slow or outside parts
    Public Property Configure As Action(Of HaSetup)

    ' ---- state ----
    Private client As HaClient
    Private haVersion As String = ""
    Private haName As String = ""
    Private hasApps As Boolean
    Private haBots As New List(Of (Id As String, Title As String, State As String))
    Private searched As Boolean
    Private runCts As CancellationTokenSource
    Private ran As Boolean

    ' ---- controls ----
    Private ReadOnly lstFound As New BrandList()
    Private lblSearch As Label
    Private txtAddress As TextBox
    Private txtToken As TextBox
    Private lblTokenResult As Label
    Private rdoMosquitto As RadioButton, rdoOwn As RadioButton, rdoBuiltIn As RadioButton, rdoKeep As RadioButton
    Private lblBuiltIn As Label
    Private chkPackage As CheckBox
    Private lblBrokerInfo As Label
    Private txtMqttHost As TextBox, txtMqttPort As TextBox, txtMqttUser As TextBox, txtMqttPass As TextBox
    Private ReadOnly ownBroker As New List(Of Control)
    Private rdoApp As RadioButton, rdoHa As RadioButton
    Private chkTurnOff As CheckBox
    Private txtTgToken As TextBox, txtTgChats As TextBox
    Private ReadOnly haOnly As New List(Of Control)
    Private lblTgWarn As Label, lblTgExisting As Label
    Private ReadOnly log As New WizardLog()
    Private lblDone As Label
    Private btnBackupFolder As BrandButton

    Public Sub New(appMqtt As MqttSettings, appTg As TelegramSettings, adminSecret As String, Optional handler As Net.Http.HttpMessageHandler = Nothing)
        Me.appMqtt = If(appMqtt, New MqttSettings())
        Me.appTg = If(appTg, New TelegramSettings())
        Me.adminSecret = adminSecret
        Me.handler = handler
        Text = Lang.T("haw_title")
        log.Rtl = Lang.Hebrew
        BuildFind()
        BuildToken()
        BuildBroker()
        BuildTelegram()
        BuildRun()
        BuildDone()
        Begin()
    End Sub

    ' ------------------------------------------------------------------ 1 find

    Private Sub BuildFind()
        Dim s As New WizardStep With {.Title = Lang.T("haw_find_t"), .Hint = Lang.T("haw_find_h"), .RailText = Lang.T("haw_rail_find")}
        lblSearch = AddText(s.Content, "", 0, 0, ContentW, 26, soft:=True)
        s.Content.Controls.Add(lstFound)
        Place(lstFound, 0, 30, ContentW, 170)
        Dim again = AddButton(s.Content, Lang.T("haw_search_again"), 0, 210, 190)
        AddText(s.Content, Lang.T("haw_address"), 0, 270, ContentW, 26)
        txtAddress = AddBox(s.Content, 0, 300, ContentW)
        AddText(s.Content, Lang.T("haw_address_hint"), 0, 338, ContentW, 60, soft:=True)
        AddHandler again.Click, Async Sub() Await SearchAsync()
        AddHandler lstFound.SelectedIndexChanged, Sub()
                                                      Dim f = TryCast(lstFound.SelectedItem, HaFound)
                                                      If f IsNot Nothing Then txtAddress.Text = f.Url
                                                  End Sub
        s.OnEnter = Sub()
                        If Not searched Then
                            searched = True
                            BeginInvoke(Async Sub() Await SearchAsync())
                        End If
                    End Sub
        s.OnNext = Function()
                       If txtAddress.Text.Trim() = "" Then
                           ShowNote(Lang.T("haw_need_address"), True)
                           Return Task.FromResult(False)
                       End If
                       Try
                           HaClient.NormalizeUrl(txtAddress.Text)
                       Catch ex As HaError
                           ShowNote(Lang.T("haw_bad_address"), True)
                           Return Task.FromResult(False)
                       End Try
                       Return Task.FromResult(True)
                   End Function
        Steps.Add(s)
    End Sub

    Private Async Function SearchAsync() As Task
        lblSearch.Text = Lang.T("haw_searching")
        lstFound.Items.Clear()
        IsBusy = True
        Dim found As List(Of HaFound)
        Try
            found = Await HaFinder.FindAsync()
        Finally
            IsBusy = False
        End Try
        If IsDisposed Then Return
        For Each f In found
            lstFound.Items.Add(f)
        Next
        lblSearch.Text = If(found.Count = 0, Lang.T("haw_found_none"), Lang.T("haw_found_n", found.Count))
        lstFound.EmptyText = If(found.Count = 0, Lang.T("haw_found_none"), "")
        lstFound.Invalidate()
        If found.Count > 0 Then lstFound.SelectedIndex = 0
    End Function

    ' Only for tests and screenshots: what a search would have found.
    Public Sub ShowFound(found As IEnumerable(Of HaFound))
        searched = True
        lstFound.Items.Clear()
        For Each f In found
            lstFound.Items.Add(f)
        Next
        lblSearch.Text = If(lstFound.Items.Count = 0, Lang.T("haw_found_none"), Lang.T("haw_found_n", lstFound.Items.Count))
        If lstFound.Items.Count > 0 Then lstFound.SelectedIndex = 0
    End Sub

    ' ------------------------------------------------------------------ 2 token

    Private Sub BuildToken()
        Dim s As New WizardStep With {.Title = Lang.T("haw_token_t"), .Hint = Lang.T("haw_token_h"), .RailText = Lang.T("haw_rail_token")}
        ' the button right under the steps as they wrap (as in the Telegram wizard); at large text
        ' the page may run past the content area, so it scrolls instead of cutting the last note
        s.Content.AutoScroll = True
        Dim stepsH = StepsHeight(Lang.T("haw_token_steps"))
        AddText(s.Content, Lang.T("haw_token_steps"), 0, 0, ContentW, stepsH)
        Dim y = stepsH + 6
        Dim open = AddButton(s.Content, Lang.T("haw_open_profile"), 0, y, 260)
        AddText(s.Content, Lang.T("haw_token_label"), 0, y + 56, ContentW, 26)
        txtToken = AddBox(s.Content, 0, y + 86, ContentW, secret:=True)
        lblTokenResult = AddText(s.Content, "", 0, y + 126, ContentW, 60, soft:=True)
        AddText(s.Content, Lang.T("haw_token_privacy"), 0, y + 190, ContentW, 70, soft:=True)
        AddHandler open.Click, Sub()
                                   Try
                                       OpenUrl(HaClient.NormalizeUrl(txtAddress.Text) & "/profile/security")
                                   Catch
                                   End Try
                               End Sub
        s.OnNext = AddressOf CheckTokenAsync
        Steps.Add(s)
    End Sub

    Private Async Function CheckTokenAsync() As Task(Of Boolean)
        lblTokenResult.ForeColor = InkSoft
        lblTokenResult.Text = Lang.T("haw_checking")
        Try
            client?.Dispose()
            Dim r = Await HaSetup.ConnectAsync(txtAddress.Text, txtToken.Text, handler)
            client = r.Client
            haVersion = HaClient.Str(r.Config, "version")
            haName = HaClient.Str(r.Config, "location_name")
            Dim probe = New HaSetup(client, BackupRoot)
            hasApps = (Await probe.MosquittoInfoAsync()) IsNot Nothing
            haBots = Await probe.TelegramEntriesAsync()
            lblTokenResult.ForeColor = LinkInk
            lblTokenResult.Text = Lang.T("haw_connected", haVersion, haName)
            Return True
        Catch ex As HaError
            lblTokenResult.ForeColor = ProblemInk
            lblTokenResult.Text = Explain(ex)
            Return False
        End Try
    End Function

    ' The usual failures in words, anything else as Home Assistant said it.
    Public Shared Function Explain(ex As HaError) As String
        Select Case ex.Kind
            Case HaErrorKind.TokenRefused : Return Lang.T("haw_err_token")
            Case HaErrorKind.Unreachable : Return Lang.T("haw_err_unreachable")
            Case HaErrorKind.NoAddress : Return ex.Message
            Case Else : Return ex.Message
        End Select
    End Function

    ' ------------------------------------------------------------------ 3 broker and package

    Private Sub BuildBroker()
        Dim s As New WizardStep With {.Title = Lang.T("haw_broker_t"), .Hint = Lang.T("haw_broker_h"), .RailText = Lang.T("haw_rail_broker")}
        lblBrokerInfo = AddText(s.Content, "", 0, 0, ContentW, 52, soft:=True)
        rdoMosquitto = AddRadio(s.Content, Lang.T("haw_do_broker"), 0, 56, ContentW, checkedNow:=True)
        rdoOwn = AddRadio(s.Content, Lang.T("haw_own_broker"), 0, 56, ContentW)
        Dim y = 90.0
        For Each pair In {("f_host", 0), ("f_port", 1), ("f_user", 2), ("f_pass", 3)}
            Dim l = AddText(s.Content, Lang.T(pair.Item1), 22, y + 3, 140, 26)
            Dim t = AddBox(s.Content, 170, y, If(pair.Item2 = 1, 100, ContentW - 170), secret:=pair.Item2 = 3)
            Select Case pair.Item2
                Case 0 : txtMqttHost = t
                Case 1 : txtMqttPort = t
                Case 2 : txtMqttUser = t
                Case 3 : txtMqttPass = t
            End Select
            ownBroker.Add(l) : ownBroker.Add(t)
            y += 36
        Next
        rdoBuiltIn = AddRadio(s.Content, Lang.T("haw_builtin"), 0, 90, ContentW)
        lblBuiltIn = AddText(s.Content, Lang.T("haw_builtin_info"), 22, 120, ContentW - 22, 70, soft:=True)
        rdoKeep = AddRadio(s.Content, Lang.T("haw_keep_broker"), 0, 190, ContentW)
        chkPackage = AddCheck(s.Content, Lang.T("haw_do_package"), 0, 300, ContentW)
        AddText(s.Content, Lang.T("haw_package_info"), 22, 330, ContentW - 22, 94, soft:=True)
        txtMqttHost.Text = appMqtt.Host
        txtMqttPort.Text = If(appMqtt.Port > 0, appMqtt.Port, 1883).ToString()
        txtMqttUser.Text = appMqtt.Username
        txtMqttPass.Text = appMqtt.Password
        For Each r In {rdoMosquitto, rdoOwn, rdoBuiltIn, rdoKeep}
            AddHandler r.CheckedChanged, Sub() ArrangeBroker()
        Next
        s.OnEnter = Sub()
                        lblBrokerInfo.Text = If(hasApps, Lang.T("haw_broker_apps"), Lang.T("haw_broker_noapps"))
                        If Not hasApps AndAlso txtMqttHost.Text = "" AndAlso client IsNot Nothing Then txtMqttHost.Text = client.Host
                        If hasApps AndAlso rdoOwn.Checked Then rdoMosquitto.Checked = True
                        If Not hasApps AndAlso rdoMosquitto.Checked Then rdoOwn.Checked = True
                        ArrangeBroker()
                    End Sub
        s.OnNext = Function()
                       If rdoOwn.Checked AndAlso txtMqttHost.Text.Trim() = "" Then
                           ShowNote(Lang.T("haw_need_broker"), True)
                           Return Task.FromResult(False)
                       End If
                       If rdoBuiltIn.Checked AndAlso BuiltInBroker Is Nothing Then
                           ShowNote(Lang.T("haw_builtin_unavailable"), True)
                           Return Task.FromResult(False)
                       End If
                       Return Task.FromResult(True)
                   End Function
        Steps.Add(s)
    End Sub

    ' The first option is the Mosquitto app (with apps) or the user's own broker (without),
    ' then the built-in broker, then "keep" when the app already has a broker.
    Private Sub ArrangeBroker()
        rdoMosquitto.Visible = hasApps
        rdoOwn.Visible = Not hasApps
        ' the broker's fields only while that option is chosen, so the others move up
        Dim fields = Not hasApps AndAlso rdoOwn.Checked
        For Each c In ownBroker
            c.Visible = fields
        Next
        Dim y = If(fields, 236.0, 90.0)
        lblBuiltIn.Visible = hasApps OrElse rdoBuiltIn.Checked
        Place(rdoBuiltIn, 0, y, ContentW, 30)
        Place(lblBuiltIn, 22, y + 30, ContentW - 22, 68)
        Place(rdoKeep, 0, y + 30 + If(lblBuiltIn.Visible, 72, 0), ContentW, 30)
        rdoKeep.Visible = appMqtt.Host <> ""
    End Sub

    ' Only for tests and screenshots.
    Public Sub ChooseBuiltInBroker()
        rdoBuiltIn.Checked = True
    End Sub

    ' ------------------------------------------------------------------ 4 who runs the Telegram bot

    Private Sub BuildTelegram()
        Dim s As New WizardStep With {.Title = Lang.T("haw_tg_t"), .Hint = Lang.T("haw_tg_h"), .RailText = Lang.T("haw_rail_tg")}
        Dim appHas = appTg.Token <> ""
        rdoApp = AddRadio(s.Content, Lang.T("haw_tg_app"), 0, 0, ContentW, checkedNow:=True)
        AddText(s.Content, Lang.T("haw_tg_app_info"), 22, 30, ContentW - 22, 44, soft:=True)
        rdoHa = AddRadio(s.Content, Lang.T("haw_tg_ha"), 0, 80, ContentW)
        AddText(s.Content, Lang.T("haw_tg_ha_info"), 22, 110, ContentW - 22, 44, soft:=True)
        lblTgWarn = AddText(s.Content, Lang.T("haw_tg_409"), 0, 160, ContentW, 66)
        lblTgWarn.BackColor = GoldSoft
        lblTgWarn.Padding = New Padding(Px(8))
        chkTurnOff = AddCheck(s.Content, Lang.T("haw_tg_turnoff"), 22, 234, ContentW - 22, checkedNow:=True)
        Dim l1 = AddText(s.Content, Lang.T("f_token"), 22, 272, 150, 26)
        txtTgToken = AddBox(s.Content, 180, 269, ContentW - 180, secret:=True)
        Dim l2 = AddText(s.Content, Lang.T("f_chats"), 22, 310, 150, 26)
        txtTgChats = AddBox(s.Content, 180, 307, ContentW - 180)
        txtTgToken.Text = appTg.Token
        txtTgChats.Text = appTg.ChatListText()
        haOnly.AddRange({chkTurnOff, l1, txtTgToken, l2, txtTgChats})
        lblTgExisting = AddText(s.Content, "", 0, 350, ContentW, 70, soft:=True)
        AddHandler rdoHa.CheckedChanged, Sub() ShowTelegramChoice()
        AddHandler rdoApp.CheckedChanged, Sub() ShowTelegramChoice()
        s.OnEnter = Sub()
                        ' the default: the app, when its own bot is already set up (always on Windows unless chosen)
                        If Not appHas AndAlso Not rdoHa.Checked Then rdoApp.Checked = True
                        ShowTelegramChoice()
                    End Sub
        s.OnNext = Function()
                       If rdoHa.Checked Then
                           If Not TelegramSettings.LooksLikeToken(txtTgToken.Text.Trim()) Then
                               ShowNote(Lang.T("haw_tg_need_token"), True)
                               Return Task.FromResult(False)
                           End If
                           If TelegramSettings.ParseChatList(txtTgChats.Text).Count = 0 Then
                               ShowNote(Lang.T("haw_tg_need_chat"), True)
                               Return Task.FromResult(False)
                           End If
                       End If
                       Return Task.FromResult(True)
                   End Function
        Steps.Add(s)
    End Sub

    Private Sub ShowTelegramChoice()
        For Each c In haOnly
            c.Visible = rdoHa.Checked
        Next
        chkTurnOff.Visible = rdoHa.Checked AndAlso appTg.Enabled
        If haBots.Count > 0 AndAlso rdoApp.Checked Then
            lblTgExisting.Text = Lang.T("haw_tg_ha_has_bot", String.Join(", ", haBots.Select(Function(b) b.Title)))
        ElseIf rdoHa.Checked AndAlso Not appTg.Enabled Then
            lblTgExisting.Text = Lang.T("haw_tg_app_off_already")
        Else
            lblTgExisting.Text = ""
        End If
    End Sub

    ' Only for tests and screenshots: pick option (b).
    Public Sub ChooseHomeAssistantTelegram()
        rdoHa.Checked = True
    End Sub

    ' ------------------------------------------------------------------ 5 run

    Private Sub BuildRun()
        Dim s As New WizardStep With {.Title = Lang.T("haw_run_t"), .Hint = Lang.T("haw_run_h"), .RailText = Lang.T("haw_rail_run"), .CanGoBack = False}
        s.Content.Controls.Add(log)
        Place(log, 0, 0, ContentW, ContentH)
        s.OnEnter = Sub()
                        If Not ran Then
                            ran = True
                            BeginInvoke(Async Sub() Await RunAsync())
                        End If
                    End Sub
        Steps.Add(s)
    End Sub

    Public ReadOnly Property RunLog As WizardLog
        Get
            Return log
        End Get
    End Property

    Public Event Finished()

    Private Async Function RunAsync() As Task
        IsBusy = True
        runCts = New CancellationTokenSource()
        Dim ct = runCts.Token
        Dim setup As New HaSetup(client, BackupRoot)
        AddHandler setup.Line, Sub(k, t) log.Add(k, t)
        Configure?.Invoke(setup)
        Try
            log.Add(HaLine.Ok, Lang.T("haw_connected", haVersion, haName))
            ' the broker
            Dim broker As HaBrokerResult = Nothing
            Dim appBroker As HaBrokerResult = Nothing      ' how the app itself reaches it, when that differs
            If rdoMosquitto.Checked AndAlso hasApps Then
                broker = Await setup.BrokerAsync(ct)
            ElseIf rdoOwn.Checked AndAlso Not hasApps Then
                Dim port = 1883
                Integer.TryParse(txtMqttPort.Text.Trim(), port)
                broker = New HaBrokerResult With {.Host = txtMqttHost.Text.Trim(), .Port = port, .User = txtMqttUser.Text.Trim(), .Pass = txtMqttPass.Text}
                broker.Reason = Await setup.BrokerLogin(broker.Host, broker.Port, broker.User, broker.Pass, ct)
                broker.Ok = broker.Reason = "ok"
                log.Add(If(broker.Ok, HaLine.Ok, HaLine.Warn), If(broker.Ok, Lang.T("haw_own_broker_ok", broker.Host), Lang.T("haw_own_broker_bad", broker.Host, broker.Reason)))
                If Not Await setup.MqttEntryExistsAsync(ct) Then log.Add(HaLine.Warn, Lang.T("haw_mqtt_missing"))
            ElseIf rdoBuiltIn.Checked Then
                log.Add(HaLine.Info, Lang.T("haw_builtin_starting"))
                broker = Await BuiltInBroker.Invoke()
                If broker.Ok Then
                    UsedBuiltInBroker = True
                    log.Add(HaLine.Ok, Lang.T("haw_builtin_ok", broker.Host, broker.Port, broker.User, broker.Pass))
                    If broker.Note <> "" Then log.Add(HaLine.Warn, broker.Note)
                    appBroker = New HaBrokerResult With {.Host = "127.0.0.1", .Port = broker.Port, .User = broker.User, .Pass = broker.Pass, .Ok = True}
                    If Await setup.MqttEntryExistsAsync(ct) Then
                        log.Add(HaLine.Warn, Lang.T("haw_builtin_ha_has_mqtt"))
                    Else
                        Dim detail = Await setup.AddMqttByHandAsync(broker.User, broker.Pass, broker.Host, broker.Port, ct)
                        If detail = "" Then
                            log.Add(HaLine.Ok, Lang.T("ha_mqtt_ok"))
                        Else
                            log.Add(HaLine.Warn, Lang.T("haw_builtin_mqtt_failed", detail))
                        End If
                    End If
                Else
                    log.Add(HaLine.Fail, Lang.T("haw_builtin_failed", broker.Reason))
                End If
            ElseIf rdoKeep.Checked Then
                log.Add(HaLine.Info, Lang.T("haw_broker_skipped"))
                broker = New HaBrokerResult With {.Host = appMqtt.Host, .Port = appMqtt.Port, .User = appMqtt.Username, .Pass = appMqtt.Password, .Ok = True}
            End If
            If appBroker Is Nothing Then appBroker = broker

            ' another piano on this broker (a Raspberry Pi): not supported together, a warning only
            If appBroker IsNot Nothing AndAlso appBroker.Ok Then
                Dim retained = Await HaSetup.PeekRetainedAsync(appBroker, {Topics.Root & "/status", Topics.Root & "/port"}, TimeSpan.FromSeconds(1.5), ct)
                Dim sameBroker = appMqtt.Enabled AndAlso (appMqtt.Host = appBroker.Host OrElse (UsedBuiltInBroker AndAlso appMqtt.Host = "127.0.0.1"))
                If HaSetup.OtherPianoSeen(retained, sameBroker) Then log.Add(HaLine.Warn, Lang.T("haw_other_piano"))
            End If

            ' the package
            If chkPackage.Checked Then
                If broker IsNot Nothing AndAlso broker.Ok Then
                    Await setup.PackageAsync(appBroker, adminSecret, ct)
                Else
                    log.Add(HaLine.Warn, Lang.T("haw_package_needs_broker"))
                End If
            End If

            ' Telegram
            If rdoHa.Checked Then
                Dim chats = TelegramSettings.ParseChatList(txtTgChats.Text)
                Dim r = Await setup.TelegramConnectAsync(txtTgToken.Text.Trim(), chats, ct:=ct)
                If r.Ok Then
                    TelegramByHa = True
                    TurnOffAppBot = chkTurnOff.Checked OrElse Not appTg.Enabled
                    log.Add(HaLine.Ok, Lang.T("haw_tg_ha_ok"))
                    If Not chkTurnOff.Checked AndAlso appTg.Enabled Then log.Add(HaLine.Warn, Lang.T("haw_tg_both_on"))
                Else
                    log.Add(HaLine.Fail, Lang.T("haw_tg_ha_failed", r.Info))
                End If
            ElseIf haBots.Count > 0 Then
                log.Add(HaLine.Warn, Lang.T("haw_tg_ha_has_bot", String.Join(", ", haBots.Select(Function(b) b.Title))))
            End If

            If appBroker IsNot Nothing AndAlso appBroker.Ok AndAlso Not rdoKeep.Checked Then
                ResultMqtt = New MqttSettings With {.Enabled = True, .Host = appBroker.Host, .Port = appBroker.Port, .Username = appBroker.User, .Password = appBroker.Pass}
                log.Add(HaLine.Ok, Lang.T("haw_app_mqtt", appBroker.Host, appBroker.Port))
            End If
        Catch ex As OperationCanceledException
            log.Add(HaLine.Warn, Lang.T("haw_cancelled"))
        Catch ex As HaError
            log.Add(HaLine.Fail, Explain(ex))
        Catch ex As Exception
            log.Add(HaLine.Fail, ex.GetType().Name & ": " & ex.Message)
        Finally
            If setup.Backup.Used Then
                BackupFolder = setup.Backup.Folder
                log.Add(HaLine.Info, Lang.T("haw_backup", BackupFolder))
            End If
            runCts = Nothing
            If Not IsDisposed Then IsBusy = False
            RaiseEvent Finished()
        End Try
    End Function

    Protected Overrides Sub btnCancel_Click(sender As Object, e As EventArgs)
        If runCts IsNot Nothing Then
            runCts.Cancel()
            Return
        End If
        MyBase.btnCancel_Click(sender, e)
    End Sub

    ' ------------------------------------------------------------------ 6 done

    Private Sub BuildDone()
        Dim s As New WizardStep With {.Title = Lang.T("haw_done_t"), .Hint = Lang.T("haw_done_h"), .RailText = Lang.T("haw_rail_done"), .NextText = Lang.T("wz_finish")}
        lblDone = AddText(s.Content, "", 0, 0, ContentW, 300)
        btnBackupFolder = AddButton(s.Content, Lang.T("haw_open_backup"), 0, 310, 240)
        AddHandler btnBackupFolder.Click, Sub() OpenUrl(BackupFolder)
        s.OnEnter = Sub()
                        Dim lines As New List(Of String)
                        lines.Add(If(ResultMqtt IsNot Nothing, Lang.T("haw_done_mqtt", ResultMqtt.Host), Lang.T("haw_done_nomqtt")))
                        If UsedBuiltInBroker Then lines.Add(Lang.T("haw_done_builtin"))
                        If TelegramByHa Then
                            lines.Add(Lang.T("haw_done_tg_ha"))
                        Else
                            lines.Add(Lang.T("haw_done_tg_app"))
                        End If
                        lines.Add(Lang.T("haw_done_token"))
                        lblDone.Text = String.Join(Environment.NewLine & Environment.NewLine, lines)
                        btnBackupFolder.Visible = BackupFolder <> ""
                    End Sub
        Steps.Add(s)
    End Sub

    ' Only for tests and screenshots.
    Public Sub GoToStep(index As Integer)
        ShowStep(index)
    End Sub

    Protected Overrides Sub Dispose(disposing As Boolean)
        If disposing Then client?.Dispose()
        MyBase.Dispose(disposing)
    End Sub

End Class
