Imports System.Drawing.Drawing2D
Imports System.Reflection

' The Armonico look in one place: the same colors as the lesson screen and the
' logo, so the Windows app, the website and the screen feel like one product.
Public NotInheritable Class Brand

    ' >>> shell
    ' The colors are properties that follow the current theme (light or dark,
    ' see BrandTheme.vb). The names are unchanged, so every caller stays the same.
    Public Shared ReadOnly Property Navy As Color
        Get
            Return ActivePalette.Navy
        End Get
    End Property
    ' The banner's navy, the same in both themes (the band, the keyboard, the welcome banner)
    Public Shared ReadOnly BannerNavy As Color = ColorTranslator.FromHtml("#0e2a47")
    Public Shared ReadOnly BannerNavyLight As Color = ColorTranslator.FromHtml("#132c52")

    ' Text in the accent (links, captions, values): the lesson screen's --link, readable on cards;
    ' the accent itself (Blue, Choice) stays for fills
    Public Shared ReadOnly Property LinkInk As Color
        Get
            Return ActivePalette.Link
        End Get
    End Property

    Public Shared ReadOnly Property NavyDeep As Color
        Get
            Return ActivePalette.NavyDeep
        End Get
    End Property
    Public Shared ReadOnly Property NavyLight As Color
        Get
            Return ActivePalette.NavyLight
        End Get
    End Property
    Public Shared ReadOnly Property NavyLine As Color
        Get
            Return ActivePalette.NavyLine
        End Get
    End Property
    Public Shared ReadOnly Property LcdBack As Color
        Get
            Return ActivePalette.LcdBack
        End Get
    End Property
    Public Shared ReadOnly Property LcdEdge As Color
        Get
            Return ActivePalette.LcdEdge
        End Get
    End Property
    Public Shared ReadOnly Property Gold As Color
        Get
            Return ActivePalette.Gold
        End Get
    End Property
    Public Shared ReadOnly Property GoldText As Color
        Get
            Return ActivePalette.GoldText
        End Get
    End Property
    Public Shared ReadOnly Property GoldSoft As Color
        Get
            Return ActivePalette.GoldSoft
        End Get
    End Property
    Public Shared ReadOnly Property Blue As Color
        Get
            Return ActivePalette.Blue
        End Get
    End Property

    Public Shared ReadOnly Property Choice As Color
        Get
            Return ActivePalette.Choice
        End Get
    End Property

    Public Shared ReadOnly Property OnBlue As Color
        Get
            Return ActivePalette.OnBlue
        End Get
    End Property
    Public Shared ReadOnly Property SkyText As Color
        Get
            Return ActivePalette.SkyText
        End Get
    End Property
    Public Shared ReadOnly Property RailText As Color
        Get
            Return ActivePalette.RailText
        End Get
    End Property
    Public Shared ReadOnly Property Page As Color
        Get
            Return ActivePalette.Page
        End Get
    End Property
    Public Shared ReadOnly Property Line As Color
        Get
            Return ActivePalette.Line
        End Get
    End Property
    Public Shared ReadOnly Property Chip As Color
        Get
            Return ActivePalette.Chip
        End Get
    End Property
    Public Shared ReadOnly Property LineSoft As Color
        Get
            Return ActivePalette.LineSoft
        End Get
    End Property
    Public Shared ReadOnly Property Ink As Color
        Get
            Return ActivePalette.Ink
        End Get
    End Property
    Public Shared ReadOnly Property InkSoft As Color
        Get
            Return ActivePalette.InkSoft
        End Get
    End Property
    Public Shared ReadOnly Property KeyWhite As Color
        Get
            Return ActivePalette.KeyWhite
        End Get
    End Property
    Public Shared ReadOnly Property KeyBlack As Color
        Get
            Return ActivePalette.KeyBlack
        End Get
    End Property
    Public Shared ReadOnly Property Green As Color
        Get
            Return ActivePalette.Green
        End Get
    End Property
    Public Shared ReadOnly Property Red As Color
        Get
            Return ActivePalette.Red
        End Get
    End Property
    ' <<< shell

    ' ---------- size ----------
    ' Everything is designed for a 1280 x 760 window and grows with the window
    ' (up to 1.8 times on a big screen), so a maximized window is not "small".
    Public Shared Property Scale As Single = 1.0F

    Public Shared Function Px(n As Double) As Integer
        Return CInt(Math.Round(n * Scale))
    End Function

    ' ---------- fonts ----------
    ' Heebo, the font of the lesson screen, packed inside the EXE. It has Hebrew
    ' and Latin in one design, so mixed lines look like one text.
    ' Two registrations are needed: GDI+ (for Font objects) and GDI (for
    ' TextRenderer, which draws Hebrew right-to-left correctly).
    Private Shared ReadOnly fonts As New Drawing.Text.PrivateFontCollection()
    Private Shared fontsLoaded As Boolean
    Private Shared heebo As FontFamily, heeboSemi As FontFamily, heeboMedium As FontFamily

    <Runtime.InteropServices.DllImport("gdi32.dll")>
    Private Shared Function AddFontMemResourceEx(pbFont As IntPtr, cbFont As UInteger, pdv As IntPtr, ByRef pcFonts As UInteger) As IntPtr
    End Function

    Public Shared Sub LoadFonts()
        If fontsLoaded Then Return
        fontsLoaded = True
        For Each name In {"Heebo-Regular.ttf", "Heebo-Medium.ttf", "Heebo-Bold.ttf", "Heebo-SemiBold.ttf"}
            Using s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Armonico." & name)
                If s Is Nothing Then Continue For
                Dim data = ReadAll(s)
                ' the memory must stay alive for as long as the fonts are used: the whole run
                Dim p = Runtime.InteropServices.Marshal.AllocCoTaskMem(data.Length)
                Runtime.InteropServices.Marshal.Copy(data, 0, p, data.Length)
                fonts.AddMemoryFont(p, data.Length)
                Dim count As UInteger
                Try
                    AddFontMemResourceEx(p, CUInt(data.Length), IntPtr.Zero, count)
                Catch
                End Try
            End Using
        Next
        heebo = fonts.Families.FirstOrDefault(Function(f) f.Name = "Heebo")
        heeboSemi = fonts.Families.FirstOrDefault(Function(f) f.Name = "Heebo SemiBold")
        heeboMedium = fonts.Families.FirstOrDefault(Function(f) f.Name = "Heebo Medium")
    End Sub

    ' size is in points at Scale 1; "semi" gives the in-between weight used for names and buttons
    Public Shared Function UiFont(size As Single, Optional style As FontStyle = FontStyle.Regular, Optional semi As Boolean = False) As Font
        ' >>> shell
        Dim pt = size * Scale * TextScale      ' Windows' text size times Normal / Large / Extra large (BrandTheme.vb)
        ' <<< shell
        If semi AndAlso heeboSemi IsNot Nothing Then Return New Font(heeboSemi, pt, FontStyle.Regular, GraphicsUnit.Point)
        ' body text in weight 500, as the lesson screen's (Regular 400 looked thin and grey next to it)
        If style = FontStyle.Regular AndAlso heeboMedium IsNot Nothing Then Return New Font(heeboMedium, pt, FontStyle.Regular, GraphicsUnit.Point)
        If heebo IsNot Nothing Then Return New Font(heebo, pt, style, GraphicsUnit.Point)
        Return New Font("Segoe UI", pt, style, GraphicsUnit.Point)
    End Function

    ' The "screen" font of the LCD strip
    Public Shared Function LcdFont(size As Single, Optional style As FontStyle = FontStyle.Regular) As Font
        Return New Font("Consolas", size * Scale, style, GraphicsUnit.Point)
    End Function

    Public Shared Function RoundRect(r As RectangleF, radius As Single) As GraphicsPath
        Dim p As New GraphicsPath()
        Dim d = Math.Min(radius * 2, Math.Min(r.Width, r.Height))
        If d <= 0 Then
            p.AddRectangle(r)
            Return p
        End If
        p.AddArc(r.X, r.Y, d, d, 180, 90)
        p.AddArc(r.Right - d, r.Y, d, d, 270, 90)
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90)
        p.AddArc(r.X, r.Bottom - d, d, d, 90, 90)
        p.CloseFigure()
        Return p
    End Function

    ' Mixes two colors: amount 0 = a, 1 = b. Used for keys that fade out.
    Public Shared Function Mix(a As Color, b As Color, amount As Double) As Color
        amount = Math.Max(0, Math.Min(1, amount))
        ' CInt first: color parts are bytes, and byte minus byte below zero is an overflow in VB
        Return Color.FromArgb(CInt(CInt(a.R) + (CInt(b.R) - CInt(a.R)) * amount), CInt(CInt(a.G) + (CInt(b.G) - CInt(a.G)) * amount), CInt(CInt(a.B) + (CInt(b.B) - CInt(a.B)) * amount))
    End Function

    ' Images are packed inside Armonico.exe so the program stays one file.
    Public Shared Function LoadImage(name As String) As Image
        Using s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Armonico." & name)
            If s Is Nothing Then Return Nothing
            Return Image.FromStream(New IO.MemoryStream(ReadAll(s)))
        End Using
    End Function

    Public Shared Function LoadIcon() As Icon
        Using s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Armonico.armonico.ico")
            If s Is Nothing Then Return SystemIcons.Application
            Return New Icon(New IO.MemoryStream(ReadAll(s)))
        End Using
    End Function

    Private Shared Function ReadAll(s As IO.Stream) As Byte()
        Using m As New IO.MemoryStream()
            s.CopyTo(m)
            Return m.ToArray()
        End Using
    End Function

    Public Shared Sub Smooth(g As Graphics)
        g.SmoothingMode = SmoothingMode.AntiAlias
        g.TextRenderingHint = Drawing.Text.TextRenderingHint.ClearTypeGridFit
    End Sub

    ' Text drawn the GDI way, which handles Hebrew and right-to-left correctly.
    ' "rtl" sets the text against the right edge; the reading direction follows the
    ' text itself (see DrawText), so a time or an English name next to Hebrew stays whole.
    Public Shared Sub DrawLabel(g As Graphics, s As String, f As Font, c As Color, r As Rectangle, Optional rtl As Boolean = False,
                    Optional center As Boolean = False, Optional vcenter As Boolean = True)
        Dim h = If(center, TextAlign.Center, If(rtl, TextAlign.Right, TextAlign.Left))
        DrawText(g, s, f, c, r, h, valign:=If(vcenter, VAlign.Middle, VAlign.Top))
    End Sub

    ' ---------- text: direction, alignment and fitting ----------
    ' Start is the side a line begins on in the window's language (right in Hebrew,
    ' left in English); Left and Right are fixed sides, whatever the language.
    Public Enum TextAlign
        Start
        [End]
        Center
        Left
        Right
    End Enum

    Public Enum VAlign
        Top
        Middle
        Bottom
    End Enum

    ' Hebrew (or another right-to-left script) anywhere in the text
    Public Shared Function HasRtl(s As String) As Boolean
        If String.IsNullOrEmpty(s) Then Return False
        For Each ch In s
            Dim c = AscW(ch)
            If (c >= &H590 AndAlso c <= &H8FF) OrElse (c >= &HFB1D AndAlso c <= &HFDFF) OrElse (c >= &HFE70 AndAlso c <= &HFEFF) Then Return True
        Next
        Return False
    End Function

    ' A text reads right to left when it holds Hebrew and the window is in Hebrew, or when
    ' it begins with Hebrew. An address, a time, a key name or an English song name stays
    ' left to right, so its brackets and punctuation keep their place.
    Public Shared Function ReadsRtl(s As String) As Boolean
        If Not HasRtl(s) Then Return False
        If Lang.Hebrew Then Return True
        For Each ch In s
            If Char.IsLetter(ch) Then Return HasRtl(ch.ToString())
        Next
        Return False
    End Function

    Private Shared Function PhysicalRight(a As TextAlign) As Boolean
        Select Case a
            Case TextAlign.Right : Return True
            Case TextAlign.Start : Return Lang.Hebrew
            Case TextAlign.End : Return Not Lang.Hebrew
            Case Else : Return False
        End Select
    End Function

    Public Shared Function TextFlags(s As String, align As TextAlign, wrap As Boolean, valign As VAlign) As TextFormatFlags
        ' the Graphics' offset and clip are kept: a button draws its parent under its corners through a
        ' moved Graphics (BrandButton.OnPaint), and without these the parent's text lands on the button
        Dim flags = TextFormatFlags.NoPrefix Or TextFormatFlags.PreserveGraphicsTranslateTransform Or TextFormatFlags.PreserveGraphicsClipping
        flags = flags Or If(wrap, TextFormatFlags.WordBreak, TextFormatFlags.SingleLine)
        Select Case valign
            Case VAlign.Middle : flags = flags Or TextFormatFlags.VerticalCenter
            Case VAlign.Bottom : flags = flags Or TextFormatFlags.Bottom
        End Select
        If align = TextAlign.Center Then
            flags = flags Or TextFormatFlags.HorizontalCenter
        ElseIf PhysicalRight(align) Then
            flags = flags Or TextFormatFlags.Right
        End If
        If ReadsRtl(s) Then flags = flags Or TextFormatFlags.RightToLeft
        Return flags
    End Function

    ' The smallest a text is made to fit its place, before it is cut with "…"
    Private Const MinFit As Single = 0.72F

    ' The font that lets the text fit in the size: the font itself when it fits, else a
    ' smaller copy of it (the caller disposes a copy: compare with the font passed in).
    Public Shared Function FitFont(s As String, f As Font, room As Size, flags As TextFormatFlags, Optional minScale As Single = MinFit) As Font
        If String.IsNullOrEmpty(s) OrElse room.Width <= 0 OrElse room.Height <= 0 Then Return f
        Dim wrap = (flags And TextFormatFlags.WordBreak) <> 0
        Dim measureFlags = flags And Not (TextFormatFlags.EndEllipsis Or TextFormatFlags.VerticalCenter Or TextFormatFlags.Bottom)
        Dim scale = 1.0F
        Dim current = f
        Do
            Dim sz = TextRenderer.MeasureText(s, current, New Size(If(wrap, room.Width, Integer.MaxValue), Integer.MaxValue), measureFlags)
            Dim fits = If(wrap, sz.Height <= room.Height AndAlso sz.Width <= room.Width + 1, sz.Width <= room.Width)
            If fits OrElse scale <= minScale Then Return current
            scale -= 0.07F
            If current IsNot f Then current.Dispose()
            current = New Font(f.FontFamily, Math.Max(1.0F, f.Size * Math.Max(minScale, scale)), f.Style, f.Unit)
        Loop
    End Function

    ' One way to draw every text of the app: the reading direction from the text, the side
    ' from the language, a smaller size when it does not fit, and "…" only as a last resort.
    Public Shared Sub DrawText(g As Graphics, s As String, f As Font, c As Color, r As Rectangle,
                               Optional align As TextAlign = TextAlign.Start, Optional wrap As Boolean = False,
                               Optional valign As VAlign = VAlign.Middle, Optional fit As Boolean = True, Optional minScale As Single = MinFit)
        If String.IsNullOrEmpty(s) OrElse r.Width <= 0 OrElse r.Height <= 0 Then Return
        s = s.Replace(vbCrLf, vbLf).Replace(vbLf, vbCrLf)
        Dim flags = TextFlags(s, align, wrap, valign)
        Dim use = If(fit, FitFont(s, f, r.Size, flags, minScale), f)
        Try
            ' "…" closes a single line that is still too long; wrapped text is never cut that way
            TextRenderer.DrawText(g, s, use, r, c, If(wrap, flags, flags Or TextFormatFlags.EndEllipsis))
        Finally
            If use IsNot f Then use.Dispose()
        End Try
    End Sub

    ' The height a wrapped text needs at this width (for laying out)
    Public Shared Function TextHeight(s As String, f As Font, width As Integer) As Integer
        If String.IsNullOrEmpty(s) OrElse width <= 0 Then Return 0
        s = s.Replace(vbCrLf, vbLf).Replace(vbLf, vbCrLf)
        Return TextRenderer.MeasureText(s, f, New Size(width, Integer.MaxValue), TextFlags(s, TextAlign.Start, True, VAlign.Top)).Height
    End Function

    ' The width a one-line text needs
    Public Shared Function TextWidth(s As String, f As Font) As Integer
        If String.IsNullOrEmpty(s) Then Return 0
        Return TextRenderer.MeasureText(s, f, New Size(Integer.MaxValue, Integer.MaxValue), TextFlags(s, TextAlign.Start, False, VAlign.Middle)).Width
    End Function

End Class
