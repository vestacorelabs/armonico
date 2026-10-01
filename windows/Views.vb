Imports System.Drawing.Drawing2D
Imports ArmonicoWin.Brand

' The painted parts of the window, in the visual language of the lesson screen:
' a light blue page, white cards with a soft shadow, small blue capital labels,
' gold for "do this", progress rings. Standard WinForms controls look like 2005,
' so these draw themselves. Every size goes through Px(), so the whole window
' grows on a big screen. Each has an Rtl switch for Hebrew.

' ---------------------------------------------------------------------------
' Screen readers: a painted control lists its painted parts (pages, buttons, rows) as children,
' each with a name, its place on the screen and, for the ones that can be pressed, a default action.
Public Class PaintedPart
    Inherits AccessibleObject

    Private ReadOnly owner As Control
    Private ReadOnly partName As String
    Private ReadOnly partRole As AccessibleRole
    Private ReadOnly rect As Func(Of Rectangle)        ' asked each time, so a part held by a screen reader follows layout and scrolling
    Private ReadOnly press As Action

    Public Sub New(owner As Control, name As String, role As AccessibleRole, rect As Func(Of Rectangle), Optional press As Action = Nothing)
        Me.owner = owner : partName = name : partRole = role : Me.rect = rect : Me.press = press
    End Sub

    Public Overrides Property Name As String
        Get
            Return partName
        End Get
        Set(value As String)
        End Set
    End Property

    Public Overrides ReadOnly Property Role As AccessibleRole
        Get
            Return partRole
        End Get
    End Property

    Public Overrides ReadOnly Property Bounds As Rectangle
        Get
            Return If(owner.IsHandleCreated, owner.RectangleToScreen(rect()), Rectangle.Empty)
        End Get
    End Property

    Public Overrides ReadOnly Property Parent As AccessibleObject
        Get
            Return owner.AccessibilityObject
        End Get
    End Property

    Public Overrides ReadOnly Property DefaultAction As String
        Get
            Return If(press Is Nothing, "", Lang.T("sr_press"))
        End Get
    End Property

    Public Overrides Sub DoDefaultAction()
        If press IsNot Nothing AndAlso owner.IsHandleCreated AndAlso Not owner.IsDisposed Then owner.BeginInvoke(press)
    End Sub
End Class

Public Class PaintedAccessible
    Inherits Control.ControlAccessibleObject

    Private ReadOnly parts As Func(Of List(Of PaintedPart))

    Public Sub New(owner As Control, parts As Func(Of List(Of PaintedPart)))
        MyBase.New(owner)
        Me.parts = parts
    End Sub

    Public Overrides Function GetChildCount() As Integer
        Return parts().Count
    End Function

    Public Overrides Function GetChild(index As Integer) As AccessibleObject
        Dim list = parts()
        Return If(index >= 0 AndAlso index < list.Count, list(index), Nothing)
    End Function
End Class

' ---------------------------------------------------------------------------
' Shared base: double buffering and the Rtl switch
Public Class PaintedControl
    Inherits Control

    Public Property Rtl As Boolean

    Public Sub New()
        DoubleBuffered = True
        SetStyle(ControlStyles.ResizeRedraw Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.UserPaint Or ControlStyles.OptimizedDoubleBuffer, True)
    End Sub

    ' a rectangle given from the left in English becomes one from the right in Hebrew
    Protected Function M(r As Rectangle) As Rectangle
        Return If(Rtl, New Rectangle(Width - r.Right, r.Y, r.Width, r.Height), r)
    End Function

    Protected Function MF(r As RectangleF) As RectangleF
        Return If(Rtl, New RectangleF(Width - r.Right, r.Y, r.Width, r.Height), r)
    End Function

    ' The side follows Rtl (alignEnd puts it on the other side); the reading direction
    ' follows the text, so "07:30 · song" set on the left in Hebrew still reads right to left.
    Protected Sub Txt(g As Graphics, s As String, f As Font, c As Color, r As Rectangle, Optional alignEnd As Boolean = False, Optional center As Boolean = False)
        DrawLabel(g, s, f, c, M(r), Rtl Xor alignEnd, center)
    End Sub

    ' One line from the start side that shrinks only a little (rows of a list)
    Protected Sub DrawLabel2(g As Graphics, s As String, f As Font, c As Color, r As Rectangle)
        DrawText(g, s, f, c, M(r), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), minScale:=0.86F)
    End Sub

    ' A wrapped block of text, from the start side
    Protected Sub Para(g As Graphics, s As String, f As Font, c As Color, r As Rectangle)
        DrawText(g, s, f, c, M(r), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top)
    End Sub

    ' the small label above each card ("Songs", "Today's lesson"), as the lesson screen's .lbl
    Protected Sub Caps(g As Graphics, s As String, x As Integer, y As Integer, w As Integer, Optional c As Color = Nothing)
        Using f = UiFont(9F, FontStyle.Bold)
            Txt(g, s, f, If(c.IsEmpty, InkSoft, c), New Rectangle(x, y, w, Px(18)))     ' on navy: SkyText
        End Using
    End Sub

    ' A card's title, as the lesson screen's panel titles (.ptitle h1): larger than the body, ink.
    ' The same size and color as CardPanel's titles, so every page matches.
    Protected Sub CardTitle(g As Graphics, s As String, x As Integer, y As Integer, w As Integer)
        Using f = UiFont(12.5F, FontStyle.Bold)
            Txt(g, s, f, Ink, New Rectangle(x, y - Px(4), w, Px(26)))
        End Using
    End Sub

    ' the lesson screen's progress ring
    Protected Shared Sub Ring(g As Graphics, r As RectangleF, percent As Double, thickness As Single, Optional back As Color = Nothing)
        Dim inset = thickness / 2
        Dim rr As New RectangleF(r.X + inset, r.Y + inset, r.Width - thickness, r.Height - thickness)
        Using p As New Pen(If(back.IsEmpty, Chip, back), thickness) : g.DrawEllipse(p, rr) : End Using
        If percent > 0 Then
            Using p As New Pen(Blue, thickness) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round}
                g.DrawArc(p, rr, -90, CSng(360 * Math.Min(1, percent / 100)))
            End Using
        End If
    End Sub

    Protected Sub Card(g As Graphics, r As RectangleF)
        ' >>> shell
        Using b As New SolidBrush(Brand.CardFill), rr = RoundRect(r, Px(14)) : g.FillPath(b, rr) : End Using
        ' <<< shell
        Using p As New Pen(Line), rr = RoundRect(r, Px(14)) : g.DrawPath(p, rr) : End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The header across the top, as on the lesson screen and in Armonico for Android: the icon
