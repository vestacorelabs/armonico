Imports System.IO
Imports System.Threading
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' What lets the Telegram bot show the actions of each shortcut in /seqlist
' without knowing anything about how they are kept.
Public Interface IShortcutActionInfo
    ' "" when the shortcut has no actions and does not go to Home Assistant
    Function ShortcutActionSummary(name As String) As String
End Interface

' Running a shortcut by its name, without the piano: Telegram's /run and the
' "run" action of piano/shortcut/cmd. Returns the answer for the chat or the reply topic.
Public Interface IShortcutRunner
    Function RunShortcutByName(name As String, source As String) As String
End Interface

' Shortcut actions in the main window: the Actions button of each shortcut,
' the editor, running the list when a shortcut fires, the switch in Settings
' for "Run a command", and what the actions may ask of the app (IActionHost).
' MainForm.vb only calls into here from a few marked lines ("' >>> actions").
Partial Public Class MainForm
    Implements IActionHost, IShortcutActionInfo, IShortcutRunner

    Public Shared ReadOnly ActionsFile As String = Path.Combine(AppPaths.DataDir, "shortcut-actions.json")
    Private Const AllowCmdSetting As String = "actions_allow_cmd"

    Private ReadOnly actionStore As New ShortcutActionStore(ActionsFile)
    Private actionRunner As ActionRunner
    Private allowCmdFlag As Integer           ' 1 = allowed; read by actions on other threads
    Private actionsLoading As Boolean

    ' Settings > Shortcut actions
    Private ReadOnly cardActions As New CardPanel()
    Private WithEvents chkAllowCmd As New BrandCheck()
    Private ReadOnly lblCmdWarn As New FitLabel()

    ' ---------- called from MainForm.vb ----------

    Private Sub ActionsBuildUi()
        actionRunner = New ActionRunner(Me)
        AddHandler actionStore.Problem, Sub(text) ActLog(text, True)
        cardActions.Controls.AddRange({chkAllowCmd, lblCmdWarn})
        pages(5).Controls.Add(cardActions)
        ' the new card sits under the others; on a small window the page scrolls to it
        pages(5).AutoScroll = True
        chkAllowCmd.BackColor = CardFill : chkAllowCmd.ForeColor = Ink
        lblCmdWarn.BackColor = CardFill
        PaintCmdWarn()
        AddHandler chkAllowCmd.CheckedChanged, Sub() PaintCmdWarn()
    End Sub

    Private Sub ActionsApplyTexts()
        cardActions.Rtl = Lang.Hebrew
        cardActions.Title = T("act_set_title")
        chkAllowCmd.Text = T("act_set_allowcmd")
        lblCmdWarn.Text = T("act_set_warn")
        lblCmdWarn.TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        scList.ButtonText = T("act_button")
        scList.HomeText = T("act_home")
        scList.NothingText = T("act_nothing")
    End Sub

    ' top: just under the last card of the Settings page
    Private Sub ActionsLayout(x As Integer, top As Integer, width As Integer)
        PutPx(cardActions, x, top, width, Brand.Px(150))
        Dim lx = Brand.Px(30)
        PutPx(chkAllowCmd, lx, Brand.Px(50), width - lx * 2, Brand.Px(30))
        PutPx(lblCmdWarn, lx + Brand.Px(22), Brand.Px(82), width - lx * 2 - Brand.Px(22), Brand.Px(48))
    End Sub

    Private Sub ActionsLoad()
        actionsLoading = True
        chkAllowCmd.Checked = Setting(AllowCmdSetting) = "1"
        actionsLoading = False
        Volatile.Write(allowCmdFlag, If(chkAllowCmd.Checked, 1, 0))
        actionStore.ReloadIfChanged()
    End Sub

    ' Runs the shortcut's actions and says whether Home Assistant should hear about it too
    Private Function ActionsOnFired(name As String, keys As String) As Boolean
        Dim s = actionStore.GetSet(name)
        If s.Actions.Count > 0 Then actionRunner.RunShortcut(name, keys, s.Actions)
        Return s.Mqtt
    End Function

    ' The icons and words under each shortcut in the list
    Private Sub ActionsDecorateList()
        scList.Details.Clear()
        For Each row In scList.Rows
            Dim s = actionStore.GetSet(row.Key)
            scList.Details(row.Key) = New ShortcutListView.Detail With {
                .Items = s.Actions.Select(Function(a) Tuple.Create(a.Kind, a.Summary())).ToList(), .Mqtt = s.Mqtt}
        Next
    End Sub

    ' ---------- the list and the editor ----------

    Private Sub scList_ActionsClicked(key As String) Handles scList.ActionsClicked
        OpenActionsEditor(key)
    End Sub

    Private Sub OpenActionsEditor(name As String)
        Dim info = shortcuts.List().FirstOrDefault(Function(s) s.Name = name)
        If info Is Nothing Then Return
        Dim songNames = homeSongs.Songs.Select(Function(s) s.Name).ToList()
        Using ed As New ActionsEditor(name, info.Keys, actionStore.GetSet(name), songNames, ActAllowCommands, actionRunner, AddressOf ActionsRename)
            Dim ok = ed.ShowDialog(Me) = DialogResult.OK
            If ok Then
                Dim problem = actionStore.SetActions(ed.ShortcutName, ed.Result, ActionOrigin.LocalUi)
                If problem <> "" Then lblScInfo.Text = Plain(problem)
            End If
            RefreshShortcutList()
            scList.SelectedKey = ed.ShortcutName
            scList.Invalidate()
        End Using
    End Sub

    ' A new name for a shortcut: shortcuts.conf gets the same keys under the new
    ' name, and its actions move with it. Returns "" or the reason it did not work.
    Private Function ActionsRename(oldName As String, newName As String) As String
        Dim all = shortcuts.List()
        Dim info = all.FirstOrDefault(Function(s) s.Name = oldName)
        If info Is Nothing Then Return Plain(T("sc_m_no_such", oldName))
        If all.Any(Function(s) s.Name = newName) Then Return T("act_e_name_taken", newName)
        ' the actions move first, so the Deleted event below finds nothing left to forget
        actionStore.Rename(oldName, newName)
        shortcuts.Delete(oldName)
        Dim r = shortcuts.Add(newName, info.Keys)
        If Not r.Success Then
            shortcuts.Add(oldName, info.Keys)
            actionStore.Rename(newName, oldName)
            Return r.Message
        End If
        If lastShortcut = oldName Then lastShortcut = newName
        Return ""
    End Function

    ' A shortcut deleted anywhere (the window, Telegram) takes its actions with it
    Private Sub shortcuts_Deleted(name As String) Handles shortcuts.Deleted
        actionStore.Remove(name)
    End Sub

    ' ---------- Settings: "Run a command" ----------

    Private Sub chkAllowCmd_CheckedChanged(sender As Object, e As EventArgs) Handles chkAllowCmd.CheckedChanged
        If actionsLoading OrElse building Then Return
        If chkAllowCmd.Checked AndAlso
           BrandMessage.Show(Me, T("act_set_confirm"), "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2, destructive:=True) <> DialogResult.Yes Then
            actionsLoading = True : chkAllowCmd.Checked = False : actionsLoading = False
            Return
        End If
        Volatile.Write(allowCmdFlag, If(chkAllowCmd.Checked, 1, 0))
        settings(AllowCmdSetting) = If(chkAllowCmd.Checked, "1", "0")
        SaveSettings()
        AddFeed(T("ev_saved"))
    End Sub

    ' ---------- running a shortcut by name (Telegram /run, MQTT) ----------

    ' Called from the bot's thread; the work happens on the window's thread
    Public Function RunShortcutByName(name As String, source As String) As String Implements IShortcutRunner.RunShortcutByName
        Return OnUi(Function() RunShortcutNow(name, source))
    End Function

    Private Function RunShortcutNow(name As String, source As String) As String
        Dim id = If(name, "").Trim().Replace(" ", "_")
        Dim all = shortcuts.List()
        Dim info = If(all.FirstOrDefault(Function(x) x.Name = id), all.FirstOrDefault(Function(x) x.Name.Equals(id, StringComparison.OrdinalIgnoreCase)))
        If info Is Nothing Then Return Lang.ForChat(T("sc_m_no_such", id))
        lastShortcut = info.Name
        AddFeed(T("act_ev_remote", info.Name, SourceText(source)), True)
        Dim s = actionStore.GetSet(info.Name)
        ' the same as playing it: Home Assistant hears it (unless switched off) and the actions run
        If s.Mqtt Then mqtt.PublishShortcut(info.Name)
        actionRunner.RunShortcut(info.Name, info.Keys, s.Actions, remote:=True)
        If s.IsDefault Then Return Lang.ForChat(T("act_r_sent_ha", info.Name))
        If s.Actions.Count = 0 AndAlso Not s.Mqtt Then Return Lang.ForChat(T("act_r_nothing", info.Name))
        Dim reply = T("act_r_ran", info.Name)
        Dim skipped = s.Actions.Where(Function(a) a.Kind = ActionKind.RunCommand).Count()
        If skipped > 0 Then reply &= vbLf & T("act_r_cmd_skipped")
        Return Lang.ForChat(reply)
    End Function

    ' "run|chat_id|name" on piano/shortcut/cmd. MqttLink raises one ShortcutCommand event;
    ' MainForm.Integrations (mqtt_ShortcutCommand) sends "run" here and keeps the other actions.
    Private Sub ActionsShortcutRun(chatId As String, args As String)
        Post(Sub()
                        Dim answer = If(args = "", Lang.ForChat(T("act_r_need_name")), RunShortcutNow(args, "MQTT"))
                        mqtt.PublishRaw(Topics.Root & "/shortcut/reply", chatId & "|" & answer, False)
                    End Sub)
    End Sub

    ' ---------- notes from the screen are never shortcuts ----------
    ' Screen and computer keys never reach the shortcut matcher or the learner;
    ' only the keyboard's MIDI input does. A keyboard that echoes what it receives
    ' (MIDI thru) would send a screen note straight back, so a note the screen just
    ' sent is not taken as played by hand.
    Private ReadOnly screenSentAt As New Dictionary(Of Integer, DateTime)

    Private Sub ActionsNoteFromScreen(note As Integer)
        screenSentAt(note) = DateTime.UtcNow
    End Sub

    Private Function ActionsIsScreenEcho(note As Integer) As Boolean
        Dim sent As DateTime
        If Not screenSentAt.TryGetValue(note, sent) Then Return False
        screenSentAt.Remove(note)
        Return (DateTime.UtcNow - sent).TotalMilliseconds < 300
    End Function

    ' ---------- IShortcutActionInfo (called from the bot's thread) ----------

    Public Function ShortcutActionSummary(name As String) As String Implements IShortcutActionInfo.ShortcutActionSummary
        Dim s = actionStore.GetSet(name)
        Dim parts = s.Actions.Select(Function(a) a.Summary()).ToList()
        If s.Mqtt Then parts.Add(T("act_home"))
        Return String.Join(" + ", parts)
    End Function

    ' ---------- IActionHost: what the actions may ask for ----------
    ' Actions run on background threads; OnUi moves each call to the window's thread.

    Private Function ActPlaySong(song As String) As String Implements IActionHost.ActPlaySong
        Return OnUi(Function()
                        Select Case PlayRequest(song, "Shortcut", False)
                            Case PlayResult.Started : Return ""
                            Case PlayResult.NotConnected : Return T("ev_noboard")
                            Case PlayResult.AlarmRinging : Return T("act_e_alarm")
                            Case PlayResult.AlreadyPlaying, PlayResult.LessonRunning : Return T("act_e_lesson_busy")
                            Case PlayResult.Failed : Return T("ev_cantplay", song)
                            Case Else : Return T("ev_notfound", song)
                        End Select
                    End Function)
    End Function

    Private Sub ActStopPlayback() Implements IActionHost.ActStopPlayback
        OnUi(Function()
                 StopPlayback("Shortcut")
                 Return True
             End Function)
    End Sub

    Private Function ActStartLesson(song As String, openWindow As Boolean) As String Implements IActionHost.ActStartLesson
        Return OnUi(Function()
                        If lessons.State <> LessonEngineState.Running Then Return LessonsNotReadyText()
                        Dim name = If(song = "", todaysSong, song)
                        If name <> "" AndAlso Not lessons.LessonActive Then lessons.SendCommand("lesson", "", name)
                        If openWindow OrElse name = "" Then LessonsOpen(False)
                        Return ""
                    End Function)
    End Function

    Private Function ActOpenLessons(inBrowser As Boolean) As String Implements IActionHost.ActOpenLessons
        Return OnUi(Function()
                        If lessons.State <> LessonEngineState.Running Then Return LessonsNotReadyText()
                        LessonsOpen(inBrowser)
                        Return ""
                    End Function)
    End Function

    Private Async Function ActSendTelegramAsync(text As String) As Task(Of String) Implements IActionHost.ActSendTelegramAsync
        Dim ts = OnUi(Function() TelegramSettings.LoadFrom(settings))
        If ts.AllowedChats.Count > 0 AndAlso OnUi(Function() RepliesThroughHa()) Then
            ' Home Assistant runs the bot: the message goes through it, as SendNotice does
            OnUi(Function()
                     For Each chat In ts.AllowedChats
                         Reply(chat.ToString(), If(text = "", "🎹", Lang.ForChat(text)))
                     Next
                     Return True
                 End Function)
            Return ""
        End If
        If Not ts.Enabled OrElse ts.Token = "" Then Return T("act_e_tg_off")
        If ts.AllowedChats.Count = 0 Then Return T("act_e_tg_nochats")
        Dim sent = 0
        For Each chat In ts.AllowedChats
            If Await bot.SendMessageAsync(chat, If(text = "", "🎹", Lang.ForChat(text))).ConfigureAwait(False) Then sent += 1
        Next
        Return If(sent > 0, "", T("act_e_tg_failed"))
    End Function

    Private Function ActPublishMqtt(topic As String, payload As String, retain As Boolean) As String Implements IActionHost.ActPublishMqtt
        If Not mqtt.IsConnected Then Return T("act_e_mqtt_off")
        mqtt.PublishRaw(topic, payload, retain)
        Return ""
    End Function

    Private Sub ActNotify(title As String, text As String) Implements IActionHost.ActNotify
        OnUi(Function()
                 ShowNotice("action", title, text)
                 Return True
             End Function)
    End Sub

    Private ReadOnly Property ActAllowCommands As Boolean Implements IActionHost.ActAllowCommands
        Get
            Return Volatile.Read(allowCmdFlag) = 1
        End Get
    End Property

    Private Sub ActLog(text As String, isError As Boolean) Implements IActionHost.ActLog
        ActionLog.Write(text, isError)
        If Not isError OrElse IsDisposed OrElse Not IsHandleCreated Then Return
        Try
            Post(Sub() AddFeed("⚠ " & text, True))
        Catch
        End Try
    End Sub

    ' The warning is plain text while commands are off, and red only once they are allowed
    Private Sub PaintCmdWarn()
        lblCmdWarn.ForeColor = If(chkAllowCmd.Checked, ProblemInk, InkSoft)
    End Sub

End Class
