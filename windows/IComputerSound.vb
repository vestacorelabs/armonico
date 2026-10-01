' The computer's own piano sound, used when the on-screen keyboard plays
' through the PC speakers instead of (or as well as) the real keyboard.
Public Interface IComputerSound
    Sub NoteOn(note As Integer, velocity As Integer)
    Sub NoteOff(note As Integer)
    Sub Pedal(down As Boolean)
    Property Volume As Double
End Interface
