Imports ArmonicoWin.Brand

' A small drop-down menu in the app's look: white, a thin blue line, Heebo,
' the soft blue of a selected row, and the action icons. Used for "Add action",
' "Browse…" and a song's right-click menu. A plain Form rather than a
' ContextMenuStrip, so it looks like the rest of the app and also opens
' under Wine, where a ContextMenuStrip fails on a DPI call.
Public Class BrandMenu
    Inherits Form

    Protected Overrides ReadOnly Property CreateParams As CreateParams
        Get
            Dim cp = MyBase.CreateParams
            cp.ClassStyle = cp.ClassStyle Or &H20000      ' CS_DROPSHADOW, as Windows' own menus
            Return cp
        End Get
    End Property

    Private Class Item
        Public Text As String = ""
        Public Icon As ActionKind?
        Public Enabled As Boolean = True
        Public OnClick As Action
        Public IsSeparator As Boolean
    End Class

    Private ReadOnly items As New List(Of Item)
    Private hover As Integer = -1
    Private ReadOnly rtl As Boolean = Lang.Hebrew

    ' the light or dark palette, and a dark title bar in dark mode (BrandTheme.vb)
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)
        MyBase.OnLoad(e)
    End Sub

    Public Sub New()
        FormBorderStyle = FormBorderStyle.None
        ShowInTaskbar = False
        StartPosition = FormStartPosition.Manual
        BackColor = CardFill
        DoubleBuffered = True
        KeyPreview = True
        Font = UiFont(10.5F)
    End Sub

    Public Sub Add(text As String, onClick As Action, Optional icon As ActionKind? = Nothing, Optional enabled As Boolean = True)
        items.Add(New Item With {.Text = text, .OnClick = onClick, .Icon = icon, .Enabled = enabled})
    End Sub

    Public Sub AddSeparator()
        items.Add(New Item With {.IsSeparator = True, .Enabled = False})
    End Sub

    Private ReadOnly Property ItemH As Integer
        Get
            Return Px(36)
        End Get
    End Property

    Private ReadOnly Property SepH As Integer
        Get
            Return Px(9)
        End Get
    End Property

    Private ReadOnly Property HasIcons As Boolean
        Get
            Return items.Any(Function(i) i.Icon.HasValue)
        End Get
    End Property

    ' p is in the anchor's own coordinates; in Hebrew the menu opens to the left of it
    Public Sub ShowAt(anchor As Control, p As Point)
        Dim textW = 0
        For Each it In items.Where(Function(i) Not i.IsSeparator)
            textW = Math.Max(textW, TextRenderer.MeasureText(it.Text, Font).Width)
        Next
        Dim w = textW + Px(32) + If(HasIcons, Px(30), 0)
        Dim h = Px(8) + items.Sum(Function(i) If(i.IsSeparator, SepH, ItemH))
        Dim screen = anchor.PointToScreen(p)
        Dim x = If(rtl, screen.X - w, screen.X)
        Dim area = System.Windows.Forms.Screen.FromPoint(screen).WorkingArea
        x = Math.Max(area.Left, Math.Min(area.Right - w, x))
        ' downward from the button; when it does not fit, moved up only as much as needed (as Windows menus do)
        Dim y = Math.Max(area.Top, Math.Min(screen.Y, area.Bottom - h))
        Bounds = New Rectangle(x, y, w, h)
        ' rounded, and lifted from the card under it by the system's menu shadow
        Using path = RoundRect(New RectangleF(0, 0, w, h), Px(10))
            Dim old = Region : Region = New Region(path) : old?.Dispose()
        End Using
        Show(anchor.FindForm())
        Activate()
    End Sub

    Private Function IndexAt(y As Integer) As Integer
        Dim top = Px(4)
        For i = 0 To items.Count - 1
            Dim ih = If(items(i).IsSeparator, SepH, ItemH)
            If y >= top AndAlso y < top + ih Then Return i
            top += ih
        Next
        Return -1
    End Function

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim i = IndexAt(e.Y)
        If i >= 0 AndAlso Not items(i).Enabled Then i = -1
        Cursor = If(i >= 0, Cursors.Hand, Cursors.Default)
        If i <> hover Then hover = i : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hover = -1 : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseUp(e As MouseEventArgs)
        Dim i = IndexAt(e.Y)
        If i < 0 OrElse Not items(i).Enabled Then Return
        Dim run = items(i).OnClick
        Close()
        run?.Invoke()
    End Sub

    Protected Overrides Sub OnKeyDown(e As KeyEventArgs)
        If e.KeyCode = Keys.Escape Then Close()
    End Sub

    ' a click anywhere else closes it, like any menu
    ' (a modeless form is disposed by Close itself)
    Protected Overrides Sub OnDeactivate(e As EventArgs)
        MyBase.OnDeactivate(e)
        If IsDisposed OrElse Not IsHandleCreated Then Return
        BeginInvoke(Sub()
                        If Not IsDisposed Then Close()
                    End Sub)
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(CardFill)
        Using p As New Pen(EdgeLine), rr = RoundRect(New RectangleF(0, 0, Width - 1, Height - 1), Px(10)) : g.DrawPath(p, rr) : End Using
        Dim top = Px(4)
        Dim iconW = If(HasIcons, Px(30), 0)
        For i = 0 To items.Count - 1
            Dim it = items(i)
            If it.IsSeparator Then
                Using p As New Pen(Line) : g.DrawLine(p, Px(10), top + SepH \ 2, Width - Px(10), top + SepH \ 2) : End Using
                top += SepH
                Continue For
            End If
            Dim r As New Rectangle(Px(4), top, Width - Px(8), ItemH)
            If i = hover Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(7)) : g.FillPath(b, rr) : End Using
            Dim c = If(it.Enabled, Ink, Mix(Ink, CardFill, 0.55))
            If it.Icon.HasValue Then
                Dim ir As New Rectangle(Px(14), top + (ItemH - Px(18)) \ 2, Px(18), Px(18))
                If rtl Then ir.X = Width - ir.Right
                ActionIcons.Draw(g, it.Icon.Value, ir, If(it.Enabled, Blue, c))
            End If
            Dim tr As New Rectangle(Px(14) + iconW, top, Width - Px(28) - iconW, ItemH)
            If rtl Then tr.X = Width - tr.Right
            DrawLabel(g, it.Text, Font, c, tr, rtl)
            top += ItemH
        Next
    End Sub

End Class
