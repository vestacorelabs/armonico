Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' ============================================================================
' The two small windows of "Phones and tablets", in the look of the rest of the app
' (and of the lesson screen): the light blue page, one white card with its small blue
' title, Heebo, gold for "do this", sizes through Px(), mirrored for Hebrew.
' ============================================================================
Public MustInherit Class BrandDialog
    Inherits Form

    Protected ReadOnly Card As New CardPanel()

    ' the light or dark palette, and a dark title bar in dark mode (BrandTheme.vb)
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)
        MyBase.OnLoad(e)
    End Sub

    Protected Sub New(title As String, width As Integer, height As Integer)
        Text = "Armonico"          ' the title is the card's own; the frame says whose window it is
        Card.Title = title
        Card.Rtl = Lang.Hebrew
        ' one dialog look: the window is the card (no box in a box), the title as a panel title
        Card.Flat = True
        Card.TitleSize = 15.0F
        FormBorderStyle = FormBorderStyle.FixedDialog
        MaximizeBox = False
        MinimizeBox = False
        ShowInTaskbar = False
        StartPosition = FormStartPosition.CenterParent
        AutoScaleMode = AutoScaleMode.None
        BackColor = CardFill
        Font = UiFont(10.5F)
        Icon = Brand.LoadIcon()
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        ClientSize = New Size(Px(width), Px(height))
        Card.SetBounds(0, 0, ClientSize.Width, ClientSize.Height)
        Controls.Add(Card)
    End Sub

    ' x from the card's left edge in English; from its right edge in Hebrew.
    Protected Sub Place(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        If c.Parent Is Nothing Then Card.Controls.Add(c)
        c.SetBounds(If(Lang.Hebrew, Card.Width - x - w, x), y, w, h)
    End Sub

    Protected Shared Function NewLabel(f As Font, color As Color, Optional ltr As Boolean = False) As BrandText
        Return New BrandText() With {.Font = f, .ForeColor = color, .Rtl = Lang.Hebrew AndAlso Not ltr, .AlignEnd = Lang.Hebrew AndAlso ltr}
    End Function

End Class

' Text drawn the way Brand.DrawLabel draws it: with Rtl the paragraph is right-to-left and
' right-aligned by the flags themselves (not by inherited RightToLeft), so Hebrew mixed with
' English names and "A > B" paths reads right on every system. Wraps; a blank line shows.
Public Class BrandText
    Inherits Control

    Public Property Rtl As Boolean
    Public Property AlignEnd As Boolean           ' left-to-right text (an address, a code) set on the right

    Public Sub New()
        SetStyle(ControlStyles.UserPaint Or ControlStyles.AllPaintingInWmPaint Or ControlStyles.OptimizedDoubleBuffer Or ControlStyles.ResizeRedraw, True)
        BackColor = CardFill
    End Sub

    Protected Overrides Sub OnTextChanged(e As EventArgs)
        MyBase.OnTextChanged(e)
        Invalidate()
    End Sub

    ' Through Brand.DrawText: the reading direction comes from the text, and a text that
    ' does not fit its box is made a little smaller before anything is cut.
    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        e.Graphics.Clear(BackColor)
        Dim side = If(Rtl OrElse AlignEnd, Brand.TextAlign.Right, Brand.TextAlign.Left)
        Brand.DrawText(e.Graphics, If(Text, ""), Font, ForeColor, ClientRectangle, side, wrap:=True, valign:=VAlign.Top)
    End Sub

End Class

' Shown once, before Windows asks about the firewall for the first time.
Public Class FirewallNotice
    Inherits BrandDialog

    Public Sub New()
        MyBase.New(T("lan_fw_title"), 580, 380)
        Dim body = NewLabel(UiFont(11.0F), Ink)
        body.Text = T("lan_fw_text")
        Dim ok As New BrandButton() With {.Kind = BrandButton.Kinds.Gold, .Text = T("lan_fw_ok"), .DialogResult = DialogResult.OK}
        Dim cancel As New BrandButton() With {.Kind = BrandButton.Kinds.Plain, .Text = T("sc_cancel"), .DialogResult = DialogResult.Cancel}
        Dim w = Card.Width
        Place(body, Px(30), Px(52), w - Px(60), Card.Height - Px(52) - Px(78))
        Place(ok, w - Px(30) - Px(160), Card.Height - Px(70), Px(160), Px(40))
        Place(cancel, w - Px(30) - Px(160) - Px(12) - Px(120), Card.Height - Px(70), Px(120), Px(40))
        AcceptButton = ok
        CancelButton = cancel
    End Sub

End Class

' Settings > General > "Phones and tablets" > address and code: the address, its QR code,
' the 6-digit code and a new one, and the status screen. Read from LessonHost every
' second, so it stays right while the engine starts, restarts, or the network changes.
Public Class LanAccessDialog
    Inherits BrandDialog

    Private Shared current As LanAccessDialog

    Private ReadOnly host As LessonHost
    Private ReadOnly qr As New PictureBox() With {.SizeMode = PictureBoxSizeMode.CenterImage, .BackColor = CardFill}
    Private ReadOnly lblState As BrandText = NewLabel(UiFont(12.0F, semi:=True), Ink)
    Private ReadOnly lblAddressCap As BrandText = NewLabel(UiFont(8.5F, FontStyle.Bold), InkSoft)
    Private ReadOnly lblAddress As BrandText = NewLabel(UiFont(15.0F, FontStyle.Bold), LinkInk, ltr:=True)
    Private ReadOnly lblCodeCap As BrandText = NewLabel(UiFont(8.5F, FontStyle.Bold), InkSoft)
    Private ReadOnly lblCode As BrandText = NewLabel(UiFont(24.0F, FontStyle.Bold), Ink, ltr:=True)
    Private ReadOnly lblHint As BrandText = NewLabel(UiFont(10.0F), InkSoft)
    Private ReadOnly btnNewCode As New BrandButton() With {.Kind = BrandButton.Kinds.Plain}
    Private ReadOnly btnStatus As New BrandButton() With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly btnClose As New BrandButton() With {.Kind = BrandButton.Kinds.Navy}
    Private WithEvents tick As New Timer() With {.Interval = 1000}
    Private shownUrl As String = Nothing

    ' After a change of language or text size: the open window is made again with the new texts
    Public Shared Sub RefreshOpen(lessons As LessonHost, owner As IWin32Window)
        If current Is Nothing OrElse current.IsDisposed Then Return
        current.Close()
        current = Nothing
        ShowFor(lessons, owner)
    End Sub

    ' One window, brought to the front when it is open already.
    Public Shared Sub ShowFor(lessons As LessonHost, owner As IWin32Window)
        If current IsNot Nothing AndAlso Not current.IsDisposed Then
            current.Activate()
            Return
        End If
        current = New LanAccessDialog(lessons)
        ' shown without blocking the window, so CenterParent does not apply: centered over it by hand
        Dim o = TryCast(owner, Form)
        If o IsNot Nothing Then
            current.StartPosition = FormStartPosition.Manual
            current.Location = New Point(o.Left + (o.Width - current.Width) \ 2, o.Top + (o.Height - current.Height) \ 2)
        End If
        current.Show(owner)
    End Sub

    Public Sub New(lessons As LessonHost)
        MyBase.New(T("lan_title"), 680, 470)
        host = lessons
        lblAddressCap.Text = T("lan_address")
        lblCodeCap.Text = T("lan_code")
        btnNewCode.Text = T("lan_new_code")
        btnStatus.Text = T("lan_status")
        btnClose.Text = T("lan_close")
        AddHandler btnNewCode.Click, Sub()
                                         host.NewScreenCode()
                                         RefreshView()
                                     End Sub
        AddHandler btnStatus.Click, Sub() LessonWindow.OpenInBrowser(host.StatusUrl)
        AddHandler btnClose.Click, Sub() Close()

        Dim w = Card.Width, h = Card.Height
        Dim m = Px(30), top = Px(52), q = Px(230)
        Place(qr, m, top, q, q)
        Dim x = m + q + Px(26), tw = w - x - m
        Place(lblState, x, top, tw, Px(54))
        Place(lblAddressCap, x, top + Px(62), tw, Px(20))
        Place(lblAddress, x, top + Px(82), tw, Px(34))
        Place(lblCodeCap, x, top + Px(128), tw, Px(20))
        Place(lblCode, x, top + Px(148), Px(170), Px(46))
        Place(btnNewCode, x + Px(176), top + Px(152), Math.Max(Px(130), tw - Px(176)), Px(38))
        Place(lblHint, m, top + q + Px(14), w - m * 2, Math.Max(Px(64), h - Px(74) - (top + q + Px(14))))   ' all the room above the buttons
        Place(btnStatus, m, h - Px(66), Px(210), Px(40))
        Place(btnClose, w - m - Px(130), h - Px(66), Px(130), Px(40))
        CancelButton = btnClose
        RefreshView()
        tick.Start()
    End Sub

    Private Sub tick_Tick(sender As Object, e As EventArgs) Handles tick.Tick
        RefreshView()
    End Sub

    Private Sub RefreshView()
        Dim running = host.State = LessonEngineState.Running
        Dim url = host.LanUrl
        btnStatus.Enabled = running
        Dim showDetails = host.LanAccess AndAlso url <> ""
        For Each c As Control In New Control() {lblAddressCap, lblAddress, lblCodeCap, lblCode, btnNewCode}
            c.Visible = showDetails
        Next
        If Not host.LanAccess Then
            lblState.Text = T("lan_state_off")
            lblHint.Text = T("lan_hint_off")
        ElseIf Not running Then
            lblState.Text = T("lesson_wait")
            lblHint.Text = ""
        ElseIf url = "" Then
            lblState.Text = T("lan_state_nonet")
            lblHint.Text = T("lan_hint_on")
        Else
            lblState.Text = T("lan_state_on")
            lblAddress.Text = url.TrimEnd("/"c)
            lblCode.Text = LanNetwork.FormatCode(host.ScreenCode)
            lblHint.Text = T("lan_hint_on")
        End If
        If Not showDetails Then url = ""
        If url <> shownUrl Then
            shownUrl = url
            Dim old = qr.Image
            qr.Image = If(url = "", Nothing, LanNetwork.QrImage(url, qr.Width, Navy))
            old?.Dispose()
        End If
    End Sub

    Protected Overrides Sub OnFormClosed(e As FormClosedEventArgs)
        tick.Stop()
        If current Is Me Then current = Nothing
        qr.Image?.Dispose()
        MyBase.OnFormClosed(e)
    End Sub

End Class
