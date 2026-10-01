' ============================================================================
' FullscreenController: the lesson window's two states.
'
'   Fullscreen  no border, the whole monitor it is on, the taskbar included; nothing
'               else of Windows is visible. Every lesson window opens like this.
'   Window      an ordinary window with a border (the size it had before, or a
'               default one), for using the PC beside the lesson.
'
' F11 switches between the two. Esc leaves fullscreen (and still reaches the page, which
' closes its own panels with Esc). Nothing is remembered between windows.
'
' Decide() holds the rule and touches no window, so it can be checked on its own.
' ============================================================================
Public Enum FullscreenAction
    None
    Toggle          ' F11
    LeaveAndPass    ' Esc in fullscreen: leave it, and let the page have the key too
End Enum

Public NotInheritable Class FullscreenController

    Private ReadOnly form As Form
    Private normalBounds As Rectangle
    Private _isFullscreen As Boolean

    Public Sub New(target As Form, defaultWindow As Rectangle)
        form = target
        normalBounds = defaultWindow
    End Sub

    Public ReadOnly Property IsFullscreen As Boolean
        Get
            Return _isFullscreen
        End Get
    End Property

    ' The rule, without a window. Modifiers count: Shift+F11 or Ctrl+Esc do nothing here.
    Public Shared Function Decide(isFullscreen As Boolean, keyData As Keys) As FullscreenAction
        Select Case keyData
            Case Keys.F11
                Return FullscreenAction.Toggle
            Case Keys.Escape
                Return If(isFullscreen, FullscreenAction.LeaveAndPass, FullscreenAction.None)
        End Select
        Return FullscreenAction.None
    End Function

    ' For Form.ProcessCmdKey: True when the key was used up (F11), False when it should
    ' still go on (every other key, Esc included).
    Public Function HandleKey(keyData As Keys) As Boolean
        Select Case Decide(_isFullscreen, keyData)
            Case FullscreenAction.Toggle
                Toggle()
                Return True
            Case FullscreenAction.LeaveAndPass
                Leave()
                Return False
        End Select
        Return False
    End Function

    Public Sub Toggle()
        If _isFullscreen Then Leave() Else Enter()
    End Sub

    ' Covers the monitor the window is on (the one it is mostly on, for a window across two).
    Public Sub Enter()
        If _isFullscreen Then Return
        If form.WindowState = FormWindowState.Normal AndAlso form.Visible AndAlso form.FormBorderStyle <> FormBorderStyle.None Then
            normalBounds = form.Bounds
        End If
        Dim screenArea = Screen.FromRectangle(If(form.Visible, form.Bounds, normalBounds)).Bounds
        form.SuspendLayout()
        form.WindowState = FormWindowState.Normal
        form.FormBorderStyle = FormBorderStyle.None
        form.Bounds = screenArea
        form.ResumeLayout()
        _isFullscreen = True
    End Sub

    Public Sub Leave()
        If Not _isFullscreen Then Return
        form.SuspendLayout()
        form.FormBorderStyle = FormBorderStyle.Sizable
        form.WindowState = FormWindowState.Normal
        form.Bounds = FitOnScreen(normalBounds)
        form.ResumeLayout()
        _isFullscreen = False
    End Sub

    ' A window size that was right for another monitor is pulled onto this one.
    Private Function FitOnScreen(r As Rectangle) As Rectangle
        Dim area = Screen.FromRectangle(form.Bounds).WorkingArea
        Dim w = Math.Min(r.Width, area.Width), h = Math.Min(r.Height, area.Height)
        Dim x = If(area.Contains(r.Location), r.X, area.X + (area.Width - w) \ 2)
        Dim y = If(area.Contains(r.Location), r.Y, area.Y + (area.Height - h) \ 2)
        x = Math.Max(area.X, Math.Min(x, area.Right - w))
        y = Math.Max(area.Y, Math.Min(y, area.Bottom - h))
        Return New Rectangle(x, y, w, h)
    End Function

    ' The window used when fullscreen is left the first time: centered on the monitor,
    ' 1200 x 820 or what fits of it.
    Public Shared Function DefaultWindow(onScreen As Screen) As Rectangle
        Dim area = onScreen.WorkingArea
        Dim w = Math.Min(1200, area.Width), h = Math.Min(820, area.Height)
        Return New Rectangle(area.X + (area.Width - w) \ 2, area.Y + (area.Height - h) \ 2, w, h)
    End Function

End Class
