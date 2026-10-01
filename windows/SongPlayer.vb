Imports System.Diagnostics
Imports System.Runtime.InteropServices
Imports System.Threading
Imports NAudio.Midi

' Plays a .mid file on the keyboard: the job aplaymidi does on Linux.
' A MIDI file counts time in "ticks", not seconds, and the tempo events
' inside it say how long a tick is. So the file is first turned into a
' list of (time in microseconds, message), then sent on a clock.
Public Class SongPlayer

    Public Event Finished(songName As String, wasStopped As Boolean)

    Private ReadOnly piano As PianoLink
    Private worker As Thread
    ' one flag per run, so a late Stop of the old song cannot be undone by the next Play
    Private NotInheritable Class RunFlag
        Public Stopped As Boolean
        Public Paused As Boolean
        Public Looping As Boolean
    End Class

    Private pausedAt As DateTime

    Public ReadOnly Property IsPaused As Boolean
        Get
            Dim f = current
            Return f IsNot Nothing AndAlso f.Paused AndAlso IsPlaying
        End Get
    End Property

    ' Pauses a song where it is, or goes on from there (the alarm is never paused). True when it changed.
    Public Function SetPaused(pause As Boolean) As Boolean
        Dim f = current
        If f Is Nothing OrElse f.Looping OrElse Not IsPlaying OrElse f.Paused = pause Then Return False
        If pause Then
            pausedAt = DateTime.Now
        Else
            roundStart = roundStart + (DateTime.Now - pausedAt)     ' the elapsed time stands still while paused
        End If
        f.Paused = pause
        Return True
    End Function
    Private current As RunFlag

    Public Property CurrentSong As String = ""

    ' For the progress bar on the screen: song length and when this round began
    Public ReadOnly Property Duration As TimeSpan
        Get
            Return _duration
        End Get
    End Property
    Private _duration As TimeSpan
    Private roundStart As DateTime

    Public ReadOnly Property Elapsed As TimeSpan
        Get
            Return If(Not IsPlaying, TimeSpan.Zero, If(IsPaused, pausedAt - roundStart, DateTime.Now - roundStart))
        End Get
    End Property

    ' Length of a MIDI file without playing it (for the "0:42" next to each song)
    Public Shared Function LengthOf(path As String) As TimeSpan
        Try
            Dim t = LoadTimeline(path)
            Return If(t.Count = 0, TimeSpan.Zero, TimeSpan.FromTicks(t.Last().Key * 10))
        Catch
            Return TimeSpan.Zero
        End Try
    End Function

    Public ReadOnly Property IsPlaying As Boolean
        Get
            Return worker IsNot Nothing AndAlso worker.IsAlive
        End Get
    End Property

    ' Windows' default timer only wakes every ~15 ms, which makes notes
    ' sound uneven; asking for 1 ms while playing fixes that.
    <DllImport("winmm.dll")>
    Private Shared Function timeBeginPeriod(ms As UInteger) As UInteger
    End Function
    <DllImport("winmm.dll")>
    Private Shared Function timeEndPeriod(ms As UInteger) As UInteger
    End Function

    Public Sub New(link As PianoLink)
        piano = link
    End Sub

    ' loopUntilStopped: the alarm plays the song again and again.
    ' computer: also (or only, with keyboard:=False) through the computer's piano sound, for a PC with
    ' no keyboard connected or with "Sound: Computer" in Settings
    Public Sub Play(path As String, loopUntilStopped As Boolean, Optional computer As IComputerSound = Nothing, Optional keyboard As Boolean = True)
        StopPlaying()
        Dim events = LoadTimeline(path)
        ' a file with no notes would loop forever doing nothing (the alarm would spin a core)
        If Not events.Any(Function(e) (e.Value And &HF0) = &H90 AndAlso ((e.Value >> 16) And &H7F) > 0) Then
            Throw New IO.InvalidDataException("no notes")
        End If
        CurrentSong = IO.Path.GetFileNameWithoutExtension(path)
        _duration = If(events.Count = 0, TimeSpan.Zero, TimeSpan.FromTicks(events.Last().Key * 10))
        roundStart = DateTime.Now
        Dim flag As New RunFlag() With {.Looping = loopUntilStopped}
        current = flag
        Dim name = CurrentSong
        worker = New Thread(Sub() Run(events, loopUntilStopped, name, flag, computer, keyboard)) With {.IsBackground = True}
        worker.Start()
    End Sub

    Public Sub StopPlaying()
        If current IsNot Nothing Then current.Stopped = True
        If worker IsNot Nothing AndAlso worker.IsAlive AndAlso Thread.CurrentThread IsNot worker Then
            worker.Join(1000)
        End If
    End Sub

    Private Sub Run(events As List(Of KeyValuePair(Of Long, Integer)), looping As Boolean, name As String, flag As RunFlag, computer As IComputerSound, keyboard As Boolean)
        timeBeginPeriod(1)
        ' the notes (and the pedal, as -1) this song holds down on the computer sound: only these are
        ' let go on pause and at the end, so notes played on the on-screen keyboard keep sounding
        Dim held As New HashSet(Of Integer)
        Try
            Do
                Dim clock = Stopwatch.StartNew()
                roundStart = DateTime.Now
                For Each ev In events
                    ' wait until this message is due (microseconds -> milliseconds)
                    Do While Not flag.Stopped
                        If flag.Paused Then
                            ' the clock stops and every note is let go until it goes on
                            If clock.IsRunning Then
                                clock.Stop()
                                If keyboard Then piano.Panic()
                                If computer IsNot Nothing Then
                                    ReleaseComputer(computer, held)
                                End If
                            End If
                            Thread.Sleep(20)
                            Continue Do
                        End If
                        If Not clock.IsRunning Then clock.Start()
                        Dim waitMs = ev.Key \ 1000 - clock.ElapsedMilliseconds
                        If waitMs <= 0 Then Exit Do
                        Thread.Sleep(CInt(Math.Min(waitMs, 20)))
                    Loop
                    If flag.Stopped Then Exit For
                    If keyboard Then piano.Send(ev.Value)
                    If computer IsNot Nothing Then ToComputer(computer, ev.Value, held)
                Next
            Loop While looping AndAlso Not flag.Stopped
        Finally
            If keyboard Then piano.Panic()
            If computer IsNot Nothing Then
                ReleaseComputer(computer, held)
            End If
            timeEndPeriod(1)
        End Try
        RaiseEvent Finished(name, flag.Stopped)
    End Sub

    ' A short MIDI message as the computer sound understands it: notes and the sustain pedal
    Private Shared Sub ToComputer(c As IComputerSound, msg As Integer, held As HashSet(Of Integer))
        Dim status = msg And &HF0, d1 = (msg >> 8) And &H7F, d2 = (msg >> 16) And &H7F
        Try
            If (msg And &HF) = 9 Then Return                       ' the drum channel has no piano sound
            If status = &H90 AndAlso d2 > 0 Then
                c.NoteOn(d1, d2) : held.Add(d1)
            ElseIf status = &H80 OrElse status = &H90 Then
                c.NoteOff(d1) : held.Remove(d1)
            ElseIf status = &HB0 AndAlso d1 = 64 Then
                c.Pedal(d2 >= 64)
                If d2 >= 64 Then held.Add(-1) Else held.Remove(-1)
            End If
        Catch
        End Try
    End Sub

    ' Lets go of what this song holds on the computer sound, and nothing else
    Private Shared Sub ReleaseComputer(c As IComputerSound, held As HashSet(Of Integer))
        Try
            If held.Remove(-1) Then c.Pedal(False)
            For Each n In held : c.NoteOff(n) : Next
            held.Clear()
        Catch
        End Try
    End Sub

    Private Shared Function LoadTimeline(path As String) As List(Of KeyValuePair(Of Long, Integer))
        Dim file As New MidiFile(path, False)
        Dim ppq = file.DeltaTicksPerQuarterNote

        ' all tracks merged into one list, in time order
        Dim all As New List(Of MidiEvent)
        For t = 0 To file.Tracks - 1
            all.AddRange(file.Events(t))
        Next
        all = all.OrderBy(Function(x) x.AbsoluteTime).ToList()

        Dim result As New List(Of KeyValuePair(Of Long, Integer))
        Dim tempo As Long = 500000          ' microseconds per beat until the file says otherwise (120 BPM)
        Dim lastTick As Long = 0
        Dim lastUs As Long = 0
        For Each ev In all
            Dim us = lastUs + (ev.AbsoluteTime - lastTick) * tempo \ ppq
            lastTick = ev.AbsoluteTime
            lastUs = us
            Dim tempoEvent = TryCast(ev, TempoEvent)
            If tempoEvent IsNot Nothing Then
                tempo = tempoEvent.MicrosecondsPerQuarterNote
                Continue For
            End If
            ' only channel messages go to the keyboard (notes, pedal, instrument...)
            Select Case ev.CommandCode
                Case MidiCommandCode.NoteOn, MidiCommandCode.NoteOff, MidiCommandCode.ControlChange,
                     MidiCommandCode.PatchChange, MidiCommandCode.PitchWheelChange
                    result.Add(New KeyValuePair(Of Long, Integer)(us, ev.GetAsShortMessage()))
            End Select
        Next
        Return result
    End Function

End Class
