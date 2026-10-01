Imports ArmonicoWin.Brand

' The live keyboard along the bottom of the window. It draws exactly the range
' that was measured (25 to 88 keys) and stretches it over the whole width.
' Keys light up gold and fade out; they can be played with the mouse and with
' the computer's keys, like on the lesson screen. Labels follow the same
' systems as the lesson screen: key numbers, C D E, Do Re Mi, computer keys.
' It is never mirrored for Hebrew: a piano's low notes are always on the left.
Public Class KeyboardView
    Inherits Control

    Public Enum LabelModes
        Numbers
        Letters
        DoReMi
        ComputerKeys
        None
    End Enum

    Public Event KeyPressedByUser(note As Integer)    ' mouse
    Public Event KeyReleasedByUser(note As Integer)

    Public Property Lowest As Integer = 36
    Public Property Highest As Integer = 96
    Public Property HeaderText As String = ""
    Public Property HeaderValue As String = ""
    Public Property InfoText As String = ""          ' right side: "61 keys · Q = C4"
    Public Property PromptText As String = ""        ' shown big over the keys while measuring
    Public Property PedalDown As Boolean
    Public Property PedalLabel As String = "Pedal"
    Public Property Labels As LabelModes = LabelModes.Numbers
    Public Property PcBase As Integer = 48           ' the note under Z (Q is an octave higher)

    Private ReadOnly glow As New Dictionary(Of Integer, Double)
    Private ReadOnly held As New HashSet(Of Integer)
    Private mouseNote As Integer = -1
    Private WithEvents fade As New Timer With {.Interval = 33}

    ' The computer keys, by their place on the keyboard (scan codes), so they
    ' work the same with a Hebrew layout. Two rows, each an octave with the
    ' black keys on the row above it: the same map as the lesson screen.
    Public Shared ReadOnly PcRows As New Dictionary(Of Integer, Integer) From {
        {&H2C, 0}, {&H1F, 1}, {&H2D, 2}, {&H20, 3}, {&H2E, 4}, {&H2F, 5}, {&H22, 6}, {&H30, 7}, {&H23, 8}, {&H31, 9}, {&H24, 10}, {&H32, 11},
        {&H33, 12}, {&H26, 13}, {&H34, 14}, {&H27, 15}, {&H35, 16},
        {&H10, 12}, {&H3, 13}, {&H11, 14}, {&H4, 15}, {&H12, 16}, {&H13, 17}, {&H6, 18}, {&H14, 19}, {&H7, 20}, {&H15, 21},
        {&H8, 22}, {&H16, 23}, {&H17, 24}, {&HA, 25}, {&H18, 26}, {&HB, 27}, {&H19, 28}, {&H1A, 29}, {&H1B, 31}}
    Private Shared ReadOnly PcLetters As New Dictionary(Of Integer, String) From {
        {&H2C, "Z"}, {&H1F, "S"}, {&H2D, "X"}, {&H20, "D"}, {&H2E, "C"}, {&H2F, "V"}, {&H22, "G"}, {&H30, "B"}, {&H23, "H"}, {&H31, "N"}, {&H24, "J"}, {&H32, "M"},
        {&H33, ","}, {&H26, "L"}, {&H34, "."}, {&H27, ";"}, {&H35, "/"},
        {&H10, "Q"}, {&H3, "2"}, {&H11, "W"}, {&H4, "3"}, {&H12, "E"}, {&H13, "R"}, {&H6, "5"}, {&H14, "T"}, {&H7, "6"}, {&H15, "Y"},
        {&H8, "7"}, {&H16, "U"}, {&H17, "I"}, {&HA, "9"}, {&H18, "O"}, {&HB, "0"}, {&H19, "P"}, {&H1A, "["}, {&H1B, "]"}}

    Public Sub New()
        DoubleBuffered = True
        SetStyle(ControlStyles.ResizeRedraw Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.UserPaint, True)
        Cursor = Cursors.Hand
    End Sub

    Public Sub Press(note As Integer)
        held.Add(note)
        glow(note) = 1.0
        fade.Start()
        Invalidate()
    End Sub

    Public Sub Release(note As Integer)
        held.Remove(note)
        fade.Start()
    End Sub

    Private Sub fade_Tick(sender As Object, e As EventArgs) Handles fade.Tick
        For Each n In glow.Keys.ToList()
            If held.Contains(n) Then Continue For
            glow(n) -= 0.04
            If glow(n) <= 0 Then glow.Remove(n)
        Next
        If glow.Count = 0 Then fade.Stop()
        Invalidate()
    End Sub

    Public Shared Function IsBlack(note As Integer) As Boolean
        Dim k = note Mod 12
        Return k = 1 OrElse k = 3 OrElse k = 6 OrElse k = 8 OrElse k = 10
    End Function

    ' The lowest and highest notes the computer keys can start from, so both rows stay on the keyboard
    Public ReadOnly Property PcBaseMin As Integer
        Get
            Return CInt(Math.Ceiling(Lowest / 12.0)) * 12
        End Get
    End Property

    Public ReadOnly Property PcBaseMax As Integer
        Get
            Return Math.Max(PcBaseMin, CInt(Math.Floor((Highest - 23) / 12.0)) * 12)
        End Get
    End Property

    ' Key numbers as on the lesson screen: 1 is the leftmost white key, a black key is "10#"
    Public Function KeyNumber(note As Integer) As String
        Dim white = If(IsBlack(note), note - 1, note)
        Dim first = If(IsBlack(Lowest), Lowest + 1, Lowest)
        Dim n = 0
        For k = first To white
            If Not IsBlack(k) Then n += 1
        Next
        Return n.ToString() & If(IsBlack(note), "#", "")
    End Function

    Public Function KeyLabel(note As Integer) As String
        Select Case Labels
            Case LabelModes.Numbers : Return KeyNumber(note)
            Case LabelModes.Letters : Return {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"}(note Mod 12) & If(note Mod 12 = 0, (note \ 12 - 1).ToString(), "")
            Case LabelModes.DoReMi : Return {"Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"}(note Mod 12)
            Case LabelModes.ComputerKeys
                ' where two keys play the same note, the upper row's key is shown
                For Each kv In PcRows.Reverse()
                    If PcBase + kv.Value = note Then Return PcLetters(kv.Key)
                Next
                Return ""
            Case Else : Return ""
        End Select
    End Function

    ' ---------- geometry ----------

    Private ReadOnly Property HeadH As Integer
        Get
            Return Px(34)
        End Get
    End Property

    Private Function KeyArea() As Rectangle
        Return New Rectangle(Px(24), HeadH, Width - Px(48), Height - HeadH - Px(14))
    End Function

    Private Function Whites() As List(Of Integer)
        Return Enumerable.Range(Lowest, Math.Max(0, Highest - Lowest + 1)).Where(Function(n) Not IsBlack(n)).ToList()
    End Function

    Private Function NoteAt(p As Point) As Integer
        Dim area = KeyArea()
        Dim ws = Whites()
        If ws.Count = 0 OrElse Not area.Contains(p) Then Return -1
        Dim ww = area.Width / CSng(ws.Count)
        If p.Y < area.Y + area.Height * 0.6F Then
            For n = Lowest To Highest
                If Not IsBlack(n) Then Continue For
                Dim i = ws.IndexOf(n - 1)
                If i < 0 Then Continue For
                Dim x = area.X + (i + 1) * ww - ww * 0.3F
                If p.X >= x AndAlso p.X <= x + ww * 0.6F Then Return n
            Next
        End If
        Dim wi = CInt(Math.Floor((p.X - area.X) / ww))
        Return If(wi >= 0 AndAlso wi < ws.Count, ws(wi), -1)
    End Function

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        Dim n = NoteAt(e.Location)
        If n < 0 Then Return
        mouseNote = n
        Capture = True
        RaiseEvent KeyPressedByUser(n)
    End Sub

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        If mouseNote < 0 OrElse e.Button <> MouseButtons.Left Then Return
        Dim n = NoteAt(e.Location)
        If n <> mouseNote AndAlso n >= 0 Then       ' a glissando across the keys
            RaiseEvent KeyReleasedByUser(mouseNote)
            mouseNote = n
            RaiseEvent KeyPressedByUser(n)
        End If
    End Sub

    Protected Overrides Sub OnMouseUp(e As MouseEventArgs)
        If mouseNote >= 0 Then RaiseEvent KeyReleasedByUser(mouseNote)
        mouseNote = -1
    End Sub

    ' ---------- drawing ----------

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Using bg As New Drawing2D.LinearGradientBrush(ClientRectangle, BannerNavyLight, BannerNavy, 90.0F)
            g.FillRectangle(bg, ClientRectangle)
        End Using

        Using f = UiFont(9.5F), fb = UiFont(9.5F, FontStyle.Bold)
            Dim hx = Px(24)
            Dim w1 = TextRenderer.MeasureText(g, HeaderText & " ", f).Width
            DrawLabel(g, HeaderText, f, SkyText, New Rectangle(hx, 0, w1 + 4, HeadH))
            DrawLabel(g, HeaderValue, fb, GoldText, New Rectangle(hx + w1, 0, Px(420), HeadH))
            Dim pw = TextRenderer.MeasureText(g, PedalLabel, f).Width
            Dim px0 = Width - Px(24) - pw
            DrawLabel(g, PedalLabel, f, SkyText, New Rectangle(px0, 0, pw + 4, HeadH))
            Using pb As New SolidBrush(If(PedalDown, Gold, Color.FromArgb(42, 66, 102)))
                Using rr = RoundRect(New RectangleF(px0 - Px(32), HeadH / 2.0F - Px(4), Px(24), Px(9)), Px(3)) : g.FillPath(pb, rr) : End Using
            End Using
            Dim iw = TextRenderer.MeasureText(g, InfoText, f).Width
            DrawLabel(g, InfoText, f, SkyText, New Rectangle(px0 - Px(52) - iw, 0, iw + 4, HeadH))
        End Using

        Dim area = KeyArea()
        Dim ws = Whites()
        If ws.Count = 0 OrElse area.Width < 50 Then Return
        Dim ww = area.Width / CSng(ws.Count)
        Dim bw = ww * 0.6F
        Dim bh = area.Height * 0.6F
        Dim labelSize = Math.Max(6.0F, Math.Min(10.0F, ww / Brand.Scale / 3.4F))

        Using f = UiFont(labelSize, FontStyle.Bold), fc = UiFont(Math.Max(6.0F, labelSize - 1.0F), FontStyle.Bold)
            For i = 0 To ws.Count - 1
                Dim n = ws(i)
                Dim r As New RectangleF(area.X + i * ww + 1, area.Y, ww - 2, area.Height)
                Dim lvl As Double = 0
                glow.TryGetValue(n, lvl)
                Using b As New SolidBrush(Mix(KeyWhite, Gold, lvl))
                    Using rr = RoundRect(New RectangleF(r.X, r.Y - Px(8), r.Width, r.Height + Px(8)), Px(5)) : g.FillPath(b, rr) : End Using
                End Using
                Dim lbl = KeyLabel(n)
                If lbl <> "" Then
                    ' >>> shell (labels on the white keys keep their color in dark mode)
                    DrawLabel(g, lbl, f, KeyText, Rectangle.Round(New RectangleF(r.X - 6, r.Bottom - Px(26), r.Width + 12, Px(22))), center:=True)
                ElseIf n Mod 12 = 0 AndAlso Labels <> LabelModes.None Then
                    DrawLabel(g, "C" & (n \ 12 - 1).ToString(), fc, KeyText, Rectangle.Round(New RectangleF(r.X - 6, r.Bottom - Px(26), r.Width + 12, Px(22))), center:=True)
                    ' <<< shell
                End If
            Next
            For n = Lowest To Highest
                If Not IsBlack(n) Then Continue For
                Dim i = ws.IndexOf(n - 1)
                If i < 0 Then Continue For
                Dim x = area.X + (i + 1) * ww - bw / 2
                Dim lvl As Double = 0
                glow.TryGetValue(n, lvl)
                Using b As New SolidBrush(Mix(KeyBlack, Gold, lvl))
                    Using rr = RoundRect(New RectangleF(x, area.Y - Px(6), bw, bh + Px(6)), Px(4)) : g.FillPath(b, rr) : End Using
                End Using
                If Labels = LabelModes.ComputerKeys OrElse (Labels <> LabelModes.None AndAlso ww >= Px(30)) Then
                    Dim lbl = KeyLabel(n)
                    ' >>> shell
                    If lbl <> "" Then DrawLabel(g, lbl, fc, If(lvl > 0.5, OnGold, SkyText), Rectangle.Round(New RectangleF(x - 8, area.Y + bh - Px(24), bw + 16, Px(20))), center:=True)
                    ' <<< shell
                End If
            Next
        End Using

        If PromptText <> "" Then
            Using shade As New SolidBrush(Color.FromArgb(215, BannerNavy)), f = UiFont(15, FontStyle.Bold)
                Dim pr As New Rectangle(area.X + area.Width \ 6, area.Y + area.Height \ 4, area.Width * 2 \ 3, area.Height \ 2)
                Using rr = RoundRect(pr, Px(12)) : g.FillPath(shade, rr) : End Using
                DrawLabel(g, PromptText, f, GoldText, pr, center:=True)
            End Using
        End If
    End Sub

End Class
