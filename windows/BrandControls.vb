Imports System.Drawing.Drawing2D
Imports System.Runtime.InteropServices
Imports ArmonicoWin.Brand

' The standard Windows controls in the look of the rest of the app. Each one keeps the
' class it replaces as its base (a FitLabel is a Label, a BrandCombo is a ComboBox), so the
' code around it stays the same; only the drawing changes:
'   - the colors of the light or dark palette, rounded corners, the gold of "on"
'   - every text through Brand.DrawText: the reading direction from the text itself, the
'     side from the language, and a smaller size (or a second line) when it does not fit
'   - in Hebrew everything starts on the right
'   - Tab shows where the keyboard is (a blue ring)

Friend Module NativeUi
    Public Const WM_PAINT As Integer = &HF
    Public Const WM_NCPAINT As Integer = &H85
    Public Const EM_SETMARGINS As Integer = &HD3
    Public Const WM_MOUSEWHEEL As Integer = &H20A

    ' the wheel's turn, from a WM_MOUSEWHEEL message
    Public Function WheelDelta(m As Message) As Integer
        Return CShort((m.WParam.ToInt64() >> 16) And &HFFFF)
    End Function

    <DllImport("user32.dll")>
    Public Function GetWindowDC(hWnd As IntPtr) As IntPtr
    End Function

    <DllImport("user32.dll")>
    Public Function ReleaseDC(hWnd As IntPtr, hDC As IntPtr) As Integer
    End Function

    <DllImport("user32.dll")>
    Public Function SendMessage(hWnd As IntPtr, msg As Integer, wParam As IntPtr, lParam As IntPtr) As IntPtr
    End Function

    <StructLayout(LayoutKind.Sequential)>
    Public Structure PAINTSTRUCT
        Public hdc As IntPtr
        Public fErase As Integer
        Public rcLeft, rcTop, rcRight, rcBottom As Integer
        Public fRestore As Integer
        Public fIncUpdate As Integer
        <MarshalAs(UnmanagedType.ByValArray, SizeConst:=32)> Public rgbReserved As Byte()
    End Structure

    <DllImport("user32.dll")>
    Public Function BeginPaint(hWnd As IntPtr, ByRef ps As PAINTSTRUCT) As IntPtr
    End Function

    <DllImport("user32.dll")>
    Public Function EndPaint(hWnd As IntPtr, ByRef ps As PAINTSTRUCT) As Boolean
    End Function

    ' The background behind a control's rounded corners
    Public Function BackOf(c As Control) As Color
        Dim p = c.Parent
        Do While p IsNot Nothing AndAlso p.BackColor = Color.Transparent
            p = p.Parent
        Loop
        Return If(p IsNot Nothing, p.BackColor, Brand.Page)
    End Function

    ' Two lines when the box is tall enough for them, or when one line would not fit and two
    ' slightly smaller lines do
    Public Function WrapsIn(s As String, f As Font, width As Integer, height As Integer) As Boolean
        If String.IsNullOrEmpty(s) Then Return False
        If s.Contains(vbLf) OrElse height >= f.Height * 1.8 Then Return True
        Return height >= f.Height * 1.5 AndAlso Brand.TextWidth(s, f) > width
    End Function

    ' A small chevron pointing down (or up)
    Public Sub Chevron(g As Graphics, cx As Single, cy As Single, size As Single, c As Color, Optional up As Boolean = False)
        Dim h = size / 2.0F
        Dim d = If(up, -1.0F, 1.0F)
        Using p As New Pen(c, Math.Max(1.4F, size / 6.5F)) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round, .LineJoin = LineJoin.Round}
            g.DrawLines(p, {New PointF(cx - h, cy - d * h / 2), New PointF(cx, cy + d * h / 2), New PointF(cx + h, cy - d * h / 2)})
        End Using
    End Sub

    ' The ring around a control that has the keyboard
    Public Sub FocusRing(g As Graphics, r As RectangleF, radius As Single)
        Using p As New Pen(Brand.Blue, Math.Max(1.5F, Brand.Px(1.8)))
            Using rr = Brand.RoundRect(r, radius) : g.DrawPath(p, rr) : End Using
        End Using
    End Sub
End Module

