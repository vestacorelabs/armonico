Imports System.Threading
Imports ArmonicoWin.Brand

' The Telegram wizard of the Smart home page: "armonico telegram" of the Linux version.
'
'   1 BotFather   how to make the bot (one minute in Telegram)
'   2 Token       pasted, and checked with getMe while typing
'   3 Profile     description and short description in English and Hebrew, the command menu in
'                 both languages, the Armonico picture (setMyProfilePhoto); what fails is shown
'                 with the way to do it in BotFather
'   4 Chats       the chats that pressed Start, to choose who may use the piano
'   5 Test        a test message to every chosen chat
'   6 Done        the window saves the token and chats and starts the app's bot
'
' The window stops the app's own bot while this is open: one bot can be read by one program
' only, and a second reader gets 409 Conflict.

Public Class TelegramWizard
    Inherits WizardForm

    Public Property Result As TelegramSettings

    Private ReadOnly api As TelegramSetup
    Private ReadOnly existing As TelegramSettings
    Private botUser As String = ""
    Private botName As String = ""
    Private checkedToken As String = ""
    Private pollCts As CancellationTokenSource

    Private txtToken As TextBox
    Private lblTokenResult As Label
    Private ReadOnly tmrCheck As New System.Windows.Forms.Timer With {.Interval = 700}
    Private chkDesc As CheckBox, chkCmds As CheckBox, chkPhoto As CheckBox
    Private ReadOnly profileLog As New WizardLog()
    Private ReadOnly lstChats As New BrandCheckList()
    Private lblChatStatus As Label
    Private txtExtra As TextBox
    Private btnFind As BrandButton
    Private ReadOnly testLog As New WizardLog()
    Private lblDone As Label

    Public Sub New(current As TelegramSettings, Optional handler As Net.Http.HttpMessageHandler = Nothing, Optional apiBase As String = Nothing)
        existing = If(current, New TelegramSettings())
        api = New TelegramSetup(handler) With {.Hebrew = Lang.Hebrew}
        If apiBase IsNot Nothing Then api.ApiBase = apiBase
        Text = Lang.T("tgw_title")
        profileLog.Rtl = Lang.Hebrew
        testLog.Rtl = Lang.Hebrew
        BuildBotFather()
        BuildToken()
        BuildProfile()
        BuildChats()
        BuildTest()
        BuildDone()
        Begin()
    End Sub

    ' ------------------------------------------------------------------ 1 BotFather

    Private Sub BuildBotFather()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_bf_t"), .Hint = Lang.T("tgw_bf_h"), .RailText = Lang.T("tgw_rail_bf")}
        ' the button right under the steps as they wrap, not at a fixed place with a gap above it
        Dim stepsH = StepsHeight(Lang.T("tgw_bf_steps"))
        AddText(s.Content, Lang.T("tgw_bf_steps"), 0, 0, ContentW, stepsH)
        Dim open = AddButton(s.Content, Lang.T("tgw_open_botfather"), 0, stepsH + 12, 240, BrandButton.Kinds.Navy)
        AddText(s.Content, Lang.T("tgw_bf_have"), 0, stepsH + 66, ContentW, 60, soft:=True)
        AddHandler open.Click, Sub() OpenUrl("https://t.me/BotFather")
        Steps.Add(s)
    End Sub

    ' ------------------------------------------------------------------ 2 token

    Private Sub BuildToken()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_token_t"), .Hint = Lang.T("tgw_token_h"), .RailText = Lang.T("tgw_rail_token")}
        AddText(s.Content, Lang.T("f_token"), 0, 0, ContentW, 26)
        txtToken = AddBox(s.Content, 0, 30, ContentW, secret:=True)
        txtToken.Text = existing.Token
        lblTokenResult = AddText(s.Content, "", 0, 72, ContentW, 70, soft:=True)
        AddText(s.Content, Lang.T("tgw_token_privacy"), 0, 150, ContentW, 90, soft:=True)
        AddHandler txtToken.TextChanged, Sub()
                                             tmrCheck.Stop()
                                             tmrCheck.Start()
                                         End Sub
        AddHandler tmrCheck.Tick, Async Sub()
                                      tmrCheck.Stop()
                                      Await CheckTokenAsync()
                                  End Sub
        s.OnEnter = Sub()
                        If txtToken.Text <> "" AndAlso checkedToken <> txtToken.Text.Trim() Then tmrCheck.Start()
                    End Sub
        s.OnNext = Async Function()
                       If checkedToken <> txtToken.Text.Trim() Then Await CheckTokenAsync()
                       If checkedToken = "" OrElse checkedToken <> txtToken.Text.Trim() Then
                           ShowNote(Lang.T("tgw_need_token"), True)
                           Return False
                       End If
                       Return True
                   End Function
        Steps.Add(s)
    End Sub

    ' The live check: the shape first, then getMe.
    Private Async Function CheckTokenAsync() As Task
        Dim token = txtToken.Text.Trim()
        checkedToken = ""
        If token = "" Then
            lblTokenResult.Text = ""
            Return
        End If
        If Not TelegramSettings.LooksLikeToken(token) Then
            lblTokenResult.ForeColor = ProblemInk
            lblTokenResult.Text = Lang.T("tgw_token_shape")
            Return
        End If
        lblTokenResult.ForeColor = InkSoft
        lblTokenResult.Text = Lang.T("tgw_checking")
        api.Token = token
        Try
            Dim me1 = Await api.GetMeAsync()
            If txtToken.Text.Trim() <> token Then Return          ' typed on meanwhile
            botUser = me1.UserName
            botName = me1.FirstName
            checkedToken = token
            lblTokenResult.ForeColor = LinkInk
            lblTokenResult.Text = Lang.T("tgw_token_ok", botUser, botName)
        Catch ex As TelegramSetupError
            If txtToken.Text.Trim() <> token Then Return
            lblTokenResult.ForeColor = ProblemInk
            lblTokenResult.Text = If(ex.Code = 401 OrElse ex.Code = 404, Lang.T("tgw_token_refused"), Lang.T("tgw_no_telegram", ex.Message))
        End Try
    End Function

    ' ------------------------------------------------------------------ 3 profile

    Private Sub BuildProfile()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_profile_t"), .Hint = Lang.T("tgw_profile_h"), .RailText = Lang.T("tgw_rail_profile")}
        chkDesc = AddCheck(s.Content, Lang.T("tgw_do_desc"), 0, 0, ContentW)
        chkCmds = AddCheck(s.Content, Lang.T("tgw_do_cmds"), 0, 32, ContentW)
        chkPhoto = AddCheck(s.Content, Lang.T("tgw_do_photo"), 0, 64, ContentW)
        Dim apply = AddButton(s.Content, Lang.T("tgw_apply"), 0, 104, 200, BrandButton.Kinds.Navy)
        Dim savePic = AddButton(s.Content, Lang.T("tgw_save_photo"), 212, 104, 200)
        Dim copyCmds = AddButton(s.Content, Lang.T("tgw_copy_cmds"), 424, 104, 174)
        s.Content.Controls.Add(profileLog)
        Place(profileLog, 0, 156, ContentW, ContentH - 156)
        AddHandler apply.Click, Async Sub()
                                    IsBusy = True
                                    Try
                                        Await ApplyProfileAsync()
                                    Finally
                                        IsBusy = False
                                    End Try
                                End Sub
        AddHandler savePic.Click, Sub() SavePhotoToDesktop()
        AddHandler copyCmds.Click, Sub()
                                       Try
                                           Clipboard.SetText(TelegramSetup.CommandsForBotFather())
                                           ShowNote(Lang.T("tgw_cmds_copied"))
                                       Catch
                                       End Try
                                   End Sub
        Steps.Add(s)
    End Sub

    Public Async Function ApplyProfileAsync() As Task
        profileLog.Clear()
        If chkDesc.Checked Then
            Try
                Await api.SetDescriptionsAsync()
                Await api.SetShortDescriptionsAsync()
                profileLog.Add(HaLine.Ok, Lang.T("tgw_desc_ok"))
            Catch ex As TelegramSetupError
                profileLog.Add(HaLine.Warn, Lang.T("tgw_desc_failed", ex.Message))
                profileLog.Add(HaLine.Info, Lang.T("tgw_desc_manual", TelegramSetup.Description, TelegramSetup.ShortDescription))
            End Try
        End If
        If chkCmds.Checked Then
            Try
                Await api.SetCommandsAsync()
                profileLog.Add(HaLine.Ok, Lang.T("tgw_cmds_ok", TelegramSetup.Commands.GetLength(0)))
            Catch ex As TelegramSetupError
                profileLog.Add(HaLine.Warn, Lang.T("tgw_cmds_failed", ex.Message))
                profileLog.Add(HaLine.Info, Lang.T("tgw_cmds_manual"))
            End Try
        End If
        If chkPhoto.Checked Then
            Try
                Await api.SetPhotoAsync()
                profileLog.Add(HaLine.Ok, Lang.T("tgw_photo_ok"))
            Catch ex As TelegramSetupError
                profileLog.Add(HaLine.Warn, Lang.T("tgw_photo_failed", ex.Message))
                profileLog.Add(HaLine.Info, Lang.T("tgw_photo_manual"))
            End Try
        End If
    End Function

    Private Sub SavePhotoToDesktop()
        Try
            Dim target = IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "armonico-bot.jpg")
            IO.File.WriteAllBytes(target, TelegramSetup.PhotoBytes())
            profileLog.Add(HaLine.Ok, Lang.T("tgw_photo_saved", target))
        Catch ex As Exception
            profileLog.Add(HaLine.Warn, ex.Message)
        End Try
    End Sub

    Public ReadOnly Property ProfileLines As WizardLog
        Get
            Return profileLog
        End Get
    End Property

    ' ------------------------------------------------------------------ 4 chats

    Private Sub BuildChats()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_chats_t"), .Hint = Lang.T("tgw_chats_h"), .RailText = Lang.T("tgw_rail_chats")}
        Dim openBot = AddButton(s.Content, Lang.T("tgw_open_bot"), 0, 0, 220, BrandButton.Kinds.Navy)
        btnFind = AddButton(s.Content, Lang.T("tgw_find"), 232, 0, 220, BrandButton.Kinds.Gold)
        lblChatStatus = AddText(s.Content, "", 0, 48, ContentW, 48, soft:=True)
        s.Content.Controls.Add(lstChats)
        Place(lstChats, 0, 100, ContentW, 200)
        AddText(s.Content, Lang.T("tgw_extra"), 0, 312, ContentW, 26)
        txtExtra = AddBox(s.Content, 0, 342, ContentW)
        AddText(s.Content, Lang.T("tgw_extra_hint"), 0, 378, ContentW, 44, soft:=True)
        For Each id In existing.AllowedChats
            lstChats.Items.Add(New ChatItem With {.Id = id, .Name = Lang.T("tgw_chat_allowed_before")}, True)
        Next
        AddHandler openBot.Click, Sub() If botUser <> "" Then OpenUrl("https://t.me/" & botUser)
        AddHandler btnFind.Click, Async Sub() Await FindChatsAsync()
        s.OnEnter = Sub() lblChatStatus.Text = Lang.T("tgw_chats_press_start", botUser)
        s.OnNext = Function()
                       pollCts?.Cancel()
                       If ChosenChats().Count = 0 Then
                           ShowNote(Lang.T("tgw_need_chat"), True)
                           Return Task.FromResult(False)
                       End If
                       Return Task.FromResult(True)
                   End Function
        Steps.Add(s)
    End Sub

    Private Class ChatItem
        Public Property Id As Long
        Public Property Name As String = ""
        Public Overrides Function ToString() As String
            Return Name & "   (" & Id & ")"
        End Function
    End Class

    ' Up to two minutes of getUpdates, ten seconds at a time; every chat that writes is listed.
    Public Async Function FindChatsAsync(Optional seconds As Integer = 120, Optional waitEach As Integer = 10) As Task
        If pollCts IsNot Nothing Then
            pollCts.Cancel()
            Return
        End If
        pollCts = New CancellationTokenSource(TimeSpan.FromSeconds(seconds))
        Dim ct = pollCts.Token
        btnFind.Text = Lang.T("tgw_stop_looking")
        lblChatStatus.ForeColor = LinkInk
        lblChatStatus.Text = Lang.T("tgw_waiting", botUser)
        Dim foundAny = False
        Try
            Await api.DeleteWebhookAsync(ct)
            Do While Not ct.IsCancellationRequested
                For Each c In Await api.PollChatsAsync(waitEach, ct)
                    foundAny = True
                    Dim known = lstChats.Items.Cast(Of ChatItem)().FirstOrDefault(Function(x) x.Id = c.Id)
                    If known Is Nothing Then
                        lstChats.Items.Add(New ChatItem With {.Id = c.Id, .Name = c.Name}, True)
                    Else
                        known.Name = c.Name
                        lstChats.SetItemChecked(lstChats.Items.IndexOf(known), True)
                        lstChats.Refresh()
                    End If
                    lblChatStatus.Text = Lang.T("tgw_found_chat", c.Name)
                Next
            Loop
        Catch ex As OperationCanceledException
        Catch ex As TelegramSetupError When ex.Code = 409
            lblChatStatus.ForeColor = ProblemInk
            lblChatStatus.Text = Lang.T("tgw_409")
        Catch ex As TelegramSetupError
            lblChatStatus.ForeColor = ProblemInk
            lblChatStatus.Text = Lang.T("tgw_no_telegram", ex.Message)
        Finally
            pollCts = Nothing
            If Not IsDisposed Then
                btnFind.Text = Lang.T("tgw_find")
                If Not foundAny AndAlso lblChatStatus.ForeColor = LinkInk Then lblChatStatus.Text = Lang.T("tgw_none_arrived", botUser)
            End If
        End Try
        Await api.ConfirmAsync()
    End Function

    Public Function ChosenChats() As List(Of Long)
        Dim ids As New List(Of Long)
        For Each item In lstChats.CheckedItems.Cast(Of ChatItem)()
            If Not ids.Contains(item.Id) Then ids.Add(item.Id)
        Next
        For Each id In TelegramSettings.ParseChatList(txtExtra.Text)
            If Not ids.Contains(id) Then ids.Add(id)
        Next
        Return ids
    End Function

    ' ------------------------------------------------------------------ 5 test

    Private Sub BuildTest()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_test_t"), .Hint = Lang.T("tgw_test_h"), .RailText = Lang.T("tgw_rail_test")}
        Dim send = AddButton(s.Content, Lang.T("tgw_send_test"), 0, 0, 240, BrandButton.Kinds.Navy)
        s.Content.Controls.Add(testLog)
        Place(testLog, 0, 52, ContentW, ContentH - 52)
        AddHandler send.Click, Async Sub()
                                   IsBusy = True
                                   Try
                                       Await SendTestAsync()
                                   Finally
                                       IsBusy = False
                                   End Try
                               End Sub
        Steps.Add(s)
    End Sub

    Public Async Function SendTestAsync() As Task
        For Each id In ChosenChats()
            Try
                Await api.SendMessageAsync(id, If(Lang.Hebrew, ChrW(&H200F), "") & Lang.T("tgw_test_message"))
                testLog.Add(HaLine.Ok, Lang.T("tgw_sent", id))
            Catch ex As TelegramSetupError
                testLog.Add(HaLine.Warn, Lang.T("tgw_not_sent", id, ex.Message))
            End Try
        Next
    End Function

    Public ReadOnly Property TestLines As WizardLog
        Get
            Return testLog
        End Get
    End Property

    ' ------------------------------------------------------------------ 6 done

    Private Sub BuildDone()
        Dim s As New WizardStep With {.Title = Lang.T("tgw_done_t"), .Hint = Lang.T("tgw_done_h"), .RailText = Lang.T("tgw_rail_done"), .NextText = Lang.T("wz_finish")}
        lblDone = AddText(s.Content, "", 0, 0, ContentW, 300)
        s.OnEnter = Sub()
                        lblDone.Text = Lang.T("tgw_done_text", botUser, String.Join(", ", ChosenChats())).Replace("\n", vbLf)
                    End Sub
        s.OnNext = Function()
                       Dim r As New TelegramSettings With {.Enabled = True, .Token = checkedToken}
                       For Each id In ChosenChats()
                           r.AllowedChats.Add(id)
                       Next
                       Result = r
                       Return Task.FromResult(True)
                   End Function
        Steps.Add(s)
    End Sub

    ' Only for tests and screenshots.
    Public Sub GoToStep(index As Integer)
        ShowStep(index)
    End Sub

    Public Sub UseToken(token As String, user As String, name As String)
        txtToken.Text = token
        checkedToken = token
        api.Token = token
        botUser = user
        botName = name
        lblTokenResult.ForeColor = LinkInk
        lblTokenResult.Text = Lang.T("tgw_token_ok", user, name)
    End Sub

    Protected Overrides Sub Dispose(disposing As Boolean)
        If disposing Then
            pollCts?.Cancel()
            tmrCheck.Dispose()
            api.Dispose()
        End If
        MyBase.Dispose(disposing)
    End Sub

End Class
