Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' Phones and tablets (see LanAccess.vb): the switch and its button in Settings > General,
' and the status screen's stop button. The switch is off unless the user turned it on;
' the setting is "lan_access" in armonico.ini.
Partial Public Class MainForm

    Private WithEvents chkLan As New BrandCheck()
    Private ReadOnly btnLan As New BrandButton() With {.Kind = BrandButton.Kinds.Plain}

    ' Before LessonsStart: the door opens the way it was left.
    Private Sub LanLoad()
        chkLan.BackColor = CardFill
        chkLan.ForeColor = Ink
        AddHandler btnLan.Click, Sub() LanAccessDialog.ShowFor(lessons, Me)
        Dim wanted = Setting("lan_access") = "1"
        building = True
        chkLan.Checked = wanted
        building = False
        If wanted Then lessons.SetLanAccess(True)
        btnLan.Enabled = wanted
    End Sub

    Private Sub LanApplyTexts()
        lblLan.Text = T("lan_switch") : chkLan.Text = ""
        btnLan.Text = T("lan_show")
    End Sub

    Private Sub chkLan_CheckedChanged(sender As Object, e As EventArgs) Handles chkLan.CheckedChanged
        If building Then Return
        Dim wanted = chkLan.Checked
        ' Windows asks about the firewall the first time; it is explained before it appears
        If wanted AndAlso Setting("lan_fw_told") <> "1" Then
            If Not LanNetwork.ExplainFirewall(Me) Then
                building = True : chkLan.Checked = False : building = False
                Return
            End If
            settings("lan_fw_told") = "1"
        End If
        chkLan.Enabled = False
        ApplyLanAsync(wanted)
    End Sub

    Private Async Sub ApplyLanAsync(wanted As Boolean)
        Dim ok As Boolean
        Try
            ok = Await Task.Run(Function() lessons.SetLanAccess(wanted))
        Catch
            ok = False
        End Try
        chkLan.Enabled = True                 ' back on the window's thread (Await resumes here)
        If Not ok Then
            building = True : chkLan.Checked = Not wanted : building = False
            AddFeed(T("lan_failed"))
        Else
            settings("lan_access") = If(wanted, "1", "0")
            SaveSettings()
            If wanted Then LanAccessDialog.ShowFor(lessons, Me)
        End If
        btnLan.Enabled = chkLan.Checked
    End Sub

    ' The status screen's stop button stops the alarm or the song, like piano/stop on Linux.
    Private Sub lessons_StopRequested(reason As String) Handles lessons.StopRequested
        Post(Sub() StopPlayback(reason))
    End Sub

End Class