' ---------------------------------------------------------------------------
' A page that scrolls smoothly: the wheel (and a touchpad) glides to its place over a few
' frames instead of jumping, the page is drawn in one pass (no cards drawn half moved), and
' clicking a field never pulls the page to it. Fields that take the wheel themselves (lists,
' numbers, times) hand it to the page unless they are being used.
Public Class SmoothScrollPanel
    Inherits Panel

    Private Const WS_EX_COMPOSITED As Integer = &H2000000
    Private WithEvents glide As New Timer With {.Interval = 10}
    Private target As Integer = -1
    Private lastTick As DateTime

    Public Sub New()
        SetStyle(ControlStyles.OptimizedDoubleBuffer Or ControlStyles.AllPaintingInWmPaint, True)
        AddHandler Brand.ThemeChanged, AddressOf ThemeScrollBar
    End Sub

    ' The page's scroll bar in the app's theme: Windows' dark scroll bar in dark mode, not a white one
    <Runtime.InteropServices.DllImport("uxtheme.dll", CharSet:=Runtime.InteropServices.CharSet.Unicode)>
    Private Shared Function SetWindowTheme(hwnd As IntPtr, appName As String, idList As String) As Integer
    End Function

    Private Sub ThemeScrollBar()
        If Not IsHandleCreated Then Return
        Try
            SetWindowTheme(Handle, If(Brand.Dark, "DarkMode_Explorer", "Explorer"), Nothing)
        Catch
        End Try
    End Sub

    Protected Overrides Sub OnHandleCreated(e As EventArgs)
        MyBase.OnHandleCreated(e)
        ThemeScrollBar()
    End Sub

    ' every child is drawn into one picture before it reaches the screen
    Protected Overrides ReadOnly Property CreateParams As CreateParams
        Get
            Dim cp = MyBase.CreateParams
            cp.ExStyle = cp.ExStyle Or WS_EX_COMPOSITED
            Return cp
        End Get
    End Property

    ' True while the page is gliding (layout that follows a card's move can wait)
    Public ReadOnly Property Scrolling As Boolean
        Get
            Return glide.Enabled
        End Get
    End Property

    Private ReadOnly Property MaxScroll As Integer
        Get
            Return Math.Max(0, DisplayRectangle.Height - ClientSize.Height)
        End Get
    End Property

    ' a click on a field keeps the page where it is
    Protected Overrides Function ScrollToControl(activeControl As Control) As Point
        Return AutoScrollPosition
    End Function

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        ScrollByWheel(e.Delta)
        If TypeOf e Is HandledMouseEventArgs Then CType(e, HandledMouseEventArgs).Handled = True
    End Sub

    ' One notch of the wheel is about three lines of text; a touchpad sends smaller steps
    Public Function ScrollByWheel(delta As Integer) As Boolean
        If Not AutoScroll OrElse MaxScroll <= 0 Then Return False
        If Not glide.Enabled Then pos = -AutoScrollPosition.Y
        Dim start = If(glide.Enabled AndAlso target >= 0, target, CInt(Math.Round(pos)))
        Dim stepPx = CInt(Math.Round(-delta / 120.0 * Px(115)))
        target = Math.Max(0, Math.Min(MaxScroll, start + stepPx))
        If target = CInt(Math.Round(pos)) Then Return True
        lastTick = DateTime.UtcNow
        glide.Start()
        Return True
    End Function

    ' where the glide is now (kept here: the page reports its position only after it moved)
    Private pos As Double

    Private Sub glide_Tick(sender As Object, e As EventArgs) Handles glide.Tick
        target = Math.Max(0, Math.Min(MaxScroll, target))
        Dim remaining = target - pos
        If Math.Abs(remaining) <= 1 Then
            pos = target
            AutoScrollPosition = New Point(-AutoScrollPosition.X, target)
            glide.Stop()
            target = -1
            Invalidate(True)
            Return
        End If
        ' the same speed on a slow or a fast timer: about 35% of the way every 16 ms
        Dim ms = Math.Max(8.0, Math.Min(50.0, (DateTime.UtcNow - lastTick).TotalMilliseconds))
        lastTick = DateTime.UtcNow
        Dim f = 1 - Math.Pow(0.65, ms / 16.0)
        Dim moveBy = remaining * f
        If Math.Abs(moveBy) < 1 Then moveBy = Math.Sign(remaining)
        pos += moveBy
        AutoScrollPosition = New Point(-AutoScrollPosition.X, CInt(Math.Round(pos)))
        Invalidate(ThumbTrack(), False)
    End Sub

    ' a scroll bar dragged by hand: the glide starts from there next time
    Protected Overrides Sub OnScroll(se As ScrollEventArgs)
        MyBase.OnScroll(se)
        If Not glide.Enabled Then pos = -AutoScrollPosition.Y
        Invalidate(ThumbTrack(), False)
    End Sub

    ' ---- a thin painted scroll bar in place of the Windows one (the lesson screen's look) ----
    <Runtime.InteropServices.DllImport("user32.dll", EntryPoint:="GetWindowLongW")>
    Private Shared Function GetWindowLong(hwnd As IntPtr, index As Integer) As Integer
    End Function
    <Runtime.InteropServices.DllImport("user32.dll", EntryPoint:="SetWindowLongW")>
    Private Shared Function SetWindowLong(hwnd As IntPtr, index As Integer, value As Integer) As Integer
    End Function
    Private Const GWL_STYLE As Integer = -16, WS_VSCROLL As Integer = &H200000, WS_HSCROLL As Integer = &H100000
    Private Const WM_NCCALCSIZE As Integer = &H83

    ' The page still scrolls (AutoScroll keeps its range); only Windows' bar is not drawn
    Protected Overrides Sub WndProc(ByRef m As Message)
        If m.Msg = WM_NCCALCSIZE AndAlso IsHandleCreated Then
            Dim style = GetWindowLong(Handle, GWL_STYLE)
            If (style And (WS_VSCROLL Or WS_HSCROLL)) <> 0 Then SetWindowLong(Handle, GWL_STYLE, style And Not (WS_VSCROLL Or WS_HSCROLL))
        End If
        MyBase.WndProc(m)
    End Sub

    ' the strip on the end side where the thumb runs, in client coordinates
    Private Function ThumbTrack() As Rectangle
        Dim w = Math.Max(6, Px(8))
        Return New Rectangle(If(Lang.Hebrew, Px(3), ClientSize.Width - w - Px(3)), Px(6), w, Math.Max(0, ClientSize.Height - Px(12)))
    End Function

    Private Function ThumbRect() As Rectangle
        Dim t = ThumbTrack()
        If MaxScroll <= 0 OrElse t.Height <= 0 Then Return Rectangle.Empty
        Dim total = DisplayRectangle.Height
        Dim h = Math.Max(Px(36), CInt(t.Height * ClientSize.Height / Math.Max(1, total)))
        Dim y = t.Y + CInt((t.Height - h) * (-AutoScrollPosition.Y) / Math.Max(1, MaxScroll))
        Return New Rectangle(t.X + (t.Width - Px(6)) \ 2, y, Px(6), h)
    End Function

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        MyBase.OnPaint(e)
        If Not AutoScroll Then Return
        Dim r = ThumbRect()
        If r.IsEmpty Then Return
        Smooth(e.Graphics)
        Using b As New SolidBrush(If(dragging OrElse thumbHot, InkSoft, Mix(Line, InkSoft, 0.25)))
            Using rr = RoundRect(r, r.Width / 2.0F) : e.Graphics.FillPath(b, rr) : End Using
        End Using
    End Sub

    Private dragging As Boolean, thumbHot As Boolean, dragFrom As Integer, dragStart As Integer

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        MyBase.OnMouseDown(e)
        Dim r = ThumbRect()
        If r.IsEmpty OrElse Not ThumbTrack().Contains(e.Location) Then Return
        If Not r.Contains(e.Location) Then
            ' a click on the track moves one page that way
            ScrollByWheel(If(e.Y < r.Y, 1, -1) * CInt(120 * ClientSize.Height / Px(115) * 0.8))
            Return
        End If
        glide.Stop() : target = -1
        dragging = True : dragFrom = e.Y : dragStart = -AutoScrollPosition.Y
        Capture = True
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        MyBase.OnMouseMove(e)
        If dragging Then
            Dim t = ThumbTrack(), r = ThumbRect()
            Dim room = Math.Max(1, t.Height - r.Height)
            Dim y = Math.Max(0, Math.Min(MaxScroll, dragStart + CInt((e.Y - dragFrom) * MaxScroll / room)))
            pos = y
            AutoScrollPosition = New Point(-AutoScrollPosition.X, y)
            Invalidate(ThumbTrack(), False)
            Return
        End If
        Dim hot = ThumbRect().Contains(e.Location)
        If hot <> thumbHot Then thumbHot = hot : Invalidate(ThumbTrack(), False)
    End Sub

    Protected Overrides Sub OnMouseUp(e As MouseEventArgs)
        MyBase.OnMouseUp(e)
        If dragging Then dragging = False : Capture = False : Invalidate(ThumbTrack(), False)
    End Sub

    ' The page around a control, for fields that pass the wheel on
    Public Shared Function ForwardWheel(from As Control, delta As Integer) As Boolean
        Dim p = from.Parent
        Do While p IsNot Nothing
            Dim sp = TryCast(p, SmoothScrollPanel)
            If sp IsNot Nothing AndAlso sp.ScrollByWheel(delta) Then Return True
            p = p.Parent
        Loop
        Return False
    End Function

    Protected Overrides Sub Dispose(disposing As Boolean)
        If disposing Then
            glide.Dispose()
            RemoveHandler Brand.ThemeChanged, AddressOf ThemeScrollBar
        End If
        MyBase.Dispose(disposing)
    End Sub

End Class

' ---------------------------------------------------------------------------
' A label whose text always fits: on one line it gets smaller, in a taller label it wraps
' (and gets smaller if even that is not enough). Starts on the right in Hebrew; the
' horizontal part of TextAlign only matters for Center.
Public Class FitLabel
    Inherits Label

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or
                 ControlStyles.ResizeRedraw Or ControlStyles.SupportsTransparentBackColor, True)
        UseMnemonic = False
        AutoSize = False
    End Sub

    ' True: set against the far side (a value next to its label)
    Public Property AlignEnd As Boolean

    ' False for a form label: its column is sized to the widest label, so it is never shrunk
    ' (one size in a column); a long text wraps instead
    Public Property Fit As Boolean = True

    Protected Overrides Sub OnTextChanged(e As EventArgs)
        MyBase.OnTextChanged(e)
        Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        g.Clear(If(BackColor = Color.Transparent, BackOf(Me), BackColor))
        If String.IsNullOrEmpty(Text) Then Return
        Dim a = TextAlign
        Dim h As Brand.TextAlign
        If a = ContentAlignment.TopCenter OrElse a = ContentAlignment.MiddleCenter OrElse a = ContentAlignment.BottomCenter Then
            h = Brand.TextAlign.Center
        ElseIf RightToLeft = RightToLeft.No AndAlso Lang.Hebrew Then
            ' set left to right on purpose (English release notes, an example address): the
            ' side is the one TextAlign names
            Select Case a
                Case ContentAlignment.TopRight, ContentAlignment.MiddleRight, ContentAlignment.BottomRight : h = Brand.TextAlign.Right
                Case Else : h = Brand.TextAlign.Left
            End Select
        Else
            h = If(AlignEnd, Brand.TextAlign.End, Brand.TextAlign.Start)
        End If
        Dim v As VAlign
        Select Case a
            Case ContentAlignment.TopLeft, ContentAlignment.TopCenter, ContentAlignment.TopRight : v = VAlign.Top
            Case ContentAlignment.BottomLeft, ContentAlignment.BottomCenter, ContentAlignment.BottomRight : v = VAlign.Bottom
            Case Else : v = VAlign.Middle
        End Select
        Dim wrap = If(Fit, WrapsIn(Text, Font, Width - Padding.Horizontal, Height - Padding.Vertical), True)
        Dim fore = If(Enabled, ForeColor, Mix(ForeColor, BackColor, 0.45))
        Dim r = New Rectangle(Padding.Left, Padding.Top, Width - Padding.Horizontal, Height - Padding.Vertical)
        Brand.DrawText(g, Text, Font, fore, r, h, wrap, v, fit:=Fit)
    End Sub

End Class

