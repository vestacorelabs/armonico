Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' The first run, in two short stops around the connect screen and the
' measuring that already exist:
'   Page.Welcome - the logo, one line about Armonico, and the language (the
'                  installer already chose one; it can still be switched here)
'   Page.Extras  - after the keyboard is measured: Telegram and Home Assistant,
'                  each "Set up now" or "Later"
Public Class WelcomeDialog
    Inherits Form

    Public Enum Pages
        Welcome
        Extras
    End Enum

    Public Event LanguagePicked(hebrew As Boolean)

    Public ReadOnly Property SetUpTelegram As Boolean
        Get
            Return tg.Chosen
        End Get
    End Property

    Public ReadOnly Property SetUpHomeAssistant As Boolean
        Get
            Return ha.Chosen
        End Get
    End Property

    Private ReadOnly page As Pages
    Private ReadOnly logo As Image
    Private ReadOnly btnNext As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly btnEn As New BrandButton(), btnHe As New BrandButton()
    Private ReadOnly tg As New ExtraCard(), ha As New ExtraCard()

    Public Sub New(which As Pages)
        page = which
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
        ClientSize = New Size(Px(640), Px(If(which = Pages.Welcome, 450, 480)))
        logo = Brand.LoadImage("logo-dark.png")
        Controls.Add(btnNext)
        AddHandler btnNext.Click, Sub()
                                      DialogResult = DialogResult.OK
                                      Close()
                                  End Sub
        If page = Pages.Welcome Then
            btnEn.Text = "English" : btnHe.Text = "עברית"
            Controls.AddRange({btnEn, btnHe})
            AddHandler btnEn.Click, Sub() PickLanguage(False)
            AddHandler btnHe.Click, Sub() PickLanguage(True)
        Else
            Controls.AddRange({tg, ha})
        End If
        ApplyTexts()
    End Sub

    Private Sub PickLanguage(hebrew As Boolean)
        If Lang.Hebrew = hebrew Then Return
        RaiseEvent LanguagePicked(hebrew)
        ApplyTexts()
    End Sub

    Private Sub ApplyTexts()
        Dim he = Lang.Hebrew
        RightToLeft = If(he, RightToLeft.Yes, RightToLeft.No)
        btnNext.Text = If(page = Pages.Welcome, T("wel_next"), T("wel_done"))
        ' one choice of two, as the lesson screen's .seg: the chosen part in --acc
        btnEn.Kind = If(he, BrandButton.Kinds.Plain, BrandButton.Kinds.Gold)
        btnHe.Kind = If(he, BrandButton.Kinds.Gold, BrandButton.Kinds.Plain)
        tg.Title = T("smart_tg") : tg.Detail = T("wel_tg")
        ha.Title = "Home Assistant" : ha.Detail = T("wel_ha")
        For Each c In {tg, ha}
            c.Rtl = he : c.NowText = T("wel_now") : c.LaterText = T("wel_later") : c.ChosenText = T("wel_chosen")
        Next
        Dim w = ClientSize.Width, pad = Px(32)
        ' the heights follow the measured text, so a long line or a large text size moves what is under it
        Dim bottom As Integer
        If page = Pages.Welcome Then
            Dim langY = LanguageLabelTop()
            Place(btnEn, pad, langY + Px(28), Px(130), Px(38))
            Place(btnHe, pad + Px(130), langY + Px(28), Px(130), Px(38))
            bottom = langY + Px(28) + Px(38)
        Else
            ' under the title (band 92 + title 52)
            Dim th = tg.NeededHeight(w - pad * 2), hh = ha.NeededHeight(w - pad * 2)
            Place(tg, pad, Px(150), w - pad * 2, th)
            Place(ha, pad, Px(150) + th + Px(10), w - pad * 2, hh)
            bottom = Px(150) + th + Px(10) + hh
        End If
        Dim needH = bottom + Px(24) + Px(42) + Px(20)
        ' as tall as the texts need, never less than the design height; after a language switch it
        ' also shrinks back, and keeps its middle where it was
        Dim wantH = Math.Max(Px(If(page = Pages.Welcome, 450, 480)), needH)
        If ClientSize.Height <> wantH Then
            Dim mid = Top + Height \ 2
            ClientSize = New Size(w, wantH)
            If Visible Then Top = Math.Max(0, mid - Height \ 2)
        End If
        Place(btnNext, w - pad - Px(150), ClientSize.Height - Px(62), Px(150), Px(42))
        Invalidate(True)
    End Sub

    Private Sub Place(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        c.SetBounds(If(Lang.Hebrew, ClientSize.Width - x - w, x), y, w, h)
    End Sub

    Protected Overrides Sub OnKeyDown(e As KeyEventArgs)
        If e.KeyCode = Keys.Escape Then Close()
        MyBase.OnKeyDown(e)
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        Dim he = Lang.Hebrew
        Dim w = ClientSize.Width, pad = Px(32)
        ' the banner with the logo, in the main window's banner navy (the same in both themes)
        Dim bandH = BandHeight
        Using b As New SolidBrush(Brand.BannerNavy) : g.FillRectangle(b, 0, 0, w, bandH) : End Using
        If logo IsNot Nothing Then
            Dim lh = If(page = Pages.Welcome, Px(96), Px(56))
            Dim lw = CInt(logo.Width * lh / logo.Height)
            g.InterpolationMode = Drawing2D.InterpolationMode.HighQualityBicubic
            g.DrawImage(logo, (w - lw) \ 2, (bandH - lh) \ 2, lw, lh)
        End If
        Using ft = UiFont(17, FontStyle.Bold), fs = UiFont(10.5F), fc = UiFont(9.5F, FontStyle.Bold)
            If page = Pages.Welcome Then
                DrawLabel(g, T("wel_title"), ft, Ink, New Rectangle(pad, Px(168), w - pad * 2, Px(40)), he)
                Dim langY = LanguageLabelTop()
                DrawText(g, T("wel_text"), fs, InkSoft, New Rectangle(pad, Px(210), w - pad * 2, langY - Px(6) - Px(210)), If(he, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top)
                ' "Language" above its two buttons, as a field's label
                DrawLabel(g, T("set_lang"), fc, InkSoft, New Rectangle(pad, langY, w - pad * 2, Px(24)), he)
            Else
                DrawLabel(g, T("wel_extras"), ft, Ink, New Rectangle(pad, bandH + Px(12), w - pad * 2, Px(40)), he)
            End If
        End Using
    End Sub

    ' where "Language" goes: under the welcome text as it measures (at least the old 84 px box)
    Private Function LanguageLabelTop() As Integer
        Dim w = ClientSize.Width, pad = Px(32)
        Using fs = UiFont(10.5F)
            Return Px(210) + Math.Max(Px(84), TextHeight(T("wel_text"), fs, w - pad * 2)) + Px(6)
        End Using
    End Function

    Private ReadOnly Property BandHeight As Integer
        Get
            Return If(page = Pages.Welcome, Px(150), Px(92))
        End Get
    End Property

    ' ---------------------------------------------------------------------
    ' One optional part: title, a line about it, "Set up now" and "Later"
    Private Class ExtraCard
        Inherits Panel

        Public Property Title As String = ""
        Public Property Detail As String = ""
        Public Property Rtl As Boolean
        Public Property Chosen As Boolean
        Public Property NowText As String = ""
        Public Property LaterText As String = ""
        Public Property ChosenText As String = ""
        Private ReadOnly btnNow As New BrandButton()
        Private ReadOnly btnLater As New BrandButton()

        Public Sub New()
            DoubleBuffered = True
            SetStyle(ControlStyles.ResizeRedraw Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.UserPaint, True)
            BackColor = CardFill
            Controls.AddRange({btnNow, btnLater})
            AddHandler btnNow.Click, Sub()
                                         Chosen = True
                                         Refresh2()
                                     End Sub
            AddHandler btnLater.Click, Sub()
                                           Chosen = False
                                           Refresh2()
                                       End Sub
        End Sub

        Private Sub Refresh2()
            ' "Set up now | Later" is one choice: the chosen half in --acc ("Done" is the dialog's button)
            btnNow.Text = If(Chosen, ChosenText, NowText)
            btnLater.Text = LaterText
            btnNow.Kind = If(Chosen, BrandButton.Kinds.Gold, BrandButton.Kinds.Plain)
            btnLater.Kind = If(Chosen, BrandButton.Kinds.Plain, BrandButton.Kinds.Gold)
            Invalidate(True)
        End Sub

        Protected Overrides Sub OnLayout(e As LayoutEventArgs)
            MyBase.OnLayout(e)
            If btnNow Is Nothing Then Return
            Dim bw = Px(150), bh = Px(38), pad = Px(18)
            Dim y = Height - pad - bh
            Dim x1 = pad, x2 = pad + bw
            btnNow.SetBounds(If(Rtl, Width - x1 - bw, x1), y, bw, bh)
            btnLater.SetBounds(If(Rtl, Width - x2 - Px(110), x2), y, Px(110), bh)
            Refresh2()
        End Sub

        Protected Overrides Sub OnPaint(e As PaintEventArgs)
            Dim g = e.Graphics
            Smooth(g)
            g.Clear(CardFill)
            Dim r As New RectangleF(1, 1, Width - 3, Height - 3)
            Using b As New SolidBrush(If(Chosen, GoldSoft, HoverFill)), rr = RoundRect(r, Px(12)) : g.FillPath(b, rr) : End Using
            Using p As New Pen(If(Chosen, Gold, EdgeLine)), rr = RoundRect(r, Px(12)) : g.DrawPath(p, rr) : End Using
            Dim pad = Px(18)
            Using ft = UiFont(12, FontStyle.Bold), fd = UiFont(9.5F)
                DrawLabel(g, Title, ft, Ink, New Rectangle(pad, Px(10), Width - pad * 2, Px(28)), Rtl)
                DrawText(g, Detail, fd, InkSoft, New Rectangle(pad, Px(38), Width - pad * 2, Math.Max(Px(44), TextHeight(Detail, fd, Width - pad * 2))), If(Rtl, Brand.TextAlign.Right, Brand.TextAlign.Left), wrap:=True, valign:=VAlign.Top)
            End Using
        End Sub

        ' title, the detail as it measures (at least 44 px), then the buttons: the old 124 px at the least
        Public Function NeededHeight(width As Integer) As Integer
            Dim pad = Px(18)
            Using fd = UiFont(9.5F)
                Return Math.Max(Px(124), Px(38) + Math.Max(Px(44), TextHeight(Detail, fd, width - pad * 2)) + Px(8) + Px(38) + pad)
            End Using
        End Function
    End Class

End Class
