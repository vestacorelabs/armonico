Imports System.Drawing.Drawing2D
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang

' The window where the actions of one shortcut are chosen: the list on one
' side (add, move, remove), the settings of the chosen action on the other,
' a Test button that runs it now, and "Also send to Home Assistant" below.
' Built in code with the same parts as the main window (CardPanel,
' BrandButton, Heebo, Px) and mirrored by hand in Hebrew, like MainForm.
Public Class ActionsEditor
    Inherits Form

    ' ---------- what the caller gives and gets back ----------
    Public Property ShortcutName As String
    Public ReadOnly Property Result As ShortcutActionSet

    Private ReadOnly originalName As String
    Private ReadOnly keys As String
    Private ReadOnly songs As IList(Of String)
    Private ReadOnly allowCommands As Boolean
    Private ReadOnly runner As ActionRunner
    Private ReadOnly renameFunc As Func(Of String, String, String)

    ' ---------- controls ----------
    Private ReadOnly header As New HeaderView()
    Private ReadOnly cardList As New CardPanel(), cardFields As New CardPanel()
    Private ReadOnly list As New ActionListView()
    Private ReadOnly btnAdd As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly btnUp As New BrandButton(), btnDown As New BrandButton(), btnRemove As New BrandButton()
    Private ReadOnly fieldsPanel As New SmoothScrollPanel With {.BackColor = CardFill, .AutoScroll = True}
    Private ReadOnly btnTest As New BrandButton With {.Kind = BrandButton.Kinds.Navy}
    Private ReadOnly lblStatus As New FitLabel With {.BackColor = CardFill, .ForeColor = InkSoft}
    Private ReadOnly lblName As New FitLabel With {.ForeColor = Ink, .BackColor = Page, .TextAlign = ContentAlignment.MiddleLeft}
    Private ReadOnly txtName As New BrandInput()
    Private ReadOnly chkMqtt As New BrandCheck With {.ForeColor = Ink, .BackColor = Page}
    Private ReadOnly btnSave As New BrandButton With {.Kind = BrandButton.Kinds.Gold}
    Private ReadOnly btnCancel As New BrandButton()
    Private testing As Boolean

    ' the light or dark palette, and a dark title bar in dark mode (BrandTheme.vb)
    Protected Overrides Sub OnLoad(e As EventArgs)
        Brand.ApplyTheme(Me)
        MyBase.OnLoad(e)
    End Sub

    Public Sub New(name As String, keys As String, current As ShortcutActionSet, songs As IList(Of String),
                   allowCommands As Boolean, runner As ActionRunner, rename As Func(Of String, String, String))
        ShortcutName = name
        originalName = name
        Me.keys = keys
        Me.songs = songs
        Me.allowCommands = allowCommands
        Me.runner = runner
        renameFunc = rename
        _Result = current.Clone()
        BuildUi()
    End Sub

    Private Sub BuildUi()
        SuspendLayout()
        Brand.LoadFonts()
        Text = "Armonico"                       ' the title is in the header; the frame says whose window it is
        Icon = Brand.LoadIcon()
        BackColor = Page
        Font = UiFont(10.5F)
        AutoScaleMode = AutoScaleMode.None
        StartPosition = FormStartPosition.CenterParent
        ShowInTaskbar = False
        MinimizeBox = False
        MinimumSize = New Size(Px(900), Px(620))
        ClientSize = New Size(Px(1000), Px(690))
        DoubleBuffered = True
        RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)

        header.Rtl = Lang.Hebrew : list.Rtl = Lang.Hebrew
        cardList.Rtl = Lang.Hebrew : cardFields.Rtl = Lang.Hebrew
        header.Caption = T("act_title")
        header.Title = SongTitles.Title(ShortcutName)
        ' the keys as note names (C4 D4 E4), as on the alarm page; Latin only, so they stay in playing order
        header.Subtitle = MainForm.NoteNames(keys)
        cardList.Title = T("act_list_title")
        list.EmptyText = T("act_list_empty")
        list.OffText = T("act_cmd_off_short")
        list.AllowCommands = allowCommands
        btnAdd.Text = T("act_add") : btnUp.Text = T("act_up") : btnDown.Text = T("act_down") : btnRemove.Text = T("act_remove")
        btnTest.Text = T("act_test")
        lblName.Text = T("sc_name")
        txtName.Text = ShortcutName
        txtName.RightToLeft = RightToLeft.No
        StyleInput(txtName)
        chkMqtt.Text = T("act_mqtt")
        chkMqtt.Checked = Result.Mqtt
        btnSave.Text = T("f_save") : btnCancel.Text = T("sc_cancel")
        CancelButton = btnCancel

        cardList.Controls.AddRange({list, btnAdd, btnUp, btnDown, btnRemove})
        cardFields.Controls.AddRange({fieldsPanel, btnTest, lblStatus})
        ' The panel itself scrolls left to right (a right-to-left panel adds a sideways bar);
        ' the fields inside are set to Hebrew one by one in MakeRow and MakeNote.
        fieldsPanel.RightToLeft = RightToLeft.No
        Controls.AddRange({header, cardList, cardFields, lblName, txtName, chkMqtt, btnSave, btnCancel})

        AddHandler btnAdd.Click, AddressOf ShowAddMenu
        AddHandler btnUp.Click, Sub() MoveSelected(-1)
        AddHandler btnDown.Click, Sub() MoveSelected(1)
        AddHandler btnRemove.Click, AddressOf RemoveSelected
        AddHandler btnTest.Click, AddressOf TestSelected
        AddHandler btnSave.Click, AddressOf SaveAndClose
        AddHandler list.SelectedChanged, Sub() ShowFields()

        list.Items = Result.Actions
        list.Selected = If(Result.Actions.Count > 0, 0, -1)
        ResumeLayout()
        DoLayoutAll()
        ShowFields()
    End Sub

    ' ---------- layout ----------

    Protected Overrides Sub OnResize(e As EventArgs)
        MyBase.OnResize(e)
        If IsHandleCreated Then DoLayoutAll()
    End Sub

    ' x from the left in English and from the right in Hebrew, in real pixels
    Private Shared Sub PutPx(c As Control, x As Integer, y As Integer, w As Integer, h As Integer)
        Dim pw = If(c.Parent IsNot Nothing, c.Parent.ClientSize.Width, 0)
        c.SetBounds(If(Lang.Hebrew, pw - x - w, x), y, w, h)
    End Sub

    Private Sub DoLayoutAll()
        If cardList.Parent Is Nothing Then Return
        SuspendLayout()
        Dim w = ClientSize.Width, h = ClientSize.Height
        Dim m = Px(14)
        Dim headH = Px(96)
        Dim bottomH = Px(64)
        PutPx(header, 0, 0, w, headH)
        Dim cardY = headH + Px(8)
        Dim cardH = h - cardY - bottomH
        Dim leftW = CInt((w - m * 2) * 0.44)
        PutPx(cardList, m, cardY, leftW, cardH)
        PutPx(cardFields, m + leftW, cardY, w - m * 2 - leftW, cardH)

        ' the list card: list on top, buttons along the bottom
        Dim ix = CardPanel.Inset + Px(16)
        Dim innerW = leftW - ix * 2
        Dim btnY = cardH - CardPanel.Inset - Px(16) - Px(38)
        PutPx(list, ix, Px(50), innerW, Math.Max(Px(60), btnY - Px(60)))
        ' Add takes what is left after the three small buttons and the gaps between them
        Dim small = Px(74), gap = Px(7)
        PutPx(btnAdd, ix, btnY, Math.Max(Px(100), innerW - small * 3 - gap * 3), Px(38))
        PutPx(btnUp, ix + innerW - small * 3 - gap * 2, btnY, small, Px(38))
        PutPx(btnDown, ix + innerW - small * 2 - gap, btnY, small, Px(38))
        PutPx(btnRemove, ix + innerW - small, btnY, small, Px(38))

        ' the fields card: fields on top, Test and its result below
        Dim fw = cardFields.Width - ix * 2
        PutPx(fieldsPanel, ix, Px(50), fw, Math.Max(Px(60), btnY - Px(60)))
        PutPx(btnTest, ix, btnY, Px(120), Px(38))
        PutPx(lblStatus, ix + Px(132), btnY - Px(4), fw - Px(132), Px(46))

        ' the strip at the bottom
        Dim by = h - bottomH + Px(12)
        PutPx(lblName, m + Px(10), by, Px(56), Px(34))
        PutPx(txtName, m + Px(70), by + Px(2), Px(210), Px(30))
        PutPx(chkMqtt, m + Px(300), by, Math.Max(Px(200), w - m * 2 - Px(300) - Px(270)), Px(34))
        PutPx(btnSave, w - m - Px(10) - Px(120), by - Px(2), Px(120), Px(38))
        PutPx(btnCancel, w - m - Px(10) - Px(250), by - Px(2), Px(120), Px(38))
        LayoutFields()
        ResumeLayout()
        Invalidate(True)
    End Sub

    ' ---------- the list ----------

    ' Every type with its icon, in groups; "Run a command" stays grey until it is allowed in Settings
    Private Sub ShowAddMenu(sender As Object, e As EventArgs)
        Dim menu As New BrandMenu()
        For Each k In ShortcutAction.MenuOrder
            Dim kind = k
            If kind = ActionKind.OpenTarget OrElse kind = ActionKind.Notify OrElse kind = ActionKind.RunCommand Then menu.AddSeparator()
            Dim off = kind = ActionKind.RunCommand AndAlso Not allowCommands
            menu.Add(ShortcutAction.KindName(kind) & If(off, "  (" & T("act_cmd_off_short") & ")", ""), Sub() AddAction(kind), kind, Not off)
        Next
        menu.ShowAt(btnAdd, New Point(If(Lang.Hebrew, btnAdd.Width, 0), btnAdd.Height + Px(4)))
    End Sub

    Private Sub AddAction(kind As ActionKind)
        If kind = ActionKind.RunCommand AndAlso Not allowCommands Then Return
        Dim a = ShortcutAction.Create(kind)
        Dim at = If(list.Selected >= 0, list.Selected + 1, Result.Actions.Count)
        Result.Actions.Insert(at, a)
        list.Selected = at
        list.Invalidate()
        ShowFields()
    End Sub

    Private Sub MoveSelected(delta As Integer)
        Dim i = list.Selected
        Dim j = i + delta
        If i < 0 OrElse j < 0 OrElse j >= Result.Actions.Count Then Return
        Dim a = Result.Actions(i)
        Result.Actions.RemoveAt(i)
        Result.Actions.Insert(j, a)
        list.Selected = j
        list.Invalidate()
        UpdateButtons()
    End Sub

    Private Sub RemoveSelected(sender As Object, e As EventArgs)
        Dim i = list.Selected
        If i < 0 OrElse i >= Result.Actions.Count Then Return
        Result.Actions.RemoveAt(i)
        list.Selected = Math.Min(i, Result.Actions.Count - 1)
        list.Invalidate()
        ShowFields()
    End Sub

    Private Sub UpdateButtons()
        Dim i = list.Selected
        btnUp.Enabled = i > 0
        btnDown.Enabled = i >= 0 AndAlso i < Result.Actions.Count - 1
        btnRemove.Enabled = i >= 0
        btnTest.Enabled = i >= 0 AndAlso Not testing
    End Sub

    Private ReadOnly Property Current As ShortcutAction
        Get
            Dim i = list.Selected
            Return If(i >= 0 AndAlso i < Result.Actions.Count, Result.Actions(i), Nothing)
        End Get
    End Property

    ' ---------- the fields of the chosen action ----------

    ' one row per setting: the control, the label next to it, an optional hint below
    Private ReadOnly rows As New List(Of Tuple(Of ActionField, Control, Control, Control))   ' field, label, input, hint
    Private lblDescription As Label

    Private Sub ShowFields()
        ' built out of sight and shown once laid out, so no half-built pane flashes between actions
        fieldsPanel.Visible = False
        fieldsPanel.SuspendLayout()
        For Each c As Control In fieldsPanel.Controls.Cast(Of Control).ToList()
            c.Dispose()
        Next
        fieldsPanel.Controls.Clear()
        rows.Clear()
        lblStatus.Text = ""
        Dim a = Current
        If a Is Nothing Then
            cardFields.Title = T("act_fields_none_t")
            lblDescription = MakeNote(T("act_fields_none"))
        Else
            cardFields.Title = ShortcutAction.KindName(a.Kind)
            lblDescription = MakeNote(T("act_d_" & a.Kind.ToString().ToLowerInvariant()))
            If a.Kind = ActionKind.RunCommand AndAlso Not allowCommands Then
                lblDescription.Text &= vbLf & T("act_cmd_off_long")
                lblDescription.ForeColor = ProblemInk
            End If
            For Each f In a.Fields()
                rows.Add(MakeRow(f))
            Next
        End If
        cardFields.Invalidate()
        UpdateButtons()
        LayoutFields()
        fieldsPanel.ResumeLayout()
        fieldsPanel.Visible = True
    End Sub

    Private Function MakeNote(text As String) As Label
        ' a hint with no Hebrew in it (an address, an example) reads left to right
        Dim rtl = Lang.Hebrew AndAlso text.Any(Function(ch) ch >= ChrW(&H590) AndAlso ch <= ChrW(&H5FF))
        Dim l As New FitLabel With {.Text = text, .ForeColor = InkSoft, .BackColor = CardFill, .Font = UiFont(9.5F),
                                 .RightToLeft = If(rtl, RightToLeft.Yes, RightToLeft.No),
                                 .TextAlign = If(Lang.Hebrew, ContentAlignment.TopRight, ContentAlignment.TopLeft)}
        fieldsPanel.Controls.Add(l)
        Return l
    End Function

    Private Function MakeRow(f As ActionField) As Tuple(Of ActionField, Control, Control, Control)
        Dim lbl As New FitLabel With {.Text = T(f.LabelKey), .ForeColor = Ink, .BackColor = CardFill,
                                   .TextAlign = If(Lang.Hebrew, ContentAlignment.MiddleRight, ContentAlignment.MiddleLeft)}
        Dim input As Control
        Select Case f.Type
            Case FieldType.Check
                Dim c As New BrandCheck With {.Text = T(f.LabelKey), .Checked = f.GetText.Invoke() = "1", .ForeColor = Ink, .BackColor = CardFill}
                AddHandler c.CheckedChanged, Sub() Changed(f, If(c.Checked, "1", "0"))
                lbl.Text = ""
                input = c
            Case FieldType.Choice
                Dim c As New BrandCombo()
                For Each k In f.Choices : c.Items.Add(T(k)) : Next
                Dim n As Integer
                Integer.TryParse(f.GetText.Invoke(), n)
                If n >= 0 AndAlso n < c.Items.Count Then c.SelectedIndex = n
                AddHandler c.SelectedIndexChanged, Sub() Changed(f, c.SelectedIndex.ToString())
                input = c
            Case FieldType.Song
                Dim c As New BrandCombo With {.DropDownStyle = ComboBoxStyle.DropDown, .AutoCompleteMode = AutoCompleteMode.SuggestAppend,
                                            .AutoCompleteSource = AutoCompleteSource.ListItems}
                For Each s In songs : c.Items.Add(s) : Next
                c.Text = f.GetText.Invoke()
                AddHandler c.TextChanged, Sub() Changed(f, c.Text)
                input = c
            Case FieldType.Number
                Dim c As New BrandNumber With {.Minimum = f.Min, .Maximum = f.Max, .BorderStyle = BorderStyle.FixedSingle,
                                                 .Increment = If(f.Max > 1000, 100, 1), .ThousandsSeparator = f.Max > 1000}
                Dim n As Integer
                Integer.TryParse(f.GetText.Invoke(), n)
                c.Value = Math.Max(f.Min, Math.Min(f.Max, n))
                AddHandler c.ValueChanged, Sub() Changed(f, CInt(c.Value).ToString())
                input = c
            Case FieldType.Path
                Dim box As New Panel With {.BackColor = CardFill}
                Dim tb As New BrandInput With {.Text = f.GetText.Invoke()}
                Dim b As New BrandButton With {.Text = T("act_browse")}
                box.Controls.AddRange({tb, b})
                AddHandler tb.TextChanged, Sub() Changed(f, tb.Text)
                AddHandler b.Click, Sub() Browse(b, tb)
                AddHandler box.Resize, Sub()
                                           Dim bw = Px(96)
                                           PutPx(tb, 0, Px(2), Math.Max(Px(40), box.Width - bw - Px(8)), Px(30))
                                           PutPx(b, box.Width - bw, 0, bw, Px(34))
                                       End Sub
                StyleInput(tb)
                If f.LeftToRight Then tb.RightToLeft = RightToLeft.No
                input = box
            Case Else
                Dim tb As New BrandInput With {.Text = f.GetText.Invoke().Replace(vbCrLf, vbLf).Replace(vbLf, vbCrLf)}
                If f.Type = FieldType.MultiLine Then
                    tb.Multiline = True
                    tb.AcceptsReturn = True
                    tb.ScrollBars = ScrollBars.None          ' the wheel and the arrows scroll it; no Windows bar in the card
                End If
                AddHandler tb.TextChanged, Sub() Changed(f, tb.Text.Replace(vbCrLf, vbLf))
                input = tb
        End Select
        StyleInput(input)
        Dim side = If(Lang.Hebrew AndAlso Not f.LeftToRight, RightToLeft.Yes, RightToLeft.No)
        input.RightToLeft = side
        lbl.RightToLeft = If(Lang.Hebrew, RightToLeft.Yes, RightToLeft.No)
        Dim hint As Control = Nothing
        If f.HintKey <> "" Then hint = MakeNote(T(f.HintKey))
        fieldsPanel.Controls.Add(lbl)
        fieldsPanel.Controls.Add(input)
        Return Tuple.Create(f, CType(lbl, Control), input, hint)
    End Function

    ' Text boxes and lists in the look of the main window's fields (BrandControls.vb), in the brand font
    Private Shared Sub StyleInput(c As Control)
        c.Font = UiFont(10.5F)
        If TypeOf c Is TextBox OrElse TypeOf c Is ComboBox OrElse TypeOf c Is NumericUpDown Then
            c.BackColor = InputFill
            c.ForeColor = InputInk
        End If
    End Sub

    Private Sub LayoutFields()
        If lblDescription Is Nothing Then Return
        ' room for the scroll bar is always kept, so a long list never needs a sideways bar
        Dim w = fieldsPanel.Width - SystemInformation.VerticalScrollBarWidth - Px(6)
        If w <= Px(100) Then Return
        Dim y = fieldsPanel.AutoScrollPosition.Y
        ' mirrored inside the reserved width, not the panel's current width, which
        ' shrinks the moment the scroll bar appears
        Dim Place = Sub(c As Control, x As Integer, top As Integer, cw As Integer, ch As Integer)
                        c.SetBounds(If(Lang.Hebrew, w - x - cw, x), top, cw, ch)
                    End Sub
        Dim descH = TextRenderer.MeasureText(lblDescription.Text, lblDescription.Font, New Size(w, 1000), TextFormatFlags.WordBreak).Height + Px(6)
        Place(lblDescription, 0, y, w, descH)
        y += descH + Px(8)
        Dim labelW = Px(130)
        Dim inputX = labelW + Px(10)
        Dim inputW = w - inputX
        For Each r In rows
            Dim f = r.Item1
            Dim h = If(f.Type = FieldType.MultiLine, Px(84), If(f.Type = FieldType.Path, Px(34), Px(30)))
            Place(r.Item2, 0, y, labelW, Px(30))
            If f.Type = FieldType.Check Then
                Place(r.Item3, inputX, y, inputW, Px(30))
            ElseIf f.Type = FieldType.Number Then
                Place(r.Item3, inputX, y, Math.Min(inputW, Px(140)), h)
            Else
                Place(r.Item3, inputX, y, inputW, h)
            End If
            y += h + Px(4)
            If r.Item4 IsNot Nothing Then
                Dim hh = TextRenderer.MeasureText(r.Item4.Text, r.Item4.Font, New Size(inputW, 1000), TextFormatFlags.WordBreak).Height + Px(4)
                Place(r.Item4, inputX, y, inputW, hh)
                y += hh
            End If
            y += Px(8)
        Next
    End Sub

    Private Sub Changed(f As ActionField, value As String)
        f.SetText.Invoke(value)
        list.Invalidate()
    End Sub

    Private Sub Browse(anchor As Control, target As TextBox)
        Dim menu As New BrandMenu()
        menu.Add(T("act_browse_file"), Sub()
                                           Using d As New OpenFileDialog With {.Filter = T("act_browse_filter") & "|*.*", .CheckFileExists = True}
                                               If d.ShowDialog(Me) = DialogResult.OK Then target.Text = d.FileName
                                           End Using
                                       End Sub)
        menu.Add(T("act_browse_folder"), Sub()
                                             Using d As New FolderBrowserDialog()
                                                 If d.ShowDialog(Me) = DialogResult.OK Then target.Text = d.SelectedPath
                                             End Using
                                         End Sub)
        menu.ShowAt(anchor, New Point(If(Lang.Hebrew, anchor.Width, 0), anchor.Height + Px(4)))
    End Sub

    ' ---------- Test and Save ----------

    Private Async Sub TestSelected(sender As Object, e As EventArgs)
        Dim a = Current
        If a Is Nothing OrElse testing Then Return
        testing = True
        UpdateButtons()
        lblStatus.ForeColor = InkSoft
        lblStatus.Text = If(a.Kind = ActionKind.SendKeys, T("act_test_keys"), T("act_test_running"))
        Dim problem As String
        Try
            problem = Await runner.TestAsync(a.Clone(), ShortcutName, keys)
        Catch ex As Exception
            problem = ex.Message
        End Try
        If IsDisposed Then Return
        testing = False
        UpdateButtons()
        If problem = "" Then
            lblStatus.ForeColor = LinkInk
            lblStatus.Text = T("act_test_ok")
        Else
            lblStatus.ForeColor = ProblemInk
            lblStatus.Text = T("act_test_failed", problem)
        End If
    End Sub

    Private Sub SaveAndClose(sender As Object, e As EventArgs)
        Dim newName = txtName.Text.Trim().Replace(" ", "_")
        If newName = "" Then
            BrandMessage.Show(Me, T("act_e_noname"), "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            Return
        End If
        If newName <> originalName Then
            Dim problem = renameFunc(originalName, newName)
            If problem <> "" Then
                BrandMessage.Show(Me, problem, "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                Return
            End If
            ShortcutName = newName
        End If
        Result.Mqtt = chkMqtt.Checked
        DialogResult = DialogResult.OK
        Close()
    End Sub

    ' ---------------------------------------------------------------------------
    ' The dark strip on top, a small cousin of the main window's band
    Friend Class HeaderView
        Inherits PaintedControl

        Public Property Caption As String = ""
        Public Property Title As String = ""
        Public Property Subtitle As String = ""

        ' the lesson screen's panel head: the card color, a small label, the title in ink, a hairline under it
        Protected Overrides Sub OnPaint(e As PaintEventArgs)
            Dim g = e.Graphics
            Smooth(g)
            g.Clear(Brand.CardFill)
            Dim left = Px(28)
            Caps(g, Caption, left, Px(12), Width - left * 2)
            Using ft = UiFont(15, FontStyle.Bold), fs = UiFont(9.5F)
                Txt(g, Title, ft, Ink, New Rectangle(left, Px(30), Width - left * 2, Px(36)))
                Txt(g, Subtitle, fs, InkSoft, New Rectangle(left, Px(64), Width - left * 2, Px(20)))
            End Using
            Using p As New Pen(Line) : g.DrawLine(p, 0, Height - 1, Width, Height - 1) : End Using
        End Sub
    End Class


End Class

' ---------------------------------------------------------------------------
' The actions of one shortcut in order: a number, the type's icon, its name,
' and a few words about its settings.
Public Class ActionListView
    Inherits PaintedControl

    Public Event SelectedChanged()

    Public Property Items As List(Of ShortcutAction) = New List(Of ShortcutAction)
    Public Property Selected As Integer = -1
    Public Property EmptyText As String = ""
    Public Property OffText As String = ""
    Public Property AllowCommands As Boolean = True
    Private scroll As Integer

    Private ReadOnly Property RowH As Integer
        Get
            Return Px(54)
        End Get
    End Property

    Protected Overrides Sub OnMouseDown(e As MouseEventArgs)
        Focus()
        Dim i = (e.Y + scroll) \ RowH
        If i < 0 OrElse i >= Items.Count OrElse i = Selected Then Return
        Selected = i
        Invalidate()
        RaiseEvent SelectedChanged()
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
        ' keep the selected row in view after Add or a move
        If Selected >= 0 Then
            If Selected * RowH < scroll Then scroll = Selected * RowH
            If (Selected + 1) * RowH > scroll + Height Then scroll = (Selected + 1) * RowH - Height
        End If
        Using f = UiFont(10.5F, semi:=True), fs = UiFont(9), fn = UiFont(8.5F, FontStyle.Bold)
            If Items.Count = 0 Then
                DrawText(g, EmptyText, fs, InkSoft, New Rectangle(Px(20), 0, Width - Px(40), Height), Brand.TextAlign.Center, wrap:=True)
            End If
            For i = 0 To Items.Count - 1
                Dim a = Items(i)
                Dim y = i * RowH - scroll
                If y > Height OrElse y + RowH < 0 Then Continue For
                Dim r As New Rectangle(0, y + Px(2), Width, RowH - Px(4))
                If i = Selected Then Using b As New SolidBrush(Chip), rr = RoundRect(r, Px(10)) : g.FillPath(b, rr) : End Using
                If i > 0 AndAlso i <> Selected AndAlso i - 1 <> Selected Then Using p As New Pen(LineSoft) : g.DrawLine(p, Px(8), y, Width - Px(8), y) : End Using
                ' the step number in a small ring, then the icon
                Dim nr = M(New Rectangle(Px(10), y + (RowH - Px(24)) \ 2, Px(24), Px(24)))
                Using p As New Pen(If(i = Selected, Blue, Line), Px(1.5)) : g.DrawEllipse(p, nr) : End Using
                DrawLabel(g, (i + 1).ToString(), fn, LinkInk, nr, center:=True)
                ActionIcons.Draw(g, a.Kind, M(New Rectangle(Px(44), y + (RowH - Px(20)) \ 2, Px(20), Px(20))), Ink)
                Dim off = a.Kind = ActionKind.RunCommand AndAlso Not AllowCommands
                Txt(g, ShortcutAction.KindName(a.Kind), f, Ink, New Rectangle(Px(76), y + Px(5), Width - Px(86), Px(24)))
                Txt(g, If(off, OffText & " · ", "") & a.Summary(), fs, If(off, ProblemInk, InkSoft),
                    New Rectangle(Px(76), y + Px(28), Width - Px(86), Px(20)))
            Next
        End Using
    End Sub

End Class
