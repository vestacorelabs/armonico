' Connects the window's IComputerSound to ComputerPiano (the Salamander sampler).
' The samples are decoded in the background when Armonico starts, so the
' first note from the screen already has sound.
Public Class ComputerSoundAdapter
    Implements IComputerSound, IDisposable

    Private ReadOnly piano As New ComputerPiano()

    Public Sub New()
        Try
            piano.Start()
        Catch
        End Try
    End Sub

    Public Sub NoteOn(note As Integer, velocity As Integer) Implements IComputerSound.NoteOn
        If Not piano.IsRunning Then piano.Start()
        piano.NoteOn(note, velocity)
    End Sub

    Public Sub NoteOff(note As Integer) Implements IComputerSound.NoteOff
        piano.NoteOff(note)
    End Sub

    Public Sub Pedal(down As Boolean) Implements IComputerSound.Pedal
        piano.Pedal(down)
    End Sub

    Public Property Volume As Double Implements IComputerSound.Volume
        Get
            Return piano.Volume
        End Get
        Set(value As Double)
            piano.Volume = CSng(value)
        End Set
    End Property

    Public Sub Dispose() Implements IDisposable.Dispose
        piano.Dispose()
    End Sub

End Class
