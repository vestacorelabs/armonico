Imports System.IO

' ============================================================================
' LessonWindow: the lesson screen of the engine, inside Armonico.
'
' It shows LessonHost.Url in EdgeView (the WebView2 Edge engine that ships with
' Windows 10 and 11). The address is the door on 127.0.0.1 (ScreenGateway), where this PC needs
' no code. Links that lead elsewhere (credits, GitHub) open in the default browser
' instead of inside the window.
'
' It always opens fullscreen on the monitor of the main window: no border, the taskbar
' covered. F11 switches to an ordinary window and back, Esc leaves fullscreen (see
' FullscreenController). Nothing about it is remembered.
'
' Without the WebView2 runtime (rare: an old or stripped Windows 10), the window
' says so and offers the same page in the default browser.
'
' Usage from the UI thread:
'     LessonWindow.ShowFor(lessons, Me)           ' one window, brought to front if open
'     LessonWindow.OpenInBrowser(lessons.Url)     ' the same page in the browser
' ============================================================================
Public Class LessonWindow
    Inherits Form

    Private Shared current As LessonWindow

    Private ReadOnly host As LessonHost
    Private web As EdgeView
    ' Shown instead of the page when it cannot open here: one card in the middle of the
    ' window, with the reason and the way to the browser
    Private ReadOnly fallback As New Panel() With {.Dock = DockStyle.Fill, .Visible = False, .BackColor = Brand.Page}
    Private ReadOnly fallbackCard As New CardPanel()
    Private fallbackFont As Font
    Private ReadOnly fallbackText As New FitLabel() With {.TextAlign = ContentAlignment.MiddleCenter, .BackColor = Brand.CardFill, .ForeColor = Brand.Ink}
    Private ReadOnly browserButton As New BrandButton() With {.Text = Lang.T("lw_browser"), .Kind = BrandButton.Kinds.Gold}
    Private ReadOnly closeButton As New BrandButton() With {.Text = Lang.T("lw_close"), .Kind = BrandButton.Kinds.Plain}
    Private origin As String = ""
    Private ReadOnly fullscreen As FullscreenController

    ' Opens the window, or brings the open one to the front.
    ' After a change of language or text size: the open window's own texts follow
    Public Shared Sub RefreshOpen()
        Dim w = current
        If w Is Nothing OrElse w.IsDisposed Then Return
        w.RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        w.browserButton.Text = Lang.T("lw_browser") : w.closeButton.Text = Lang.T("lw_close")
        w.fallbackCard.Title = Lang.T("lw_title") : w.fallbackCard.Rtl = Lang.Hebrew
        ' the font this window made last time is let go (never the inherited one)
        Dim oldFont = w.fallbackFont : w.fallbackFont = Brand.UiFont(12.0F) : w.fallbackText.Font = w.fallbackFont : oldFont?.Dispose()
        w.fallbackText.TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        If w.web Is Nothing OrElse String.IsNullOrWhiteSpace(w.web.DocumentTitle) Then w.Text = Lang.T("lw_title")
        If w.fallbackKey <> "" Then w.fallbackText.Text = If(w.fallbackArg Is Nothing, Lang.T(w.fallbackKey), Lang.T(w.fallbackKey, w.fallbackArg))
        w.LayoutFallback()
        w.fallbackCard.Invalidate()
    End Sub

    Public Shared Sub ShowFor(lessons As LessonHost, owner As IWin32Window)
        If current IsNot Nothing AndAlso Not current.IsDisposed Then
            If current.WindowState = FormWindowState.Minimized Then current.WindowState = FormWindowState.Normal
            current.Activate()
            Return
        End If
        current = New LessonWindow(lessons, OwnerScreen(owner))
        current.Show(owner)
    End Sub

    ' The page in the default browser. Only http://127.0.0.1 addresses are opened.
    Public Shared Sub OpenInBrowser(url As String)
        If String.IsNullOrEmpty(url) OrElse Not url.StartsWith("http://127.0.0.1:", StringComparison.Ordinal) Then Return
        Try
            Process.Start(New ProcessStartInfo(url) With {.UseShellExecute = True})
        Catch
        End Try
    End Sub

    Private Shared Function OwnerScreen(owner As IWin32Window) As Screen
        Try
            If owner IsNot Nothing Then Return Screen.FromHandle(owner.Handle)
        Catch
        End Try
        Return Screen.PrimaryScreen
    End Function

    Public Sub New(lessons As LessonHost, Optional onScreen As Screen = Nothing)
        host = lessons
        Text = Lang.T("lw_title")
        BackColor = Brand.Page
        Dim where = If(onScreen, Screen.PrimaryScreen)
        StartPosition = FormStartPosition.Manual
        Bounds = FullscreenController.DefaultWindow(where)
        MinimumSize = New Size(640, 480)
        KeyPreview = True
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        fullscreen = New FullscreenController(Me, Bounds)
        Try
            Using s = GetType(LessonWindow).Assembly.GetManifestResourceStream("Armonico.armonico.ico")
                If s IsNot Nothing Then Icon = New Icon(s)
            End Using
        Catch
        End Try

        AddHandler browserButton.Click, Sub() OpenInBrowser(host.Url)
        AddHandler closeButton.Click, Sub() Close()
        Brand.LoadFonts()
        fallbackFont = Brand.UiFont(12.0F) : fallbackText.Font = fallbackFont
        fallbackCard.Title = Lang.T("lw_title")
        fallbackCard.TitleSize = 15.0F
        fallbackCard.Rtl = Lang.Hebrew
        ' one alignment for the card: the title, the text and the buttons from the start side
        fallbackText.TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        fallbackCard.Controls.AddRange({fallbackText, browserButton, closeButton})
        fallback.Controls.Add(fallbackCard)
        AddHandler fallback.Resize, Sub() LayoutFallback()
        Controls.Add(fallback)
    End Sub

    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)                      ' a dark title bar in dark mode
        MyBase.OnLoad(e)
        fullscreen.Enter()                          ' every lesson window opens fullscreen
    End Sub

    ' F11 and Esc. While the page has the focus the keys go to the browser's own window, and
    ' whether they come back to the form depends on the browser, so the page reports them itself:
    ' a small script (KeyScript) sends "armonico:f11" or "armonico:esc", and OnWebMessage acts
    ' on it. ProcessCmdKey covers the window without the page: the fallback card, or the moment
    ' before the page has loaded. A key from the page is never taken twice, which would turn
    ' F11 back at once.
    Protected Overrides Function ProcessCmdKey(ByRef msg As Message, keyData As Keys) As Boolean
        ' the card shown instead of the page: Esc first leaves fullscreen (as everywhere), then closes the window
        If fallback.Visible AndAlso keyData = Keys.Escape AndAlso Not fullscreen.IsFullscreen Then Close() : Return True
        If web IsNot Nothing AndAlso web.ContainsFocus Then Return MyBase.ProcessCmdKey(msg, keyData)
        If TakeKey(keyData, fromPage:=False) Then Return True
        Return MyBase.ProcessCmdKey(msg, keyData)
    End Function

    ' One press is acted on once, even if both ways report it: the same key from the other
    ' way within 300 ms is the same press. Two presses the same way always count.
    Private lastKey As Keys = Keys.None
    Private lastFromPage As Boolean
    Private lastKeyAt As DateTime = DateTime.MinValue

    Private Function TakeKey(key As Keys, fromPage As Boolean) As Boolean
        If key <> Keys.F11 AndAlso key <> Keys.Escape Then Return fullscreen.HandleKey(key)
        Dim now = DateTime.UtcNow
        If key = lastKey AndAlso fromPage <> lastFromPage AndAlso (now - lastKeyAt).TotalMilliseconds < 300 Then
            lastKey = Keys.None
            Return key = Keys.F11
        End If
        lastKey = key : lastFromPage = fromPage : lastKeyAt = now
        Return fullscreen.HandleKey(key)
    End Function

    ' F11 never reaches the page's own handlers. Esc is the page's first: while one of its menus,
    ' windows or the profiles panel is open (or the city search has the focus), the page closes it
    ' and the window stays in fullscreen; otherwise Esc is reported and leaves fullscreen.
    ' Modifiers count, as in FullscreenController: Shift+F11 does nothing.
    ' When the page has loaded it also reports its size, which goes to the log.
    Private Const KeyScript As String =
        "document.addEventListener('keydown',function(e){" &
        "if(e.repeat||e.shiftKey||e.ctrlKey||e.altKey||e.metaKey)return;" &
        "if(e.key==='F11'){e.preventDefault();e.stopImmediatePropagation();window.chrome.webview.postMessage('armonico:f11');}" &
        "else if(e.key==='Escape'){if(document.querySelector('.langPick.open,#profiles.show,#edModal.show')||(e.target&&e.target.id==='cityQ'))return;window.chrome.webview.postMessage('armonico:esc');}" &
        "},true);" &
        "addEventListener('load',function(){window.chrome.webview.postMessage('armonico:size '+innerWidth+'x'+innerHeight+'@'+devicePixelRatio);});"

    Private Sub OnWebMessage(sender As Object, e As EdgeView.MessageEventArgs)
        If Not IsOwnPage(e.Source) Then Return
        ' the page's size as it sees it, for the log: it shows how the page fits the window
        If e.Message IsNot Nothing AndAlso e.Message.StartsWith("armonico:size ", StringComparison.Ordinal) Then
            AppLog.Write("Lesson window page " & e.Message.Substring(14) & " in " & ClientSize.Width & "x" & ClientSize.Height & " at " & DeviceDpi & " dpi")
            Return
        End If
        Select Case e.Message
            Case "armonico:f11" : BeginInvoke(Sub() TakeKey(Keys.F11, fromPage:=True))
            Case "armonico:esc" : BeginInvoke(Sub() TakeKey(Keys.Escape, fromPage:=True))
        End Select
    End Sub

    Public ReadOnly Property IsFullscreen As Boolean
        Get
            Return fullscreen.IsFullscreen
        End Get
    End Property

    Protected Overrides Async Sub OnShown(e As EventArgs)
        MyBase.OnShown(e)
        Dim url = host.Url
        If url = "" Then
            ShowFallback("lw_starting", Nothing, canOpen:=False)
            Return
        End If
        origin = New Uri(url).GetLeftPart(UriPartial.Authority)

        Dim version As String = Nothing
        Try
            version = EdgeView.AvailableVersion()
        Catch ex As Exception
        End Try
        If String.IsNullOrEmpty(version) Then
            ShowFallback("lw_no_webview", Nothing, canOpen:=True)
            Return
        End If

        Try
            web = New EdgeView() With {.Dock = DockStyle.Fill}
            Controls.Add(web)
            web.BringToFront()
            ' The browser profile goes with Armonico's data: next to the EXE it is not
            ' writable in Program Files and is lost when the EXE moves.
            Await web.InitializeAsync(Path.Combine(AppPaths.DataDir, "webview2"))
            web.SetSettings(devTools:=False, statusBar:=False)
            Await web.AddScriptOnDocumentCreatedAsync(KeyScript)
            AddHandler web.WebMessageReceived, AddressOf OnWebMessage
            AddHandler web.NavigationStarting, AddressOf OnNavigationStarting
            AddHandler web.NewWindowRequested, AddressOf OnNewWindow
            AddHandler web.BrowserStopped, Sub() BeginInvoke(Sub() ShowFallback("lw_failed", "WebView2", canOpen:=True))
            AddHandler web.DocumentTitleChanged, Sub() Text = If(String.IsNullOrWhiteSpace(web.DocumentTitle), Lang.T("lw_title"), web.DocumentTitle)
            web.Navigate(url)
            web.Focus()
        Catch ex As Exception
            ShowFallback("lw_failed", ex.Message, canOpen:=True)
        End Try
    End Sub

    ' The window stays on the engine's own page; anything else goes to the browser.
    Private Sub OnNavigationStarting(sender As Object, e As EdgeView.NavigationEventArgs)
        If IsOwnPage(e.Uri) Then Return
        e.Cancel = True
        OpenExternal(e.Uri)
    End Sub

    Private Sub OnNewWindow(sender As Object, e As EdgeView.NewWindowEventArgs)
        e.Handled = True
        If IsOwnPage(e.Uri) Then
            web.Navigate(e.Uri)
        Else
            OpenExternal(e.Uri)
        End If
    End Sub

    Private Function IsOwnPage(uri As String) As Boolean
        Return uri.StartsWith(origin & "/", StringComparison.OrdinalIgnoreCase) OrElse
               uri.Equals(origin, StringComparison.OrdinalIgnoreCase) OrElse
               uri.StartsWith("data:", StringComparison.OrdinalIgnoreCase) OrElse
               uri.StartsWith("blob:", StringComparison.OrdinalIgnoreCase) OrElse
               uri = "about:blank"
    End Function

    ' Only web addresses leave the window; a file: or other scheme is ignored.
    Private Shared Sub OpenExternal(uri As String)
        If Not (uri.StartsWith("https://", StringComparison.OrdinalIgnoreCase) OrElse
                uri.StartsWith("http://", StringComparison.OrdinalIgnoreCase)) Then Return
        Try
            Process.Start(New ProcessStartInfo(uri) With {.UseShellExecute = True})
        Catch
        End Try
    End Sub

    Private Sub LayoutFallback()
        Dim w = Math.Min(fallback.ClientSize.Width - Brand.Px(40), Brand.Px(620))
        Dim textW = w - Brand.Px(80)
        Dim textH = Math.Max(Brand.Px(60), Brand.TextHeight(fallbackText.Text, fallbackText.Font, textW) + Brand.Px(10))
        Dim h = Brand.Px(56) + textH + Brand.Px(20) + Brand.Px(44) + Brand.Px(28)
        fallbackCard.SetBounds((fallback.ClientSize.Width - w) \ 2, Math.Max(Brand.Px(20), (fallback.ClientSize.Height - h) \ 2), w, h)
        Dim x0 = Brand.Px(30)
        fallbackText.SetBounds(x0, Brand.Px(56), w - x0 * 2, textH)
        Dim by = Brand.Px(56) + textH + Brand.Px(20)
        Dim bw, cw As Integer
        Using bf = Brand.UiFont(10, FontStyle.Bold)
            bw = Math.Max(Brand.Px(200), Brand.TextWidth(browserButton.Text, bf) + Brand.Px(48))
            cw = Math.Max(Brand.Px(110), Brand.TextWidth(closeButton.Text, bf) + Brand.Px(40))
        End Using
        Dim x = x0
        For Each b In {browserButton, closeButton}
            If Not b.Visible Then Continue For
            Dim bwi = If(b Is browserButton, bw, cw)
            b.SetBounds(If(Lang.Hebrew, w - x - bwi, x), by, bwi, Brand.Px(44))
            x += bwi + Brand.Px(10)
        Next
    End Sub

    Private fallbackKey As String = "", fallbackArg As String

    Private Sub ShowFallback(key As String, arg As String, canOpen As Boolean)
        fallbackKey = key : fallbackArg = arg
        fallbackText.Text = If(arg Is Nothing, Lang.T(key), Lang.T(key, arg))
        browserButton.Visible = canOpen
        LayoutFallback()
        fallback.Visible = True
        fallback.BringToFront()
    End Sub

    Protected Overrides Sub OnFormClosed(e As FormClosedEventArgs)
        If current Is Me Then current = Nothing
        web?.Dispose()
        MyBase.OnFormClosed(e)
    End Sub

End Class
