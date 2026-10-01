' Catches key presses for the whole window before any control sees them, so the
' computer's keys can play the on-screen piano. It reads the scan code (the
' key's physical place) and not the letter, so Z is Z on a Hebrew layout too,
' the same idea as e.code on the lesson screen.
Friend Class PcKeysFilter
    Implements IMessageFilter

    Private Const WM_KEYDOWN = &H100, WM_KEYUP = &H101
    Private ReadOnly form As MainForm

    Public Sub New(owner As MainForm)
        form = owner
    End Sub

    Public Function PreFilterMessage(ByRef m As Message) As Boolean Implements IMessageFilter.PreFilterMessage
        If m.Msg <> WM_KEYDOWN AndAlso m.Msg <> WM_KEYUP Then Return False
        If (Control.ModifierKeys And (Keys.Control Or Keys.Alt)) <> Keys.None Then Return False
        Dim lp = m.LParam.ToInt64()
        Dim scan = CInt((lp >> 16) And &HFF)
        Dim repeat = m.Msg = WM_KEYDOWN AndAlso ((lp >> 30) And 1) = 1
        Return form.HandlePcKey(scan, m.Msg = WM_KEYDOWN, repeat)
    End Function

End Class
