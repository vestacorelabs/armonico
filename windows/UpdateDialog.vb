Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' "Install Armonico 1.1 now?" in the look of the rest of the app: the light blue page, one
' white card with its small blue title, Heebo, gold for "do this", sizes through Px(),
' mirrored for Hebrew. Shows the start of the release text, and a link to the full page.
' (The same frame as BrandDialog in LanDialogs.vb; it can inherit from it once both are in.)
Public Class UpdateDialog
    Inherits Form

    Private ReadOnly card As New CardPanel()
    Private ReadOnly releaseUrl As String

    ' the light or dark palette, and a dark title bar in dark mode (BrandTheme.vb)
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)
        MyBase.OnLoad(e)
    End Sub

    ' busyNote: what the update stops (a song, the alarm, a lesson), or ""
    Public Sub New(info As UpdateInfo, Optional busyNote As String = "")
        releaseUrl = info.ReleaseUrl
        Dim title = T("upd_dialog_title", info.LatestVersion)
        Text = "Armonico"          ' the title is the card's own; the frame says whose window it is
        card.Title = title
        card.Rtl = Lang.Hebrew
        card.Flat = True             ' the dialogs' one look: the window is the card
        card.TitleSize = 15.0F
        FormBorderStyle = FormBorderStyle.FixedDialog
        MaximizeBox = False
        MinimizeBox = False
        ShowInTaskbar = False
        StartPosition = FormStartPosition.CenterParent
        AutoScaleMode = AutoScaleMode.None
        BackColor = CardFill
        Font = UiFont(10.5F)
        Icon = Brand.LoadIcon()
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        ClientSize = New Size(Px(560), Px(380))
        card.SetBounds(0, 0, ClientSize.Width, ClientSize.Height)
        Controls.Add(card)

        Dim w = card.Width, h = card.Height
        Dim question = NewLabel(UiFont(11.0F), Ink)
        question.Text = T("upd_confirm", info.LatestVersion) & If(busyNote = "", "", " " & busyNote)
        ' as tall as the question measures (with what the update stops), the notes start under it
        Dim qh = Math.Max(Px(50), TextHeight(question.Text, question.Font, w - Px(60)) + Px(6))
        If qh > Px(50) Then
            ClientSize = New Size(ClientSize.Width, ClientSize.Height + qh - Px(50))
            card.SetBounds(0, 0, ClientSize.Width, ClientSize.Height)
            w = card.Width : h = card.Height
        End If
        Place(question, Px(30), Px(50), w - Px(60), qh)

        ' The release text is written in English on GitHub, so it keeps its own direction.
        ' "## " lines are drawn as bold headings in Ink, the rest in InkSoft, "- " lines with a bullet.
        Dim parsed = NoteLines(info.ReleaseNotes, 700)
        Dim notes As New Panel With {.BackColor = CardFill, .RightToLeft = RightToLeft.No}
        AddHandler notes.Paint,
            Sub(sender As Object, e As PaintEventArgs)
                Dim y = 0
                Using fb = UiFont(9.5F, FontStyle.Bold), fr = UiFont(9.5F)
                    For Each ln In parsed
                        Dim f = If(ln.Heading, fb, fr)
                        Dim flags = TextFormatFlags.WordBreak Or TextFormatFlags.NoPrefix Or TextFormatFlags.Left
                        Dim sz = TextRenderer.MeasureText(e.Graphics, ln.Text, f, New Size(notes.Width, Integer.MaxValue), flags)
                        If y + sz.Height > notes.Height Then Exit For
                        TextRenderer.DrawText(e.Graphics, ln.Text, f, New Rectangle(0, y, notes.Width, sz.Height), If(ln.Heading, Ink, InkSoft), flags)
                        y += sz.Height + If(ln.Heading, Px(2), 0)
                    Next
                End Using
            End Sub
        Place(notes, Px(30), Px(54) + qh, w - Px(60), h - Px(54) - qh - Px(118))

        Dim more As New LinkLabel With {.AutoSize = False, .BackColor = CardFill, .Font = UiFont(9.5F),
                                        .LinkColor = LinkInk, .ActiveLinkColor = Ink, .VisitedLinkColor = LinkInk, .LinkBehavior = LinkBehavior.HoverUnderline, .Text = T("upd_whats_new"),
                                        .Visible = releaseUrl.StartsWith("https://github.com/", StringComparison.OrdinalIgnoreCase)}
        AddHandler more.LinkClicked, Sub(s, e) OpenReleasePage()
        Place(more, Px(30), h - Px(108), w - Px(60), Px(26))

        Dim ok As New BrandButton() With {.Kind = BrandButton.Kinds.Gold, .Text = T("upd_install_btn"), .DialogResult = DialogResult.OK}
        Dim later As New BrandButton() With {.Kind = BrandButton.Kinds.Plain, .Text = T("upd_later"), .DialogResult = DialogResult.Cancel}
        Place(ok, w - Px(30) - Px(150), h - Px(70), Px(150), Px(40))
        Place(later, w - Px(30) - Px(150) - Px(12) - Px(120), h - Px(70), Px(120), Px(40))
        more.TabStop = False
        AcceptButton = ok
        CancelButton = later
        ActiveControl = ok              ' Enter installs, Esc is "Later"
    End Sub

    ' x from the card's left edge in English; from its right edge in Hebrew.
    Private Sub Place(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        If c.Parent Is Nothing Then card.Controls.Add(c)
        c.SetBounds(If(Lang.Hebrew, card.Width - x - w, x), y, w, h)
    End Sub

    Private Shared Function NewLabel(f As Font, color As Color) As Label
        Return New FitLabel() With {.AutoSize = False, .BackColor = CardFill, .ForeColor = color, .Font = f,
                                 .UseMnemonic = False, .TextAlign = ContentAlignment.TopLeft}
    End Function

    ' Markdown as written on GitHub, read as plain text: headings and list marks dropped.
    Private Shared Function NoteLines(md As String, max As Integer) As List(Of (Text As String, Heading As Boolean))
        Dim result As New List(Of (Text As String, Heading As Boolean))
        Dim total = 0
        For Each raw In If(md, "").Replace(vbCr, "").Split(ChrW(10))
            Dim t = raw.Trim().Replace("**", "")
            If t = "" Then Continue For
            Dim heading = t.StartsWith("#")
            If heading Then
                t = t.TrimStart("#"c).Trim()
            ElseIf t.StartsWith("- ") OrElse t.StartsWith("* ") Then
                t = "• " & t.Substring(2)
            End If
            If total + t.Length > max Then
                result.Add((t.Substring(0, Math.Max(0, max - total)).TrimEnd() & "…", heading))
                Exit For
            End If
            total += t.Length
            result.Add((t, heading))
        Next
        Return result
    End Function

    Private Sub OpenReleasePage()
        Try
            Process.Start(New ProcessStartInfo(releaseUrl) With {.UseShellExecute = True})?.Dispose()
        Catch
        End Try
    End Sub

End Class
