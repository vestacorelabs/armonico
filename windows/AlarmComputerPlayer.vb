Imports System.Diagnostics
Imports System.Threading
Imports NAudio.Midi

' The alarm's backup: when the keyboard is not back after the computer wakes
' up, the alarm song plays through the computer's own piano sound instead of
' staying silent. Same idea as SongPlayer (a MIDI file turned into a timeline),
' but notes and the pedal go to IComputerSound, again and again until stopped.
Public Class AlarmComputerPlayer

    Public Event Finished(songName As String)

    Private ReadOnly sound As IComputerSound
    Private worker As Thread
    Private stopRequested As Boolean
    Private target As Double = 1.0
    Private Const RampSeconds As Double = 60
    Private Const StartLevel As Double = 0.15
    Public Property CurrentSong As String = ""

    Public Sub New(target As IComputerSound)
        sound = target
    End Sub

    Public ReadOnly Property IsPlaying As Boolean
        Get
            Return worker IsNot Nothing AndAlso worker.IsAlive
        End Get
    End Property

    ' targetVolume: the computer sound's volume; the alarm starts at 15 % of it
    ' and rises to it over the first minute, so it wakes without a jolt
    Public Sub Play(path As String, targetVolume As Double)
        StopPlaying()
        target = targetVolume
        Dim events = Timeline(path)
        If Not events.Any(Function(e) e.Kind = 0) Then Throw New IO.InvalidDataException("no notes")
        Start(events, IO.Path.GetFileNameWithoutExtension(path))
    End Sub

    ' No song to ring with (none in the folder, or none chosen): a short four-note call, again and again
    Public Sub PlayBuiltIn(targetVolume As Double, title As String)
        StopPlaying()
        target = targetVolume
        Dim events As New List(Of (Us As Long, Kind As Integer, Note As Integer, Value As Integer))
        Dim t As Long = 0
        For Each n In {72, 76, 79, 84}
            events.Add((t, 0, n, 100)) : events.Add((t + 220000, 1, n, 0)) : t += 250000
        Next
        events.Add((t + 1500000, 1, 84, 0))   ' a rest before the next round
        Start(events, title)
    End Sub

    Private Sub Start(events As List(Of (Us As Long, Kind As Integer, Note As Integer, Value As Integer)), title As String)
        CurrentSong = title
        stopRequested = False
        Dim name = CurrentSong
        worker = New Thread(Sub() Run(events, name)) With {.IsBackground = True}
        worker.Start()
    End Sub

    Public Sub StopPlaying()
        stopRequested = True
        If worker IsNot Nothing AndAlso worker.IsAlive AndAlso Thread.CurrentThread IsNot worker Then worker.Join(1000)
    End Sub

    Private Sub Run(events As List(Of (Us As Long, Kind As Integer, Note As Integer, Value As Integer)), name As String)
        Dim ramp = Stopwatch.StartNew()
        Dim lastSet As Double = -1
        Dim held As New HashSet(Of Integer)       ' only the alarm's own notes are let go at the end
        Dim pedalDown = False
        Try
            If events.Count = 0 Then Return
            Do
                Dim clock = Stopwatch.StartNew()
                For Each ev In events
                    Do While Not stopRequested
                        Dim waitMs = ev.Us \ 1000 - clock.ElapsedMilliseconds
                        If waitMs <= 0 Then Exit Do
                        Thread.Sleep(CInt(Math.Min(waitMs, 20)))
                    Loop
                    If stopRequested Then Exit For
                    Dim level = target * Math.Min(1.0, StartLevel + (1 - StartLevel) * ramp.Elapsed.TotalSeconds / RampSeconds)
                    If Math.Abs(level - lastSet) > 0.005 Then
                        sound.Volume = level
                        lastSet = level
                    End If
                    Select Case ev.Kind
                        Case 0 : sound.NoteOn(ev.Note, ev.Value) : held.Add(ev.Note)
                        Case 1 : sound.NoteOff(ev.Note) : held.Remove(ev.Note)
                        Case 2 : sound.Pedal(ev.Value >= 64) : pedalDown = ev.Value >= 64
                    End Select
                Next
            Loop While Not stopRequested
        Catch
        Finally
            Try
                sound.Volume = target         ' back to the normal volume for the screen keys
                If pedalDown Then sound.Pedal(False)
                For Each n In held : sound.NoteOff(n) : Next
            Catch
            End Try
        End Try
        RaiseEvent Finished(name)
    End Sub

    ' kind: 0 note on, 1 note off, 2 sustain pedal
    Private Shared Function Timeline(path As String) As List(Of (Us As Long, Kind As Integer, Note As Integer, Value As Integer))
        Dim result As New List(Of (Us As Long, Kind As Integer, Note As Integer, Value As Integer))
        Dim file As New MidiFile(path, False)
        Dim ppq = file.DeltaTicksPerQuarterNote
        Dim all As New List(Of MidiEvent)
        For t = 0 To file.Tracks - 1
            all.AddRange(file.Events(t))
        Next
        all = all.OrderBy(Function(x) x.AbsoluteTime).ToList()
        Dim tempo As Long = 500000, lastTick As Long = 0, lastUs As Long = 0
        For Each ev In all
            Dim us = lastUs + (ev.AbsoluteTime - lastTick) * tempo \ ppq
            lastTick = ev.AbsoluteTime
            lastUs = us
            Dim te = TryCast(ev, TempoEvent)
            If te IsNot Nothing Then
                tempo = te.MicrosecondsPerQuarterNote
                Continue For
            End If
            Dim noteOn = TryCast(ev, NoteOnEvent)
            If noteOn IsNot Nothing AndAlso ev.CommandCode = MidiCommandCode.NoteOn AndAlso noteOn.Velocity > 0 Then
                result.Add((us, 0, noteOn.NoteNumber, noteOn.Velocity))
            ElseIf ev.CommandCode = MidiCommandCode.NoteOff OrElse (noteOn IsNot Nothing AndAlso noteOn.Velocity = 0) Then
                result.Add((us, 1, CType(ev, NoteEvent).NoteNumber, 0))
            Else
                Dim cc = TryCast(ev, ControlChangeEvent)
                If cc IsNot Nothing AndAlso cc.Controller = MidiController.Sustain Then result.Add((us, 2, 0, cc.ControllerValue))
            End If
        Next
        Return result
    End Function

End Class
