Imports System.Reflection
Imports System.Runtime.InteropServices
Imports Microsoft.Win32

' Light and dark: the same Armonico family in two palettes, the lesson screen's
' default theme (anime) by day and after dark. The lesson web page is not affected.
' "Follow Windows" reads the same switch the Settings app writes
' (Personalization > Colors > "Choose your app mode").
Partial Public NotInheritable Class Brand

    Public Class Palette
        Public Navy, NavyDeep, NavyLight, NavyLine, LcdBack, LcdEdge As Color
        Public Gold, GoldText, GoldSoft, Blue, SkyText, RailText As Color
        Public Page, Line, Chip, LineSoft, Ink, InkSoft, KeyWhite, KeyBlack, Green, Red As Color
        ' added with the dark theme
        Public Card As Color        ' card and dialog background
        Public Edge As Color        ' outline of plain buttons and play circles
        Public Hover As Color       ' a row under the mouse
        Public Strong As Color      ' the filled "navy" button
        Public Input As Color       ' text boxes and lists
        Public InputText As Color
        Public OnGold As Color      ' text on gold buttons
        Public KeyText As Color     ' labels on the white piano keys
        Public Choice As Color      ' a chosen switch, box, dot or part of a switch: the lesson screen's --acc (gold) in both themes
        Public OnBlue As Color      ' text on that fill (--accInk)
        Public Link As Color        ' accent text: the lesson screen's --link
    End Class

    Private Shared Function C(hex As String) As Color
        Return ColorTranslator.FromHtml(hex)
    End Function

    ' The values of the lesson screen's default theme, anime (lessons/piano_game.py, its CSS): light is
    ' its day look (warm cream, ink #2f2a33, orange --acc #d9843f for what is chosen) and dark is its look
    ' after the Sun is down (--acc #f0a25a). The panels there are see-through over a night picture; solid,
    ' its #1b1f3a reads as purple, so the dark surfaces here are the lesson screen's classic night
    ' (--solid #161f33, --pane2 #1c2740, --sceneBg #0c1630, ink #e9eef7). The banner keeps the screen's --navy.
    Public Shared ReadOnly LightPalette As New Palette With {
        .Navy = C("#0e2a47"), .NavyDeep = C("#0a1b31"), .NavyLight = C("#1b3150"), .NavyLine = C("#22385a"),
        .LcdBack = C("#0a1120"), .LcdEdge = C("#1d2c45"),
        .Gold = C("#d9843f"), .GoldText = C("#f0c36a"), .GoldSoft = C("#fff1d8"), .Blue = C("#d9843f"),
        .SkyText = C("#a8d4f0"), .RailText = C("#c3d1e3"),
        .Page = C("#f3ece4"), .Line = C("#e8e1de"), .Chip = C("#f1e9e4"), .LineSoft = C("#efe7e2"),
        .Ink = C("#2f2a33"), .InkSoft = C("#6b6170"), .KeyWhite = C("#f4f8fc"), .KeyBlack = C("#0a1120"),
        .Green = C("#2c9c5e"), .Red = C("#cf4b45"),
        .Card = C("#fffaf5"), .Edge = C("#d6ccc8"), .Hover = C("#f8f1ea"), .Strong = C("#3a3340"),
        .Input = Color.White, .InputText = C("#2f2a33"), .OnGold = Color.White, .KeyText = C("#2c4566"), .Choice = C("#d9843f"), .OnBlue = Color.White, .Link = C("#a95a22")}

    Public Shared ReadOnly DarkPalette As New Palette With {
        .Navy = C("#0e2a47"), .NavyDeep = C("#050a14"), .NavyLight = C("#1b3150"), .NavyLine = C("#22385a"),
        .LcdBack = C("#050a14"), .LcdEdge = C("#1d2c45"),
        .Gold = C("#f0a25a"), .GoldText = C("#ffcf8a"), .GoldSoft = C("#3a2c0c"), .Blue = C("#f0a25a"),
        .SkyText = C("#a8d4f0"), .RailText = C("#c3d1e3"),
        .Page = C("#0c1630"), .Line = C("#2b3345"), .Chip = C("#262f41"), .LineSoft = C("#1c2740"),
        .Ink = C("#e9eef7"), .InkSoft = C("#a2b2ca"), .KeyWhite = C("#f4f8fc"), .KeyBlack = C("#0a1120"),
        .Green = C("#2c9c5e"), .Red = C("#cf4b45"),
        .Card = C("#161f33"), .Edge = C("#3a4862"), .Hover = C("#1c2740"), .Strong = C("#26324d"),
        .Input = C("#0c1630"), .InputText = C("#e9eef7"), .OnGold = C("#1d1606"), .KeyText = C("#2c4566"), .Choice = C("#f0a25a"), .OnBlue = C("#1d1606"), .Link = C("#ffcf8a")}

    Private Shared currentPalette As Palette = LightPalette

    Public Shared ReadOnly Property ActivePalette As Palette
        Get
            Return currentPalette
        End Get
    End Property

    Public Shared ReadOnly Property CardFill As Color
        Get
            Return currentPalette.Card
        End Get
    End Property

    Public Shared ReadOnly Property EdgeLine As Color
        Get
            Return currentPalette.Edge
        End Get
    End Property

    Public Shared ReadOnly Property HoverFill As Color
        Get
            Return currentPalette.Hover
        End Get
    End Property

    Public Shared ReadOnly Property StrongFill As Color
        Get
            Return currentPalette.Strong
        End Get
    End Property

    Public Shared ReadOnly Property InputFill As Color
        Get
            Return currentPalette.Input
        End Get
    End Property

    Public Shared ReadOnly Property InputInk As Color
        Get
            Return currentPalette.InputText
        End Get
    End Property

    Public Shared ReadOnly Property OnGold As Color
        Get
            Return currentPalette.OnGold
        End Get
    End Property

    ' Text that reports a problem (a failed check, a wrong token): dark red on a light card,
    ' the palette's red on a dark one.
    Public Shared ReadOnly Property ProblemInk As Color
        Get
            Return ProblemInkOf(currentPalette)
        End Get
    End Property

    Private Shared Function ProblemInkOf(p As Palette) As Color
        Return If(p Is DarkPalette, p.Red, ColorTranslator.FromHtml("#b3261e"))
    End Function

    Public Shared ReadOnly Property KeyText As Color
        Get
            Return currentPalette.KeyText
        End Get
    End Property

    ' ---------- the switch ----------

    Public Enum ThemeModes
        FollowWindows
        Light
        Dark
    End Enum

    Public Shared Event ThemeChanged()

    Private Shared themeModeValue As ThemeModes = ThemeModes.FollowWindows
    Private Shared listening As Boolean

    Public Shared ReadOnly Property Dark As Boolean
        Get
            Return currentPalette Is DarkPalette
        End Get
    End Property

    Public Shared Property ThemeSetting As ThemeModes
        Get
            Return themeModeValue
        End Get
        Set(value As ThemeModes)
            themeModeValue = value
            RefreshTheme()
        End Set
    End Property

    ' "follow" / "light" / "dark", the values of ui_theme in armonico.ini
    Public Shared Function ParseMode(s As String) As ThemeModes
        Select Case If(s, "").Trim().ToLowerInvariant()
            Case "light" : Return ThemeModes.Light
            Case "dark" : Return ThemeModes.Dark
            Case Else : Return ThemeModes.FollowWindows
        End Select
    End Function

    Public Shared Function ModeText(m As ThemeModes) As String
        Select Case m
            Case ThemeModes.Light : Return "light"
            Case ThemeModes.Dark : Return "dark"
            Case Else : Return "follow"
        End Select
    End Function

    ' Windows writes 0 for dark apps, 1 (or nothing, on older versions) for light
    Public Shared Function WindowsAppsDark() As Boolean
        Try
            Using k = Registry.CurrentUser.OpenSubKey("Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
                Dim v = k?.GetValue("AppsUseLightTheme")
                If TypeOf v Is Integer Then Return CInt(v) = 0
            End Using
        Catch
        End Try
        Return False
    End Function

    ' Picks the palette for the current mode; raises ThemeChanged only when it really changes.
    Public Shared Sub RefreshTheme()
        If Not listening Then
            listening = True
            Try
                AddHandler SystemEvents.UserPreferenceChanged, AddressOf OnUserPreferenceChanged
            Catch
            End Try
        End If
        Dim wantDark = themeModeValue = ThemeModes.Dark OrElse (themeModeValue = ThemeModes.FollowWindows AndAlso WindowsAppsDark())
        Dim target = If(wantDark, DarkPalette, LightPalette)
        If target Is currentPalette Then Return
        Dim old = currentPalette
        currentPalette = target
        For Each f As Form In Application.OpenForms.Cast(Of Form)().ToList()
            ApplyTitleBar(f)
            Recolor(f, old, target)
            f.Invalidate(True)
        Next
        RaiseEvent ThemeChanged()
    End Sub

    ' The "General" preference category is what Windows sends with
    ' WM_SETTINGCHANGE "ImmersiveColorSet" when the app mode is switched.
    Private Shared Sub OnUserPreferenceChanged(sender As Object, e As UserPreferenceChangedEventArgs)
        If e.Category <> UserPreferenceCategory.General AndAlso e.Category <> UserPreferenceCategory.Color Then Return
        If themeModeValue <> ThemeModes.FollowWindows Then Return
        Dim f = Application.OpenForms.Cast(Of Form)().FirstOrDefault()
        If f IsNot Nothing AndAlso f.IsHandleCreated AndAlso f.InvokeRequired Then
            f.BeginInvoke(New Action(AddressOf RefreshTheme))
        Else
            RefreshTheme()
        End If
    End Sub

    ' ---------- text size ----------
    ' Windows: Settings > Accessibility > Text size (TextScaleFactor, 100..225 %),
    ' times Armonico's own choice (ui_textsize: normal / large / xlarge). Kept at
    ' or below 1.5 so the cards (sized from the window) still hold their text.

    Public Enum TextSizes
        Normal
        Large
        ExtraLarge
    End Enum

    Private Shared textSizeValue As TextSizes = TextSizes.Normal
    Private Shared textScaleValue As Single = 1.0F

    Public Shared ReadOnly Property TextScale As Single
        Get
            Return textScaleValue
        End Get
    End Property

    Public Shared Property TextSize As TextSizes
        Get
            Return textSizeValue
        End Get
        Set(value As TextSizes)
            textSizeValue = value
            RefreshTextScale()
        End Set
    End Property

    Public Shared Function ParseTextSize(s As String) As TextSizes
        Select Case If(s, "").Trim().ToLowerInvariant()
            Case "large" : Return TextSizes.Large
            Case "xlarge" : Return TextSizes.ExtraLarge
            Case Else : Return TextSizes.Normal
        End Select
    End Function

    Public Shared Function TextSizeText(t As TextSizes) As String
        Return {"normal", "large", "xlarge"}(CInt(t))
    End Function

    Public Shared Function WindowsTextFactor() As Single
        Try
            Using k = Registry.CurrentUser.OpenSubKey("Software\Microsoft\Accessibility")
                Dim v = k?.GetValue("TextScaleFactor")
                If TypeOf v Is Integer Then Return Math.Max(1.0F, Math.Min(2.25F, CInt(v) / 100.0F))
            End Using
        Catch
        End Try
        Return 1.0F
    End Function

    ' True when the factor changed (the caller lays the window out again)
    Public Shared Function RefreshTextScale() As Boolean
        Dim own = {1.0F, 1.15F, 1.3F}(CInt(textSizeValue))
        Dim target = Math.Min(1.5F, WindowsTextFactor() * own)
        If Math.Abs(target - textScaleValue) < 0.001F Then Return False
        textScaleValue = target
        Return True
    End Function

    ' ---------- the title bar ----------

    <DllImport("dwmapi.dll")>
    Private Shared Function DwmSetWindowAttribute(hwnd As IntPtr, attr As Integer, ByRef value As Integer, size As Integer) As Integer
    End Function

    <DllImport("uxtheme.dll", CharSet:=CharSet.Unicode)>
    Private Shared Function SetWindowTheme(hwnd As IntPtr, appName As String, idList As String) As Integer
    End Function

    ' DWMWA_USE_IMMERSIVE_DARK_MODE is 20 on Windows 10 20H1 and later, 19 before that
    Public Shared Sub ApplyTitleBar(f As Form)
        If f Is Nothing OrElse Not f.IsHandleCreated Then Return
        Dim useDark = If(Dark, 1, 0)
        Try
            If DwmSetWindowAttribute(f.Handle, 20, useDark, 4) <> 0 Then DwmSetWindowAttribute(f.Handle, 19, useDark, 4)
        Catch
        End Try
    End Sub

    ' Dark scroll bars on a scrolling panel
    Public Shared Sub ApplyScrollTheme(c As Control)
        If c Is Nothing OrElse Not c.IsHandleCreated Then Return
        Try
            SetWindowTheme(c.Handle, If(Dark, "DarkMode_Explorer", "Explorer"), Nothing)
        Catch
        End Try
    End Sub

    ' ---------- standard controls ----------
    ' Painted controls read the palette when they paint. Standard ones (labels,
    ' text boxes, check boxes) keep the color they were given, so a theme change
    ' swaps every color taken from the old palette for the same one in the new.
    Private Shared ReadOnly PaletteFields As FieldInfo() = GetType(Palette).GetFields()
    Private Shared ReadOnly flattened As New HashSet(Of ComboBox)

    ' Light Navy, Ink, Strong and OnGold are the same color, so the field names
    ' are tried in an order that fits the use: backgrounds first look at the
    ' page and card colors, text first at the text colors.
    Private Shared ReadOnly BackOrder As String() = {"Page", "Card", "Input", "Chip", "Hover", "GoldSoft", "Strong", "Navy"}
    Private Shared ReadOnly ForeOrder As String() = {"Ink", "InkSoft", "Blue", "InputText", "SkyText", "GoldText"}

    Private Shared Function Swap(col As Color, old As Palette, target As Palette, order As String()) As Color
        Dim argb = col.ToArgb()
        For Each name In order
            Dim fi = GetType(Palette).GetField(name)
            If CType(fi.GetValue(old), Color).ToArgb() = argb Then Return CType(fi.GetValue(target), Color)
        Next
        For Each fi In PaletteFields
            If CType(fi.GetValue(old), Color).ToArgb() = argb Then Return CType(fi.GetValue(target), Color)
        Next
        Return col
    End Function

    Public Shared Sub Recolor(root As Control, old As Palette, target As Palette)
        If root Is Nothing Then Return
        Dim isInput = TypeOf root Is TextBoxBase OrElse TypeOf root Is ComboBox OrElse TypeOf root Is NumericUpDown OrElse TypeOf root Is ListBox
        If isInput Then
            root.BackColor = If(root.BackColor = SystemColors.Window, target.Input, Swap(root.BackColor, old, target, {"Input", "Card", "Page"}))
            Dim fore = root.ForeColor
            If fore = SystemColors.WindowText OrElse fore.ToArgb() = old.InputText.ToArgb() OrElse fore.ToArgb() = old.Ink.ToArgb() Then root.ForeColor = target.InputText
            Dim cb = TryCast(root, ComboBox)
            If cb IsNot Nothing Then
                ' a drop-down list only takes colors when it is flat
                If target Is DarkPalette AndAlso cb.FlatStyle = FlatStyle.Standard Then
                    cb.FlatStyle = FlatStyle.Flat : flattened.Add(cb)
                ElseIf target Is LightPalette AndAlso flattened.Remove(cb) Then
                    cb.FlatStyle = FlatStyle.Standard
                End If
            End If
        ElseIf Not TypeOf root Is PaintedControl AndAlso Not TypeOf root Is KeyboardView Then
            root.BackColor = Swap(root.BackColor, old, target, BackOrder)
            ' problem text keeps its meaning: the light red is not a palette color, so Swap misses it
            If root.ForeColor.ToArgb() = ProblemInkOf(old).ToArgb() Then
                root.ForeColor = ProblemInkOf(target)
            Else
                root.ForeColor = Swap(root.ForeColor, old, target, ForeOrder)
            End If
            If TypeOf root Is ScrollableControl AndAlso CType(root, ScrollableControl).AutoScroll Then ApplyScrollTheme(root)
        End If
        For Each child As Control In root.Controls
            Recolor(child, old, target)
        Next
    End Sub

    ' For a window built after the theme was chosen: inputs start with Windows'
    ' own white, so they are brought into the dark palette too.
    Public Shared Sub ApplyTheme(f As Control)
        If Dark Then Recolor(f, LightPalette, DarkPalette)
        Dim form = TryCast(f, Form)
        If form IsNot Nothing Then ApplyTitleBar(form)
    End Sub

End Class
