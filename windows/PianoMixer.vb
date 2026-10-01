Imports System.Collections.Concurrent
Imports System.Threading
Imports NAudio.Wave

' The sound engine behind "Computer sound": it turns NoteOn / NoteOff / Pedal into audio.
' It knows nothing about speakers or Windows; ComputerPiano.vb gives it a device to play on.
' Keeping it apart means it can also be tested on its own, by rendering into a WAV file.
'
' It copies the lesson screen (piano_game.py, the "Grand piano" voice) so both feel the same:
'   - 30 recorded notes (Salamander Grand Piano), every third key from A0 to C8.
'   - A key with no recording of its own plays the nearest recording, sped up or slowed down
'     by one key at most (2^(1/12), about 6%), exactly like playbackRate in the browser.
'   - Loudness = velocity / 127 x 1.1, the same straight line as "vel * 1.1" on the screen.
'   - Letting go fades the note out over 0.3 seconds, down to 1/10000 of its loudness.
'   - The pedal keeps let-go notes ringing; when it comes up they fade out.
'   - Striking a key that still sounds fades the old one out first, as the damper would.
'   - A held key is let go anyway after 8 seconds, a quick tap after 0.7 seconds,
'     unless the pedal is down (the same safety clocks as the screen).
'   - A gentle compressor at the end (threshold -12 dB, ratio 4) so a big chord never clips,
'     the same settings as the screen's DynamicsCompressor.
'
' Two threads touch this class:
'   - the UI thread, when a key is clicked or typed (NoteOn, NoteOff, Pedal, Volume);
'   - the audio thread, which Windows wakes every few milliseconds to ask for the next slice
'     of sound (Read). If Read is ever late, the speakers click.
' So the UI thread never changes the voices itself. It drops a small message into a queue
' (ConcurrentQueue, built for exactly this: one side adds, the other takes, no lock), and the
' audio thread reads the queue at the start of every slice. Nothing on the audio thread waits
' for a lock or creates new objects, because both can stall it for longer than a slice lasts.
Public Class PianoMixer
    Inherits SampleProviderBase

    ' The recorded notes: MIDI numbers 21 (A0), 24 (C1), 27 (D#1) ... 108 (C8)
    Public Const FirstSampleNote As Integer = 21
    Public Const LastSampleNote As Integer = 108
    Public Const SampleSpacing As Integer = 3
    Public Const SampleCount As Integer = (LastSampleNote - FirstSampleNote) \ SampleSpacing + 1   ' 30

    ' The screen plays its own keys at 0.8 of full loudness; 102 is the same on the MIDI scale
    Public Const DefaultVelocity As Integer = 102

    ' Up to 48 notes ring at once. A 49th makes the oldest one fade out quickly (10 ms) to make
    ' room. 16 spare places let those quick fades finish while new notes keep coming.
    Public Const Polyphony As Integer = 48
    Private Const Slots As Integer = Polyphony + 16

    Private Const ReleaseSeconds As Double = 0.3      ' fade after letting go (screen: 0.3)
    Private Const ReleaseFloor As Double = 0.0001     ' the fade ends at this loudness (screen: 0.0001)
    Private Const ReleaseTail As Double = 0.35        ' the note is dropped after this long (screen: +0.05)
    Private Const StealSeconds As Double = 0.01       ' quick fade for a note pushed out by a new one
    Private Const HeldLimitSeconds As Double = 8      ' a held key with no release is let go after this
    Private Const TapSeconds As Double = 0.7          ' a tap (no release will come) is let go after this

    ' Commands from the UI thread. A Structure, so putting one in the queue copies a few numbers
    ' instead of creating an object the garbage collector would have to clean up later.
    Private Enum Cmd As Byte
        NoteOn
        NoteOff
        Pedal
        AllOff
    End Enum
    Private Structure Command
        Public Kind As Cmd
        Public Note As Integer
        Public Velocity As Integer
        Public Held As Boolean
    End Structure
    Private ReadOnly queue As New ConcurrentQueue(Of Command)

    ' One ringing note. All 64 are made once, at the start, and reused forever.
    Private NotInheritable Class Voice
        Public Active As Boolean
        Public Note As Integer
        Public Sample As PianoSample
        Public Position As Double          ' where in the recording we are, in frames (with a fraction)
        Public StepSize As Double          ' how far to move per output frame: pitch change x rate change
        Public Gain As Single              ' velocity loudness
        Public Env As Single               ' 1 while held, falls during the fade
        Public Releasing As Boolean
        Public ReleaseMul As Single        ' Env is multiplied by this every frame of the fade
        Public ReleaseLeft As Integer      ' frames until the fade is over
        Public Held As Boolean             ' a release will come (a key on the screen or the computer)
        Public KeyDown As Boolean          ' the release has not come yet
        Public Sustained As Boolean        ' released while the pedal was down: rings until pedal up
        Public ClockLeft As Integer        ' frames until the safety clock lets it go (8 s / 0.7 s)
        Public Order As Long               ' when it started, to find the oldest
    End Class
    Private ReadOnly voices(Slots - 1) As Voice
    Private orderCounter As Long
    Private pedalDown As Boolean           ' only the audio thread reads or writes this

    ' The recordings, swapped in whole when loading finishes. Reading or writing a reference to an
    ' array is a single step for the processor, so the audio thread sees either the old set or the
    ' new one, never half of each.
    Private bank As PianoSample()

    ' Master volume 0..1. The UI writes the target; the audio thread glides to it over one slice,
    ' because a sudden jump in loudness is heard as a click.
    Private targetVolume As Single = 1.0F
    Private currentVolume As Single = 1.0F

    ' Compressor state (see Compress below)
    Private ReadOnly attackCoef As Single
    Private ReadOnly releaseCoef As Single
    Private ReadOnly makeupDb As Single
    Private compEnvDb As Single
    Private limGain As Single = 1.0F
    Private ReadOnly limRecover As Single
    Private Const LimitCeiling As Single = 0.9F
    Private Const CompThresholdDb As Single = -12.0F
    Private Const CompKneeDb As Single = 30.0F
    Private Const CompRatio As Single = 4.0F

    Private ReadOnly outRate As Integer

    ' sampleRate: the rate the speakers run at (48000 on most PCs). The recordings are 44100;
    ' each voice is stretched to the device rate as part of its pitch change, so no second
    ' resampler (and no extra delay) is needed after the mixer.
    Public Sub New(sampleRate As Integer)
        SetWaveFormat(sampleRate, 2)       ' 32-bit float, stereo
        outRate = sampleRate
        For i = 0 To Slots - 1
            voices(i) = New Voice()
        Next
        ' The screen's compressor: 3 ms attack, 250 ms release (the browser's defaults)
        attackCoef = CSng(Math.Exp(-1.0 / (0.003 * sampleRate)))
        releaseCoef = CSng(Math.Exp(-1.0 / (0.25 * sampleRate)))
        limRecover = CSng(Math.Exp(-1.0 / (0.1 * sampleRate)))
        ' The browser adds back some loudness after compressing ("makeup gain"):
        ' 0.6 x how much a full-scale signal is turned down. Copied so quiet notes match too.
        makeupDb = -0.6F * StaticReductionDb(0.0F)
    End Sub

    ' ---------- called from the UI thread ----------

    Public Sub SetSamples(samples As PianoSample())
        Volatile.Write(bank, samples)
    End Sub

    Public Property Volume As Single
        Get
            Return Volatile.Read(targetVolume)
        End Get
        Set(value As Single)
            If Single.IsNaN(value) Then value = 0
            Volatile.Write(targetVolume, Math.Clamp(value, 0.0F, 1.0F))
        End Set
    End Property

    ' held = True: a release will come (NoteOff). False: a tap that is let go after 0.7 s.
    Public Sub NoteOn(note As Integer, velocity As Integer, held As Boolean)
        If note < 0 OrElse note > 127 Then Return
        If velocity <= 0 Then NoteOff(note) : Return      ' MIDI habit: velocity 0 means release
        queue.Enqueue(New Command With {.Kind = Cmd.NoteOn, .Note = note, .Velocity = Math.Min(velocity, 127), .Held = held})
    End Sub

    Public Sub NoteOff(note As Integer)
        If note < 0 OrElse note > 127 Then Return
        queue.Enqueue(New Command With {.Kind = Cmd.NoteOff, .Note = note})
    End Sub

    Public Sub Pedal(down As Boolean)
        queue.Enqueue(New Command With {.Kind = Cmd.Pedal, .Held = down})
    End Sub

    ' Every note fades out (0.3 s) and the pedal comes up. For Stop and for switching off the sound.
    Public Sub AllNotesOff()
        queue.Enqueue(New Command With {.Kind = Cmd.AllOff})
    End Sub

    ' How many notes are sounding right now (for a debug line or a test; a rough count, read
    ' while the audio thread may be changing it)
    Public ReadOnly Property ActiveVoices As Integer
        Get
            Dim n = 0
            For i = 0 To Slots - 1
                If voices(i).Active Then n += 1
            Next
            Return n
        End Get
    End Property

    ' Which recording plays a key, and how much it is shifted (in keys, -1..+1 inside the range)
    Public Shared Function NearestSampleNote(note As Integer) As Integer
        Dim idx = CInt(Math.Round((note - FirstSampleNote) / CDbl(SampleSpacing), MidpointRounding.AwayFromZero))
        Return FirstSampleNote + Math.Clamp(idx, 0, SampleCount - 1) * SampleSpacing
    End Function

    ' ---------- the audio thread ----------

    ' Windows calls this every few milliseconds: fill "count" numbers (left, right, left, ...)
    Public Overrides Function Read(buffer As Single(), offset As Integer, count As Integer) As Integer
        Dim frames = count \ 2
        Array.Clear(buffer, offset, count)

        ' 1. what the UI asked for since the last slice
        Dim c As Command
        While queue.TryDequeue(c)
            Apply(c)
        End While

        ' 2. every ringing note adds itself into the buffer
        For i = 0 To Slots - 1
            Dim v = voices(i)
            If v.Active Then Render(v, buffer, offset, frames)
        Next

        ' 3. volume, compressor and a last safety net against clipping
        Dim target = Volatile.Read(targetVolume)
        Dim volStep = (target - currentVolume) / Math.Max(1, frames)
        Dim vol = currentVolume
        For f = 0 To frames - 1
            vol += volStep
            Dim k = offset + f * 2
            Dim l = buffer(k) * vol
            Dim r = buffer(k + 1) * vol
            Dim g = Compress(Math.Max(Math.Abs(l), Math.Abs(r)))
            l *= g : r *= g
            g = Limit(Math.Max(Math.Abs(l), Math.Abs(r)))
            buffer(k) = SoftClip(l * g)
            buffer(k + 1) = SoftClip(r * g)
        Next
        currentVolume = target

        ' 4. the safety clocks (8 s held, 0.7 s tap), counted once per slice
        For i = 0 To Slots - 1
            Dim v = voices(i)
            If v.Active AndAlso v.KeyDown AndAlso Not v.Releasing Then
                v.ClockLeft -= frames
                If v.ClockLeft <= 0 Then KeyUp(v)
            End If
        Next

        ' Always the full count: returning less would tell the player the sound has ended
        Return count
    End Function

    Private Sub Apply(c As Command)
        Select Case c.Kind
            Case Cmd.NoteOn
                StartNote(c.Note, c.Velocity, c.Held)
            Case Cmd.NoteOff
                For i = 0 To Slots - 1
                    Dim v = voices(i)
                    If v.Active AndAlso v.Note = c.Note AndAlso v.KeyDown AndAlso Not v.Releasing Then KeyUp(v)
                Next
            Case Cmd.Pedal
                If c.Held = pedalDown Then Return
                pedalDown = c.Held
                If Not pedalDown Then
                    ' pedal up: notes kept by the pedal, and taps, fade out (as on the screen)
                    For i = 0 To Slots - 1
                        Dim v = voices(i)
                        If v.Active AndAlso Not v.Releasing AndAlso (v.Sustained OrElse Not v.Held) Then StartRelease(v, ReleaseSeconds, ReleaseTail)
                    Next
                End If
            Case Cmd.AllOff
                pedalDown = False
                For i = 0 To Slots - 1
                    Dim v = voices(i)
                    If v.Active AndAlso Not v.Releasing Then StartRelease(v, ReleaseSeconds, ReleaseTail)
                Next
        End Select
    End Sub

    ' The release of a key (or its safety clock): fade, or keep ringing if the pedal is down
    Private Sub KeyUp(v As Voice)
        v.KeyDown = False
        If pedalDown Then
            v.Sustained = True
        Else
            StartRelease(v, ReleaseSeconds, ReleaseTail)
        End If
    End Sub

    Private Sub StartNote(note As Integer, velocity As Integer, held As Boolean)
        Dim samples = Volatile.Read(bank)
        If samples Is Nothing Then Return                       ' still loading: silent, as the screen
        Dim root = NearestSampleNote(note)
        Dim s = samples((root - FirstSampleNote) \ SampleSpacing)
        If s Is Nothing OrElse s.Frames < 4 Then Return

        ' struck again while still sounding: the old one fades, as the damper would
        Dim active = 0
        For i = 0 To Slots - 1
            Dim o = voices(i)
            If Not o.Active Then Continue For
            If o.Note = note AndAlso Not o.Releasing Then StartRelease(o, ReleaseSeconds, ReleaseTail)
            active += 1
        Next

        ' too many notes: the oldest one that is not already on its way out fades quickly
        If active >= Polyphony Then
            Dim oldest As Voice = Nothing
            For i = 0 To Slots - 1
                Dim o = voices(i)
                If o.Active AndAlso Not (o.Releasing AndAlso o.ReleaseLeft <= StealSeconds * outRate) Then
                    If oldest Is Nothing OrElse o.Order < oldest.Order Then oldest = o
                End If
            Next
            If oldest IsNot Nothing Then StartRelease(oldest, StealSeconds, StealSeconds)
        End If

        ' a free place, or (very rarely, all 64 busy) the oldest place outright
        Dim v As Voice = Nothing
        For i = 0 To Slots - 1
            If Not voices(i).Active Then v = voices(i) : Exit For
        Next
        If v Is Nothing Then
            v = voices(0)
            For i = 1 To Slots - 1
                If voices(i).Order < v.Order Then v = voices(i)
            Next
        End If

        orderCounter += 1
        v.Active = True
        v.Note = note
        v.Sample = s
        v.Position = 0
        ' One key up = 2^(1/12) faster. Times 44100/48000 so the recording keeps its pitch at the device rate.
        v.StepSize = Math.Pow(2.0, (note - root) / 12.0) * s.SampleRate / outRate
        v.Gain = CSng(velocity / 127.0 * 1.1)
        v.Env = 1.0F
        v.Releasing = False
        v.Held = held
        v.KeyDown = True
        v.Sustained = False
        v.ClockLeft = CInt(If(held, HeldLimitSeconds, TapSeconds) * outRate)
        v.Order = orderCounter
    End Sub

    ' An exponential fade, like exponentialRampToValueAtTime on the screen: the same share of
    ' loudness is lost every millisecond, which the ear hears as an even fade.
    Private Sub StartRelease(v As Voice, seconds As Double, dropAfter As Double)
        Dim fromLevel = Math.Max(v.Gain * v.Env, ReleaseFloor)
        v.ReleaseMul = CSng(Math.Pow(ReleaseFloor / fromLevel, 1.0 / Math.Max(1.0, seconds * outRate)))
        v.ReleaseLeft = CInt(Math.Max(1.0, dropAfter * outRate))
        v.Releasing = True
        v.KeyDown = False
    End Sub

    ' Reads the recording at a fractional position. Between two stored points the value is
    ' guessed from four neighbours (a "Hermite" curve). Plain straight-line guessing would dull
    ' the high notes a little and add a faint hiss when the pitch is shifted.
    Private Sub Render(v As Voice, buffer As Single(), offset As Integer, frames As Integer)
        Dim s = v.Sample
        Dim data = s.Data
        Dim last = s.Frames - 1
        Dim pos = v.Position
        Dim stepSize = v.StepSize
        Dim gain = v.Gain
        Dim env = v.Env
        Const Scale As Single = 1.0F / 32768.0F

        For f = 0 To frames - 1
            Dim i = CInt(Math.Floor(pos))
            If i >= last Then v.Active = False : Exit For
            If v.Releasing Then
                env *= v.ReleaseMul
                v.ReleaseLeft -= 1
                If v.ReleaseLeft <= 0 Then v.Active = False : Exit For
            End If
            Dim t = CSng(pos - i)
            Dim i0 = If(i > 0, i - 1, 0)
            Dim i2 = i + 1
            Dim i3 = If(i + 2 <= last, i + 2, last)
            Dim g = gain * env * Scale
            Dim k = offset + f * 2
            buffer(k) += Hermite(data(i0 * 2), data(i * 2), data(i2 * 2), data(i3 * 2), t) * g
            buffer(k + 1) += Hermite(data(i0 * 2 + 1), data(i * 2 + 1), data(i2 * 2 + 1), data(i3 * 2 + 1), t) * g
            pos += stepSize
        Next
        v.Position = pos
        v.Env = env
    End Sub

    Private Shared Function Hermite(ym1 As Short, y0 As Short, y1 As Short, y2 As Short, t As Single) As Single
        Dim c1 = 0.5F * (CSng(y1) - ym1)
        Dim c2 = ym1 - 2.5F * y0 + 2.0F * y1 - 0.5F * y2
        Dim c3 = 0.5F * (CSng(y2) - ym1) + 1.5F * (CSng(y0) - y1)
        Return ((c3 * t + c2) * t + c1) * t + y0
    End Function

    ' How much the compressor turns a level down, before smoothing (both in dB).
    ' Below -12 dB nothing; from -12 to +18 dB it bends gradually ("soft knee", like the browser's
    ' 30 dB knee); above that 4 dB in become 1 dB out.
    Private Shared Function StaticReductionDb(xDb As Single) As Single
        Dim over = xDb - CompThresholdDb
        If over <= 0 Then Return 0
        If over < CompKneeDb Then Return (1.0F / CompRatio - 1.0F) * over * over / (2.0F * CompKneeDb)
        Dim kneeTop = (1.0F / CompRatio - 1.0F) * CompKneeDb / 2.0F
        Return kneeTop + (1.0F / CompRatio - 1.0F) * (over - CompKneeDb)
    End Function

    ' Returns the gain for this frame. The reduction follows the music quickly when it gets louder
    ' (3 ms) and slowly when it gets quieter (250 ms), so it does not pump on every note.
    Private Function Compress(peak As Single) As Single
        Dim xDb = If(peak > 0.00001F, 20.0F * CSng(Math.Log10(peak)), -100.0F)
        Dim want = StaticReductionDb(xDb)
        Dim coef = If(want < compEnvDb, attackCoef, releaseCoef)
        compEnvDb = want + coef * (compEnvDb - want)
        Return CSng(Math.Pow(10.0, (compEnvDb + makeupDb) / 20.0))
    End Function

    ' The compressor needs 3 ms to react, and with ten loud fingers at once it is not strong enough
    ' anyway (the browser simply clips there). This "limiter" is the hard ceiling: the moment a frame
    ' would pass 0.9 the gain drops just enough, then recovers over about 100 ms. Turning everything
    ' down for a moment is heard far less than a wave cut flat at the top.
    Private Function Limit(peak As Single) As Single
        limGain = 1.0F - (1.0F - limGain) * limRecover
        If peak * limGain > LimitCeiling Then limGain = LimitCeiling / peak
        Return limGain
    End Function

    ' The last net: above 0.9 the wave is bent smoothly so it can never pass 1.0 (the speakers'
    ' limit, where sound gets torn). With the limiter in front, normal playing never gets here.
    Private Shared Function SoftClip(x As Single) As Single
        Dim a = Math.Abs(x)
        If a <= 0.9F Then Return x
        If Single.IsNaN(x) Then Return 0
        Dim y = 0.9F + 0.1F * CSng(Math.Tanh((a - 0.9F) / 0.1F))
        Return If(x < 0, -y, y)
    End Function

End Class

' One recorded note, kept in memory as 16-bit stereo (left, right, left, ...).
' 16-bit instead of 32-bit float halves the memory (about 70 MB instead of 140 MB for all 30)
' and sounds the same: the recordings came from MP3 and hold nothing finer than 16 bits.
Public NotInheritable Class PianoSample
    Public ReadOnly Property RootNote As Integer
    Public ReadOnly Property SampleRate As Integer
    Public ReadOnly Property Data As Short()
    Public ReadOnly Property Frames As Integer

    Public Sub New(rootNote As Integer, sampleRate As Integer, stereoData As Short())
        Me.RootNote = rootNote
        Me.SampleRate = sampleRate
        Me.Data = stereoData
        Me.Frames = stereoData.Length \ 2
    End Sub

    ' From decoded audio (any channel count). The silent end of the file (below -60 dB of the
    ' note's loudest point) is cut off to save memory, with a 50 ms fade so the cut is not heard.
    ' The start is kept as it is: the screen plays the files from their first sample too.
    Public Shared Function FromInterleaved(rootNote As Integer, sampleRate As Integer, channels As Integer, samples As Single(), count As Integer) As PianoSample
        If channels < 1 Then Throw New ArgumentException("channels")
        Dim frames = count \ channels
        Dim peak = 0.0F
        For i = 0 To frames * channels - 1
            peak = Math.Max(peak, Math.Abs(samples(i)))
        Next
        Dim floor = peak * 0.001F       ' -60 dB
        Dim used = frames
        While used > 0
            Dim f = used - 1
            Dim loud = False
            For ch = 0 To channels - 1
                If Math.Abs(samples(f * channels + ch)) > floor Then loud = True
            Next
            If loud Then Exit While
            used -= 1
        End While

        Dim fade = Math.Min(used, sampleRate \ 20)
        Dim data(used * 2 - 1) As Short
        For f = 0 To used - 1
            Dim l = samples(f * channels)
            Dim r = If(channels > 1, samples(f * channels + 1), l)
            Dim g = If(f >= used - fade, CSng(used - f) / fade, 1.0F)
            data(f * 2) = ToShort(l * g)
            data(f * 2 + 1) = ToShort(r * g)
        Next
        Return New PianoSample(rootNote, sampleRate, data)
    End Function

    Private Shared Function ToShort(x As Single) As Short
        Return CShort(Math.Clamp(Math.Round(x * 32767.0F), -32768.0F, 32767.0F))
    End Function
End Class
