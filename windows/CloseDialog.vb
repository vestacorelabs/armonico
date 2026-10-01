Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' Asked the first time the window's X is pressed: keep Armonico running next
' to the clock (alarm, shortcuts and Telegram keep working) or exit it.
' "Remember my choice" stores the answer as close_action (tray / exit);
' it can be changed again in Settings.
Public Class CloseDialog
    Inherits Form

    Public Enum Choices
        Cancel
        Tray
        [Exit]
    End Enum

    Public Property Choice As Choices = Choices.Cancel
    Public ReadOnly Property Remember As Boolean
        Get
            Return chkRemember.Checked
        End Get
    End Property

    Private ReadOnly btnTray As New OptionButton()
    Private ReadOnly btnExit As New OptionButton()
    Private ReadOnly chkRemember As New BrandCheck()
    Private ReadOnly btnCancel As New BrandButton()

    Public Sub New()
        Brand.LoadFonts()
        Text = "Armonico"
        Icon = Brand.LoadIcon()
        FormBorderStyle = FormBorderStyle.FixedDialog   ' the same window frame as every other dialog (update, LAN, wizards)
        MaximizeBox = False
        MinimizeBox = False
        StartPosition = FormStartPosition.CenterParent
        ShowInTaskbar = False
        KeyPreview = True
        DoubleBuffered = True
        AutoScaleMode = AutoScaleMode.None
        BackColor = CardFill
        ClientSize = New Size(Px(560), Px(380))
        Dim he = Lang.Hebrew
        RightToLeft = If(he, RightToLeft.Yes, RightToLeft.No)

        btnTray.Title = T("close_tray") : btnTray.Detail = T("close_tray_detail") : btnTray.Primary = True
        btnExit.Title = T("close_exit") : btnExit.Detail = T("close_exit_detail")
        chkRemember.Text = T("close_remember")
        chkRemember.Font = UiFont(10)
        chkRemember.ForeColor = Ink
        chkRemember.BackColor = CardFill
        btnCancel.Text = T("sc_cancel")
        For Each b In {btnTray, btnExit} : b.Rtl = he : Next
        Controls.AddRange({btnTray, btnExit, chkRemember, btnCancel})

        ' each option is as tall as its words (large text, long Hebrew), and the dialog grows with them
        Dim x = Px(28), w = ClientSize.Width - Px(56)
        Dim hTray = btnTray.NeededHeight(w), hExit = btnExit.NeededHeight(w)
        Dim y = Px(96)
        Place(btnTray, x, y, w, hTray) : y += hTray + Px(10)
        Place(btnExit, x, y, w, hExit) : y += hExit + Px(20)
        Place(chkRemember, x, y, Px(300), Px(30)) : y += Px(38)
        Place(btnCancel, ClientSize.Width - Px(28) - Px(110), y, Px(110), Px(38))
        ClientSize = New Size(ClientSize.Width, y + Px(38) + Px(22))

        AddHandler btnTray.Click, Sub() Finish(Choices.Tray)
        AddHandler btnExit.Click, Sub() Finish(Choices.Exit)
        AddHandler btnCancel.Click, Sub() Finish(Choices.Cancel)
    End Sub

    ' x from the left in English, from the right in Hebrew
    Private Sub Place(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        c.SetBounds(If(Lang.Hebrew, ClientSize.Width - x - w, x), y, w, h)
    End Sub

    Private Sub Finish(c As Choices)
        Choice = c
        DialogResult = If(c = Choices.Cancel, DialogResult.Cancel, DialogResult.OK)
        Close()
    End Sub

    Protected Overrides Sub OnKeyDown(e As KeyEventArgs)
        If e.KeyCode = Keys.Escape Then Finish(Choices.Cancel)
        MyBase.OnKeyDown(e)
    End Sub

    Protected Overrides Sub OnShown(e As EventArgs)
        MyBase.OnShown(e)
        btnTray.Focus()
    End Sub

    ' the lesson screen's panel: the question as the title in ink, the line under it, one hairline
    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Dim head = New Rectangle(0, 0, ClientSize.Width, Px(76))
        Using p As New Pen(Line) : g.DrawLine(p, 0, head.Bottom - 1, ClientSize.Width, head.Bottom - 1) : End Using
        Dim tr = New Rectangle(Px(28), Px(14), ClientSize.Width - Px(56), Px(30))
        Dim sr = New Rectangle(Px(28), Px(42), ClientSize.Width - Px(56), Px(24))
        Using ft = UiFont(15, FontStyle.Bold), fs = UiFont(9.5F)
            DrawLabel(g, T("close_title"), ft, Ink, tr, Lang.Hebrew)
            DrawLabel(g, T("close_sub"), fs, InkSoft, sr, Lang.Hebrew)
        End Using
    End Sub

    ' ---------------------------------------------------------------------
    ' A large choice: bold title and a line of detail, the primary one gold-edged
    Private Class OptionButton
        Inherits Button

        Public Property Title As String = ""
        Public Property Detail As String = ""
        Public Property Primary As Boolean
        Public Property Rtl As Boolean
        Private hot As Boolean

        Public Sub New()
            FlatStyle = FlatStyle.Flat
            FlatAppearance.BorderSize = 0
            Cursor = Cursors.Hand
            SetStyle(ControlStyles.AllPaintingInWmPaint Or ControlStyles.UserPaint Or ControlStyles.OptimizedDoubleBuffer, True)
        End Sub

        Protected Overrides Sub OnMouseEnter(e As EventArgs)
            hot = True : Invalidate() : MyBase.OnMouseEnter(e)
        End Sub

        Protected Overrides Sub OnMouseLeave(e As EventArgs)
            hot = False : Invalidate() : MyBase.OnMouseLeave(e)
        End Sub

        ' the title line, the detail as wrapped, and the padding
        Public Function NeededHeight(w As Integer) As Integer
            Using fd = UiFont(9.5F)
                Dim th = TextRenderer.MeasureText(Detail, fd, New Size(w - Px(40), 2000), TextFormatFlags.WordBreak).Height
                Return Math.Max(Px(72), Px(40) + th + Px(14))
            End Using
        End Function

        Protected Overrides Sub OnPaint(e As PaintEventArgs)
            Dim g = e.Graphics
            Smooth(g)
            g.Clear(CardFill)
            Dim r As New RectangleF(1, 1, Width - 3, Height - 3)
            Using b As New SolidBrush(If(hot OrElse Focused, If(Primary, GoldSoft, HoverFill), If(Primary, GoldSoft, CardFill)))
                Using rr = RoundRect(r, Px(12)) : g.FillPath(b, rr) : End Using
            End Using
            Using p As New Pen(If(Primary, Gold, EdgeLine), If(Primary OrElse hot, Px(2), 1))
                Using rr = RoundRect(r, Px(12)) : g.DrawPath(p, rr) : End Using
            End Using
            Dim pad = Px(20)
            Using ft = UiFont(12, FontStyle.Bold), fd = UiFont(9.5F)
                DrawLabel(g, Title, ft, Ink, New Rectangle(pad, Px(10), Width - pad * 2, Px(30)), Rtl)
                DrawText(g, Detail, fd, InkSoft, New Rectangle(pad, Px(40), Width - pad * 2, Height - Px(44)), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top)
            End Using
        End Sub
    End Class

End Class
