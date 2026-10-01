Imports System.Drawing.Drawing2D
Imports ArmonicoWin.Brand

' The frame both setup wizards share, in the look of the main window: the navy rail with the
' logo and the steps, one white card for the current step, Back / Next / Cancel under it.
' Every size goes through Px(), and in Hebrew everything is mirrored (rail on the right, text
' from the right, Next on the left), the same way MainForm lays out its pages.

Public Class WizardStep
    Public Property Title As String = ""
    Public Property Hint As String = ""
    Public Property RailText As String = ""
    Public ReadOnly Property Content As New Panel With {.BackColor = CardFill}
    Public Property NextText As String = ""            ' "" = the usual Next
    Public Property OnEnter As Action
    ' Runs when Next is pressed; False keeps the wizard on this step.
    Public Property OnNext As Func(Of Task(Of Boolean))
    Public Property CanGoBack As Boolean = True
End Class

Public Class WizardForm
    Inherits Form

    ' design size of the window and of a step's content area (before Px)
    Public Const DesignW As Integer = 920
    Public Const DesignH As Integer = 640
    Public Const RailW As Integer = 230
    Public Const ContentW As Integer = 598
    Public Const ContentH As Integer = 424

    ' The height of a block of steps in design units (the wizard's Place scales them), so what comes
    ' after the steps sits right under them as they wrap, not at a fixed place with a gap above it
    Protected Shared Function StepsHeight(text As String) As Integer
        Using f = UiFont(10.5F)
            Dim h = TextRenderer.MeasureText(text, f, New Size(Px(ContentW), 4000), TextFormatFlags.WordBreak).Height
            Return Math.Min(250, CInt(h / Math.Max(0.5F, Brand.Scale)) + 12)
        End Using
    End Function

    Protected ReadOnly Steps As New List(Of WizardStep)
    Protected ReadOnly rail As New WizardRail()
    Protected ReadOnly card As New CardPanel()
    Protected WithEvents btnNext As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Protected WithEvents btnBack As New BrandButton()
    Protected WithEvents btnCancel As New BrandButton()
    ' A short message in the button row (a missing field, a refused token), instead of a
    ' grey message box.
    Protected ReadOnly note As New FitLabel With {.AutoSize = False, .UseMnemonic = False, .BackColor = Page, .ForeColor = Ink,
                                               .TextAlign = ContentAlignment.MiddleLeft, .Visible = False}
    Private current As Integer = -1
    Private busy As Boolean

    Public ReadOnly Property CurrentIndex As Integer
        Get
            Return current
        End Get
    End Property

    Public Sub New()
        Brand.LoadFonts()
        AutoScaleMode = AutoScaleMode.None
        FormBorderStyle = FormBorderStyle.FixedDialog
        MaximizeBox = False
        MinimizeBox = False
        StartPosition = FormStartPosition.CenterParent
        ShowInTaskbar = False
        BackColor = Page
        DoubleBuffered = True
        Icon = Brand.LoadIcon()
        Font = UiFont(10.5F)
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        rail.Rtl = Lang.Hebrew
        rail.Logo = Brand.LoadImage("icon-light.png")
        rail.LogoDark = Brand.LoadImage("icon-dark.png")
        card.Rtl = Lang.Hebrew
        Controls.AddRange({rail, card, btnNext, btnBack, btnCancel, note})
        btnBack.Text = Lang.T("wz_back")
        btnCancel.Text = Lang.T("wz_cancel")
        ClientSize = New Size(Px(DesignW), Px(DesignH))
    End Sub

    ' Called by the wizard after it filled Steps.
    Protected Sub Begin()
        rail.Steps.Clear()
        For Each s In Steps
            rail.Steps.Add(If(s.RailText <> "", s.RailText, s.Title))
            s.Content.Visible = False
            card.Controls.Add(s.Content)
            ScaleFontsIn(s.Content)
        Next
        DoLayoutWizard()
    End Sub

    ' The first step is entered once the window exists, so its OnEnter may use BeginInvoke.
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)                      ' light or dark palette (BrandTheme.vb)
        MyBase.OnLoad(e)
        If current < 0 Then ShowStep(0)
    End Sub

    Private Sub DoLayoutWizard()
        Dim w = Px(DesignW), h = Px(DesignH)
        PlaceIn(Me, rail, 0, 0, Px(RailW), h)
        Dim cardX = Px(RailW + 16), cardW = Px(DesignW - RailW - 32)
        PlaceIn(Me, card, cardX, Px(16), cardW, Px(DesignH - 16 - 76))
        For Each s In Steps
            PlaceIn(card, s.Content, Px(30), Px(96), Px(ContentW), Px(ContentH))
        Next
        Dim by = h - Px(60)
        PlaceIn(Me, btnNext, cardX + cardW - Px(10) - Px(170), by, Px(170), Px(42))
        PlaceIn(Me, btnBack, cardX + cardW - Px(10) - Px(170) - Px(12) - Px(130), by, Px(130), Px(42))
        PlaceIn(Me, btnCancel, cardX + Px(10), by, Px(130), Px(42))
        Dim noteX = cardX + Px(10) + Px(130) + Px(12)
        PlaceIn(Me, note, noteX, by - Px(6), cardX + cardW - Px(10) - Px(170) - Px(12) - Px(130) - Px(12) - noteX, Px(54))
        note.Font = UiFont(9.5F, semi:=True)
    End Sub

    ' x from the left in English, from the right in Hebrew
    Protected Shared Sub PlaceIn(parent As Control, c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        Dim pw = parent.ClientSize.Width
        c.SetBounds(If(Lang.Hebrew, pw - x - w, x), y, w, h)
    End Sub

    ' A control inside a step's content, in design units (Px is applied here).
    Protected Shared Sub Place(c As Control, x As Double, y As Double, w As Double, h As Double)
        Dim pw = Px(ContentW)
        Dim px1 = Px(x), pwid = Px(w)
        c.SetBounds(If(Lang.Hebrew, pw - px1 - pwid, px1), Px(y), pwid, Px(h))
    End Sub

    Private Shared Sub ScaleFontsIn(parent As Control)
        For Each c As Control In parent.Controls
            If TypeOf c Is PaintedControl OrElse TypeOf c Is BrandButton Then Continue For
            If TypeOf c Is Panel Then
                ScaleFontsIn(c)
                Continue For
            End If
            If c.Tag Is Nothing Then c.Font = UiFont(10.5F)
        Next
    End Sub

    Protected Sub ShowStep(index As Integer)
        If index < 0 OrElse index >= Steps.Count Then Return
        If current >= 0 Then Steps(current).Content.Visible = False
        current = index
        ShowNote("")
        Dim s = Steps(index)
        card.Title = s.Title
        card.TitleSize = 15.0F          ' a step's question is a heading
        card.Hint = s.Hint
        s.Content.Visible = True
        rail.Current = index
        rail.Invalidate()
        card.Invalidate()
        s.OnEnter?.Invoke()
        UpdateButtons()
    End Sub

    Protected Sub UpdateButtons()
        If current < 0 Then Return
        Dim s = Steps(current)
        btnNext.Text = If(s.NextText <> "", s.NextText, Lang.T("wz_next"))
        btnNext.Enabled = Not busy
        btnBack.Enabled = Not busy AndAlso current > 0 AndAlso s.CanGoBack
        btnBack.Visible = current > 0
        btnCancel.Enabled = True
        btnNext.Invalidate() : btnBack.Invalidate()
    End Sub

    Protected Property IsBusy As Boolean
        Get
            Return busy
        End Get
        Set(value As Boolean)
            busy = value
            UseWaitCursor = value
            UpdateButtons()
        End Set
    End Property

    ' Next on the last step closes the wizard with OK.
    Private Async Sub btnNext_Click(sender As Object, e As EventArgs) Handles btnNext.Click
        If busy OrElse current < 0 Then Return
        Dim s = Steps(current)
        If s.OnNext IsNot Nothing Then
            IsBusy = True
            Dim ok As Boolean
            Try
                ok = Await s.OnNext.Invoke()
            Catch ex As Exception
                ok = False
                ShowNote(ex.Message, True)
            Finally
                IsBusy = False
            End Try
            If Not ok OrElse IsDisposed Then Return
        End If
        If current = Steps.Count - 1 Then
            DialogResult = DialogResult.OK
            Close()
        Else
            ShowStep(current + 1)
        End If
    End Sub

    ' For tests and screenshots: what pressing Next does.
    Friend Sub PressNext()
        btnNext.PerformClick()
    End Sub

    Private Sub btnBack_Click(sender As Object, e As EventArgs) Handles btnBack.Click
        If Not busy Then ShowStep(current - 1)
    End Sub

    Protected Overridable Sub btnCancel_Click(sender As Object, e As EventArgs) Handles btnCancel.Click
        DialogResult = DialogResult.Cancel
        Close()
    End Sub

    ' The message in the button row; "" hides it. A problem is shown in red, a hint in blue.
    Public Sub ShowNote(text As String, Optional problem As Boolean = False)
        note.Text = text
        note.ForeColor = If(problem, ProblemInk, LinkInk)
        note.RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        note.Visible = text <> ""
    End Sub

    Public ReadOnly Property NoteText As String
        Get
            Return If(note.Visible, note.Text, "")
        End Get
    End Property

    ' ---- small builders for the steps ----

    ' A text block (wraps, mirrors in Hebrew).
    Protected Shared Function AddText(parent As Control, text As String, x As Double, y As Double, w As Double, h As Double,
                                      Optional soft As Boolean = False, Optional bold As Boolean = False) As Label
        Dim l As New FitLabel With {.Text = text.Replace("\n", vbLf), .AutoSize = False, .BackColor = CardFill, .ForeColor = If(soft, InkSoft, Ink),
                                 .UseMnemonic = False, .TextAlign = ContentAlignment.TopLeft}
        If bold Then
            l.Font = UiFont(10.5F, FontStyle.Bold)
            l.Tag = "keep"
        End If
        parent.Controls.Add(l)
        Place(l, x, y, w, h)
        Return l
    End Function

    Protected Shared Function AddBox(parent As Control, x As Double, y As Double, w As Double, Optional secret As Boolean = False) As TextBox
        Dim t As New BrandInput With {.UseSystemPasswordChar = secret}
        parent.Controls.Add(t)
        Place(t, x, y, w, 30)
        Return t
    End Function

    Protected Shared Function AddButton(parent As Control, text As String, x As Double, y As Double, w As Double,
                                        Optional kind As BrandButton.Kinds = BrandButton.Kinds.Plain) As BrandButton
        Dim b As New BrandButton With {.Text = text, .Kind = kind}
        parent.Controls.Add(b)
        Place(b, x, y, w, 38)
        Return b
    End Function

    Protected Shared Function AddCheck(parent As Control, text As String, x As Double, y As Double, w As Double, Optional checkedNow As Boolean = True) As CheckBox
        Dim c As New BrandCheck With {.Text = text, .Checked = checkedNow, .BackColor = CardFill, .ForeColor = Ink}
        parent.Controls.Add(c)
        Place(c, x, y, w, 30)
        Return c
    End Function

    Protected Shared Function AddRadio(parent As Control, text As String, x As Double, y As Double, w As Double, Optional checkedNow As Boolean = False) As RadioButton
        Dim r As New BrandRadio With {.Text = text, .Checked = checkedNow, .BackColor = CardFill, .ForeColor = Ink}
        parent.Controls.Add(r)
        Place(r, x, y, w, 30)
        Return r
    End Function

    ' Opens a web page in the default browser.
    Protected Shared Sub OpenUrl(url As String)
        Try
            Process.Start(New ProcessStartInfo(url) With {.UseShellExecute = True})
        Catch
        End Try
    End Sub

End Class

' ---------------------------------------------------------------------------
' The navy rail of a wizard: the logo, then the steps with a number in a ring
' (gold with a check when done, white for the current one).
Public Class WizardRail
    Inherits PaintedControl

    Public Property Logo As Image
    Public Property LogoDark As Image
    Public ReadOnly Steps As New List(Of String)
    Public Property Current As Integer

    ' The lesson screen's look: the page color, the icon and name as in the header, the steps as
    ' numbered circles (the current one filled with --acc, done ones with a check, the rest a line)
    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(Page)
        Using p As New Pen(Line) : g.DrawLine(p, If(Rtl, 0, Width - 1), 0, If(Rtl, 0, Width - 1), Height) : End Using
        Dim y = Px(26)
        Dim icon = If(Brand.Dark AndAlso LogoDark IsNot Nothing, LogoDark, Logo)
        If icon IsNot Nothing Then
            g.InterpolationMode = InterpolationMode.HighQualityBicubic
            g.DrawImage(icon, M(New Rectangle(Px(24), y, Px(34), Px(34))))
        End If
        Using fname = UiFont(13, FontStyle.Bold)
            Txt(g, "Armonico", fname, Ink, New Rectangle(Px(66), y, Width - Px(78), Px(34)))
        End Using
        y += Px(34) + Px(34)
        Dim rowH = Px(50)
        Using f = UiFont(10.5F), fb = UiFont(10.5F, FontStyle.Bold), fn = UiFont(9.5F, FontStyle.Bold)
            For i = 0 To Steps.Count - 1
                Dim ring = M(New Rectangle(Px(24), y + (rowH - Px(28)) \ 2, Px(28), Px(28)))
                If i < Current Then
                    Using p As New Pen(Choice, Px(2)) : g.DrawEllipse(p, ring) : End Using
                    Using p As New Pen(Choice, Px(2.2)) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round, .LineJoin = LineJoin.Round}
                        g.DrawLines(p, {New PointF(ring.X + ring.Width * 0.28F, ring.Y + ring.Height * 0.52F),
                                        New PointF(ring.X + ring.Width * 0.44F, ring.Y + ring.Height * 0.68F),
                                        New PointF(ring.X + ring.Width * 0.73F, ring.Y + ring.Height * 0.34F)})
                    End Using
                ElseIf i = Current Then
                    Using b As New SolidBrush(Choice) : g.FillEllipse(b, ring) : End Using
                    DrawLabel(g, (i + 1).ToString(), fn, OnBlue, ring, center:=True)
                Else
                    Using p As New Pen(Line, Px(2)) : g.DrawEllipse(p, ring) : End Using
                    DrawLabel(g, (i + 1).ToString(), fn, InkSoft, ring, center:=True)
                End If
                If i < Steps.Count - 1 Then
                    Using p As New Pen(Line, Px(2))
                        Dim cx = ring.X + ring.Width \ 2
                        g.DrawLine(p, cx, ring.Bottom + Px(3), cx, ring.Bottom + rowH - Px(28) - Px(3))
                    End Using
                End If
                Txt(g, Steps(i), If(i = Current, fb, f), If(i = Current, Ink, InkSoft), New Rectangle(Px(64), y, Width - Px(76), rowH))
                y += rowH
            Next
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The running log of a wizard step: one line per result, with a colored dot
' (green done, gold warning, red failed, blue information). Wraps long lines,
' and keeps the newest line in view.
Public Class WizardLog
    Inherits PaintedControl

    Private ReadOnly lines As New List(Of Tuple(Of HaLine, String))
    Private scroll As Integer

    Public Sub Add(kind As HaLine, text As String)
        If InvokeRequired Then
            BeginInvoke(Sub() Add(kind, text))
            Return
        End If
        lines.Add(Tuple.Create(kind, text))
        scroll = Integer.MaxValue
        Invalidate()
    End Sub

    Public Sub Clear()
        lines.Clear()
        scroll = 0
        Invalidate()
    End Sub

    Public ReadOnly Property Count As Integer
        Get
            Return lines.Count
        End Get
    End Property

    Public Function AllText() As String
        Return String.Join(Environment.NewLine, lines.Select(Function(l) l.Item1.ToString().ToUpperInvariant() & "  " & l.Item2))
    End Function

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        scroll = Math.Max(0, scroll - Math.Sign(e.Delta) * Px(40))
        Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(CardFill)
        Using b As New SolidBrush(Page), rr = RoundRect(New RectangleF(0, 0, Width - 1, Height - 1), Px(10)) : g.FillPath(b, rr) : End Using
        Using f = UiFont(9.5F)
            Dim textW = Width - Px(52)
            Dim heights = lines.Select(Function(l) Math.Max(Px(22), TextHeight(l.Item2, f, textW) + Px(6))).ToList()
            Dim total = heights.Sum() + Px(16)
            Dim maxScroll = Math.Max(0, total - Height)
            scroll = Math.Min(scroll, maxScroll)
            Dim y = Px(8) - scroll
            For i = 0 To lines.Count - 1
                Dim h = heights(i)
                If y + h > 0 AndAlso y < Height Then
                    Dim c As Color
                    Select Case lines(i).Item1
                        Case HaLine.Ok : c = Green
                        Case HaLine.Warn : c = Gold
                        Case HaLine.Fail : c = Red
                        Case Else : c = Blue
                    End Select
                    Using b As New SolidBrush(c) : g.FillEllipse(b, M(New Rectangle(Px(14), y + Px(6), Px(10), Px(10)))) : End Using
                    DrawText(g, lines(i).Item2, f, Ink, M(New Rectangle(Px(34), y, textW, h)), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top, fit:=False)
                End If
                y += h
            Next
        End Using
    End Sub

End Class