' ---------------------------------------------------------------------------
' A check box drawn as a switch (the default, as in Windows 11 settings) or as a rounded box.
Public Class BrandCheck
    Inherits CheckBox

    ' False: a rounded box with a check mark, for "remember my choice" and lists of choices
    Public Property IsSwitch As Boolean = True
    Private hot As Boolean

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or
                 ControlStyles.ResizeRedraw Or ControlStyles.SupportsTransparentBackColor, True)
        AutoSize = False
        Cursor = Cursors.Hand
        UseMnemonic = False
    End Sub

    Protected Overrides Sub OnCheckedChanged(e As EventArgs)
        MyBase.OnCheckedChanged(e)
        Invalidate()
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnEnabledChanged(e As EventArgs)
        MyBase.OnEnabledChanged(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Dim back = If(BackColor = Color.Transparent, BackOf(Me), BackColor)
        g.Clear(back)
        Dim rtl = Lang.Hebrew
        Dim ts = Math.Min(1.25, CDbl(Brand.TextScale))           ' grows with the text size, as the fields do
        Dim gw = If(IsSwitch, Px(38 * ts), Px(19 * ts)), gh = If(IsSwitch, Px(22 * ts), Px(19 * ts))
        ' the switch sits beside the first line of text
        Dim lineH = Math.Min(Height, Math.Max(gh + Px(6), Font.Height + Px(6)))
        Dim gy = (lineH - gh) \ 2
        If Height < Font.Height * 1.8 Then gy = (Height - gh) \ 2
        Dim gx = If(rtl, Width - gw - Px(2), Px(2))
        Dim glyph As New RectangleF(gx, gy, gw, gh)
        Dim fade = Function(c As Color) If(Enabled, c, Mix(c, back, 0.55))
        If IsSwitch Then
            ' the lesson screen's .sw: a gray track when off (rgba(127,127,127,.42)), --ok green when on, a white knob
            Dim track = If(Checked, Green, Mix(back, Color.FromArgb(127, 127, 127), If(hot, 0.52F, 0.42F)))
            Using b As New SolidBrush(fade(track)), path = RoundRect(glyph, gh / 2.0F) : g.FillPath(b, path) : End Using
            Dim k = gh - Px(6)
            ' "on" moves the knob toward the end of the line: right in English, left in Hebrew
            Dim kx = If(Checked Xor rtl, glyph.Right - k - Px(3), glyph.X + Px(3))
            Using b As New SolidBrush(fade(Color.White))
                g.FillEllipse(b, kx, glyph.Y + Px(3), k, k)
            End Using
        Else
            If Checked Then
                Using b As New SolidBrush(fade(Choice)), path = RoundRect(glyph, Px(5)) : g.FillPath(b, path) : End Using
                Using p As New Pen(fade(OnBlue), Math.Max(1.6F, Px(2))) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round, .LineJoin = LineJoin.Round}
                    g.DrawLines(p, {New PointF(glyph.X + gw * 0.25F, glyph.Y + gh * 0.52F), New PointF(glyph.X + gw * 0.43F, glyph.Y + gh * 0.7F), New PointF(glyph.X + gw * 0.76F, glyph.Y + gh * 0.32F)})
                End Using
            Else
                Using b As New SolidBrush(InputFill), p As New Pen(fade(If(hot, Blue, EdgeLine)), Math.Max(1.0F, Px(1.4))), path = RoundRect(glyph, Px(5))
                    g.FillPath(b, path) : g.DrawPath(p, path)
                End Using
            End If
        End If
        If Focused AndAlso ShowFocusCues Then
            Dim fr = glyph
            fr.Inflate(Px(3), Px(3))
            FocusRing(g, fr, fr.Height / 2.0F)
        End If
        Dim tx = gw + Px(10)
        Dim r = New Rectangle(If(rtl, 0, tx), 0, Width - tx - Px(2), Height)
        Dim wrap = WrapsIn(Text, Font, r.Width, Height)
        DrawText(g, Text, Font, fade(ForeColor), r, Brand.TextAlign.Start, wrap, If(wrap AndAlso Height > lineH * 2, VAlign.Top, VAlign.Middle))
    End Sub

End Class

