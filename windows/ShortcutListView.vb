Imports System.Drawing.Drawing2D
Imports ArmonicoWin.Brand

' Line icons for the action types, drawn like the icons of the side menu
' (lines and arcs on an 18 x 18 grid), so no image files are needed.
Public NotInheritable Class ActionIcons

    Public Shared Sub Draw(g As Graphics, kind As ActionKind, r As Rectangle, c As Color)
        Dim s = r.Width / 18.0F
        Dim P = Function(x As Single, y As Single) New PointF(r.X + x * s, r.Y + y * s)
        Dim Rc = Function(x As Single, y As Single, w As Single, h As Single) New RectangleF(r.X + x * s, r.Y + y * s, w * s, h * s)
        Dim oldMode = g.SmoothingMode
        g.SmoothingMode = SmoothingMode.AntiAlias
        Using pen As New Pen(c, Math.Max(1.2F, 1.6F * s)) With {.LineJoin = LineJoin.Round, .StartCap = LineCap.Round, .EndCap = LineCap.Round}, br As New SolidBrush(c)
            Select Case kind
                Case ActionKind.PlaySong
                    g.DrawEllipse(pen, Rc(1, 1, 16, 16))
                    g.FillPolygon(br, {P(7, 5), P(13, 9), P(7, 13)})
                Case ActionKind.StopPlayback
                    g.DrawEllipse(pen, Rc(1, 1, 16, 16))
                    g.FillRectangle(br, Rc(6, 6, 6, 6))
                Case ActionKind.StartLesson
                    g.DrawLines(pen, {P(9, 4), P(9, 16)})
                    g.DrawLines(pen, {P(9, 4), P(5, 3), P(1, 4), P(1, 15), P(5, 14), P(9, 16), P(13, 14), P(17, 15), P(17, 4), P(13, 3), P(9, 4)})
                Case ActionKind.OpenLessons
                    g.DrawRectangle(pen, r.X + 1 * s, r.Y + 3 * s, 16 * s, 10 * s)
                    g.DrawLine(pen, P(5, 16), P(13, 16))
                    g.DrawLine(pen, P(9, 13), P(9, 16))
                Case ActionKind.Telegram
                    g.DrawPolygon(pen, {P(1, 8), P(17, 2), P(13, 16), P(8, 11)})
                    g.DrawLine(pen, P(8, 11), P(17, 2))
                Case ActionKind.OpenTarget
                    g.DrawLines(pen, {P(8, 3), P(2, 3), P(2, 16), P(15, 16), P(15, 10)})
                    g.DrawLine(pen, P(8, 10), P(16, 2))
                    g.DrawLines(pen, {P(11, 2), P(16, 2), P(16, 7)})
                Case ActionKind.RunCommand
                    g.DrawRectangle(pen, r.X + 1 * s, r.Y + 2 * s, 16 * s, 14 * s)
                    g.DrawLines(pen, {P(4, 6), P(7, 9), P(4, 12)})
                    g.DrawLine(pen, P(9, 12), P(13, 12))
                Case ActionKind.MediaKey
                    g.DrawPolygon(pen, {P(1, 7), P(4, 7), P(8, 3), P(8, 15), P(4, 11), P(1, 11)})
                    g.DrawArc(pen, Rc(7, 5, 6, 8), -60, 120)
                    g.DrawArc(pen, Rc(7, 2, 10, 14), -60, 120)
                Case ActionKind.SendKeys
                    g.DrawRectangle(pen, r.X + 1 * s, r.Y + 4 * s, 16 * s, 11 * s)
                    For Each x In {4.0F, 7.0F, 10.0F, 13.0F}
                        g.FillRectangle(br, Rc(x, 7, 1.6F, 1.6F))
                    Next
                    g.DrawLine(pen, P(5, 12), P(13, 12))
                Case ActionKind.LockPc
                    g.DrawRectangle(pen, r.X + 3 * s, r.Y + 8 * s, 12 * s, 9 * s)
                    g.DrawArc(pen, Rc(5, 2, 8, 10), 180, 180)
                    g.FillEllipse(br, Rc(8, 11, 2, 2))
                Case ActionKind.SleepPc
                    Using path As New GraphicsPath()
                        path.AddArc(Rc(2, 2, 14, 14), 300, 270)
                        path.AddArc(Rc(6, 0, 11, 11), 140, -150)
                        path.CloseFigure()
                        g.DrawPath(pen, path)
                    End Using
                Case ActionKind.ShowDesktop
                    g.DrawRectangle(pen, r.X + 1 * s, r.Y + 2 * s, 16 * s, 14 * s)
                    g.FillRectangle(br, Rc(1, 13, 16, 3))
                Case ActionKind.Webhook
                    g.DrawEllipse(pen, Rc(1, 1, 16, 16))
                    g.DrawEllipse(pen, Rc(5.5F, 1, 7, 16))
                    g.DrawLine(pen, P(1, 9), P(17, 9))
                Case ActionKind.MqttPublish
                    g.FillEllipse(br, Rc(7.5F, 10, 3, 3))
                    g.DrawArc(pen, Rc(4, 6.5F, 10, 10), 220, 100)
                    g.DrawArc(pen, Rc(1, 3, 16, 16), 220, 100)
                    g.DrawLine(pen, P(9, 12), P(9, 17))
                Case ActionKind.Notify
                    g.DrawLines(pen, {P(3, 13), P(4, 11), P(4, 7)})
                    g.DrawArc(pen, Rc(4, 2, 10, 10), 180, 180)
                    g.DrawLines(pen, {P(14, 7), P(14, 11), P(15, 13), P(3, 13)})
                    g.DrawArc(pen, Rc(7, 13, 4, 4), 0, 180)
                Case Else ' Wait
                    g.DrawEllipse(pen, Rc(1, 1, 16, 16))
                    g.DrawLines(pen, {P(9, 4), P(9, 9), P(12, 11)})
            End Select
        End Using
        g.SmoothingMode = oldMode
    End Sub

    ' The small house shown when a shortcut also goes to Home Assistant
    Public Shared Sub DrawHome(g As Graphics, r As Rectangle, c As Color)
        Dim s = r.Width / 18.0F
        Dim P = Function(x As Single, y As Single) New PointF(r.X + x * s, r.Y + y * s)
        Using pen As New Pen(c, Math.Max(1.2F, 1.6F * s)) With {.LineJoin = LineJoin.Round, .StartCap = LineCap.Round, .EndCap = LineCap.Round}
            g.DrawLines(pen, {P(1, 9), P(9, 2), P(17, 9)})
            g.DrawLines(pen, {P(3, 8), P(3, 16), P(15, 16), P(15, 8)})
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The shortcuts list with what each shortcut does: name and keys on top, the
' actions as small icons and words below, and an "Actions" button at the end.
' It is a RowListView, so everything the window already does with the list
' (Rows, SelectedKey, EmptyText, SelectionChanged) keeps working.
Public Class ShortcutListView
    Inherits RowListView

    Public Class Detail
        Public Property Items As New List(Of Tuple(Of ActionKind, String))
        Public Property Mqtt As Boolean = True
    End Class

    Public Event ActionsClicked(key As String)

    Public ReadOnly Details As New Dictionary(Of String, Detail)(StringComparer.Ordinal)
    Public Property ButtonText As String = "Actions"
    Public Property HomeText As String = "Home Assistant"
    Public Property NothingText As String = "Does nothing"

    Private myScroll As Integer
    Private hotButton As Integer = -1

    Private ReadOnly Property RowHeight As Integer
        Get
            Return Px(64)
        End Get
    End Property

    Private Function RowIndexAt(y As Integer) As Integer
        Dim i = (y + myScroll) \ RowHeight
        Return If(i >= 0 AndAlso i < Rows.Count, i, -1)
    End Function

    Private Function ButtonRect(i As Integer) As Rectangle
        Dim y = i * RowHeight - myScroll
        Return M(New Rectangle(Width - Px(112), y + (RowHeight - Px(34)) \ 2, Px(100), Px(34)))
    End Function

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        Dim i = RowIndexAt(e.Y)
        If i < 0 Then Return
        ' the base list does the selecting and raises SelectionChanged; it counts
        ' its own (shorter) rows and never scrolls, so it gets a point inside row i
        MyBase.OnMouseDown(New MouseEventArgs(e.Button, e.Clicks, e.X, i * Px(46) + 1, e.Delta))
        If e.Button = MouseButtons.Left AndAlso ButtonRect(i).Contains(e.Location) Then RaiseEvent ActionsClicked(Rows(i).Key)
    End Sub

    Protected Overrides Sub OnMouseDoubleClick(e As MouseEventArgs)
        MyBase.OnMouseDoubleClick(e)
        Dim i = RowIndexAt(e.Y)
        If i >= 0 AndAlso Not ButtonRect(i).Contains(e.Location) Then RaiseEvent ActionsClicked(Rows(i).Key)
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        MyBase.OnMouseMove(e)
        Dim i = RowIndexAt(e.Y)
        Dim h = If(i >= 0 AndAlso ButtonRect(i).Contains(e.Location), i, -1)
        Cursor = If(h >= 0, Cursors.Hand, Cursors.Default)
        If h <> hotButton Then hotButton = h : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        MyBase.OnMouseLeave(e)
        If hotButton <> -1 Then hotButton = -1 : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        Dim maxScroll = Math.Max(0, Rows.Count * RowHeight - Height)
        myScroll = Math.Max(0, Math.Min(maxScroll, myScroll - Math.Sign(e.Delta) * RowHeight))
        Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(CardFill)
        Dim rh = RowHeight
        Using f = UiFont(10.5F, semi:=True), fs = UiFont(9), fb = UiFont(9.5F, FontStyle.Bold)
            If Rows.Count = 0 Then DrawLabel(g, EmptyText, fs, InkSoft, ClientRectangle, center:=True)
            For i = 0 To Rows.Count - 1
                Dim y = i * rh - myScroll
                If y > Height OrElse y + rh < 0 Then Continue For
                Dim row = Rows(i)
                Dim r As New Rectangle(0, y + Px(2), Width, rh - Px(4))
                If row.Key = SelectedKey Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(10)) : g.FillPath(b, rr) : End Using
                If i > 0 Then Using p As New Pen(LineSoft) : g.DrawLine(p, Px(8), y, Width - Px(8), y) : End Using
                Dim textW = Width - Px(14) - Px(250)
                Txt(g, row.Title, f, Ink, New Rectangle(Px(14), y + Px(6), textW, Px(26)))
                Txt(g, row.Side, fs, InkSoft, New Rectangle(Width - Px(240), y, Px(118), rh), alignEnd:=True)
                DrawDetail(g, row.Key, fs, New Rectangle(Px(14), y + Px(33), textW, Px(22)))
                ' the Actions button, in the style of BrandButton
                Dim br = ButtonRect(i)
                Dim back = If(i = hotButton, HoverFill, CardFill)
                Using b As New SolidBrush(back), rr = RoundRect(br, Px(9)) : g.FillPath(b, rr) : End Using
                Using p As New Pen(EdgeLine), rr = RoundRect(br, Px(9)) : g.DrawPath(p, rr) : End Using
                DrawLabel(g, ButtonText, fb, Ink, br, center:=True)
            Next
        End Using
    End Sub

    ' icon, words, icon, words... from the start side, cut where the room ends
    Private Sub DrawDetail(g As Graphics, key As String, f As Font, area As Rectangle)
        Dim d As Detail = Nothing
        If Not Details.TryGetValue(key, d) Then d = New Detail()
        Dim parts As New List(Of Tuple(Of ActionKind?, String))
        For Each it In d.Items : parts.Add(Tuple.Create(CType(it.Item1, ActionKind?), it.Item2)) : Next
        If d.Mqtt Then parts.Add(Tuple.Create(CType(Nothing, ActionKind?), HomeText))
        If parts.Count = 0 Then parts.Add(Tuple.Create(CType(Nothing, ActionKind?), NothingText))
        Dim x = area.X
        Dim icon = Px(15)
        For Each p In parts
            If x > area.Right - Px(40) Then Exit For
            Dim isNothing = d.Items.Count = 0 AndAlso Not d.Mqtt
            If Not isNothing Then
                Dim ir = M(New Rectangle(x, area.Y + (area.Height - icon) \ 2, icon, icon))
                If p.Item1.HasValue Then ActionIcons.Draw(g, p.Item1.Value, ir, Blue) Else ActionIcons.DrawHome(g, ir, Blue)
                x += icon + Px(6)
            End If
            Dim w = Math.Min(TextRenderer.MeasureText(g, p.Item2, f).Width + Px(2), area.Right - x)
            If w <= 0 Then Exit For
            Txt(g, p.Item2, f, InkSoft, New Rectangle(x, area.Y, w, area.Height))
            x += w + Px(14)
        Next
    End Sub

End Class