' and name, the pages, the connection tags, the theme and language buttons and the gold
' Lessons button, on the header's own white (the page's dark in the dark theme).
Public Class RailView
    Inherits PaintedControl

    Public Event PageSelected(index As Integer)
    Public Event LessonsClicked()
    Public Event ThemeClicked()
    Public Event LangClicked()

    Public Property Logo As Image          ' the icon for a light header
    Public Property LogoDark As Image      ' the icon for a dark header
    Public ReadOnly Items As New List(Of String)
    Public Property LessonsText As String = "Lessons"
    Public Property LangText As String = "EN"
    Public Property Selected As Integer
    Public ReadOnly Lights As New List(Of Tuple(Of Color, String, String))   ' dot, text, bold line
    Public ReadOnly Dots As New HashSet(Of Integer)    ' items with a small gold dot (an update waits on Settings)

    Private hover As Integer = -1                ' -2 Lessons, -3 theme, -4 language
    Private itemRects As New List(Of Rectangle)  ' from the left, as in English; M() mirrors them
    Private lessonsRect, themeRect, langRect As Rectangle
    Private pillRects As New List(Of Rectangle)
    Private navScale As Single = 1.0F

    Public Sub New()
        Cursor = Cursors.Hand
    End Sub

    Public Shared ReadOnly Property HeadFill As Color
        Get
            Return If(Brand.Dark, Page, Brand.CardFill)     ' the lesson screen's --head: warm cream, not white
        End Get
    End Property

    Private Sub Measure(g As Graphics)
        Dim pad = Px(22)
        itemRects.Clear()
        pillRects.Clear()
        Dim bh = CInt(Px(38) * Math.Min(1.3F, Brand.TextScale)), by = (Height - bh) \ 2   ' grows with the text size, as the nav does
        Using fb = UiFont(11, FontStyle.Bold), fn = UiFont(10.5F, FontStyle.Bold), fp = UiFont(9, FontStyle.Bold)
            ' the end side: Lessons, language, theme
            Dim lw = TextRenderer.MeasureText(g, LessonsText, fb).Width + Px(20) + Px(40)
            lessonsRect = New Rectangle(Width - pad - lw, by, lw, bh)
            langRect = New Rectangle(lessonsRect.X - Px(8) - bh, by, bh, bh)
            themeRect = New Rectangle(langRect.X - Px(6) - bh, by, bh, bh)
            ' the start side: icon, name, pages
            Dim nameW = TextRenderer.MeasureText(g, "Armonico", UiFont(13, FontStyle.Bold)).Width
            Dim x = pad + Px(40) + nameW + Px(18)
            Dim ih = Px(36), iy = (Height - ih) \ 2
            ' the pages keep their padding while they fit; with a large text size the padding
            ' narrows first and then each name is drawn a little smaller (navScale)
            Dim widths = Items.Select(Function(it) TextRenderer.MeasureText(g, it, fn).Width).ToList()
            Dim room = themeRect.X - Px(10) - x
            Dim padW = Px(22)
            Dim need = widths.Sum() + Items.Count * (padW + Px(2))
            If need > room Then padW = Math.Max(Px(8), (room - widths.Sum()) \ Math.Max(1, Items.Count) - Px(2))
            need = widths.Sum() + Items.Count * (padW + Px(2))
            navScale = If(need > room AndAlso need > 0, Math.Max(0.7F, CSng(room / need)), 1.0F)
            For i = 0 To Items.Count - 1
                Dim w = CInt((widths(i) + padW) * navScale)
                itemRects.Add(New Rectangle(x, iy, w, ih))
                x += w + Px(2)
            Next
            ' the connection tags, from the theme button back toward the pages. A tag that does not
            ' fit with its words is drawn as its dot alone (its words in the tooltip), as the lesson
            ' screen does on a narrow window; the keyboard's tag (the first) always stays.
            ' all of them keep their words or all go down to their dots: a dot alone next to a tag with
            ' words reads as a second dot of that tag
            Dim ex = themeRect.X - Px(10)
            Dim fulls = Lights.Select(Function(l) TextRenderer.MeasureText(g, l.Item2, fp).Width + Px(34)).ToList()
            Dim dotsOnly = ex - fulls.Sum() - Px(6) * Math.Max(0, fulls.Count - 1) < x + Px(10)
            For i = 0 To Lights.Count - 1
                Dim w = If(dotsOnly, Px(24), fulls(i))
                If ex - w < x + Px(4) AndAlso i > 0 Then Exit For
                pillRects.Add(New Rectangle(ex - w, (Height - Px(28)) \ 2, w, Px(28)))
                ex -= w + Px(6)
            Next
        End Using
    End Sub

    ' The tooltip for the place under the mouse: each button its own, a dot-only tag its words
    Public Function TipAt(p As Point) As String
        Select Case HitTest(p)
            Case -2 : Return Lang.T("tip_lessons_btn")
            Case -3 : Return Lang.T("tip_theme")
            Case -4 : Return If(Lang.Hebrew, "English", "עברית")
            Case Is >= 0 : Return Lang.T("tip_rail")
        End Select
        For i = 0 To pillRects.Count - 1
            If M(pillRects(i)).Contains(p) Then Return Lights(i).Item2
        Next
        Return ""
    End Function

    Private Function HitTest(p As Point) As Integer
        If M(lessonsRect).Contains(p) Then Return -2
        If M(themeRect).Contains(p) Then Return -3
        If M(langRect).Contains(p) Then Return -4
        For i = 0 To itemRects.Count - 1
            If M(itemRects(i)).Contains(p) Then Return i
        Next
        Return -1
    End Function

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim h = HitTest(e.Location)
        If h <> hover Then hover = h : Invalidate()
        Cursor = If(h = -1, Cursors.Default, Cursors.Hand)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hover = -1 : Invalidate()
    End Sub

    ' for screen readers: the pages, the status tags, Lessons, the theme and the language, by name
    Protected Overrides Function CreateAccessibilityInstance() As AccessibleObject
        Return New PaintedAccessible(Me, Function()
                                             Dim list As New List(Of PaintedPart)
                                             For i = 0 To Math.Min(Items.Count, itemRects.Count) - 1
                                                 Dim n = i
                                                 list.Add(New PaintedPart(Me, Items(i), AccessibleRole.PageTab, Function() If(n < itemRects.Count, M(itemRects(n)), Rectangle.Empty),
                                                                          Sub()
                                                                              Selected = n : Invalidate() : RaiseEvent PageSelected(n)
                                                                          End Sub))
                                             Next
                                             For i = 0 To Math.Min(Lights.Count, pillRects.Count) - 1
                                                 Dim p = i
                                                 Dim words = String.Join(" · ", {Lights(i).Item2, Lights(i).Item3}.Where(Function(t) Not String.IsNullOrEmpty(t)))
                                                 list.Add(New PaintedPart(Me, words, AccessibleRole.StaticText, Function() If(p < pillRects.Count, M(pillRects(p)), Rectangle.Empty)))
                                             Next
                                             list.Add(New PaintedPart(Me, LessonsText, AccessibleRole.PushButton, Function() M(lessonsRect), Sub() RaiseEvent LessonsClicked()))
                                             list.Add(New PaintedPart(Me, Lang.T("tip_theme"), AccessibleRole.PushButton, Function() M(themeRect), Sub() RaiseEvent ThemeClicked()))
                                             list.Add(New PaintedPart(Me, LangText, AccessibleRole.PushButton, Function() M(langRect), Sub() RaiseEvent LangClicked()))
                                             Return list
                                         End Function)
    End Function

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        Dim h = HitTest(e.Location)
        Select Case h
            Case -2 : RaiseEvent LessonsClicked()
            Case -3 : RaiseEvent ThemeClicked()
            Case -4 : RaiseEvent LangClicked()
            Case Is >= 0
                Selected = h
                Invalidate()
                RaiseEvent PageSelected(h)
        End Select
    End Sub

    ' the lesson screen's status tags: green when on, red when off, grey otherwise
    Private Shared Sub PillColors(dot As Color, ByRef back As Color, ByRef fore As Color, ByRef mark As Color)
        ' the lesson screen's .pill: no fill, an 8 px dot and the text in --mut; red text when something is off
        back = Color.Empty
        If dot = Green Then
            fore = InkSoft
            mark = ColorTranslator.FromHtml("#2c9c5e")
        ElseIf dot = Red Then
            fore = If(Brand.Dark, ColorTranslator.FromHtml("#ff8a8d"), ColorTranslator.FromHtml("#c0282d"))
            mark = ColorTranslator.FromHtml("#cf4b45")
        Else
            fore = InkSoft
            mark = If(dot = Gold, Gold, ColorTranslator.FromHtml("#9aa8bb"))
        End If
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(HeadFill)
        Measure(g)
        Using p As New Pen(Line) : g.DrawLine(p, 0, Height - 1, Width, Height - 1) : End Using
        Dim pad = Px(22)
        ' icon and name
        Dim icon = If(Brand.Dark AndAlso LogoDark IsNot Nothing, LogoDark, Logo)
        If icon IsNot Nothing Then
            g.InterpolationMode = InterpolationMode.HighQualityBicubic
            g.DrawImage(icon, M(New Rectangle(pad, (Height - Px(34)) \ 2, Px(34), Px(34))))
        End If
        Using f = UiFont(13, FontStyle.Bold)
            Dim nameW = TextRenderer.MeasureText(g, "Armonico", f).Width
            DrawLabel(g, "Armonico", f, Brand.Ink, M(New Rectangle(pad + Px(40), 0, nameW + Px(4), Height)), Rtl)
        End Using
        ' pages
        Using f = UiFont(10.5F * navScale, FontStyle.Bold)
            For i = 0 To itemRects.Count - 1
                Dim r = M(itemRects(i))
                ' the lesson screen's nav: the open page has a 2 px frame in --sel, a page under the mouse a light fill
                If i = hover AndAlso i <> Selected Then
                    Using b As New SolidBrush(Mix(Chip, HeadFill, 0.5)), rr = RoundRect(r, Px(9)) : g.FillPath(b, rr) : End Using
                End If
                If i = Selected Then
                    ' nav a.on: --pane2 under a 2 px --sel frame
                    Dim fr = RectangleF.Inflate(r, -Px(1), -Px(1))
                    Using b As New SolidBrush(Chip), rr = RoundRect(fr, Px(9)) : g.FillPath(b, rr) : End Using
                    Using p As New Pen(Choice, Px(2)), rr = RoundRect(fr, Px(9)) : g.DrawPath(p, rr) : End Using
                End If
                DrawLabel(g, Items(i), f, If(i = Selected, Brand.Ink, InkSoft), r, center:=True)
                If Dots.Contains(i) Then
                    Dim dx = If(Rtl, r.X + Px(3), r.Right - Px(9))
                    Using b As New SolidBrush(Gold) : g.FillEllipse(b, dx, r.Y + Px(4), Px(6), Px(6)) : End Using
                End If
            Next
        End Using
        ' connection tags
        Using f = UiFont(9, FontStyle.Bold)
            For i = 0 To pillRects.Count - 1
                Dim l = Lights(i)
                Dim back, fore, mark As Color
                PillColors(l.Item1, back, fore, mark)
                Dim r = M(pillRects(i))
                If back <> Color.Empty Then Using b As New SolidBrush(back), rr = RoundRect(r, r.Height / 2.0F) : g.FillPath(b, rr) : End Using
                Dim d = Px(8)
                If r.Width <= Px(24) Then
                    ' the dot alone, centered (the words are in the tooltip)
                    Using b As New SolidBrush(mark) : g.FillEllipse(b, r.X + (r.Width - d) \ 2, r.Y + (r.Height - d) \ 2, d, d) : End Using
                    Continue For
                End If
                Dim dotX = If(Rtl, r.Right - Px(12) - d, r.X + Px(12))
                Using b As New SolidBrush(mark) : g.FillEllipse(b, dotX, r.Y + (r.Height - d) \ 2, d, d) : End Using
                Dim tr = If(Rtl, New Rectangle(r.X + Px(8), r.Y, r.Width - Px(30), r.Height), New Rectangle(r.X + Px(24), r.Y, r.Width - Px(30), r.Height))
                DrawLabel(g, l.Item2, f, fore, tr, center:=True)
            Next
        End Using
        ' theme and language
        For Each pair In {Tuple.Create(themeRect, -3, ""), Tuple.Create(langRect, -4, LangText)}
            Dim r = M(pair.Item1)
            Dim fill = If(hover = pair.Item2, Mix(Chip, Ink, 0.06), Chip)       ' --pane2, so they show on the cream header
            Using b As New SolidBrush(fill), rr = RoundRect(r, Px(9)) : g.FillPath(b, rr) : End Using
            Using p As New Pen(Line), rr = RoundRect(r, Px(9)) : g.DrawPath(p, rr) : End Using
            If pair.Item2 = -4 Then
                Using f = UiFont(9.5F, FontStyle.Bold) : DrawLabel(g, pair.Item3, f, InkSoft, r, center:=True) : End Using
            Else
                Dim d = Px(14)
                Dim c As New RectangleF(r.X + (r.Width - d) / 2.0F, r.Y + (r.Height - d) / 2.0F, d, d)
                If Brand.Dark Then
                    ' a sun: switch to light
                    Using b As New SolidBrush(InkSoft) : g.FillEllipse(b, c.X + d * 0.25F, c.Y + d * 0.25F, d * 0.5F, d * 0.5F) : End Using
                    Using p As New Pen(InkSoft, Math.Max(1.2F, Px(1.5))) With {.StartCap = LineCap.Round, .EndCap = LineCap.Round}
                        For k = 0 To 7
                            Dim a = k * Math.PI / 4
                            Dim cx = c.X + d / 2.0F, cy = c.Y + d / 2.0F
                            g.DrawLine(p, CSng(cx + Math.Cos(a) * d * 0.4), CSng(cy + Math.Sin(a) * d * 0.4), CSng(cx + Math.Cos(a) * d * 0.55), CSng(cy + Math.Sin(a) * d * 0.55))
                        Next
                    End Using
                Else
                    ' a crescent moon: switch to dark
                    Using b As New SolidBrush(InkSoft) : g.FillEllipse(b, c) : End Using
                    Using b As New SolidBrush(fill) : g.FillEllipse(b, c.X + d * 0.35F, c.Y - d * 0.15F, d, d) : End Using
                End If
            End If
        Next
        ' the gold Lessons button, like "Continue" on the lesson screen
        Dim lr = M(lessonsRect)
        Using b As New SolidBrush(If(hover = -2, Mix(Gold, Color.White, 0.15), Gold)), rr = RoundRect(lr, Px(10)) : g.FillPath(b, rr) : End Using
        Using f = UiFont(11, FontStyle.Bold)
            Dim tw = TextRenderer.MeasureText(g, LessonsText, f).Width
            Dim iconW = Px(20)
            Dim startX = lr.X + (lr.Width - tw - iconW - Px(10)) \ 2
            DrawScreenIcon(g, New Rectangle(If(Rtl, lr.Right - (startX - lr.X) - iconW, startX), lr.Y + (lr.Height - iconW) \ 2, iconW, iconW), OnGold)
            Dim tr = If(Rtl, New Rectangle(startX - Px(2), lr.Y, tw + Px(4), lr.Height), New Rectangle(startX + iconW + Px(10), lr.Y, tw + Px(4), lr.Height))
            DrawLabel(g, LessonsText, f, OnGold, tr, Rtl)
        End Using
    End Sub

    Private Shared Sub DrawScreenIcon(g As Graphics, r As Rectangle, c As Color)
        Using p As New Pen(c, Math.Max(1.6F, r.Width / 11.0F)) With {.LineJoin = LineJoin.Round}
            g.DrawRectangle(p, r.X + r.Width * 0.05F, r.Y + r.Height * 0.15F, r.Width * 0.9F, r.Height * 0.55F)
            g.DrawLine(p, r.X + r.Width * 0.3F, r.Bottom - r.Height * 0.1F, r.Right - r.Width * 0.3F, r.Bottom - r.Height * 0.1F)
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The band under the header, drawn as the lesson screen's banner: the brand's blue over a
' dark keyboard, the same in both themes. When nothing plays it carries the logo, as the
' banner does; while a song, the alarm or the measuring runs it carries that, with Stop.
' The clock is on its side.
Public Class BandView
    Inherits PaintedControl

    Public Event StopClicked()

    Public Property Caption As String = ""
    Public Property Title As String = ""
    Public Property Subtitle As String = ""
    Public Property Progress As Double = -1
    Public Property ShowStop As Boolean
    Public Property StopText As String = "Stop"
    Public Property ClockText As String = ""
    Public Property ClockSub As String = ""
    Public Property ShowLogo As Boolean
    Public Property Logo As Image

    Private stopHot As Boolean

    Private ReadOnly Property ClockW As Integer
        Get
            Return Px(250)
        End Get
    End Property

    Private ReadOnly Property StopRect As Rectangle
        Get
            Return M(New Rectangle(Width - ClockW - Px(130), (Height - Px(18) - Px(44)) \ 2, Px(104), Px(44)))
        End Get
    End Property

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim h = ShowStop AndAlso StopRect.Contains(e.Location)
        If h <> stopHot Then
            stopHot = h
            Cursor = If(h, Cursors.Hand, Cursors.Default)
            Invalidate()
        End If
    End Sub

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        If ShowStop AndAlso StopRect.Contains(e.Location) Then RaiseEvent StopClicked()
    End Sub

    ' for screen readers: the Stop button while something can be stopped
    Protected Overrides Function CreateAccessibilityInstance() As AccessibleObject
        Return New PaintedAccessible(Me, Function()
                                             Dim list As New List(Of PaintedPart)
                                             If ShowStop Then list.Add(New PaintedPart(Me, StopText, AccessibleRole.PushButton, Function() StopRect, Sub() RaiseEvent StopClicked()))
                                             Return list
                                         End Function)
    End Function

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        ' the banner: band1 in the middle, band2 at 62 percent, band3 at the edge
        Dim band1 = ColorTranslator.FromHtml("#0e2a47"), band2 = ColorTranslator.FromHtml("#0a1b31"), band3 = ColorTranslator.FromHtml("#050a14")
        g.Clear(band3)
        ' two soft lights that fade out at their edges: band2 over the whole band, then band1 in the middle
        For Each layer In {Tuple.Create(1.5F, 2.4F, band2, band3), Tuple.Create(0.9F, 1.5F, band1, band2)}
            Using path As New GraphicsPath()
                Dim ew = Width * layer.Item1, eh = Height * layer.Item2
                path.AddEllipse(Width * 0.5F - ew / 2, Height * 0.38F - eh / 2, ew, eh)
                Using b As New PathGradientBrush(path) With {.CenterPoint = New PointF(Width * 0.5F, Height * 0.38F), .CenterColor = layer.Item3, .SurroundColors = {Color.FromArgb(0, layer.Item3)}}
                    g.FillPath(b, path)
                End Using
            End Using
        Next
        Dim stripH = Px(20)
        Dim inner = Height - stripH
        Dim left = Px(32)
        Dim mainW = Width - ClockW - Px(170) - left
        If ShowLogo AndAlso Logo IsNot Nothing Then
            Dim lh = inner - Px(22)
            Dim lw = CInt(Logo.Width * lh / Logo.Height)
            g.InterpolationMode = InterpolationMode.HighQualityBicubic
            g.DrawImage(Logo, (Width - lw) \ 2, Px(11), lw, lh)
        Else
        Caps(g, Caption, left, Px(16), mainW, SkyText)
        Using ft = UiFont(20, FontStyle.Bold), fs = UiFont(10)
            Txt(g, Title, ft, Color.White, New Rectangle(left, Px(34), mainW, Px(44)))
            Txt(g, Subtitle, fs, ColorTranslator.FromHtml("#dbe4f0"), New Rectangle(left, Px(78), mainW, Px(24)))
        End Using
        If Progress >= 0 Then
            Dim bar = MF(New RectangleF(left, inner - Px(22), Math.Min(mainW, Px(560)), Px(5)))
            Using b As New SolidBrush(ColorTranslator.FromHtml("#2a4266")), rr = RoundRect(bar, Px(3)) : g.FillPath(b, rr) : End Using
            Dim w = CSng(bar.Width * Math.Min(1, Progress))
            If w > 2 Then
                Dim fill = If(Rtl, New RectangleF(bar.Right - w, bar.Y, w, bar.Height), New RectangleF(bar.X, bar.Y, w, bar.Height))
                Using b As New SolidBrush(Gold), rr = RoundRect(fill, Px(3)) : g.FillPath(b, rr) : End Using
            End If
        End If
        End If
        If ShowStop Then
            Dim sr = StopRect
            Using p As New Pen(If(stopHot, Color.White, SkyText), Px(1.5)), rr = RoundRect(sr, Px(10)) : g.DrawPath(p, rr) : End Using
            ' a painted square, as on the song rows, then the word
            Using f = UiFont(10.5F, FontStyle.Bold)
                Dim tw = TextRenderer.MeasureText(g, StopText, f).Width
                Dim sq = Px(10), gap = Px(8)
                Dim x0 = sr.X + (sr.Width - sq - gap - tw) \ 2
                Dim sqX = If(Rtl, sr.Right - (x0 - sr.X) - sq, x0)
                Using b As New SolidBrush(Color.White), rr = RoundRect(New RectangleF(sqX, sr.Y + (sr.Height - sq) / 2.0F, sq, sq), Px(2)) : g.FillPath(b, rr) : End Using
                Dim tr = If(Rtl, New Rectangle(sqX - gap - tw - Px(2), sr.Y, tw + Px(4), sr.Height), New Rectangle(sqX + sq + gap, sr.Y, tw + Px(4), sr.Height))
                DrawLabel(g, StopText, f, Color.White, tr, Rtl)
            End Using
        End If
        ' clock side
        Dim dx = Width - ClockW
        Using p As New Pen(ColorTranslator.FromHtml("#2a4266")) : g.DrawLine(p, M(New Rectangle(dx, Px(18), 1, inner - Px(36))).X, Px(18), M(New Rectangle(dx, Px(18), 1, inner - Px(36))).X, inner - Px(18)) : End Using
        Using fc = UiFont(26, FontStyle.Bold), fs = UiFont(9)
            Txt(g, ClockText, fc, Color.White, New Rectangle(dx + Px(16), Px(14), ClockW - Px(46), Px(52)), alignEnd:=True)
            Txt(g, ClockSub, fs, SkyText, New Rectangle(dx + Px(16), Px(66), ClockW - Px(46), Px(22)), alignEnd:=True)
        End Using
        ' the key strip, as under the lesson screen's banner
        Using b As New SolidBrush(ColorTranslator.FromHtml("#132c52")) : g.FillRectangle(b, 0, inner, Width, stripH) : End Using
        Using b As New SolidBrush(ColorTranslator.FromHtml("#070f1e"))
            Dim kw = Math.Max(10, Px(16))
            Dim i = 0
            For x = 0 To Width Step kw
                g.FillRectangle(b, x, inner, Math.Max(1, Px(1)), stripH)
                If i Mod 7 <> 2 AndAlso i Mod 7 <> 6 Then g.FillRectangle(b, x + kw * 0.68F, inner, kw * 0.6F, stripH * 0.6F)
                i += 1
            Next
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' A white card with the shadow and a small capital label. Holds normal
' controls (text boxes, lists) for the settings pages.
Public Class CardPanel
    Inherits Panel

    Private titleText As String = ""
    ' the card's title is also its name for screen readers
    Public Property Title As String
        Get
            Return titleText
        End Get
        Set(value As String)
            titleText = If(value, "")
            AccessibleName = titleText
            AccessibleRole = AccessibleRole.Grouping
        End Set
    End Property
    Public Property Hint As String = ""
    Public Property Rtl As Boolean
    Public Property TitleSize As Single = 12.5F     ' 15 for a dialog's or a wizard step's title
    Public Property Flat As Boolean                 ' the whole window of a dialog: no frame of its own
    Public Property Highlight As Boolean            ' framed in --sel (a shortcut being learned)

    Public Sub New()
        DoubleBuffered = True
        SetStyle(ControlStyles.ResizeRedraw Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.UserPaint, True)
        ' >>> shell
        BackColor = Brand.CardFill
        ' <<< shell
        Padding = New Padding(0)
    End Sub

    ' Where the hint under the title ends: the rows of the card start below it (large text needs more lines)
    Public Function HintBottom() As Integer
        Dim top = Inset + Px(10) + Px(26) + Px(4)
        If Hint = "" Then Return top
        Using f = UiFont(9.5F)
            Dim w = Math.Max(10, Width - Inset * 2 - Px(40))
            Return top + Math.Max(Px(44), TextRenderer.MeasureText(Hint, f, New Size(w, 2000), TextFormatFlags.WordBreak).Height + Px(4))
        End Using
    End Function

    ' the shadow needs a little room around the card, so the card is drawn inset
    Public Shared ReadOnly Property Inset As Integer
        Get
            Return Px(10)
        End Get
    End Property

    Protected Overrides Sub OnPaintBackground(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        If Flat Then
            g.Clear(Brand.CardFill)
        Else
            g.Clear(If(Parent IsNot Nothing, Parent.BackColor, Page))
            Dim r As New RectangleF(Inset, Inset / 2.0F, Width - Inset * 2, Height - Inset * 2)
            ' >>> shell
            Using b As New SolidBrush(Brand.CardFill), rr = RoundRect(r, Px(14)) : g.FillPath(b, rr) : End Using
            ' <<< shell
            Using p As New Pen(If(Highlight, Choice, Line), If(Highlight, Px(2), 1)), rr = RoundRect(r, Px(14)) : g.DrawPath(p, rr) : End Using
        End If
        Using fb = UiFont(TitleSize, FontStyle.Bold), f = UiFont(9.5F)
            Dim tr = New Rectangle(Inset + Px(20), Inset + Px(10), Width - Inset * 2 - Px(40), Px(26))
            DrawLabel(g, Title, fb, Ink, tr, Rtl)
            If Hint <> "" Then
                DrawText(g, Hint, f, InkSoft, New Rectangle(tr.X, tr.Bottom + Px(4), tr.Width, HintBottom() - tr.Bottom - Px(4)), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top)
            End If
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The songs card: label, an All / Learning switch, and one row per song with
' a play button, the name, a small ring for lesson progress and the length.
Public Class SongsCard
    Inherits PaintedControl

    Public Class Song
        Public Property Name As String = ""
        Public Property Length As String = ""
        Public Property Percent As Double = -1     ' lesson progress, -1 = never practiced
        Public Property Active As Boolean
    End Class

    Public Event PlayClicked(name As String)
    Public Event LessonClicked(name As String)    ' double-click on a name opens its lesson
    ' >>> songs
    ' right-click on a song (Remove, Show in folder), and the "Open folder" link in the header
    Public Event RowMenuRequested(name As String, location As Point)
    Public Event FolderLinkClicked()
    Public Property FolderLinkText As String = ""

    Private Function FolderLinkRect() As Rectangle
        If FolderLinkText = "" Then Return Rectangle.Empty
        Using f = UiFont(9, semi:=True)
            Dim w = TextRenderer.MeasureText(FolderLinkText, f).Width + Px(8)
            ' beside the seg, which grows with the text size (SegRects)
            Dim ts = Math.Min(1.25, CDbl(Brand.TextScale))
            Dim right = Width - CardPanel.Inset - Px(18) - Px(92 * ts) * 2 - Px(14)
            Return M(New Rectangle(right - w, CardPanel.Inset + Px(12), w, Px(30 * ts)))
        End Using
    End Function
    ' <<< songs

    Public Property Title As String = "Songs"
    Public Property AllText As String = "All"
    Public Property LearningText As String = "Learning"
    Public Property EmptyText As String = ""
    Public Property LearningOnly As Boolean
    Public ReadOnly Songs As New List(Of Song)

    Private scroll As Integer
    Private hoverRow As Integer = -1

    Private Function Shown() As List(Of Song)
        Return If(LearningOnly, Songs.Where(Function(s) s.Percent > 0).ToList(), Songs)
    End Function

    Private ReadOnly Property ListTop As Integer
        Get
            Return CardPanel.Inset + Px(56)
        End Get
    End Property

    Private ReadOnly Property RowH As Integer
        Get
            Return Px(54)
        End Get
    End Property

    Private Function SegRects() As Rectangle()
        Dim ts = Math.Min(1.25, CDbl(Brand.TextScale))           ' grows with the text size, as the fields do
        Dim w = Px(92 * ts), h = Px(30 * ts), y = CardPanel.Inset + Px(12)
        Dim right = Width - CardPanel.Inset - Px(18)
        Dim a = M(New Rectangle(right - w * 2, y, w, h)), b = M(New Rectangle(right - w, y, w, h))
        Return {a, b}
    End Function

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        ' >>> songs
        If e.Button = MouseButtons.Right Then
            Dim r = RowAt(e.Y)
            If r >= 0 Then RaiseEvent RowMenuRequested(Shown()(r).Name, e.Location)
            Return
        End If
        If FolderLinkRect().Contains(e.Location) Then RaiseEvent FolderLinkClicked() : Return
        ' <<< songs
        Dim seg = SegRects()
        If seg(0).Contains(e.Location) Then LearningOnly = False : scroll = 0 : Invalidate() : Return
        If seg(1).Contains(e.Location) Then LearningOnly = True : scroll = 0 : Invalidate() : Return
        Dim i = RowAt(e.Y)
        If i >= 0 AndAlso M(New Rectangle(CardPanel.Inset + Px(14), 0, Px(48), Height)).Contains(e.X, 1) Then RaiseEvent PlayClicked(Shown()(i).Name)
    End Sub

    Protected Overrides Sub OnMouseDoubleClick(e As MouseEventArgs)
        Dim i = RowAt(e.Y)
        If i >= 0 Then RaiseEvent PlayClicked(Shown()(i).Name)
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim i = RowAt(e.Y)
        Cursor = If(i >= 0 OrElse SegRects().Any(Function(r) r.Contains(e.Location)), Cursors.Hand, Cursors.Default)
        ' >>> songs
        If FolderLinkRect().Contains(e.Location) Then Cursor = Cursors.Hand
        ' <<< songs
        If i <> hoverRow Then hoverRow = i : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hoverRow = -1 : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        Dim maxScroll = Math.Max(0, Shown().Count * RowH - (Height - ListTop - CardPanel.Inset * 2))
        scroll = Math.Max(0, Math.Min(maxScroll, scroll - Math.Sign(e.Delta) * RowH))
        Invalidate()
    End Sub

    ' for screen readers: each song in view, by its title; pressing it plays the song
    Protected Overrides Function CreateAccessibilityInstance() As AccessibleObject
        Return New PaintedAccessible(Me, Function()
                                             Dim list As New List(Of PaintedPart)
                                             Dim shownSongs = Shown()
                                             For i = 0 To shownSongs.Count - 1
                                                 Dim y = ListTop + i * RowH - scroll
                                                 If y + RowH < ListTop OrElse y > Height - CardPanel.Inset * 2 Then Continue For
                                                 Dim name = shownSongs(i).Name, row = i
                                                 list.Add(New PaintedPart(Me, SongTitles.Title(name), AccessibleRole.ListItem,
                                                                          Function() New Rectangle(CardPanel.Inset, ListTop + row * RowH - scroll, Width - CardPanel.Inset * 2, RowH),
                                                                          Sub() RaiseEvent PlayClicked(name)))
                                             Next
                                             Return list
                                         End Function)
    End Function

    Private Function RowAt(y As Integer) As Integer
        If y < ListTop OrElse y > Height - CardPanel.Inset * 2 Then Return -1
        Dim i = (y - ListTop + scroll) \ RowH
        Return If(i < Shown().Count, i, -1)
    End Function

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(Parent.BackColor)
        Dim mg = CardPanel.Inset
        Card(g, New RectangleF(mg, mg / 2.0F, Width - mg * 2, Height - mg * 2))
        CardTitle(g, Title, mg + Px(20), mg + Px(18), Width \ 2)
        ' segmented switch
        Dim seg = SegRects()
        Dim whole = Rectangle.Union(seg(0), seg(1))
        ' the lesson screen's .seg: a soft box with a 1 px line, the chosen part filled with --acc
        Using b As New SolidBrush(Chip), rr = RoundRect(whole, Px(9)) : g.FillPath(b, rr) : End Using
        Using p As New Pen(Line), rr = RoundRect(whole, Px(9)) : g.DrawPath(p, rr) : End Using
        ' the chosen part fills its whole segment, rounded only where the box is (.seg button.on)
        Dim sel = If(LearningOnly, seg(1), seg(0))
        Using clipPath = RoundRect(whole, Px(9))
            Dim st = g.Save()
            g.SetClip(clipPath)
            Using b As New SolidBrush(Choice) : g.FillRectangle(b, sel) : End Using
            g.Restore(st)
        End Using
        Using f = UiFont(8.5F, FontStyle.Bold)
            DrawLabel(g, AllText, f, If(LearningOnly, InkSoft, OnBlue), seg(0), center:=True)
            DrawLabel(g, LearningText, f, If(LearningOnly, OnBlue, InkSoft), seg(1), center:=True)
        End Using
        ' >>> songs
        If FolderLinkText <> "" Then
            Using f = UiFont(9, semi:=True) : DrawLabel(g, FolderLinkText, f, LinkInk, FolderLinkRect(), center:=True) : End Using
        End If
        ' <<< songs

        Dim list = Shown()
        Dim clip As New Rectangle(mg + 1, ListTop, Width - mg * 2 - 2, Height - ListTop - mg * 2)
        g.SetClip(clip)
        Using f = UiFont(11), fa = UiFont(11, semi:=True), fs = UiFont(9)
            If list.Count = 0 Then DrawLabel(g, EmptyText, fs, InkSoft, clip, center:=True)
            For i = 0 To list.Count - 1
                Dim s = list(i)
                Dim y = ListTop + i * RowH - scroll
                If y > Height OrElse y + RowH < ListTop Then Continue For
                Dim row As New Rectangle(mg + Px(16), y + Px(3), Width - mg * 2 - Px(32), RowH - Px(6))
                If s.Active Then
                    Using b As New SolidBrush(GoldSoft), rr = RoundRect(row, Px(10)) : g.FillPath(b, rr) : End Using
                ElseIf i = hoverRow Then
                    ' >>> shell
                    Using b As New SolidBrush(HoverFill), rr = RoundRect(row, Px(10)) : g.FillPath(b, rr) : End Using
                    ' <<< shell
                End If
                If i > 0 AndAlso Not s.Active AndAlso Not list(i - 1).Active Then
                    Using p As New Pen(LineSoft) : g.DrawLine(p, row.X, y, row.Right, y) : End Using
                End If
                ' play / stop button
                Dim btn = M(New Rectangle(row.X + Px(6), y + (RowH - Px(34)) \ 2, Px(34), Px(34)))
                If s.Active Then
                    Using b As New SolidBrush(Gold) : g.FillEllipse(b, btn) : End Using
                    ' >>> shell (text on gold)
                    Using b As New SolidBrush(OnGold) : g.FillRectangle(b, btn.X + btn.Width \ 2 - Px(5), btn.Y + btn.Height \ 2 - Px(5), Px(10), Px(10)) : End Using
                    ' <<< shell
                Else
                    ' >>> shell
                    Using p As New Pen(EdgeLine, Px(1.5)) : g.DrawEllipse(p, btn) : End Using
                    ' <<< shell
                    Using b As New SolidBrush(Ink)
                        Dim cx = btn.X + btn.Width \ 2 - Px(4), cy = btn.Y + btn.Height \ 2
                        g.FillPolygon(b, {New Point(cx, cy - Px(7)), New Point(cx + Px(11), cy), New Point(cx, cy + Px(7))})
                    End Using
                End If
                ' name, ring, length. On a wide card (the Songs page) the columns stop at a readable
                ' width, so the length stays near its name, like the lesson screen's .songrow
                Dim lenW = Px(52), ringW = Px(30)
                Dim colRight = row.X + Math.Min(row.Width, Px(680))
                ' a song's name as words (the file keeps its underscores); a long name gets only a
                ' little smaller, so the rows of the list stay one size, then "…"
                DrawLabel2(g, SongTitles.Title(s.Name), If(s.Active, fa, f), Ink, New Rectangle(row.X + Px(56), y, colRight - row.X - Px(56) - lenW - ringW - Px(30), RowH))
                If s.Percent >= 0 Then
                    Dim rr = MF(New RectangleF(colRight - lenW - ringW - Px(14), y + (RowH - ringW) / 2.0F, ringW, ringW))
                    Ring(g, rr, s.Percent, Px(4))
                End If
                Txt(g, s.Length, fs, InkSoft, New Rectangle(colRight - lenW - Px(4), y, lenW, RowH), alignEnd:=True)
            Next
        End Using
        g.ResetClip()
        ' more rows below: a fade into the card and a thin thumb on the end side, so the list reads as scrollable
        Dim maxScroll = Math.Max(0, list.Count * RowH - clip.Height)
        If maxScroll > 0 Then
            If scroll < maxScroll Then
                Dim fade As New Rectangle(clip.X, clip.Bottom - Px(24), clip.Width, Px(24))
                Using b As New LinearGradientBrush(New Rectangle(fade.X, fade.Y - 1, fade.Width, fade.Height + 2), Color.FromArgb(0, Brand.CardFill), Brand.CardFill, 90.0F)
                    g.FillRectangle(b, fade)
                End Using
            End If
            Dim trackH = clip.Height - Px(12)
            Dim thumbH = Math.Max(Px(24), CInt(trackH * clip.Height / (list.Count * RowH)))
            Dim thumbY = clip.Y + Px(6) + CInt((trackH - thumbH) * scroll / maxScroll)
            Dim thumbX = If(Rtl, clip.X + Px(4), clip.Right - Px(8))
            Using b As New SolidBrush(Line), rr = RoundRect(New RectangleF(thumbX, thumbY, Px(4), thumbH), Px(2)) : g.FillPath(b, rr) : End Using
        End If
    End Sub

End Class

' ---------------------------------------------------------------------------
' "Today's lesson": the ring, the song, the gold button and four small tiles,
' filled from the lesson engine. Before the first lesson it invites to start.
Public Class LessonCard
    Inherits PaintedControl

    Public Event OpenClicked()
    Public Property EmptyHint As String = ""
    Public Event AllClicked()

    Public Property Title As String = "Today's lesson"
    Public Property Song As String = ""
    Public Property Detail As String = ""
    Public Property Percent As Double = -1
    Public Property ButtonText As String = "Open lessons"
    Public Property LinkText As String = "All lessons"
    Public ReadOnly Tiles As New List(Of Tuple(Of String, String))    ' big value, small text

    Private hot As Integer

    Private Function ButtonRect() As Rectangle
        Using f = UiFont(11, FontStyle.Bold)
            Dim w = TextRenderer.MeasureText(ButtonText, f).Width + Px(44)
            Return M(New Rectangle(CardPanel.Inset + Px(22), CardPanel.Inset + Math.Max(Px(178), Px(94) + DetailHeight() + Px(10)), w, Px(50)))
        End Using
    End Function

    ' The lesson's line of numbers as wrapped (large text takes more lines): the button follows it
    Private Function DetailHeight() As Integer
        Dim mg = CardPanel.Inset
        Dim textX = mg + Px(22) + If(Percent >= 0, Px(90) + Px(20), 0)
        Using fd = UiFont(9.5F)
            Return Math.Max(Px(72), TextRenderer.MeasureText(Detail, fd, New Size(Math.Max(10, Width - textX - mg - Px(20)), 2000), TextFormatFlags.WordBreak).Height + Px(4))
        End Using
    End Function

    ' Next to the button when it fits inside the card, otherwise under it (large text sizes)
    Private Function LinkRect() As Rectangle
        Dim b = M(ButtonRect())
        Using f = UiFont(10.5F, semi:=True)
            Dim lw = TextRenderer.MeasureText(LinkText, f).Width + Px(12)
            If LinkBelow() Then Return M(New Rectangle(b.X, b.Bottom + Px(4), lw, Px(34)))
            Return M(New Rectangle(b.Right + Px(16), b.Y, lw, b.Height))
        End Using
    End Function

    Private Function LinkBelow() As Boolean
        Dim b = M(ButtonRect())
        Using f = UiFont(10.5F, semi:=True)
            Return b.Right + Px(16) + TextRenderer.MeasureText(LinkText, f).Width + Px(12) > Width - CardPanel.Inset - Px(8)
        End Using
    End Function

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim h = If(ButtonRect().Contains(e.Location), 1, If(LinkRect().Contains(e.Location), 2, 0))
        Cursor = If(h > 0, Cursors.Hand, Cursors.Default)
        If h <> hot Then hot = h : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        If ButtonRect().Contains(e.Location) Then RaiseEvent OpenClicked()
        If LinkRect().Contains(e.Location) Then RaiseEvent AllClicked()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(Parent.BackColor)
        Dim mg = CardPanel.Inset
        Card(g, New RectangleF(mg, mg / 2.0F, Width - mg * 2, Height - mg * 2))
        CardTitle(g, Title, mg + Px(22), mg + Px(18), Width - mg * 2 - Px(44))
        Dim x = mg + Px(22)
        Dim ringW = Px(90)
        Dim textX = x
        If Percent >= 0 Then
            Dim rr = MF(New RectangleF(x, mg + Px(48), ringW, ringW))
            Ring(g, rr, Percent, Px(9))
            Using f = UiFont(12, FontStyle.Bold) : DrawLabel(g, CInt(Percent).ToString() & "%", f, Ink, Rectangle.Round(rr), center:=True) : End Using
            textX = x + ringW + Px(20)
        End If
        Using ft = UiFont(17, FontStyle.Bold), fd = UiFont(9.5F)
            Txt(g, Song, ft, Ink, New Rectangle(textX, mg + Px(52), Width - textX - mg - Px(20), Px(40)))
            Para(g, Detail, fd, InkSoft, New Rectangle(textX, mg + Px(94), Width - textX - mg - Px(20), DetailHeight()))
        End Using
        Dim br = ButtonRect()
        Using b As New SolidBrush(If(hot = 1, Mix(Gold, Color.White, 0.15), Gold)), rr = RoundRect(br, Px(10)) : g.FillPath(b, rr) : End Using
        Using fb = UiFont(11, FontStyle.Bold), fl = UiFont(10.5F, semi:=True)
            ' >>> shell
            DrawLabel(g, ButtonText, fb, OnGold, br, center:=True)
            DrawLabel(g, LinkText, fl, If(hot = 2, Ink, LinkInk), LinkRect(), Rtl)
            ' <<< shell
        End Using
        ' tiles, two per row
        Dim ty = ButtonRect().Bottom + Px(22) + If(LinkBelow(), Px(30), 0)
        Dim tw = (Width - mg * 2 - Px(44) - Px(14)) \ 2
        Dim th = Px(80)
        Using fv = UiFont(16, FontStyle.Bold), fs = UiFont(8.5F)
            ' before the first lesson: one line on what comes here, instead of an empty card
            If Tiles.Count = 0 AndAlso EmptyHint <> "" Then
                Para(g, EmptyHint, fs, InkSoft, New Rectangle(x, ty, Width - x - mg - Px(22), Px(60)))
            End If
            For i = 0 To Tiles.Count - 1
                Dim r = M(New Rectangle(x + (i Mod 2) * (tw + Px(14)), ty + (i \ 2) * (th + Px(14)), tw, th))
                If r.Bottom > Height - mg * 2 Then Exit For
                Using b As New SolidBrush(Page), rr = RoundRect(r, Px(12)) : g.FillPath(b, rr) : End Using
                DrawLabel(g, Tiles(i).Item1, fv, Ink, New Rectangle(r.X + Px(16), r.Y + Px(10), r.Width - Px(32), Px(34)), Rtl)
                DrawLabel(g, Tiles(i).Item2, fs, InkSoft, New Rectangle(r.X + Px(16), r.Y + Px(44), r.Width - Px(32), Px(24)), Rtl)
            Next
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' The third card: the alarm with its switch, and "Today" as a small timeline.
Public Class AlarmFeedCard
    Inherits PaintedControl

    Public Event Toggled(isOn As Boolean)

    Public Property AlarmTitle As String = "Alarm"
    Public Property TodayTitle As String = "Today"
    Public Property TimeText As String = "07:00"
    Public Property Line1 As String = ""
    Public Property Line2 As String = ""
    Public Property IsOn As Boolean
    Public Property EmptyText As String = ""
    Private ReadOnly items As New List(Of Tuple(Of String, String, Boolean))

    ' the lesson screen's .sw: about 38 x 22
    Private Function SwitchRect() As Rectangle
        Dim ts = Math.Min(1.25, CDbl(Brand.TextScale))           ' grows with the text size, as the switches in the forms
        Return M(New Rectangle(Width - CardPanel.Inset - Px(22) - Px(38 * ts), CardPanel.Inset + Px(60), Px(38 * ts), Px(22 * ts)))
    End Function

    ' The lines are kept as shown, so a change of language starts the list over
    Public Sub Clear()
        items.Clear()
        Invalidate()
    End Sub

    Public Sub Add(text As String, Optional highlight As Boolean = False)
        items.Insert(0, Tuple.Create(text, DateTime.Now.ToString("HH:mm"), highlight))
        If items.Count > 200 Then items.RemoveAt(items.Count - 1)
        Invalidate()
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Cursor = If(SwitchRect().Contains(e.Location), Cursors.Hand, Cursors.Default)
    End Sub

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        If SwitchRect().Contains(e.Location) Then
            IsOn = Not IsOn
            Invalidate()
            RaiseEvent Toggled(IsOn)
        End If
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(Parent.BackColor)
        Dim mg = CardPanel.Inset
        Card(g, New RectangleF(mg, mg / 2.0F, Width - mg * 2, Height - mg * 2))
        Dim x = mg + Px(22)
        CardTitle(g, AlarmTitle, x, mg + Px(18), Width - mg * 2 - Px(44))
        Using ft = UiFont(22, FontStyle.Bold), f = UiFont(9.5F)
            Dim tw = TextRenderer.MeasureText(g, TimeText, ft).Width
            Txt(g, TimeText, ft, If(IsOn, Ink, InkSoft), New Rectangle(x, mg + Px(44), tw + Px(6), Px(52)))
            Txt(g, String.Join("  ·  ", {Line1, Line2}.Where(Function(t) t <> "")), f, InkSoft, New Rectangle(x, mg + Px(96), Width - x - mg - Px(22), Px(24)))
        End Using
        Dim sw = SwitchRect()
        Using b As New SolidBrush(If(IsOn, Green, Mix(Brand.CardFill, Color.FromArgb(127, 127, 127), 0.42F))), path = RoundRect(sw, sw.Height / 2.0F) : g.FillPath(b, path) : End Using
        Dim knob = sw.Height - Px(6)
        Dim kx = If(IsOn Xor Rtl, sw.Right - knob - Px(3), sw.X + Px(3))
        Using b As New SolidBrush(Color.White) : g.FillEllipse(b, kx, sw.Y + Px(3), knob, knob) : End Using

        Caps(g, TodayTitle, x, mg + Px(138), Width - mg * 2 - Px(44))
        Dim y0 = mg + Px(168)
        Dim stepH = Px(52)
        Dim visible = Math.Max(0, Math.Min(items.Count, (Height - mg * 2 - y0) \ stepH))
        Dim lineX = M(New Rectangle(x + Px(5), 0, 1, 1)).X
        If visible > 1 Then Using p As New Pen(Line, Px(2)) : g.DrawLine(p, lineX, y0 + Px(10), lineX, y0 + (visible - 1) * stepH + Px(10)) : End Using
        Using f = UiFont(10), fs = UiFont(8.5F)
            If items.Count = 0 AndAlso EmptyText <> "" Then Txt(g, EmptyText, fs, InkSoft, New Rectangle(x, y0, Width - x - mg - Px(22), Px(22)))
            For i = 0 To visible - 1
                Dim it = items(i)
                Dim y = y0 + i * stepH
                Dim dot = M(New Rectangle(x, y + Px(5), Px(11), Px(11)))
                If it.Item3 Then
                    Using b As New SolidBrush(Gold) : g.FillEllipse(b, dot) : End Using
                Else
                    ' >>> shell
                    Using b As New SolidBrush(Brand.CardFill) : g.FillEllipse(b, dot) : End Using
                    ' <<< shell
                    Using p As New Pen(Blue, Px(2)) : g.DrawEllipse(p, dot) : End Using
                End If
                Txt(g, it.Item1, f, Ink, New Rectangle(x + Px(24), y, Width - x - mg - Px(40), Px(22)))
                Txt(g, it.Item2, fs, InkSoft, New Rectangle(x + Px(24), y + Px(22), Width - x - mg - Px(40), Px(20)))
            Next
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' A simple list of rows (used for the shortcuts).
Public Class RowListView
    Inherits PaintedControl

    Public Class Row
        Public Property Key As String = ""
        Public Property Title As String = ""
        Public Property Side As String = ""
    End Class

    Public Event SelectionChanged(key As String)
    Public Property EmptyText As String = ""
    Public ReadOnly Rows As New List(Of Row)
    Public Property SelectedKey As String = ""
    Private scroll As Integer

    Private ReadOnly Property RowH As Integer
        Get
            Return Px(46)
        End Get
    End Property

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        Dim i = (e.Y + scroll) \ RowH
        If i < 0 OrElse i >= Rows.Count Then Return
        SelectedKey = Rows(i).Key
        RaiseEvent SelectionChanged(SelectedKey)
        Invalidate()
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        Dim maxScroll = Math.Max(0, Rows.Count * RowH - Height)
        scroll = Math.Max(0, Math.Min(maxScroll, scroll - Math.Sign(e.Delta) * RowH))
        Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        ' >>> shell
        g.Clear(Brand.CardFill)
        ' <<< shell
        Using f = UiFont(10.5F), fs = UiFont(9)
            If Rows.Count = 0 Then DrawLabel(g, EmptyText, fs, InkSoft, ClientRectangle, center:=True)
            For i = 0 To Rows.Count - 1
                Dim y = i * RowH - scroll
                Dim r As New Rectangle(0, y + Px(2), Width, RowH - Px(4))
                If Rows(i).Key = SelectedKey Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(10)) : g.FillPath(b, rr) : End Using
                If i > 0 Then Using p As New Pen(LineSoft) : g.DrawLine(p, Px(8), y, Width - Px(8), y) : End Using
                Txt(g, Rows(i).Title, f, Ink, New Rectangle(Px(14), y, Width - Px(150), RowH))
                Txt(g, Rows(i).Side, fs, InkSoft, New Rectangle(Width - Px(140), y, Px(126), RowH), alignEnd:=True)
            Next
        End Using
    End Sub

End Class

' ---------------------------------------------------------------------------
' A rounded button in one of three styles.
Public Class BrandButton
    Inherits Button

    Public Enum Kinds
        Plain
        Gold
        Navy      ' drawn as the lesson screen's ghost button (.btn.ghost); the name is kept
        Red       ' the lesson screen's .btn.red (--bad): a Yes that deletes or turns a risk on
    End Enum

    Public Property Kind As Kinds = Kinds.Plain
    Private hot As Boolean

    Public Sub New()
        FlatStyle = FlatStyle.Flat
        FlatAppearance.BorderSize = 0
        Cursor = Cursors.Hand
        SetStyle(ControlStyles.SupportsTransparentBackColor, True)
    End Sub

    Protected Overrides Sub OnMouseEnter(e As EventArgs)
        hot = True : Invalidate() : MyBase.OnMouseEnter(e)
    End Sub

    Protected Overrides Sub OnMouseLeave(e As EventArgs)
        hot = False : Invalidate() : MyBase.OnMouseLeave(e)
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        ' the corners show what is painted under the button (a card, a tinted box), not a flat color
        If Parent IsNot Nothing Then
            Dim st = g.Save()
            g.TranslateTransform(-Left, -Top)
            Using pe As New PaintEventArgs(g, New Rectangle(Left, Top, Width, Height))
                InvokePaintBackground(Parent, pe)
                InvokePaint(Parent, pe)
            End Using
            g.Restore(st)
        Else
            g.Clear(Page)
        End If
        Smooth(g)
        ' the lesson screen's two button styles: .btn (filled --acc) and .btn.ghost (--pane2, a --line edge)
        Dim back As Color, fore As Color, edge As Color
        Select Case Kind
            ' >>> shell
            Case Kinds.Gold : back = Gold : fore = OnGold : edge = Gold
            Case Kinds.Navy : back = Chip : fore = Ink : edge = Line
            Case Kinds.Red : back = Red : fore = Color.White : edge = Red
            Case Else : back = Brand.CardFill : fore = Ink : edge = EdgeLine
            ' <<< shell
        End Select
        If Not Enabled Then back = Mix(back, Page, 0.6) : fore = Mix(fore, Page, 0.5) : edge = Mix(edge, Page, 0.5)
        ' hover: a little brighter on gold, a gold edge on the others (.btn:hover, .btn.ghost:hover)
        If hot AndAlso Enabled Then
            If Kind = Kinds.Gold OrElse Kind = Kinds.Red Then back = Mix(back, Color.White, 0.08) Else edge = Choice
        End If
        ' reached with Tab: one gold ring outside the fill, like outline: 2px solid --sel; outline-offset: 2px
        Dim ring = Focused AndAlso ShowFocusCues
        Dim inset = If(ring, Px(3.5), 0.5F)
        Dim r As New RectangleF(inset, inset, Width - 1 - inset * 2, Height - 1 - inset * 2)
        Using b As New SolidBrush(back), rr = RoundRect(r, Px(8)) : g.FillPath(b, rr) : End Using
        Using p As New Pen(edge), rr = RoundRect(r, Px(8)) : g.DrawPath(p, rr) : End Using
        If ring Then
            Using p As New Pen(Choice, Math.Max(1.5F, Px(2)))
                Using rr = RoundRect(New RectangleF(1, 1, Width - 3, Height - 3), Px(10)) : g.DrawPath(p, rr) : End Using
            End Using
        End If
        ' the text fits the button: smaller when it is long, on two lines when the button is tall
        Using f = UiFont(10, FontStyle.Bold)
            Dim inner = Rectangle.Inflate(ClientRectangle, -Px(8), -Px(2))
            DrawText(g, Text, f, fore, inner, Brand.TextAlign.Center, wrap:=Height >= f.Height * 2.4)
        End Using
    End Sub

    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e) : Invalidate()
    End Sub

    Protected Overrides Sub OnLostFocus(e As EventArgs)
        MyBase.OnLostFocus(e) : Invalidate()
    End Sub

End Class
