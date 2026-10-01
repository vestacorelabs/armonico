Imports System.IO
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' Adding and removing songs in the main window: the "Add songs" button,
' dropping files, folders or a ZIP anywhere on the window, the right-click
' menu of a song (Play, Show in folder, Remove), and MIDI files that arrive
' through the Telegram bot. The files go to the songs folder the lesson engine
' reads too (SONGS_DIR = AppPaths.SongsDir), so new songs appear in the
' lessons on the next refresh without anything else to do.
Partial Public Class MainForm
    Implements ISongImport

    Private WithEvents btnAddSongs As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly lblSongsInfo As New FitLabel With {.ForeColor = InkSoft, .BackColor = CardFill}
    Private ReadOnly cardSongsSide As New CardPanel()
    ' finding free MIDI online, through the lesson engine (SongSearch.vb)
    Private WithEvents txtSongSearch As New BrandInput With {.BackColor = InputFill, .ForeColor = InputInk}
    Private WithEvents btnSongSearch As New BrandButton With {.Kind = BrandButton.Kinds.Navy}

    ' ---------- called from MainForm.vb ----------

    Private Sub SongsBuildUi()
        cardSongsSide.Controls.AddRange({btnStop, btnAddSongs, txtSongSearch, btnSongSearch, lblSongsInfo})
        pages(1).Controls.Add(cardSongsSide)
        EnableDrop(Me)
    End Sub

    Private Sub SongsApplyTexts()
        btnAddSongs.Text = T("songs_add")
        btnSongSearch.Text = T("songs_search_button")
        txtSongSearch.PlaceholderText = T("songs_search_hint")
        allSongs.FolderLinkText = T("songs_open_folder")
        cardSongsSide.Title = T("songs_actions") : cardSongsSide.Rtl = Lang.Hebrew
        lblSongsInfo.TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)
        If lblSongsInfo.Text = "" OrElse lblSongsInfo.Tag Is Nothing Then
            lblSongsInfo.Text = T("songs_drop_hint")
        End If
    End Sub

    ' the card beside the songs: Stop, Add songs, and the search online; the hint under them
    Private Sub SongsLayout(x As Integer, top As Integer, width As Integer, height As Integer)
        PutPx(cardSongsSide, x, top, width, height)
        Dim ix = Brand.Px(28), iw = width - Brand.Px(56)
        Dim bh = Brand.Px(40)
        PutPx(btnStop, ix, Brand.Px(60), iw, bh)
        PutPx(btnAddSongs, ix, Brand.Px(110), iw, bh)
        PutPx(txtSongSearch, ix, Brand.Px(176), iw, bh)          ' the same height as the buttons
        PutPx(btnSongSearch, ix, Brand.Px(222), iw, bh)
        PutPx(lblSongsInfo, ix, Brand.Px(276), iw, Math.Max(Brand.Px(60), height - Brand.Px(276) - Brand.Px(24)))
    End Sub

    ' ---------- adding ----------

    Private Sub btnAddSongs_Click(sender As Object, e As EventArgs) Handles btnAddSongs.Click
        Using d As New OpenFileDialog With {
            .Multiselect = True,
            .Title = T("songs_add"),
            .Filter = T("songs_filter_midi") & " (*.mid, *.midi, *.kar)|*.mid;*.midi;*.kar|" & T("songs_filter_zip") & " (*.zip)|*.zip|" & T("act_browse_filter") & "|*.*"}
            If d.ShowDialog(Me) = DialogResult.OK Then RunSongImport(d.FileNames)
        End Using
    End Sub

    ' Files are read and checked away from the window's thread: a dropped folder may hold hundreds
    Private Sub RunSongImport(paths As IEnumerable(Of String))
        Dim list = paths.ToList()
        If list.Count = 0 Then Return
        lblSongsInfo.Tag = True
        lblSongsInfo.Text = T("songs_importing")
        Task.Run(Function() SongLibrary.ImportPaths(list)).ContinueWith(
            Sub(job)
                If IsDisposed OrElse Not IsHandleCreated Then Return
                Dim outcome = If(job.IsFaulted, New SongLibrary.Outcome(), job.Result)
                If job.IsFaulted Then outcome.Skipped.Add(Tuple.Create("", job.Exception.GetBaseException().Message))
                Post(Sub() AfterSongImport(outcome))
            End Sub)
    End Sub

    Private Sub AfterSongImport(outcome As SongLibrary.Outcome)
        Dim text = SongLibrary.SummaryText(outcome)
        lblSongsInfo.Text = text
        AddFeed(text, outcome.Added.Count > 0)
        FillSongs()
        If outcome.Added.Count > 0 Then RefreshLessonData()
    End Sub

    ' ---------- finding songs online ----------

    Private Sub btnSongSearch_Click(sender As Object, e As EventArgs) Handles btnSongSearch.Click
        OpenSongSearch()
    End Sub

    Private Sub txtSongSearch_KeyDown(sender As Object, e As KeyEventArgs) Handles txtSongSearch.KeyDown
        If e.KeyCode <> Keys.Enter Then Return
        e.SuppressKeyPress = True
        OpenSongSearch()
    End Sub

    ' The search belongs to the lesson engine; without it running there is nothing to ask
    Private Sub OpenSongSearch()
        If lessons.State <> LessonEngineState.Running Then
            lblSongsInfo.Tag = True
            lblSongsInfo.Text = If(lessons.State = LessonEngineState.Unavailable,
                                   If(lessons.MissingVCRuntime, T("lesson_need_vcruntime", LessonHost.VCRedistUrl), T("songs_search_noengine")),
                                   T("lesson_wait"))
            Return
        End If
        Using d As New SongSearchDialog(lessons.Url, txtSongSearch.Text.Trim(),
                                        Sub(name)
                                            AddFeed(T("songs_added_one", SongTitles.Title(name)), True)
                                            FillSongs()
                                            RefreshLessonData()
                                        End Sub)
            d.ShowDialog(Me)
        End Using
    End Sub

    ' ---------- drag and drop ----------

    ' Every part of the window takes a drop, except boxes where text can be dropped
    Private Sub EnableDrop(c As Control)
        If TypeOf c Is TextBox OrElse TypeOf c Is ComboBox OrElse TypeOf c Is NumericUpDown Then Return
        c.AllowDrop = True
        AddHandler c.DragEnter, AddressOf SongsDragEnter
        AddHandler c.DragDrop, AddressOf SongsDragDrop
        For Each child As Control In c.Controls
            EnableDrop(child)
        Next
    End Sub

    Private Shared Function DroppedPaths(e As DragEventArgs) As String()
        If e.Data Is Nothing OrElse Not e.Data.GetDataPresent(DataFormats.FileDrop) Then Return {}
        Dim files = TryCast(e.Data.GetData(DataFormats.FileDrop), String())
        If files Is Nothing Then Return {}
        Return files.Where(Function(f) Directory.Exists(f) OrElse SongLibrary.IsMidiName(f) OrElse SongLibrary.IsZipName(f)).ToArray()
    End Function

    Private Sub SongsDragEnter(sender As Object, e As DragEventArgs)
        e.Effect = If(DroppedPaths(e).Length > 0, DragDropEffects.Copy, DragDropEffects.None)
    End Sub

    Private Sub SongsDragDrop(sender As Object, e As DragEventArgs)
        Dim files = DroppedPaths(e)
        If files.Length = 0 Then Return
        ShowPage(1)
        RunSongImport(files)
    End Sub

    ' ---------- a song's menu ----------

    Private Sub SongRowMenu(name As String, location As Point) Handles allSongs.RowMenuRequested, homeSongs.RowMenuRequested
        Dim card = If(pages(1).Visible, CType(allSongs, Control), homeSongs)
        Dim menu As New BrandMenu()
        menu.Add(T("songs_menu_play"), Sub() SongRowActivated(name))
        menu.Add(T("songs_menu_show"), Sub() ShowSongInFolder(name))
        menu.AddSeparator()
        Dim bundled = SongLibrary.IsBundled(name)
        menu.Add(T("songs_menu_remove") & If(bundled, "  (" & T("songs_bundled") & ")", ""), Sub() RemoveSong(name), enabled:=Not bundled)
        menu.ShowAt(card, location)
    End Sub

    Private Sub ShowSongInFolder(name As String)
        Dim p = SongLibrary.FileOf(name)
        Try
            If p Is Nothing Then
                Process.Start("explorer.exe", AppPaths.SongsDir)
            Else
                Process.Start("explorer.exe", "/select,""" & p & """")
            End If
        Catch
        End Try
    End Sub

    Private Sub RemoveSong(name As String)
        If SongLibrary.IsBundled(name) Then Return
        ' say it when the song is the alarm's or today's lesson
        Dim ask = T("songs_remove_ask", SongTitles.Title(name))
        If name.Equals(Setting("alarm_song"), StringComparison.OrdinalIgnoreCase) Then ask &= vbLf & vbLf & T("songs_remove_alarm")
        If name.Equals(todaysSong, StringComparison.OrdinalIgnoreCase) Then ask &= vbLf & vbLf & T("songs_remove_today")
        If BrandMessage.Show(Me, ask, "Armonico", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2, destructive:=True) <> DialogResult.Yes Then Return
        If player.IsPlaying AndAlso player.CurrentSong.Equals(name, StringComparison.OrdinalIgnoreCase) Then StopPlayback("Window")
        Try
            SongLibrary.Remove(name)
            AddFeed(T("songs_removed", SongTitles.Title(name)))
        Catch ex As Exception
            AddFeed(T("songs_remove_failed", name, ex.Message))
        End Try
        FillSongs()
        RefreshLessonData()
    End Sub

    Private Sub SongsFolderLink() Handles allSongs.FolderLinkClicked, homeSongs.FolderLinkClicked
        OpenSongsFolder(Me, EventArgs.Empty)
    End Sub

    ' ---------- ISongImport: a MIDI file sent to the Telegram bot ----------
    ' Called on the bot's thread. The answer is in the app's language (Lang.ForChat).

    Public Function ImportSong(fileName As String, data As Byte()) As String Implements ISongImport.ImportSong
        Dim problem = ""
        Dim saved = SongLibrary.Save(fileName, data, problem)
        If saved = "" Then Return Lang.ForChat(T("song_r_failed", problem))
        Try
            Post(Sub()
                            AddFeed(T("songs_added_one", SongTitles.Title(saved)), True)
                            FillSongs()
                            RefreshLessonData()
                        End Sub)
        Catch
        End Try
        Return Lang.ForChat(T("song_r_added", saved))
    End Function

End Class
