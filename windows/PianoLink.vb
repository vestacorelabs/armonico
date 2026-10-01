Imports NAudio.Midi

' The connection to the keyboard: the same job aseqdump (keys in) and
' amidi/aplaymidi (sound out) do in the Linux bridge.
' Events arrive on a background thread; the form moves them to the UI thread.
Public Class PianoLink
    Implements IDisposable

    Public Event NoteOn(note As Integer, velocity As Integer)
    Public Event NoteOff(note As Integer)
    Public Event PedalChanged(isDown As Boolean)
    ' Every message except clock/active sensing, unchanged, for the lesson engine (LessonHost).
    Public Event RawMessage(status As Integer, data1 As Integer, data2 As Integer)

    Private midiIn As MidiIn
    Private midiOut As MidiOut
    Private ReadOnly outLock As New Object()

    Public Property InputName As String = ""
    Public Property OutputName As String = ""

    ' For StuckGuard: when anything at all last arrived (Active Sensing and clock included), whether
    ' this keyboard sends Active Sensing (FE, every 300 ms on many keyboards), and whether the last
    ' Connect failed because another program holds the port.
    Private lastAnyTicks As Long
    Public ReadOnly Property LastMessageAt As DateTime
        Get
            Return New DateTime(Threading.Interlocked.Read(lastAnyTicks), DateTimeKind.Utc)
        End Get
    End Property
    Public ReadOnly Property ActiveSensingSeen As Boolean
        Get
            Return _sensing
        End Get
    End Property
    Private _sensing As Boolean
    Public ReadOnly Property LastOpenBusy As Boolean
        Get
            Return _busy
        End Get
    End Property
    Private _busy As Boolean
    ' The last Connect opened the input but not the output (usually another program holds it):
    ' the keys work, and nothing is sent to the keyboard until the next Connect.
    Public ReadOnly Property OutputFailed As Boolean
        Get
            Return _outFailed
        End Get
    End Property
    Private _outFailed As Boolean

    ' Connected, and a keyboard that sends Active Sensing has sent nothing for this long.
    Public Function IsSilent(limit As TimeSpan) As Boolean
        Return IsConnected AndAlso _sensing AndAlso DateTime.UtcNow - LastMessageAt > limit
    End Function

    Public ReadOnly Property IsConnected As Boolean
        Get
            Return midiIn IsNot Nothing
        End Get
    End Property

    Public Shared Function InputNames() As List(Of String)
        Dim names As New List(Of String)
        For i = 0 To MidiIn.NumberOfDevices - 1
            names.Add(MidiIn.DeviceInfo(i).ProductName)
        Next
        Return names
    End Function

    Public Shared Function OutputNames() As List(Of String)
        Dim names As New List(Of String)
        For i = 0 To MidiOut.NumberOfDevices - 1
            names.Add(MidiOut.DeviceInfo(i).ProductName)
        Next
        Return names
    End Function

    ' Windows numbers the ports by position, and the position changes when
    ' devices are plugged in or out, so the port is always found by name.
    Public Function Connect(inName As String, outName As String) As Boolean
        Disconnect()
        lastOpen = Me
        Dim inIndex = InputNames().IndexOf(inName)
        _busy = False
        _outFailed = False
        _sensing = False
        Threading.Interlocked.Exchange(lastAnyTicks, DateTime.UtcNow.Ticks)
        If inIndex < 0 Then Return False
        Try
            midiIn = New MidiIn(inIndex)
            AddHandler midiIn.MessageReceived, AddressOf OnMessage
            midiIn.Start()
            Dim outIndex = OutputNames().IndexOf(outName)
            If outIndex >= 0 Then
                ' a busy output does not cost the keys: the input stays open without it
                Try
                    Dim opened = New MidiOut(outIndex)
                    SyncLock outLock
                        midiOut = opened
                    End SyncLock
                Catch ex As NAudio.MmException
                    _outFailed = True
                End Try
            End If
            InputName = inName
            OutputName = outName
            Return True
        Catch ex As NAudio.MmException
            _busy = (ex.Result = NAudio.MmResult.AlreadyAllocated)
            Disconnect()   ' usually: another program holds the port
            Return False
        Catch
            Disconnect()
            Return False
        End Try
    End Function

    Public Sub Disconnect()
        If midiIn IsNot Nothing Then
            Try
                midiIn.Stop()
                midiIn.Dispose()
            Catch
            End Try
            midiIn = Nothing
        End If
        SyncLock outLock
            If midiOut IsNot Nothing Then
                Try
                    midiOut.Dispose()
                Catch
                End Try
                midiOut = Nothing
            End If
        End SyncLock
    End Sub

    ' The watchdog question: is the keyboard still in the device list?
    Public Function StillPresent() As Boolean
        Return InputNames().Contains(InputName)
    End Function

    ' One packed short message (status, data1, data2) to the keyboard.
    Public Sub Send(message As Integer)
        SyncLock outLock
            If midiOut Is Nothing Then Return
            Try
                midiOut.Send(message)
            Catch
            End Try
        End SyncLock
    End Sub

    ' A long message (SysEx, F0 ... F7), e.g. the master volume the lesson screen sets.
    Public Sub SendBytes(data As Byte())
        SyncLock outLock
            If midiOut Is Nothing Then Return
            Try
                midiOut.SendBuffer(data)
            Catch
            End Try
        End SyncLock
    End Sub

    ' The open keyboard, for PanicAll (one keyboard per Armonico)
    Private Shared lastOpen As PianoLink

    ' From CrashGuard before Armonico ends: no note may keep sounding on the keyboard
    Public Shared Sub PanicAll()
        Try
            lastOpen?.Panic()
        Catch
        End Try
    End Sub

    ' Silence everything: sustain off and all notes off on all 16 channels.
    Public Sub Panic()
        ' a short message is packed as status + (data1 << 8) + (data2 << 16);
        ' status B0..BF is "control change" on channels 1..16
        For ch = 0 To 15
            Send((&HB0 Or ch) Or (64 << 8))    ' controller 64 (sustain pedal) = 0
            Send((&HB0 Or ch) Or (123 << 8))   ' controller 123 = all notes off
        Next
    End Sub

    Private Sub OnMessage(sender As Object, e As MidiInMessageEventArgs)
        Dim raw = e.RawMessage
        Dim status = raw And &HFF
        Dim data1 = (raw >> 8) And &HFF
        Dim data2 = (raw >> 16) And &HFF

        Threading.Interlocked.Exchange(lastAnyTicks, DateTime.UtcNow.Ticks)
        If status = &HFE Then _sensing = True
        ' Clock (F8) and Active Sensing (FE) arrive nonstop and mean nothing here
        If status >= &HF0 Then Return
        RaiseEvent RawMessage(status, data1, data2)

        Select Case status And &HF0
            Case &H90
                ' a Note On with velocity 0 is how many keyboards say Note Off
                If data2 > 0 Then RaiseEvent NoteOn(data1, data2) Else RaiseEvent NoteOff(data1)
            Case &H80
                RaiseEvent NoteOff(data1)
            Case &HB0
                If data1 = 64 Then RaiseEvent PedalChanged(data2 >= 64)
        End Select
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        Disconnect()
    End Sub

End Class
