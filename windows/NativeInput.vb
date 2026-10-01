Imports System.ComponentModel
Imports System.Runtime.InteropServices

' Talking to Windows directly for the shortcut actions: pressing keys (media
' keys, combinations, typed text), locking the computer and putting it to sleep.
'
' Keys go through SendInput, which puts them in the same queue as a real
' keyboard. They reach whatever window is in front. Windows does not let a
' normal program send keys into a program that runs as administrator (UIPI),
' so a combination aimed at such a window is silently dropped by Windows.
Public Module NativeInput

    Private Const INPUT_KEYBOARD As UInteger = 1
    Private Const KEYEVENTF_EXTENDEDKEY As UInteger = &H1
    Private Const KEYEVENTF_KEYUP As UInteger = &H2
    Private Const KEYEVENTF_UNICODE As UInteger = &H4

    Public Const VK_MEDIA_NEXT_TRACK As UShort = &HB0
    Public Const VK_MEDIA_PREV_TRACK As UShort = &HB1
    Public Const VK_MEDIA_STOP As UShort = &HB2
    Public Const VK_MEDIA_PLAY_PAUSE As UShort = &HB3
    Public Const VK_VOLUME_MUTE As UShort = &HAD
    Public Const VK_VOLUME_DOWN As UShort = &HAE
    Public Const VK_VOLUME_UP As UShort = &HAF

    <StructLayout(LayoutKind.Sequential)>
    Private Structure KEYBDINPUT
        Public wVk As UShort
        Public wScan As UShort
        Public dwFlags As UInteger
        Public time As UInteger
        Public dwExtraInfo As IntPtr
    End Structure

    ' Only here so the union has the size Windows expects (the mouse part is the largest)
    <StructLayout(LayoutKind.Sequential)>
    Private Structure MOUSEINPUT
        Public dx As Integer
        Public dy As Integer
        Public mouseData As UInteger
        Public dwFlags As UInteger
        Public time As UInteger
        Public dwExtraInfo As IntPtr
    End Structure

    <StructLayout(LayoutKind.Explicit)>
    Private Structure InputUnion
        <FieldOffset(0)> Public mi As MOUSEINPUT
        <FieldOffset(0)> Public ki As KEYBDINPUT
    End Structure

    <StructLayout(LayoutKind.Sequential)>
    Private Structure INPUT
        Public type As UInteger
        Public u As InputUnion
    End Structure

    <DllImport("user32.dll", SetLastError:=True)>
    Private Function SendInput(cInputs As UInteger, <MarshalAs(UnmanagedType.LPArray)> pInputs As INPUT(), cbSize As Integer) As UInteger
    End Function

    <DllImport("user32.dll")>
    Private Function MapVirtualKey(uCode As UInteger, uMapType As UInteger) As UInteger
    End Function

    <DllImport("user32.dll", SetLastError:=True)>
    Private Function LockWorkStation() As <MarshalAs(UnmanagedType.Bool)> Boolean
    End Function

    ' powrprof uses the one-byte BOOLEAN, not the four-byte BOOL
    <DllImport("powrprof.dll", SetLastError:=True)>
    Private Function SetSuspendState(<MarshalAs(UnmanagedType.I1)> hibernate As Boolean,
                                     <MarshalAs(UnmanagedType.I1)> force As Boolean,
                                     <MarshalAs(UnmanagedType.I1)> disableWakeEvent As Boolean) As <MarshalAs(UnmanagedType.I1)> Boolean
    End Function

    ' ---------- whole-computer actions ----------

    Public Sub LockComputer()
        If Not LockWorkStation() Then Throw New Win32Exception(Marshal.GetLastWin32Error())
    End Sub

    ' Sleep, not hibernate. When hibernation is the only power state the PC
    ' allows, Windows decides by itself; that is a Windows setting, not ours.
    Public Sub SleepComputer()
        If Not SetSuspendState(False, False, False) Then Throw New Win32Exception(Marshal.GetLastWin32Error())
    End Sub

    ' The same as Win+D: shows the desktop, and a second time brings the windows back
    Public Sub ShowDesktop()
        PressCombo(New List(Of UShort) From {&H5B, CUShort(AscW("D"c))})
    End Sub

    ' ---------- keys ----------

    Public Sub PressKey(vk As UShort, Optional times As Integer = 1)
        For i = 1 To Math.Max(1, Math.Min(50, times))
            Send({KeyEvent(vk, False), KeyEvent(vk, True)})
        Next
    End Sub

    ' Holds every key in order and lets go in reverse, like fingers on a keyboard
    Public Sub PressCombo(keys As IList(Of UShort))
        If keys Is Nothing OrElse keys.Count = 0 Then Return
        Dim events As New List(Of INPUT)
        For Each k In keys : events.Add(KeyEvent(k, False)) : Next
        For i = keys.Count - 1 To 0 Step -1 : events.Add(KeyEvent(keys(i), True)) : Next
        Send(events.ToArray())
    End Sub

    ' "Ctrl+Alt+T" or several, one after another: "Ctrl+C, Ctrl+V".
    ' Returns an empty string when it worked, otherwise the part it could not read.
    Public Function PressSequence(text As String) As String
        Dim combos As New List(Of List(Of UShort))
        Dim bad = ""
        If Not TryParseSequence(text, combos, bad) Then Return bad
        For Each c In combos
            PressCombo(c)
            Threading.Thread.Sleep(40)
        Next
        Return ""
    End Function

    ' Types text as it is, any language: each letter goes as a Unicode character,
    ' so the keyboard layout (Hebrew or English) does not matter.
    Public Sub TypeText(text As String)
        If String.IsNullOrEmpty(text) Then Return
        Dim events As New List(Of INPUT)
        For Each ch In text.Replace(vbCrLf, vbLf)
            If ch = ControlChars.Lf Then
                events.Add(KeyEvent(&HD, False)) : events.Add(KeyEvent(&HD, True))
            ElseIf ch = ControlChars.Tab Then
                events.Add(KeyEvent(&H9, False)) : events.Add(KeyEvent(&H9, True))
            Else
                events.Add(UnicodeEvent(ch, False)) : events.Add(UnicodeEvent(ch, True))
            End If
        Next
        ' in small groups, so a long text does not overflow the input queue
        For i = 0 To events.Count - 1 Step 40
            Send(events.Skip(i).Take(40).ToArray())
            Threading.Thread.Sleep(5)
        Next
    End Sub

    Public Function TryParseSequence(text As String, result As List(Of List(Of UShort)), ByRef bad As String) As Boolean
        result.Clear()
        bad = ""
        If String.IsNullOrWhiteSpace(text) Then
            bad = "(empty)"
            Return False
        End If
        For Each comboText In text.Split(","c, ";"c)
            Dim t = comboText.Trim()
            If t = "" Then Continue For
            Dim keys As New List(Of UShort)
            For Each part In t.Split("+"c)
                Dim vk As UShort
                If Not TryKeyName(part.Trim(), vk) Then
                    bad = part.Trim()
                    Return False
                End If
                keys.Add(vk)
            Next
            result.Add(keys)
        Next
        If result.Count = 0 Then bad = "(empty)"
        Return result.Count > 0
    End Function

    Private ReadOnly Names As New Dictionary(Of String, UShort)(StringComparer.OrdinalIgnoreCase) From {
        {"ctrl", &H11}, {"control", &H11}, {"alt", &H12}, {"shift", &H10},
        {"win", &H5B}, {"windows", &H5B}, {"meta", &H5B}, {"super", &H5B},
        {"enter", &HD}, {"return", &HD}, {"esc", &H1B}, {"escape", &H1B}, {"tab", &H9},
        {"space", &H20}, {"backspace", &H8}, {"bksp", &H8}, {"del", &H2E}, {"delete", &H2E},
        {"ins", &H2D}, {"insert", &H2D}, {"home", &H24}, {"end", &H23},
        {"pgup", &H21}, {"pageup", &H21}, {"pgdn", &H22}, {"pagedown", &H22},
        {"up", &H26}, {"down", &H28}, {"left", &H25}, {"right", &H27},
        {"prtsc", &H2C}, {"printscreen", &H2C}, {"capslock", &H14}, {"apps", &H5D}, {"menu", &H5D},
        {"plus", &HBB}, {"minus", &HBD}, {"comma", &HBC}, {"period", &HBE}, {"dot", &HBE},
        {"playpause", VK_MEDIA_PLAY_PAUSE}, {"next", VK_MEDIA_NEXT_TRACK}, {"prev", VK_MEDIA_PREV_TRACK},
        {"previous", VK_MEDIA_PREV_TRACK}, {"mute", VK_VOLUME_MUTE}, {"volup", VK_VOLUME_UP}, {"voldown", VK_VOLUME_DOWN}
    }

    Public Function TryKeyName(name As String, ByRef vk As UShort) As Boolean
        If String.IsNullOrEmpty(name) Then Return False
        If Names.TryGetValue(name, vk) Then Return True
        If name.Length = 1 Then
            Dim c = Char.ToUpperInvariant(name(0))
            If (c >= "A"c AndAlso c <= "Z"c) OrElse (c >= "0"c AndAlso c <= "9"c) Then
                vk = CUShort(AscW(c))
                Return True
            End If
        End If
        Dim f As Integer
        If name.Length >= 2 AndAlso (name(0) = "F"c OrElse name(0) = "f"c) AndAlso Integer.TryParse(name.Substring(1), f) AndAlso f >= 1 AndAlso f <= 24 Then
            vk = CUShort(&H70 + f - 1)
            Return True
        End If
        ' anything else WinForms has a name for: NumPad5, OemQuestion, BrowserBack...
        Dim k As Keys
        If [Enum].TryParse(name, True, k) AndAlso Not IsNumeric(name) Then
            Dim code = CInt(k) And CInt(Keys.KeyCode)
            If code > 0 AndAlso code < 255 Then
                vk = CUShort(code)
                Return True
            End If
        End If
        Return False
    End Function

    ' Keys that live on the "extended" part of the keyboard need a flag, or
    ' Windows mistakes the arrows for the number pad.
    Private Function IsExtended(vk As UShort) As Boolean
        Select Case vk
            Case &H21 To &H28, &H2C, &H2D, &H2E, &H5B, &H5C, &H5D, &H6F, &H90, &HA3, &HA5, &HA6 To &HB7
                Return True
        End Select
        Return False
    End Function

    Private Function KeyEvent(vk As UShort, up As Boolean) As INPUT
        Dim i As New INPUT With {.type = INPUT_KEYBOARD}
        i.u.ki.wVk = vk
        i.u.ki.wScan = CUShort(MapVirtualKey(vk, 0) And &HFFFFUI)
        i.u.ki.dwFlags = If(up, KEYEVENTF_KEYUP, 0UI) Or If(IsExtended(vk), KEYEVENTF_EXTENDEDKEY, 0UI)
        Return i
    End Function

    Private Function UnicodeEvent(ch As Char, up As Boolean) As INPUT
        Dim i As New INPUT With {.type = INPUT_KEYBOARD}
        i.u.ki.wVk = 0
        i.u.ki.wScan = CUShort(AscW(ch) And &HFFFF)
        i.u.ki.dwFlags = KEYEVENTF_UNICODE Or If(up, KEYEVENTF_KEYUP, 0UI)
        Return i
    End Function

    Private Sub Send(events As INPUT())
        If events.Length = 0 Then Return
        Dim sent = SendInput(CUInt(events.Length), events, Marshal.SizeOf(GetType(INPUT)))
        If sent <> CUInt(events.Length) Then Throw New Win32Exception(Marshal.GetLastWin32Error())
    End Sub

End Module