' ---------------------------------------------------------------------------
' A radio button: a ring, gold in the middle when chosen.
Public Class BrandRadio
    Inherits RadioButton

    Private hot As Boolean

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or
                 ControlStyles.ResizeRedraw Or ControlStyles.SupportsTransparentBackColor, True)
        AutoSize = False
        Cursor = Cursors.Hand
        UseMnemonic = False
    End Sub

    Protected Overrides Sub OnCheckedChanged(e As EventArgs)
        MyBase.OnCheckedChanged(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Dim back = If(BackColor = Color.Transparent, BackOf(Me), BackColor)
        g.Clear(back)
        Dim rtl = Lang.Hebrew
        Dim d = Px(19)
        Dim gy = If(Height < Font.Height * 1.8, (Height - d) \ 2, Math.Max(0, (Font.Height + Px(6) - d) \ 2))
        Dim ring As New RectangleF(If(rtl, Width - d - Px(2), Px(2)), gy, d, d)
        Using b As New SolidBrush(InputFill) : g.FillEllipse(b, ring) : End Using
        Using p As New Pen(If(Checked, Choice, If(hot, Blue, EdgeLine)), Math.Max(1.2F, Px(If(Checked, 2.2, 1.4)))) : g.DrawEllipse(p, ring) : End Using
        If Checked Then
            Dim inner = ring
            inner.Inflate(-Px(5), -Px(5))
            Using b As New SolidBrush(Choice) : g.FillEllipse(b, inner) : End Using
        End If
        If Focused AndAlso ShowFocusCues Then
            Dim fr = ring
            fr.Inflate(Px(3), Px(3))
            FocusRing(g, fr, fr.Height / 2.0F)
        End If
        Dim tx = d + Px(10)
        Dim r = New Rectangle(If(rtl, 0, tx), 0, Width - tx - Px(2), Height)
        Dim wrap = WrapsIn(Text, Font, r.Width, Height)
        DrawText(g, Text, Font, If(Enabled, ForeColor, Mix(ForeColor, back, 0.55)), r, Brand.TextAlign.Start, wrap, If(wrap AndAlso Height >= Font.Height * 1.8, VAlign.Top, VAlign.Middle))
    End Sub

End Class

' ---------------------------------------------------------------------------
' A drop-down list: a rounded field with a chevron, the list in the palette's colors.
' The height asked for by the layout sets the row height, so it lines up with the labels.
Public Class BrandCombo
    Inherits ComboBox

    Private hot As Boolean
    Private sizing As Boolean

    Public Sub New()
        DrawMode = DrawMode.OwnerDrawFixed
        DropDownStyle = ComboBoxStyle.DropDownList
        FlatStyle = FlatStyle.Flat
        IntegralHeight = False
        MaxDropDownItems = 12
        Cursor = Cursors.Hand
    End Sub

    Protected Overrides Sub SetBoundsCore(x As Integer, y As Integer, width As Integer, height As Integer, specified As BoundsSpecified)
        If Not sizing AndAlso (specified And BoundsSpecified.Height) <> 0 AndAlso height > 0 Then
            sizing = True
            Try
                Dim ih = Math.Max(Font.Height + 2, height - 6)
                If ItemHeight <> ih Then ItemHeight = ih
            Finally
                sizing = False
            End Try
        End If
        MyBase.SetBoundsCore(x, y, width, height, specified)
    End Sub

    Protected Overrides Sub OnFontChanged(e As EventArgs)
        MyBase.OnFontChanged(e)
        If ItemHeight < Font.Height + 2 Then ItemHeight = Font.Height + 2
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnSelectedIndexChanged(e As EventArgs)
        MyBase.OnSelectedIndexChanged(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnDropDownClosed(e As EventArgs)
        MyBase.OnDropDownClosed(e) : Invalidate()
    End Sub

    ' The open list is as wide as its longest entry
    Protected Overrides Sub OnDropDown(e As EventArgs)
        Dim w = Width
        For Each it In Items
            w = Math.Max(w, TextWidth(GetItemText(it), Font) + Px(36))
        Next
        Dim screenW = Screen.FromControl(Me).WorkingArea.Width
        DropDownWidth = Math.Min(w, screenW \ 2)
        MyBase.OnDropDown(e)
    End Sub

    Protected Overrides Sub OnDrawItem(e As DrawItemEventArgs)
        If e.Index < 0 Then Return
        Dim g = e.Graphics
        Dim sel = (e.State And DrawItemState.Selected) <> 0
        Dim edit = (e.State And DrawItemState.ComboBoxEdit) <> 0
        Using b As New SolidBrush(If(sel AndAlso Not edit, Chip, InputFill)) : g.FillRectangle(b, e.Bounds) : End Using
        Dim r = Rectangle.Inflate(e.Bounds, -Px(10), 0)
        DrawText(g, GetItemText(Items(e.Index)), Font, InputInk, r, Brand.TextAlign.Start)
    End Sub

    Protected Overrides Sub WndProc(ByRef m As Message)
        ' the wheel over a closed list scrolls the page; it changes the choice only while the
        ' list has the keyboard and there is no page to scroll
        If m.Msg = WM_MOUSEWHEEL AndAlso Not DroppedDown Then
            If SmoothScrollPanel.ForwardWheel(Me, WheelDelta(m)) OrElse Not Focused Then
                m.Result = IntPtr.Zero
                Return
            End If
        End If
        If m.Msg = WM_PAINT AndAlso IsHandleCreated Then
            Dim ps As New PAINTSTRUCT()
            Dim hdc = BeginPaint(Handle, ps)
            Try
                Using g = Graphics.FromHdc(hdc)
                    PaintFace(g)
                End Using
            Finally
                EndPaint(Handle, ps)
            End Try
            m.Result = IntPtr.Zero
            Return
        End If
        MyBase.WndProc(m)
    End Sub

    ' The closed field, drawn whole (the Windows field cannot take these colors)
    Private Sub PaintFace(target As Graphics)
        If Width <= 0 OrElse Height <= 0 Then Return
        ' an opaque bitmap: Windows draws text onto it the same way as onto the screen
        Using bmp As New Bitmap(Width, Height, Imaging.PixelFormat.Format24bppRgb)
            Using g = Graphics.FromImage(bmp)
                Smooth(g)
                Dim back = BackOf(Me)
                g.Clear(back)
                Dim r As New RectangleF(0.5F, 0.5F, Width - 1.5F, Height - 1.5F)
                Dim radius = Px(8)
                Dim fill = If(Enabled, If(hot AndAlso Not DroppedDown, Mix(InputFill, Blue, 0.04), InputFill), Mix(InputFill, back, 0.5))
                Using b As New SolidBrush(fill), rr = RoundRect(r, radius) : g.FillPath(b, rr) : End Using
                Dim active = Focused OrElse DroppedDown
                Using p As New Pen(If(active, Blue, If(hot, Mix(EdgeLine, Blue, 0.4), EdgeLine)), If(active, Math.Max(1.5F, Px(1.6)), 1.0F))
                    Using rr = RoundRect(r, radius) : g.DrawPath(p, rr) : End Using
                End Using
                Dim rtl = Lang.Hebrew
                Dim cw = Px(30)
                Dim chevX = If(rtl, cw / 2.0F + Px(2), Width - cw / 2.0F - Px(2))
                Chevron(g, chevX, Height / 2.0F, Px(10), If(Enabled, Ink, Mix(Ink, back, 0.5)), DroppedDown)
                Dim tr = New Rectangle(If(rtl, cw, Px(10)), 0, Width - cw - Px(10), Height)
                Dim textInk = If(Enabled, InputInk, Mix(InputInk, back, 0.5))
                If SelectedIndex >= 0 AndAlso DropDownStyle = ComboBoxStyle.DropDownList Then DrawText(g, GetItemText(SelectedItem), Font, textInk, tr, Brand.TextAlign.Start)
            End Using
            target.DrawImageUnscaled(bmp, 0, 0)
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' A text box in the look of the drop-down lists: a rounded field with room inside, the
' palette's border (blue while typing in it), and one line of text in the middle of the
' row the layout gives it. The frame is drawn around the Windows edit field (its
' non-client area), so typing, selecting and pasting stay exactly as Windows does them.
' Ltr: for addresses, tokens and numbers, which read left to right in Hebrew too.
Public Class BrandInput
    Inherits TextBox

    Private Const WM_NCCALCSIZE As Integer = &H83
    Private Const SWP_FRAMECHANGED As Integer = &H20, SWP_NOMOVE As Integer = &H2, SWP_NOSIZE As Integer = &H1, SWP_NOZORDER As Integer = &H4

    <StructLayout(LayoutKind.Sequential)>
    Private Structure RECT
        Public Left, Top, Right, Bottom As Integer
    End Structure

    <DllImport("user32.dll")>
    Private Shared Function SetWindowPos(hWnd As IntPtr, after As IntPtr, x As Integer, y As Integer, cx As Integer, cy As Integer, flags As Integer) As Boolean
    End Function

    Private hot As Boolean
    Private ltrValue As Boolean

    Public Sub New()
        BorderStyle = BorderStyle.None
        AutoSize = False
    End Sub

    Public Property Ltr As Boolean
        Get
            Return ltrValue
        End Get
        Set(value As Boolean)
            ltrValue = value
            RightToLeft = If(value, RightToLeft.No, RightToLeft.Inherit)
        End Set
    End Property

    Protected Overrides Sub OnParentChanged(e As EventArgs)
        MyBase.OnParentChanged(e)
        If ltrValue Then RightToLeft = RightToLeft.No
    End Sub

    ' the room between the frame and the text
    Private ReadOnly Property PadX As Integer
        Get
            Return Px(9)
        End Get
    End Property

    Private Function PadY(totalHeight As Integer) As Integer
        If Multiline Then Return Px(6)
        Return Math.Max(Px(2), (totalHeight - (FontHeight + 2)) \ 2)
    End Function

    Protected Overrides Sub SetBoundsCore(x As Integer, y As Integer, width As Integer, height As Integer, specified As BoundsSpecified)
        ' never lower than one line of text and its frame
        If (specified And BoundsSpecified.Height) <> 0 AndAlso Not Multiline Then height = Math.Max(height, FontHeight + Px(12))
        MyBase.SetBoundsCore(x, y, width, height, specified)
    End Sub

    Private Sub RecalcFrame()
        If IsHandleCreated Then SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, SWP_FRAMECHANGED Or SWP_NOMOVE Or SWP_NOSIZE Or SWP_NOZORDER)
    End Sub

    Protected Overrides Sub OnHandleCreated(e As EventArgs)
        MyBase.OnHandleCreated(e)
        RecalcFrame()
    End Sub

    Protected Overrides Sub OnSizeChanged(e As EventArgs)
        MyBase.OnSizeChanged(e)
        RecalcFrame()
    End Sub

    Protected Overrides Sub OnFontChanged(e As EventArgs)
        MyBase.OnFontChanged(e)
        RecalcFrame()
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : PaintFrame() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : PaintFrame() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : PaintFrame()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : PaintFrame()
    End Sub

    Protected Overrides Sub OnEnabledChanged(e As EventArgs)
        MyBase.OnEnabledChanged(e) : PaintFrame()
    End Sub

    Protected Overrides Sub OnBackColorChanged(e As EventArgs)
        MyBase.OnBackColorChanged(e) : PaintFrame()
    End Sub

    Protected Overrides Sub WndProc(ByRef m As Message)
        Select Case m.Msg
            Case WM_NCCALCSIZE
                ' Windows works out the edit field (and scroll bars, if any) first; then the
                ' room for the frame is taken from all four sides
                MyBase.WndProc(m)
                If m.LParam = IntPtr.Zero Then Return
                Dim r = Marshal.PtrToStructure(Of RECT)(m.LParam)
                Dim py = PadY(Height)
                r.Left += PadX : r.Right -= PadX : r.Top += py : r.Bottom -= py
                If r.Right < r.Left Then r.Right = r.Left
                If r.Bottom < r.Top Then r.Bottom = r.Top
                Marshal.StructureToPtr(r, m.LParam, False)
                Return
            Case WM_NCPAINT
                MyBase.WndProc(m)       ' scroll bars of a multi-line box
                PaintFrame()
                m.Result = IntPtr.Zero
                Return
        End Select
        MyBase.WndProc(m)
    End Sub

    Private Sub PaintFrame()
        If Not IsHandleCreated OrElse Width <= 0 OrElse Height <= 0 Then Return
        Dim hdc = GetWindowDC(Handle)
        If hdc = IntPtr.Zero Then Return
        Try
            Using g = Graphics.FromHdc(hdc)
                ' everything but the edit field itself (and its scroll bars)
                Dim py = PadY(Height)
                g.ExcludeClip(New Rectangle(PadX, py, Width - PadX * 2, Height - py * 2))
                Using bmp As New Bitmap(Width, Height, Imaging.PixelFormat.Format24bppRgb)
                    Using bg = Graphics.FromImage(bmp)
                        Smooth(bg)
                        Dim back = BackOf(Me)
                        bg.Clear(back)
                        Dim r As New RectangleF(0.5F, 0.5F, Width - 1.5F, Height - 1.5F)
                        Dim radius = Px(8)
                        Using b As New SolidBrush(BackColor), rr = RoundRect(r, radius) : bg.FillPath(b, rr) : End Using
                        Dim edge = If(Focused, Blue, If(hot, Mix(EdgeLine, Blue, 0.4), EdgeLine))
                        If Not Enabled Then edge = Mix(EdgeLine, back, 0.4)
                        Using p As New Pen(edge, If(Focused, Math.Max(1.5F, Px(1.6)), 1.0F)), rr = RoundRect(r, radius) : bg.DrawPath(p, rr) : End Using
                    End Using
                    g.DrawImageUnscaled(bmp, 0, 0)
                End Using
            End Using
        Finally
            ReleaseDC(Handle, hdc)
        End Try
    End Sub

End Class

' ---------------------------------------------------------------------------
' A number box: the palette's border and two small chevrons in place of the grey arrows.
' Numbers read left to right in Hebrew too.
Public Class BrandNumber
    Inherits NumericUpDown

    Private hot As Boolean

    Public Sub New()
        ' no Windows frame: the card under it draws the same rounded box as the text boxes (PaintFrame)
        BorderStyle = BorderStyle.None
        RightToLeft = RightToLeft.No
        AddHandler ControlAdded, Sub(s, e) HookButtons()
        HookButtons()
        AddHandler GotFocus, Sub() Parent?.Invalidate(FrameRect(), False)
        AddHandler LostFocus, Sub() Parent?.Invalidate(FrameRect(), False)
    End Sub

    Private frameParent As Control

    ' the box around the number, in the parent's coordinates
    Private Function FrameRect() As Rectangle
        Return Rectangle.Inflate(Bounds, Px(6), Px(5))
    End Function

    Private Sub PaintFrame(sender As Object, e As PaintEventArgs)
        If Not Visible Then Return
        Dim g = e.Graphics
        Smooth(g)
        Dim r As RectangleF = FrameRect()
        r.Width -= 1 : r.Height -= 1
        Using b As New SolidBrush(If(Enabled, InputFill, Mix(InputFill, Parent.BackColor, 0.5))), rr = RoundRect(r, Px(8)) : g.FillPath(b, rr) : End Using
        Using p As New Pen(If(ContainsFocus, Blue, If(hot, Mix(EdgeLine, Blue, 0.4), EdgeLine)), If(ContainsFocus, Math.Max(1.5F, Px(1.6)), 1.0F))
            Using rr = RoundRect(r, Px(8)) : g.DrawPath(p, rr) : End Using
        End Using
    End Sub

    ' the text and the spin buttons follow the reading direction, as in TimeBox
    Public Sub Mirror(rtl As Boolean)
        TextAlign = If(rtl, HorizontalAlignment.Right, HorizontalAlignment.Left)
        UpDownAlign = If(rtl, LeftRightAlignment.Left, LeftRightAlignment.Right)
    End Sub

    Private hooked As Control

    Private Sub HookButtons()
        For Each c As Control In Controls
            If c.GetType().Name.Contains("UpDownButtons") AndAlso c IsNot hooked Then
                hooked = c
                AddHandler c.Paint, AddressOf PaintButtons
                AddHandler c.MouseEnter, Sub() c.Invalidate()
                AddHandler c.MouseLeave, Sub() c.Invalidate()
                AddHandler c.MouseUp, Sub() c.Invalidate()
            End If
        Next
    End Sub

    Protected Overrides Sub OnParentChanged(e As EventArgs)
        MyBase.OnParentChanged(e)
        RightToLeft = RightToLeft.No
        If frameParent IsNot Nothing Then RemoveHandler frameParent.Paint, AddressOf PaintFrame
        frameParent = Parent
        If frameParent IsNot Nothing Then AddHandler frameParent.Paint, AddressOf PaintFrame
        BackColor = InputFill
    End Sub

    Protected Overrides Sub OnMove(e As EventArgs)
        MyBase.OnMove(e)
        Parent?.Invalidate()
    End Sub

    Protected Overrides Sub SetBoundsCore(x As Integer, y As Integer, width As Integer, height As Integer, specified As BoundsSpecified)
        If (specified And BoundsSpecified.Height) <> 0 Then
            Dim ph = PreferredHeight
            If height > ph Then
                If (specified And BoundsSpecified.Y) <> 0 Then y += (height - ph) \ 2
                height = ph
            End If
        End If
        MyBase.SetBoundsCore(x, y, width, height, specified)
    End Sub

    Private Sub PaintButtons(sender As Object, e As PaintEventArgs)
        Dim c = CType(sender, Control)
        Dim g = e.Graphics
        Smooth(g)
        Using b As New SolidBrush(BackColor) : g.FillRectangle(b, c.ClientRectangle) : End Using
        Dim inside = c.RectangleToScreen(c.ClientRectangle).Contains(Control.MousePosition)
        Dim arrowInk = If(Enabled, If(inside, Blue, Ink), Mix(Ink, BackColor, 0.5))
        Dim cx = c.Width / 2.0F, s = Math.Min(c.Width * 0.5F, Px(9))
        Chevron(g, cx, c.Height * 0.3F, s, arrowInk, up:=True)
        Chevron(g, cx, c.Height * 0.72F, s, arrowInk)
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : Parent?.Invalidate(FrameRect(), False) : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : Parent?.Invalidate(FrameRect(), False) : MyBase.OnMouseLeave(e)
    End Sub

    ' the wheel changes the number only while typing in it; otherwise it scrolls the page
    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        If Not ContainsFocus Then
            SmoothScrollPanel.ForwardWheel(Me, e.Delta)
            If TypeOf e Is HandledMouseEventArgs Then CType(e, HandledMouseEventArgs).Handled = True
            Return
        End If
        MyBase.OnMouseWheel(e)
    End Sub

    Protected Overrides Sub OnEnter(e As EventArgs)
        MyBase.OnEnter(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLeave(e As EventArgs)
        MyBase.OnLeave(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        MyBase.OnPaint(e)
        Using p As New Pen(If(ContainsFocus, Blue, If(hot, Mix(EdgeLine, Blue, 0.4), EdgeLine)))
            e.Graphics.DrawRectangle(p, 0, 0, Width - 1, Height - 1)
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' A time (hours and minutes), in place of the Windows time picker that cannot take the
' palette. Click the hours or the minutes, then type, use the arrow keys, the wheel or the
' chevrons. The value keeps today's date, as the picker did.
Public Class TimeBox
    Inherits Control

    Public Event ValueChanged As EventHandler

    Private time As TimeSpan = TimeSpan.FromHours(7)
    Private part As Integer          ' 0 = hours, 1 = minutes
    Private typed As String = ""
    Private hot As Boolean

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or
                 ControlStyles.ResizeRedraw Or ControlStyles.Selectable Or ControlStyles.StandardClick, True)
        TabStop = True
        Cursor = Cursors.Hand
    End Sub

    Public Property Value As DateTime
        Get
            Return DateTime.Today.Add(time)
        End Get
        Set(v As DateTime)
            SetTime(New TimeSpan(v.Hour, v.Minute, 0))
        End Set
    End Property

    Private Sub SetTime(t As TimeSpan)
        If t = time Then Return
        time = t
        Invalidate()
        RaiseEvent ValueChanged(Me, EventArgs.Empty)
    End Sub

    Private Sub StepBy(d As Integer)
        typed = ""
        If part = 0 Then
            SetTime(New TimeSpan((time.Hours + d + 24) Mod 24, time.Minutes, 0))
        Else
            SetTime(New TimeSpan(time.Hours, (time.Minutes + d + 60) Mod 60, 0))
        End If
    End Sub

    Private ReadOnly Property ArrowW As Integer
        Get
            Return Px(26)
        End Get
    End Property

    ' the chevrons sit at the end of the field: right in English, left in Hebrew
    Private Function ArrowRect() As Rectangle
        Return If(Lang.Hebrew, New Rectangle(0, 0, ArrowW, Height), New Rectangle(Width - ArrowW, 0, ArrowW, Height))
    End Function

    Private Function TextRect() As Rectangle
        Return If(Lang.Hebrew, New Rectangle(ArrowW, 0, Width - ArrowW, Height), New Rectangle(0, 0, Width - ArrowW, Height))
    End Function

    ' where the hours and the minutes are drawn (a time always reads left to right)
    Private Sub PartRects(g As Graphics, ByRef hours As Rectangle, ByRef minutes As Rectangle, ByRef colon As Rectangle)
        Dim tr = TextRect()
        Dim hw = TextRenderer.MeasureText(g, "00", Font, Size.Empty, TextFormatFlags.NoPadding).Width
        Dim cw = TextRenderer.MeasureText(g, ":", Font, Size.Empty, TextFormatFlags.NoPadding).Width
        Dim total = hw * 2 + cw + Px(8)
        Dim x0 = tr.X + (tr.Width - total) \ 2
        hours = New Rectangle(x0, Px(4), hw + Px(4), Height - Px(8))
        colon = New Rectangle(hours.Right, 0, cw, Height)
        minutes = New Rectangle(colon.Right, Px(4), hw + Px(4), Height - Px(8))
    End Sub

    Protected Overrides Function IsInputKey(keyData As Keys) As Boolean
        Select Case keyData And Keys.KeyCode
            Case Keys.Up, Keys.Down, Keys.Left, Keys.Right : Return True
        End Select
        Return MyBase.IsInputKey(keyData)
    End Function

    Protected Overrides Sub OnKeyDown(e As KeyEventArgs)
        Select Case e.KeyCode
            Case Keys.Up : StepBy(1) : e.Handled = True
            Case Keys.Down : StepBy(-1) : e.Handled = True
            Case Keys.PageUp : StepBy(If(part = 0, 1, 10)) : e.Handled = True
            Case Keys.PageDown : StepBy(If(part = 0, -1, -10)) : e.Handled = True
            Case Keys.Left : part = 0 : typed = "" : Invalidate() : e.Handled = True
            Case Keys.Right : part = 1 : typed = "" : Invalidate() : e.Handled = True
        End Select
        MyBase.OnKeyDown(e)
    End Sub

    Protected Overrides Sub OnKeyPress(e As KeyPressEventArgs)
        If Char.IsDigit(e.KeyChar) Then
            typed &= e.KeyChar
            Dim n = CInt(typed)
            If part = 0 Then
                If n > 23 Then typed = e.KeyChar.ToString() : n = CInt(typed)
                SetTime(New TimeSpan(n, time.Minutes, 0))
                If typed.Length >= 2 OrElse n > 2 Then part = 1 : typed = ""
            Else
                If n > 59 Then typed = e.KeyChar.ToString() : n = CInt(typed)
                SetTime(New TimeSpan(time.Hours, n, 0))
                If typed.Length >= 2 Then typed = ""
            End If
            Invalidate()
            e.Handled = True
        ElseIf e.KeyChar = ":"c OrElse e.KeyChar = "."c Then
            part = 1 : typed = "" : Invalidate() : e.Handled = True
        End If
        MyBase.OnKeyPress(e)
    End Sub

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        MyBase.OnMouseDown(e)
        Focus()
        If ArrowRect().Contains(e.Location) Then
            StepBy(If(e.Y < Height \ 2, 1, -1))
            Return
        End If
        Using g = CreateGraphics()
            Dim h, m, c As Rectangle
            PartRects(g, h, m, c)
            part = If(e.X >= c.X + c.Width \ 2, 1, 0)
        End Using
        typed = ""
        Invalidate()
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        ' the wheel changes the time once the field was clicked; before that it scrolls the page
        If Focused OrElse Not SmoothScrollPanel.ForwardWheel(Me, e.Delta) Then StepBy(Math.Sign(e.Delta))
        If TypeOf e Is HandledMouseEventArgs Then CType(e, HandledMouseEventArgs).Handled = True
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        typed = ""
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnEnabledChanged(e As EventArgs)
        MyBase.OnEnabledChanged(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Dim back = BackOf(Me)
        g.Clear(back)
        Dim r As New RectangleF(0.5F, 0.5F, Width - 1.5F, Height - 1.5F)
        Using b As New SolidBrush(If(Enabled, InputFill, Mix(InputFill, back, 0.5))), rr = RoundRect(r, Px(8)) : g.FillPath(b, rr) : End Using
        Using p As New Pen(If(Focused, Blue, If(hot, Mix(EdgeLine, Blue, 0.4), EdgeLine)), If(Focused, Math.Max(1.5F, Px(1.6)), 1.0F))
            Using rr = RoundRect(r, Px(8)) : g.DrawPath(p, rr) : End Using
        End Using
        Dim h, m, c As Rectangle
        PartRects(g, h, m, c)
        If Focused Then
            Using b As New SolidBrush(Chip), rr = RoundRect(If(part = 0, h, m), Px(5)) : g.FillPath(b, rr) : End Using
        End If
        Dim textInk = If(Enabled, InputInk, Mix(InputInk, back, 0.5))
        Dim f = TextFormatFlags.NoPadding Or TextFormatFlags.VerticalCenter Or TextFormatFlags.HorizontalCenter Or TextFormatFlags.SingleLine
        TextRenderer.DrawText(g, time.Hours.ToString("00"), Font, h, textInk, f)
        TextRenderer.DrawText(g, ":", Font, c, textInk, f)
        TextRenderer.DrawText(g, time.Minutes.ToString("00"), Font, m, textInk, f)
        Dim a = ArrowRect()
        Using p As New Pen(LineSoft) : g.DrawLine(p, If(Lang.Hebrew, a.Right, a.X), Px(6), If(Lang.Hebrew, a.Right, a.X), Height - Px(6)) : End Using
        Dim s = Px(8)
        Chevron(g, a.X + a.Width / 2.0F, Height * 0.32F, s, textInk, up:=True)
        Chevron(g, a.X + a.Width / 2.0F, Height * 0.7F, s, textInk)
    End Sub

End Class

' ---------------------------------------------------------------------------
' A slider in place of the Windows track bar: a rounded track, gold up to the knob.
' In Hebrew it grows from right to left. Arrow keys, Page Up / Down, Home / End and the
' wheel move it too.
Public Class BrandSlider
    Inherits Control

    Public Event ValueChanged As EventHandler

    Private minValue As Integer = 0
    Private maxValue As Integer = 100
    Private current As Integer = 50
    Private dragging As Boolean
    Private hot As Boolean

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or
                 ControlStyles.ResizeRedraw Or ControlStyles.Selectable Or ControlStyles.StandardClick, True)
        TabStop = True
        Cursor = Cursors.Hand
    End Sub

    Public Property Minimum As Integer
        Get
            Return minValue
        End Get
        Set(v As Integer)
            minValue = v
            If maxValue < v Then maxValue = v
            Value = current
            Invalidate()
        End Set
    End Property

    Public Property Maximum As Integer
        Get
            Return maxValue
        End Get
        Set(v As Integer)
            maxValue = Math.Max(minValue, v)
            Value = current
            Invalidate()
        End Set
    End Property

    Public Property Value As Integer
        Get
            Return current
        End Get
        Set(v As Integer)
            v = Math.Max(minValue, Math.Min(maxValue, v))
            If v = current Then Return
            current = v
            Invalidate()
            RaiseEvent ValueChanged(Me, EventArgs.Empty)
        End Set
    End Property

    Private ReadOnly Property Knob As Integer
        Get
            Return Px(20)
        End Get
    End Property

    Private Function Fraction() As Single
        Return If(maxValue = minValue, 0.0F, CSng((current - minValue) / (maxValue - minValue)))
    End Function

    Private Function KnobX() As Single
        Dim span = Width - Knob
        Dim f = Fraction()
        Return If(Lang.Hebrew, span * (1 - f), span * f)
    End Function

    Private Sub ValueAt(x As Integer)
        Dim span = Math.Max(1, Width - Knob)
        Dim f = Math.Max(0.0, Math.Min(1.0, (x - Knob / 2.0) / span))
        If Lang.Hebrew Then f = 1 - f
        Value = CInt(Math.Round(minValue + f * (maxValue - minValue)))
    End Sub

    Protected Overrides Function IsInputKey(keyData As Keys) As Boolean
        Select Case keyData And Keys.KeyCode
            Case Keys.Up, Keys.Down, Keys.Left, Keys.Right : Return True
        End Select
        Return MyBase.IsInputKey(keyData)
    End Function

    Protected Overrides Sub OnKeyDown(e As KeyEventArgs)
        Dim towardEnd = If(Lang.Hebrew, Keys.Left, Keys.Right)
        Dim towardStart = If(Lang.Hebrew, Keys.Right, Keys.Left)
        Select Case e.KeyCode
            Case Keys.Up, towardEnd : Value += 1 : e.Handled = True
            Case Keys.Down, towardStart : Value -= 1 : e.Handled = True
            Case Keys.PageUp : Value += 10 : e.Handled = True
            Case Keys.PageDown : Value -= 10 : e.Handled = True
            Case Keys.Home : Value = minValue : e.Handled = True
            Case Keys.End : Value = maxValue : e.Handled = True
        End Select
        MyBase.OnKeyDown(e)
    End Sub

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        MyBase.OnMouseDown(e)
        Focus()
        If e.Button <> MouseButtons.Left Then Return
        dragging = True
        Capture = True
        ValueAt(e.X)
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        MyBase.OnMouseMove(e)
        If dragging Then ValueAt(e.X)
    End Sub

    Protected Overrides Sub OnMouseUp(e As MouseEventArgs)
        MyBase.OnMouseUp(e)
        dragging = False
        Capture = False
        Invalidate()
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        If Focused OrElse Not SmoothScrollPanel.ForwardWheel(Me, e.Delta) Then Value += Math.Sign(e.Delta) * 5
        If TypeOf e Is HandledMouseEventArgs Then CType(e, HandledMouseEventArgs).Handled = True
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(If(BackColor = Color.Transparent, BackOf(Me), BackColor))
        Dim k = Knob
        Dim th = Px(6)
        Dim cy = Height / 2.0F
        Dim track As New RectangleF(k / 2.0F, cy - th / 2.0F, Width - k, th)
        Using b As New SolidBrush(Chip), rr = RoundRect(track, th / 2.0F) : g.FillPath(b, rr) : End Using
        Dim kx = KnobX()
        Dim filled = If(Lang.Hebrew, New RectangleF(kx + k / 2.0F, track.Y, track.Right - kx - k / 2.0F, th), New RectangleF(track.X, track.Y, kx, th))
        If filled.Width > 0.5F Then Using b As New SolidBrush(If(Enabled, Gold, EdgeLine)), rr = RoundRect(filled, th / 2.0F) : g.FillPath(b, rr) : End Using
        Dim knobR As New RectangleF(kx, cy - k / 2.0F, k, k)
        Using b As New SolidBrush(CardFill) : g.FillEllipse(b, knobR) : End Using
        Using p As New Pen(If(Enabled, If(hot OrElse dragging, Mix(Gold, Ink, 0.15), Gold), EdgeLine), Math.Max(1.5F, Px(2.2))) : g.DrawEllipse(p, knobR) : End Using
        If Focused AndAlso ShowFocusCues Then
            Dim fr = knobR
            fr.Inflate(Px(3), Px(3))
            FocusRing(g, fr, fr.Height / 2.0F)
        End If
    End Sub

End Class

' ---------------------------------------------------------------------------
' A list with roomy rows, the palette's colors and a light border; each entry starts on
' the right in Hebrew.
Public Class BrandList
    Inherits ListBox

    Public Sub New()
        DrawMode = DrawMode.OwnerDrawFixed
        BorderStyle = BorderStyle.FixedSingle
        IntegralHeight = False
    End Sub

    Protected Overrides Sub OnFontChanged(e As EventArgs)
        MyBase.OnFontChanged(e)
        ItemHeight = Font.Height + Px(14)
    End Sub

    Protected Overrides Sub OnHandleCreated(e As EventArgs)
        MyBase.OnHandleCreated(e)
        ItemHeight = Font.Height + Px(14)
    End Sub

    Protected Overrides Sub OnDrawItem(e As DrawItemEventArgs)
        If e.Index < 0 Then Return
        Dim g = e.Graphics
        Smooth(g)
        Using b As New SolidBrush(InputFill) : g.FillRectangle(b, e.Bounds) : End Using
        Dim sel = (e.State And DrawItemState.Selected) <> 0
        Dim r = Rectangle.Inflate(e.Bounds, -Px(4), -Px(2))
        If sel Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(7)) : g.FillPath(b, rr) : End Using
        If sel Then
            Using b As New SolidBrush(Gold)
                Dim bar = If(Lang.Hebrew, New Rectangle(r.Right - Px(4), r.Y + Px(6), Px(3), r.Height - Px(12)), New Rectangle(r.X + Px(1), r.Y + Px(6), Px(3), r.Height - Px(12)))
                g.FillRectangle(b, bar)
            End Using
        End If
        DrawText(g, GetItemText(Items(e.Index)), Font, InputInk, Rectangle.Inflate(r, -Px(10), 0), Brand.TextAlign.Start)
    End Sub

    ' Drawn inside the empty list (for example "nobody answered"), instead of a blank box
    Public Property EmptyText As String = ""

    Protected Overrides Sub WndProc(ByRef m As Message)
        MyBase.WndProc(m)
        If m.Msg = &HF AndAlso Items.Count = 0 AndAlso EmptyText <> "" AndAlso IsHandleCreated Then
            Using g = Graphics.FromHwnd(Handle)
                DrawText(g, EmptyText, Font, InkSoft, Rectangle.Inflate(ClientRectangle, -Px(14), -Px(10)), Brand.TextAlign.Center, wrap:=True)
            End Using
        End If
        If m.Msg = WM_NCPAINT AndAlso IsHandleCreated Then
            Dim hdc = GetWindowDC(Handle)
            If hdc = IntPtr.Zero Then Return
            Try
                Using g = Graphics.FromHdc(hdc)
                    Using p As New Pen(EdgeLine) : g.DrawRectangle(p, 0, 0, Width - 1, Height - 1) : End Using
                End Using
            Finally
                ReleaseDC(Handle, hdc)
            End Try
        End If
    End Sub

End Class

' ---------------------------------------------------------------------------
' A list with a check box on each row (the Telegram chats), drawn like BrandCheck's box.
Public Class BrandCheckList
    Inherits CheckedListBox

    Public Sub New()
        BorderStyle = BorderStyle.FixedSingle
        IntegralHeight = False
        CheckOnClick = True
    End Sub

    Protected Overrides Sub OnDrawItem(e As DrawItemEventArgs)
        If e.Index < 0 OrElse e.Index >= Items.Count Then Return
        Dim g = e.Graphics
        Smooth(g)
        Using b As New SolidBrush(InputFill) : g.FillRectangle(b, e.Bounds) : End Using
        Dim sel = (e.State And DrawItemState.Selected) <> 0
        Dim r = Rectangle.Inflate(e.Bounds, -Px(2), -1)
        If sel Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(6)) : g.FillPath(b, rr) : End Using
        Dim d = Math.Min(Px(17), r.Height - Px(4))
        Dim bx = If(Lang.Hebrew, r.Right - d - Px(6), r.X + Px(6))
        Dim box As New RectangleF(bx, r.Y + (r.Height - d) / 2.0F, d, d)
        If GetItemChecked(e.Index) Then
            Using b As New SolidBrush(Choice), rr = RoundRect(box, Px(4)) : g.FillPath(b, rr) : End Using
            Using p As New Pen(OnBlue, Math.Max(1.5F, Px(1.8))) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round, .LineJoin = LineJoin.Round}
                g.DrawLines(p, {New PointF(box.X + d * 0.25F, box.Y + d * 0.52F), New PointF(box.X + d * 0.43F, box.Y + d * 0.7F), New PointF(box.X + d * 0.76F, box.Y + d * 0.32F)})
            End Using
        Else
            Using b As New SolidBrush(CardFill), rr = RoundRect(box, Px(4)) : g.FillPath(b, rr) : End Using
            Using p As New Pen(EdgeLine, Math.Max(1.0F, Px(1.3))), rr = RoundRect(box, Px(4)) : g.DrawPath(p, rr) : End Using
        End If
        Dim tx = d + Px(16)
        Dim tr = If(Lang.Hebrew, New Rectangle(r.X + Px(6), r.Y, r.Width - tx - Px(6), r.Height), New Rectangle(r.X + tx, r.Y, r.Width - tx - Px(6), r.Height))
        DrawText(g, GetItemText(Items(e.Index)), Font, InputInk, tr, Brand.TextAlign.Start)
    End Sub

    Protected Overrides Sub WndProc(ByRef m As Message)
        MyBase.WndProc(m)
        If m.Msg = WM_NCPAINT AndAlso IsHandleCreated Then
            Dim hdc = GetWindowDC(Handle)
            If hdc = IntPtr.Zero Then Return
            Try
                Using g = Graphics.FromHdc(hdc)
                    Using p As New Pen(EdgeLine) : g.DrawRectangle(p, 0, 0, Width - 1, Height - 1) : End Using
                End Using
            Finally
                ReleaseDC(Handle, hdc)
            End Try
        End If
    End Sub

