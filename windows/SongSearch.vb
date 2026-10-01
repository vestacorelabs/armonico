Imports System.IO
Imports System.Net.Http
Imports System.Text
Imports System.Text.Json
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' Free MIDI files from the internet, found by the lesson engine's own search
' (Mutopia Project and Wikimedia Commons, see search_midi in piano_game.py).
' The window only asks the engine running on this PC: GET /api/search?q=...
' for the list and POST /songs/fetch for one file, exactly what the lesson
' screen does. The engine saves the file in the songs folder with its
' licence beside it (<song>.credit.json), so nothing is reimplemented here.
Public Class SongSearchDialog
    Inherits Form

    Private ReadOnly baseUrl As String
    Private ReadOnly onAdded As Action(Of String)
    Private Shared ReadOnly http As New HttpClient With {.Timeout = TimeSpan.FromSeconds(60)}

    Private ReadOnly header As New ActionsEditor.HeaderView()
    Private ReadOnly card As New CardPanel()
    Private ReadOnly txtQuery As New BrandInput()
    Private ReadOnly btnSearch As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly results As New SearchResultsView()
    Private ReadOnly lblStatus As New FitLabel With {.BackColor = CardFill, .ForeColor = InkSoft}
    Private ReadOnly lblResults As New FitLabel With {.BackColor = CardFill, .ForeColor = InkSoft}   ' "Results" over the list, not over the search box
    Private ReadOnly btnClose As New BrandButton()
    Private searchToken As String = ""
    Private busy As Boolean

    ' the light or dark palette, and a dark title bar in dark mode (BrandTheme.vb)
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)
        MyBase.OnLoad(e)
    End Sub

    Public Sub New(engineUrl As String, query As String, added As Action(Of String))
        baseUrl = engineUrl.TrimEnd("/"c)
        onAdded = added
        Brand.LoadFonts()
        Text = "Armonico"                       ' the title is in the header; the frame says whose window it is
        Icon = Brand.LoadIcon()
        BackColor = Page
        Font = UiFont(10.5F)
        AutoScaleMode = AutoScaleMode.None
        StartPosition = FormStartPosition.CenterParent
        ShowInTaskbar = False
        MinimizeBox = False
        MinimumSize = New Size(Px(700), Px(520))
        ClientSize = New Size(Px(820), Px(640))
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        header.Rtl = Lang.Hebrew : card.Rtl = Lang.Hebrew : results.Rtl = Lang.Hebrew
        header.Caption = T("songs_search_title")
        header.Title = T("songs_search_head")
        header.Subtitle = T("songs_search_sub")
        card.Title = T("songs_search_results")
        btnSearch.Text = T("songs_search_go")
        btnClose.Text = T("songs_search_close")
        results.DownloadText = T("songs_search_download")
        results.EmptyText = T("songs_search_empty")
        txtQuery.Text = query
        txtQuery.BackColor = InputFill : txtQuery.ForeColor = InputInk : txtQuery.Font = UiFont(11)
        lblStatus.Font = UiFont(9.5F)
        lblStatus.TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        lblResults.Text = T("songs_search_list") : lblResults.Font = UiFont(9.5F, FontStyle.Bold)
        lblResults.TextAlign = If(Lang.Hebrew, ContentAlignment.MiddleRight, ContentAlignment.MiddleLeft)
        card.Controls.AddRange({txtQuery, btnSearch, lblResults, results, lblStatus})
        Controls.AddRange({header, card, btnClose})
        CancelButton = btnClose
        AcceptButton = btnSearch
        AddHandler btnClose.Click, Sub() Close()
        AddHandler btnSearch.Click, Sub() RunSearch()
        AddHandler results.DownloadClicked, AddressOf Download
        DoLayoutAll()
    End Sub

    Protected Overrides Sub OnShown(e As EventArgs)
        MyBase.OnShown(e)
        txtQuery.Focus()
        If txtQuery.Text.Trim() <> "" Then RunSearch()
    End Sub

    Protected Overrides Sub OnResize(e As EventArgs)
        MyBase.OnResize(e)
        If IsHandleCreated Then DoLayoutAll()
    End Sub

    Private Shared Sub PutPx(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        Dim pw = If(c.Parent IsNot Nothing, c.Parent.ClientSize.Width, 0)
        c.SetBounds(If(Lang.Hebrew, pw - x - w, x), y, w, h)
    End Sub

    Private Sub DoLayoutAll()
        Dim w = ClientSize.Width, h = ClientSize.Height
        Dim m = Px(14)
        PutPx(header, 0, 0, w, Px(96))
        Dim cy = Px(104), ch = h - cy - Px(64)
        PutPx(card, m, cy, w - m * 2, ch)
        Dim ix = CardPanel.Inset + Px(16), iw = card.Width - ix * 2
        PutPx(txtQuery, ix, Px(50), iw - Px(150), Px(32))
        PutPx(btnSearch, ix + iw - Px(140), Px(47), Px(140), Px(38))
        PutPx(lblResults, ix, Px(94), iw, Px(24))
        PutPx(results, ix, Px(120), iw, Math.Max(Px(60), ch - Px(120) - Px(70)))
        PutPx(lblStatus, ix, ch - Px(66), iw, Px(44))
        PutPx(btnClose, w - m - Px(10) - Px(120), h - Px(52), Px(120), Px(38))
        Invalidate(True)
    End Sub

    ' The engine's own door: no code by default (LessonHost starts it with SCREEN_CODE=off),
    ' but if the code was switched on from the lesson screen, it is sent like a script would.
    Private Function Request(method As HttpMethod, route As String, Optional json As String = Nothing) As HttpRequestMessage
        Dim req As New HttpRequestMessage(method, baseUrl & route)
        Try
            Dim codeFile = Path.Combine(AppPaths.DataDir, "screen_code")
            If File.Exists(codeFile) Then req.Headers.TryAddWithoutValidation("X-Screen-Code", File.ReadAllText(codeFile).Trim())
        Catch
        End Try
        If json IsNot Nothing Then req.Content = New StringContent(json, Encoding.UTF8, "application/json")
        Return req
    End Function

    Private Async Sub RunSearch()
        Dim q = txtQuery.Text.Trim()
        If q = "" OrElse busy Then Return
        busy = True
        btnSearch.Enabled = False
        lblStatus.ForeColor = InkSoft
        lblStatus.Text = T("songs_search_wait")
        results.Items.Clear()
        results.Invalidate()
        Try
            Using req = Request(HttpMethod.Get, "/api/search?q=" & Uri.EscapeDataString(If(q.Length > 80, q.Substring(0, 80), q)))
                Using resp = Await http.SendAsync(req)
                    If resp.StatusCode = Net.HttpStatusCode.Unauthorized Then Throw New InvalidOperationException(T("songs_search_locked"))
                    resp.EnsureSuccessStatusCode()
                    Using doc = JsonDocument.Parse(Await resp.Content.ReadAsStringAsync())
                        Dim root = doc.RootElement
                        Dim errEl As JsonElement
                        If root.TryGetProperty("error", errEl) Then Throw New InvalidOperationException(errEl.GetString())
                        searchToken = root.GetProperty("search").GetString()
                        For Each r In root.GetProperty("results").EnumerateArray()
                            results.Items.Add(New SearchResultsView.Hit With {
                                .Id = r.GetProperty("id").GetInt32(), .Name = r.GetProperty("name").GetString(),
                                .Detail = r.GetProperty("source").GetString() & " · " & r.GetProperty("license").GetString()})
                        Next
                        Dim notes As New List(Of String)
                        notes.Add(If(results.Items.Count = 0, T("songs_search_none"), T("songs_search_found", results.Items.Count)))
                        Dim missing = root.GetProperty("missing").EnumerateArray().Select(Function(x) x.GetString()).ToList()
                        If missing.Count > 0 Then notes.Add(T("songs_search_missing", String.Join(", ", missing)))
                        Dim failed = root.GetProperty("failed").EnumerateArray().Select(Function(x) x.GetString()).ToList()
                        If failed.Count > 0 Then notes.Add(T("songs_search_failed", String.Join(", ", failed)))
                        lblStatus.Text = String.Join(" · ", notes)
                    End Using
                End Using
            End Using
        Catch ex As Exception
            If IsDisposed Then Return
            lblStatus.ForeColor = ProblemInk
            lblStatus.Text = T("songs_search_error", ex.Message)
        End Try
        If IsDisposed Then Return
        busy = False
        btnSearch.Enabled = True
        results.Invalidate()
    End Sub

    Private Async Sub Download(index As Integer)
        Dim hit = results.Items(index)
        If hit.State = SearchResultsView.HitState.Working OrElse hit.State = SearchResultsView.HitState.Added Then Return
        hit.State = SearchResultsView.HitState.Working
        hit.Note = T("songs_search_getting")
        results.Invalidate()
        Try
            Dim body = JsonSerializer.Serialize(New Dictionary(Of String, Object) From {{"search", searchToken}, {"id", hit.Id}})
            Using req = Request(HttpMethod.Post, "/songs/fetch", body)
                Using resp = Await http.SendAsync(req)
                    If resp.StatusCode = Net.HttpStatusCode.NotFound Then Throw New InvalidOperationException(T("songs_search_stale"))
                    If resp.StatusCode = Net.HttpStatusCode.Unauthorized Then Throw New InvalidOperationException(T("songs_search_locked"))
                    Dim text = Await resp.Content.ReadAsStringAsync()
                    Using doc = JsonDocument.Parse(text)
                        Dim root = doc.RootElement
                        Dim nameEl As JsonElement, whyEl As JsonElement
                        Dim saved = If(root.TryGetProperty("name", nameEl), nameEl.GetString(), "")
                        Dim why = If(root.TryGetProperty("why", whyEl), whyEl.GetString(), "")
                        If saved = "" Then Throw New InvalidOperationException(If(why <> "", why, "HTTP " & CInt(resp.StatusCode)))
                        ' saved, even when the engine found no melody in it (then it plays but cannot be a lesson)
                        hit.State = SearchResultsView.HitState.Added
                        hit.Note = If(root.GetProperty("ok").GetBoolean(), T("songs_added_one", SongTitles.Title(saved)), T("songs_search_nomelody", why))
                        onAdded?.Invoke(saved)
                    End Using
                End Using
            End Using
        Catch ex As Exception
            If IsDisposed Then Return
            hit.State = SearchResultsView.HitState.Failed
            hit.Note = ex.Message
        End Try
        If Not IsDisposed Then results.Invalidate()
    End Sub

End Class

' The results: name, archive and licence, and a Download button on each row
Public Class SearchResultsView
    Inherits PaintedControl

    Public Enum HitState
        Ready
        Working
        Added
        Failed
    End Enum

    Public Class Hit
        Public Property Id As Integer
        Public Property Name As String = ""
        Public Property Detail As String = ""
        Public Property State As HitState
        Public Property Note As String = ""
    End Class

    Public Event DownloadClicked(index As Integer)
    Public ReadOnly Items As New List(Of Hit)
    Public Property DownloadText As String = "Download"
    Public Property EmptyText As String = ""
    Private scroll As Integer
    Private hot As Integer = -1

    Private ReadOnly Property RowH As Integer
        Get
            Return Px(58)
        End Get
    End Property

    Private Function ButtonRect(i As Integer) As Rectangle
        Return M(New Rectangle(Width - Px(130), i * RowH - scroll + (RowH - Px(34)) \ 2, Px(120), Px(34)))
    End Function

    Private Function RowAt(y As Integer) As Integer
        Dim i = (y + scroll) \ RowH
        Return If(i >= 0 AndAlso i < Items.Count, i, -1)
    End Function

    Protected Overrides Sub OnMouseMove(e As MouseEventArgs)
        Dim i = RowAt(e.Y)
        Dim h = If(i >= 0 AndAlso Items(i).State <> HitState.Added AndAlso Items(i).State <> HitState.Working AndAlso ButtonRect(i).Contains(e.Location), i, -1)
        Cursor = If(h >= 0, Cursors.Hand, Cursors.Default)
        If h <> hot Then hot = h : Invalidate()
    End Sub

    Protected Overrides Sub OnMouseClick(e As MouseEventArgs)
        Dim i = RowAt(e.Y)
        If i >= 0 AndAlso ButtonRect(i).Contains(e.Location) Then RaiseEvent DownloadClicked(i)
    End Sub

    Protected Overrides Sub OnMouseWheel(e As MouseEventArgs)
        Dim maxScroll = Math.Max(0, Items.Count * RowH - Height)
        scroll = Math.Max(0, Math.Min(maxScroll, scroll - Math.Sign(e.Delta) * RowH))
        Invalidate()
    End Sub

    Protected Overrides Sub OnPaint(e As PaintEventArgs)
        Dim g = e.Graphics
        Smooth(g)
        g.Clear(CardFill)
        Using f = UiFont(10.5F, semi:=True), fs = UiFont(9), fb = UiFont(9.5F, FontStyle.Bold)
            If Items.Count = 0 Then DrawLabel(g, EmptyText, fs, InkSoft, ClientRectangle, center:=True)
            For i = 0 To Items.Count - 1
                Dim it = Items(i)
                Dim y = i * RowH - scroll
                If y > Height OrElse y + RowH < 0 Then Continue For
                If i > 0 Then Using p As New Pen(LineSoft) : g.DrawLine(p, Px(8), y, Width - Px(8), y) : End Using
                Dim tw = Width - Px(150) - Px(14)
                Txt(g, it.Name, f, Ink, New Rectangle(Px(14), y + Px(6), tw, Px(26)))
                Dim noteColor = If(it.State = HitState.Failed, ProblemInk, If(it.State = HitState.Added, LinkInk, InkSoft))
                Txt(g, If(it.Note <> "", it.Note, it.Detail), fs, noteColor, New Rectangle(Px(14), y + Px(32), tw, Px(20)))
                If it.State = HitState.Added OrElse it.State = HitState.Working Then Continue For
                Dim br = ButtonRect(i)
                Using b As New SolidBrush(If(i = hot, Mix(Gold, Color.White, 0.15), Gold)), rr = RoundRect(br, Px(9)) : g.FillPath(b, rr) : End Using
                DrawLabel(g, DownloadText, fb, OnGold, br, center:=True)
            Next
        End Using
    End Sub

End Class
