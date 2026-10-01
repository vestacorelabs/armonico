Imports System.Drawing.Drawing2D
Imports ArmonicoWin.Brand

' "Connect your keyboard": what the home page shows while there is no piano
' (no MIDI device at all, or one that was never measured). A drawing of the
' keyboard and its USB cable, three short steps, the live list of MIDI
' devices, and Retry. As soon as a keyboard appears the window connects to
' it by itself and this card goes away (see MainForm.Shell.vb).
Public Class ConnectView
    Inherits PaintedControl

    Public Event RetryClicked()
    Public Event SkipClicked()
    Public Event DeviceClicked(name As String)

    Public Property Title As String = "Connect your keyboard"
    Public Property Steps As String() = {"", "", ""}
    Public Property DevicesTitle As String = "MIDI devices"
    Public Property NoDevicesText As String = ""
    Public Property Status As String = ""
    Public Property SkipText As String = ""
    Public ReadOnly Devices As New List(Of String)

    Private ReadOnly retry As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private hot As Integer = -1            ' device row under the mouse, -2 = the skip link
    Private pulse As Single
    Private WithEvents anim As New Timer With {.Interval = 60}

    Public Sub New()
        Controls.Add(retry)
        AddHandler retry.Click, Sub() RaiseEvent RetryClicked()
        anim.Start()
    End Sub

    Public Property RetryText As String
        Get
            Return retry.Text
        End Get
        Set(value As String)
            retry.Text = value
        End Set
    End Property

    Private Sub anim_Tick(sender As Object, e As EventArgs) Handles anim.Tick
        If Not Visible Then Return
        pulse = (pulse + 0.035F) Mod 1.0F
        Invalidate(IllustrationRect())
    End Sub

    Protected Overrides Sub Dispose(disposing As Boolean)
        If disposing Then anim.Dispose()
        MyBase.Dispose(disposing)
    End Sub

    ' ---------- geometry (from the left; mirrored in Hebrew) ----------

    Private ReadOnly Property CardRect As Rectangle
        Get
            Dim mg = CardPanel.Inset
            Return New Rectangle(Px(22) + mg, Px(10) + mg \ 2, Width - Px(44) - mg * 2, Height - Px(14) - mg * 2)
        End Get
    End Property

    Private Function IllustrationRect() As Rectangle
        Dim c = CardRect
        Dim w = CInt(c.Width * 0.4)
        Return M(New Rectangle(c.X + Px(10), c.Y + Px(10), w - Px(20), c.Height - Px(20)))
    End Function

    Private ReadOnly Property TextX As Integer
        Get
            Dim c = CardRect
            Return c.X + CInt(c.Width * 0.4) + Px(10)
        End Get
    End Property

    Private ReadOnly Property TextW As Integer
        Get
            Return CardRect.Right - TextX - Px(30)
        End Get
    End Property

    ' how many device rows fit: the same number for the centering and for the list itself
    Private Function ListRows() As Integer
        Dim fit = Math.Max(1, (CardRect.Height - Px(100) - Px(212)) \ RowH)
        Return Math.Max(1, Math.Min(Math.Max(1, Devices.Count), fit))
    End Function

    ' the text block (title, steps, list, buttons) is centered in the card's height, beside the illustration
    Private ReadOnly Property BlockTop As Integer
        Get
            Dim c = CardRect
            Dim blockH = Px(212) + ListRows() * RowH + Px(4) + Px(30) + Px(38)
            Return c.Y + Math.Max(0, (c.Height - blockH) \ 2)
        End Get
    End Property

    Private ReadOnly Property ListTop As Integer
        Get
            Return BlockTop + Px(212)
        End Get
    End Property

    Private ReadOnly Property RowH As Integer
        Get
            Return Px(30)
        End Get
    End Property

    Private Function VisibleRows() As Integer
        Return Math.Max(1, Math.Min(Devices.Count, ListRows()))   ' at least the "looking for a keyboard" row
    End Function

    ' the status line and the buttons follow the list, instead of waiting at the card's bottom
    Private ReadOnly Property StatusTop As Integer
        Get
            Return ListTop + VisibleRows() * RowH + Px(4)
        End Get
    End Property

    Private ReadOnly Property ButtonsTop As Integer
        Get
            Return Math.Min(CardRect.Bottom - Px(54), StatusTop + Px(30))
        End Get
    End Property

    Private Function RowRect(i As Integer) As Rectangle
        Return M(New Rectangle(TextX, ListTop + i * RowH, Math.Min(TextW, Px(420)), RowH - Px(4)))
    End Function

    Private Function SkipRect() As Rectangle
        Using f = UiFont(10, semi:=True)
            Dim w = TextRenderer.MeasureText(SkipText, f).Width + Px(8)
            Return M(New Rectangle(TextX + Px(150), ButtonsTop, w, Px(38)))
        End Using
    End Function

    Protected Overrides Sub OnLayout(e As LayoutEventArgs)
        MyBase.OnLayout(e)
        If retry Is Nothing Then Return
        Dim r = M(New Rectangle(TextX, ButtonsTop, Px(136), Px(38)))
        retry.SetBounds(r.X, r.Y, r.Width, r.Height)
    End Sub

    Protected Overrides Sub OnResize(e As EventArgs)
        MyBase.OnResize(e)
        PerformLayout()
    End Sub

    ' ---------- mouse ----------

    Private Function HitTest(p As Point) As Integer
        If SkipText <> "" AndAlso SkipRect().Contains(p) Then Return -2
        For i = 0 To If(Devices.Count = 0, -1, VisibleRows() - 1)
            If RowRect(i).Contains(p) Then Return i
        Next
        Return -1
    End Function

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim h = HitTest(e.Location)
        Cursor = If(h <> -1, Cursors.Hand, Cursors.Default)
        If h <> hot Then hot = h : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = -1 : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        Dim h = HitTest(e.Location)
        If h = -2 Then
            RaiseEvent SkipClicked()
        ElseIf h >= 0 AndAlso h < Devices.Count Then
            RaiseEvent DeviceClicked(Devices(h))
        End If
    End Sub

    ' ---------- drawing ----------

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(If(Parent IsNot Nothing, Parent.BackColor, Page))
        Dim c = CardRect
        Card(g, c)
        DrawIllustration(g, IllustrationRect())

        Dim x = TextX, w = TextW
        Dim bt = BlockTop
        Caps(g, DevicesTitle, x, bt + Px(186), w)
        Using ft = UiFont(19, FontStyle.Bold), fs = UiFont(10.5F), fn = UiFont(10, FontStyle.Bold), fr = UiFont(10), fst = UiFont(9.5F)
            Txt(g, Title, ft, Ink, New Rectangle(x, bt + Px(22), w, Px(42)))
            ' three steps, plainly numbered
            For i = 0 To Math.Min(2, Steps.Length - 1)
                Dim y = bt + Px(74) + i * Px(34)
                Dim dot = M(New Rectangle(x, y, Px(24), Px(30)))
                DrawLabel(g, (i + 1).ToString() & ".", fn, InkSoft, dot, Rtl)
                Txt(g, Steps(i), fs, Ink, New Rectangle(x + Px(36), y, w - Px(36), Px(30)))
            Next

            ' live device list
            If Devices.Count = 0 Then
                Dim r = M(New Rectangle(x, ListTop, Math.Min(w, Px(420)), RowH - Px(4)))
                DrawSearching(g, New Rectangle(r.X + If(Rtl, r.Width - Px(18), Px(4)), r.Y + Px(7), Px(12), Px(12)))
                Txt(g, NoDevicesText, fr, InkSoft, New Rectangle(x + Px(26), ListTop, w - Px(26), RowH - Px(4)))
            Else
                For i = 0 To VisibleRows() - 1
                    Dim r = RowRect(i)
                    Using b As New SolidBrush(If(hot = i, Chip, HoverFill)), rr = RoundRect(r, Px(8)) : g.FillPath(b, rr) : End Using
                    Dim d = New Rectangle(If(Rtl, r.Right - Px(20), r.X + Px(10)), r.Y + (r.Height - Px(9)) \ 2, Px(9), Px(9))
                    Using b As New SolidBrush(Green) : g.FillEllipse(b, d) : End Using
                    DrawLabel(g, Devices(i), fr, Ink, New Rectangle(If(Rtl, r.X + Px(8), r.X + Px(28)), r.Y, r.Width - Px(36), r.Height), Rtl)
                Next
            End If
            If Status <> "" Then Txt(g, Status, fst, LinkInk, New Rectangle(x, StatusTop, w, Px(24)))
        End Using
        If SkipText <> "" Then
            Using f = UiFont(10, semi:=True)
                Dim sr = SkipRect()
                DrawLabel(g, SkipText, f, If(hot = -2, Ink, LinkInk), sr, Rtl)
                ' the underline as wide as the words, just under them
                Dim tw = TextRenderer.MeasureText(g, SkipText, f, Size.Empty, TextFormatFlags.NoPadding).Width
                Dim pad = (TextRenderer.MeasureText(g, SkipText, f).Width - tw) \ 2
                Using p As New Pen(If(hot = -2, Ink, LinkInk))
                    Dim lx = If(Rtl, sr.Right - pad - tw, sr.X + pad)
                    Dim ly = sr.Y + (sr.Height + f.Height) \ 2 - Px(2)
                    g.DrawLine(p, lx, ly, lx + tw, ly)
                End Using
            End Using
        End If
    End Sub

    ' a small turning arc: "still looking"
    Private Sub DrawSearching(g As Graphics, r As Rectangle)
        Using p As New Pen(Chip, Px(2.5)) : g.DrawEllipse(p, r) : End Using
        Using p As New Pen(Blue, Px(2.5)) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round}
            g.DrawArc(p, r, pulse * 360, 100)
        End Using
    End Sub

    ' The keyboard seen from above, a USB cable curving to a plug, and the
    ' port it goes into, which "breathes" in gold to show where to look.
    Private Sub DrawIllustration(g As Graphics, area As Rectangle)
        Dim s = Math.Min(area.Width / 360.0F, area.Height / 300.0F)
        If s <= 0 Then Return
        Dim ox = area.X + (area.Width - 360 * s) / 2, oy = area.Y + (area.Height - 300 * s) / 2
        Dim pt = Function(px As Single, py As Single) New PointF(ox + px * s, oy + py * s)
        Dim rc = Function(px As Single, py As Single, pw As Single, ph As Single) New RectangleF(ox + px * s, oy + py * s, pw * s, ph * s)

        ' soft round backdrop
        Using b As New SolidBrush(Page) : g.FillEllipse(b, rc(20, 10, 320, 280)) : End Using

        ' keyboard body
        Dim body = rc(40, 70, 280, 110)
        Using b As New SolidBrush(Navy), rr = RoundRect(body, 14 * s) : g.FillPath(b, rr) : End Using
        ' panel strip with a small screen and two knobs
        Using b As New SolidBrush(LcdBack), rr = RoundRect(rc(130, 80, 100, 18), 4 * s) : g.FillPath(b, rr) : End Using
        Using b As New SolidBrush(GoldText)
            g.FillEllipse(b, rc(62, 82, 12, 12)) : g.FillEllipse(b, rc(84, 82, 12, 12))
        End Using
        Using p As New Pen(SkyText, 1.5F * s)
            g.DrawLine(p, pt(140, 89), pt(190, 89))
        End Using
        ' keys
        Dim keysArea = rc(54, 108, 252, 62)
        Dim whites = 14
        Dim ww = keysArea.Width / whites
        Using b As New SolidBrush(KeyWhite)
            For i = 0 To whites - 1
                Using rr = RoundRect(New RectangleF(keysArea.X + i * ww + 0.8F, keysArea.Y, ww - 1.6F, keysArea.Height), 2.5F * s) : g.FillPath(b, rr) : End Using
            Next
        End Using
        Dim lit = CInt(Math.Floor(pulse * whites)) Mod whites
        Using b As New SolidBrush(Mix(KeyWhite, Gold, 0.85))
            Using rr = RoundRect(New RectangleF(keysArea.X + lit * ww + 0.8F, keysArea.Y, ww - 1.6F, keysArea.Height), 2.5F * s) : g.FillPath(b, rr) : End Using
        End Using
        Using b As New SolidBrush(KeyBlack)
            For i = 0 To whites - 2
                If i Mod 7 = 2 OrElse i Mod 7 = 6 Then Continue For
                Using rr = RoundRect(New RectangleF(keysArea.X + (i + 1) * ww - ww * 0.3F, keysArea.Y, ww * 0.6F, keysArea.Height * 0.6F), 2 * s) : g.FillPath(b, rr) : End Using
            Next
        End Using

        ' the cable: from the back of the keyboard down to the plug
        Using p As New Pen(Blue, 5 * s) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round}
            g.DrawBezier(p, pt(290, 70), pt(300, 20), pt(350, 60), pt(330, 150))
            g.DrawBezier(p, pt(330, 150), pt(315, 215), pt(230, 200), pt(200, 236))
        End Using
        ' USB plug
        Using b As New SolidBrush(StrongFill), rr = RoundRect(rc(176, 232, 40, 22), 4 * s) : g.FillPath(b, rr) : End Using
        Using b As New SolidBrush(EdgeLine) : g.FillRectangle(b, rc(184, 254, 24, 12)) : End Using
        ' the port on a laptop edge, with a breathing gold ring
        Dim glow = CInt(90 + 120 * Math.Abs(Math.Sin(pulse * Math.PI * 2)))
        Using b As New SolidBrush(InkSoft), rr = RoundRect(rc(120, 272, 160, 14), 5 * s) : g.FillPath(b, rr) : End Using
        Using p As New Pen(Color.FromArgb(Math.Min(255, glow), Gold), 3 * s), rr = RoundRect(rc(178, 264, 36, 18), 5 * s) : g.DrawPath(p, rr) : End Using
        Using b As New SolidBrush(LcdBack) : g.FillRectangle(b, rc(186, 270, 20, 6)) : End Using
    End Sub

End Class