End Class

' ---------------------------------------------------------------------------
' The app's own message box, in place of the grey Windows one: the card, a round sign
' (i, ?, !, ×), the text from the right in Hebrew, and buttons in the app's words.
' BrandMessage.Show takes the same arguments as MessageBox.Show.
Public Class BrandMessage
    Inherits BrandDialog

    Private ReadOnly kind As MessageBoxIcon
    Private ReadOnly body As BrandText

    Public Sub New(text As String, buttons As MessageBoxButtons, icon As MessageBoxIcon, defaultButton As MessageBoxDefaultButton,
                   Optional yesText As String = Nothing, Optional noText As String = Nothing, Optional destructive As Boolean = False)
        MyBase.New("Armonico", 520, 240)
        Card.Title = ""
        kind = icon
        TopMost = False
        body = NewLabel(UiFont(11.0F), Ink)
        body.Text = text

        ' the buttons, in the order they are read (the first is the answer to the question)
        Dim specs As New List(Of (Text As String, Result As DialogResult))
        Select Case buttons
            Case MessageBoxButtons.YesNo
                specs.Add((If(yesText, Lang.T("msg_yes")), DialogResult.Yes)) : specs.Add((If(noText, Lang.T("msg_no")), DialogResult.No))
            Case MessageBoxButtons.YesNoCancel
                specs.Add((Lang.T("msg_yes"), DialogResult.Yes)) : specs.Add((Lang.T("msg_no"), DialogResult.No)) : specs.Add((Lang.T("sc_cancel"), DialogResult.Cancel))
            Case MessageBoxButtons.OKCancel
                specs.Add((Lang.T("msg_ok"), DialogResult.OK)) : specs.Add((Lang.T("sc_cancel"), DialogResult.Cancel))
            Case Else
                specs.Add((Lang.T("msg_ok"), DialogResult.OK))
        End Select
        Dim def = Math.Min(specs.Count - 1, If(defaultButton = MessageBoxDefaultButton.Button2, 1, If(defaultButton = MessageBoxDefaultButton.Button3, 2, 0)))

        ' the window grows with the text, up to a size that still fits small screens
        Dim w = Card.Width
        Dim sign = If(icon = MessageBoxIcon.None, 0, Px(40))
        Dim textX = Px(30) + If(sign > 0, sign + Px(18), 0)
        Dim textW = w - textX - Px(30)
        Dim textH = Math.Min(Px(420), Math.Max(Px(44), TextHeight(text, body.Font, textW) + Px(8)))
        Dim needed = Px(34) + textH + Px(30) + Px(42) + Px(26)
        Dim extra = needed - Card.Height
        If extra > 0 Then
            ClientSize = New Size(ClientSize.Width, ClientSize.Height + extra)
            Card.Height += extra
        End If
        Place(body, textX, Px(34), textW, textH)
        Dim bw = Px(120), gap = Px(10), by = Card.Height - Px(30) - Px(42)
        For Each sp In specs
            bw = Math.Max(bw, TextWidth(sp.Text, UiFont(10, FontStyle.Bold)) + Px(40))
        Next
        ' the buttons sit at the end side (right in English, left in Hebrew), as in the other dialogs.
        ' The gold one is the first answer; when the safe answer is the default (No), none is gold
        ' and the focus stays on No, so a quick Enter never does the risky thing.
        ' The first answer (Yes, OK) sits last, at the very end, as in the update dialog.
        Dim x0 = w - Px(30) - (bw * specs.Count + gap * (specs.Count - 1))
        Dim gold = If(def = 0, 0, -1)
        For i = 0 To specs.Count - 1
            Dim b As New BrandButton With {.Text = specs(i).Text, .DialogResult = specs(i).Result,
                                           .Kind = If(destructive AndAlso specs(i).Result = DialogResult.Yes, BrandButton.Kinds.Red,
                                                      If(i = gold, BrandButton.Kinds.Gold, BrandButton.Kinds.Plain))}
            Place(b, x0 + (specs.Count - 1 - i) * (bw + gap), by, bw, Px(42))
            If i = def Then AcceptButton = b : ActiveControl = b
            If specs(i).Result = DialogResult.Cancel OrElse specs(i).Result = DialogResult.No OrElse specs.Count = 1 Then CancelButton = b
        Next
        AddHandler Card.Paint, AddressOf PaintSign
    End Sub

    Private Sub PaintSign(sender As Object, e As PaintEventArgs)
        If kind = MessageBoxIcon.None Then Return
        Dim g = e.Graphics
        Smooth(g)
        Dim d = Px(40)
        Dim x = If(Lang.Hebrew, Card.Width - Px(30) - d, Px(30))
        Dim r As New Rectangle(x, Px(34), d, d)
        ' a question or a note is calm (a soft chip), a warning amber, an error red
        Dim fill As Color, ink As Color, mark As String
        Select Case kind
            Case MessageBoxIcon.Question : fill = Chip : ink = Brand.Ink : mark = "?"
            Case MessageBoxIcon.Warning : fill = GoldSoft : ink = If(Brand.Dark, GoldText, ColorTranslator.FromHtml("#8a5a00")) : mark = "!"
            Case MessageBoxIcon.Error : fill = ProblemInk : ink = Color.White : mark = "×"
            Case Else : fill = Chip : ink = Brand.Ink : mark = "i"
        End Select
        Using b As New SolidBrush(fill) : g.FillEllipse(b, r) : End Using
        Using f = UiFont(15, FontStyle.Bold)
            TextRenderer.DrawText(g, mark, f, r, ink,
                                  TextFormatFlags.HorizontalCenter Or TextFormatFlags.VerticalCenter Or TextFormatFlags.SingleLine Or TextFormatFlags.NoPadding Or TextFormatFlags.PreserveGraphicsTranslateTransform)
        End Using
    End Sub

    Public Overloads Shared Function Show(owner As IWin32Window, text As String, caption As String, buttons As MessageBoxButtons,
                                          icon As MessageBoxIcon, Optional defaultButton As MessageBoxDefaultButton = MessageBoxDefaultButton.Button1,
                                          Optional destructive As Boolean = False) As DialogResult
        Try
            Brand.LoadFonts()
            Using d As New BrandMessage(text, buttons, icon, defaultButton, destructive:=destructive)
                If owner Is Nothing Then
                    d.StartPosition = FormStartPosition.CenterScreen
                    d.ShowInTaskbar = True
                    Return d.ShowDialog()
                End If
                Return d.ShowDialog(owner)
            End Using
        Catch ex As Exception
            ' never lose the question: the Windows box, right to left in Hebrew
            Dim opts = If(Lang.Hebrew, MessageBoxOptions.RtlReading Or MessageBoxOptions.RightAlign, CType(0, MessageBoxOptions))
            Return MessageBox.Show(text, caption, buttons, icon, defaultButton, opts)
        End Try
    End Function

    ' A question whose two answers say what they do ("Measure again" / "Keep it"); True for the first
    Public Shared Function Ask(owner As IWin32Window, text As String, yesText As String, noText As String) As Boolean
        Try
            Using d As New BrandMessage(text, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button1, yesText, noText)
                Return d.ShowDialog(owner) = DialogResult.Yes
            End Using
        Catch
            Return Show(owner, text, "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question) = DialogResult.Yes
        End Try
    End Function

    Public Overloads Shared Function Show(text As String, caption As String, buttons As MessageBoxButtons, icon As MessageBoxIcon) As DialogResult
        Return Show(Nothing, text, caption, buttons, icon)
    End Function

End Class
