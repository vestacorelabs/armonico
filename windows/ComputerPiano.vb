Imports System.IO
Imports System.Reflection
Imports System.Threading
Imports NAudio.CoreAudioApi
Imports NAudio.Wave

' "Computer sound": the on-screen keyboard plays a grand piano through the PC's own speakers,
' like the "Computer sound" option of the lesson screen. The sound itself is made by PianoMixer;
' this class loads the recordings and connects the mixer to the speakers.
'
' Where the recordings come from: the 30 MP3 files of the lesson screen (Salamander Grand Piano,
' CC BY 3.0, see Assets\piano\SOURCE.md) are stored inside Armonico.exe, so the app stays one
' file. Together they are 2 MB. Unpacked into raw sound they would be 70 MB, too big to carry in
' the EXE (even squeezed, raw sound only shrinks to about 40 MB), so they are unpacked once, in
' memory, when the sound is first switched on.
'
' Unpacking MP3 needs a decoder. Windows has two built in, and both are tried:
'   1. ACM, the old Windows sound-codec system. Present on every Windows since the 90s, and also
'      in Wine, which is why it goes first.
'   2. Media Foundation, the newer one. Present on normal Windows editions; the "N" editions sold
'      in Europe lack it until the free Media Feature Pack is installed.
' If neither works, IsReady stays False and LoadError says why; the rest of the app is unaffected.
'
' How quickly a click is heard ("latency") depends mostly on how much sound waits in line before
' the speakers. WASAPI in shared mode with 25 ms is the lowest that stays smooth on ordinary PCs
' while other apps keep playing; the even shorter "low latency" mode (about 10 ms) is left off on
' purpose, because then a short pause of the .NET garbage collector is enough to cause a click.
' The audio thread gets "Pro Audio" priority from Windows (MMCSS), so a busy UI cannot starve it.
' If WASAPI cannot open, the older WaveOut is used (about 50 ms).
Public Class ComputerPiano
    Implements IDisposable

    Public Const DefaultVelocity As Integer = PianoMixer.DefaultVelocity
    Private Const WasapiLatencyMs As Integer = 25
    Private Const WaveOutLatencyMs As Integer = 50

    Private ReadOnly gate As New Object()      ' only for Start / Stop / Dispose, never on the audio thread
    Private mixer As PianoMixer
    Private output As IWavePlayer
    Private samples As PianoSample()
    Private loader As Task
    Private disposed As Boolean
    Private restarting As Integer

    ' Remembered here so a new mixer (after Stop and Start, or a new audio device) picks them up
    Private volumeValue As Single = 1.0F
    Private pedalValue As Boolean

    ' True once all 30 recordings are unpacked. Notes played before that are silent.
    Public ReadOnly Property IsReady As Boolean
        Get
            Return Volatile.Read(samples) IsNot Nothing
        End Get
    End Property

    ' True while connected to the speakers
    Public ReadOnly Property IsRunning As Boolean
        Get
            Dim o = output
            Return o IsNot Nothing AndAlso o.PlaybackState = PlaybackState.Playing
        End Get
    End Property

    ' Which way the sound goes out, for a settings or about screen: "WASAPI 25 ms", "WaveOut 50 ms" or ""
    Public Property OutputName As String = ""

    ' The last problem, in plain words (no decoder, no audio device ...), or "" when all is well
    Public Property LoadError As String = ""
    ' Which decoder unpacked the recordings: "ACM" or "Media Foundation" (for an about screen or a bug report)
    Public Property DecoderName As String = ""
    Public Property OutputError As String = ""

    ' Master volume of the computer sound, 0 (silent) to 1 (full). Changes sounding notes too.
    Public Property Volume As Single
        Get
            Return volumeValue
        End Get
        Set(value As Single)
            volumeValue = Math.Clamp(If(Single.IsNaN(value), 0.0F, value), 0.0F, 1.0F)
            Dim m = mixer
            If m IsNot Nothing Then m.Volume = volumeValue
        End Set
    End Property

    ' Starts unpacking the recordings in the background (if not done yet) and opens the speakers.
    ' Returns False when no audio device could be opened; OutputError then says why.
    ' Safe to call again: a running piano is left as it is.
    Public Function Start() As Boolean
        SyncLock gate
            If disposed Then Return False
            BeginLoad()
            If output IsNot Nothing Then Return True
            Return OpenOutput()
        End SyncLock
    End Function

    ' Fades every note out, then lets go of the speakers so other apps (and exclusive-mode players)
    ' have them. The recordings stay in memory, so Start again is instant.
    Public Sub [Stop]()
        SyncLock gate
            CloseOutput()
        End SyncLock
    End Sub

    ' Unpacks the recordings now, on the calling thread, and waits for it (about a second).
    ' Start does this by itself in the background; this is for code that wants to know it is done.
    Public Function LoadSamples() As Boolean
        SyncLock gate
            BeginLoad()
        End SyncLock
        Try
            loader.Wait()
        Catch
        End Try
        Return IsReady
    End Function

    ' A key goes down. velocity 1..127 (the screen's keys use 102). held = False for a tap that
    ' will get no NoteOff (it is let go after 0.7 s, like a demo note on the screen).
    Public Sub NoteOn(note As Integer, Optional velocity As Integer = DefaultVelocity, Optional held As Boolean = True)
        Dim m = mixer
        If m IsNot Nothing Then m.NoteOn(note, velocity, held)
    End Sub

    ' A key comes up: the note fades out over 0.3 s, or keeps ringing while the pedal is down
    Public Sub NoteOff(note As Integer)
        Dim m = mixer
        If m IsNot Nothing Then m.NoteOff(note)
    End Sub

    ' The sustain pedal (the space bar on the screen)
    Public Sub Pedal(down As Boolean)
        pedalValue = down
        Dim m = mixer
        If m IsNot Nothing Then m.Pedal(down)
    End Sub

    ' Every note fades out and the pedal comes up (for leaving the screen, or a panic key)
    Public Sub AllNotesOff()
        pedalValue = False
        Dim m = mixer
        If m IsNot Nothing Then m.AllNotesOff()
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        SyncLock gate
            If disposed Then Return
            disposed = True
            CloseOutput()
        End SyncLock
        GC.SuppressFinalize(Me)
    End Sub

    ' ---------- loading ----------

    Private Sub BeginLoad()
        If loader IsNot Nothing Then Return
        loader = Task.Run(Sub() LoadAll())
    End Sub

    Private Sub LoadAll()
        Dim result(PianoMixer.SampleCount - 1) As PianoSample
        Dim names = {"C", "Cs", "D", "Ds", "E", "F", "Fs", "G", "Gs", "A", "As", "B"}
        Dim asm = Assembly.GetExecutingAssembly()
        Try
            For i = 0 To PianoMixer.SampleCount - 1
                Dim note = PianoMixer.FirstSampleNote + i * PianoMixer.SampleSpacing
                ' the file names of the lesson screen: A0, C1, Ds1, Fs1 ... C8 (MIDI 60 = C4)
                Dim name = names(note Mod 12) & (note \ 12 - 1).ToString()
                Using stream = asm.GetManifestResourceStream("Armonico.piano." & name & ".mp3")
                    If stream Is Nothing Then Throw New FileNotFoundException("The piano recording " & name & " is missing from the EXE")
                    Dim bytes = New MemoryStream()
                    stream.CopyTo(bytes)
                    result(i) = Decode(bytes.ToArray(), note)
                End Using
            Next
            ' under the same lock as Start, so a mixer made at this very moment cannot miss them
            SyncLock gate
                Volatile.Write(samples, result)
                LoadError = ""
                If mixer IsNot Nothing Then mixer.SetSamples(result)
            End SyncLock
        Catch ex As Exception
            LoadError = "The piano sound could not be loaded: " & ex.Message
        End Try
    End Sub

    ' MP3 -> sound, with ACM first and Media Foundation second (see the top of the file)
    Private Function Decode(mp3 As Byte(), note As Integer) As PianoSample
        Dim firstError As Exception = Nothing
        Try
            Using reader = New Mp3FileReader(New MemoryStream(mp3))
                Dim s = ReadAll(reader, note)
                DecoderName = "ACM"
                Return s
            End Using
        Catch ex As Exception
            firstError = ex
        End Try
        Try
            Using reader = New StreamMediaFoundationReader(New MemoryStream(mp3))
                Dim s = ReadAll(reader, note)
                DecoderName = "Media Foundation"
                Return s
            End Using
        Catch ex As Exception
            Throw New InvalidOperationException("no MP3 decoder on this PC (ACM: " & firstError.Message & "; Media Foundation: " & ex.Message & ")", ex)
        End Try
    End Function

    ' Reads a whole decoded stream into floats. Decoders hand out 16-bit or 32-bit float sound;
    ' both are accepted.
    Private Shared Function ReadAll(reader As WaveStream, note As Integer) As PianoSample
        Dim fmt = reader.WaveFormat
        Dim raw = New MemoryStream()
        Dim chunk(65535) As Byte
        Do
            Dim n = reader.Read(chunk, 0, chunk.Length)
            If n <= 0 Then Exit Do
            raw.Write(chunk, 0, n)
        Loop
        Dim bytes = raw.GetBuffer()
        Dim len = CInt(raw.Length)
        Dim floats As Single()
        If fmt.Encoding = WaveFormatEncoding.IeeeFloat AndAlso fmt.BitsPerSample = 32 Then
            ReDim floats(len \ 4 - 1)
            Buffer.BlockCopy(bytes, 0, floats, 0, (len \ 4) * 4)
        ElseIf fmt.Encoding = WaveFormatEncoding.Pcm AndAlso fmt.BitsPerSample = 16 Then
            ReDim floats(len \ 2 - 1)
            For i = 0 To floats.Length - 1
                floats(i) = BitConverter.ToInt16(bytes, i * 2) / 32768.0F
            Next
        Else
            Throw New NotSupportedException("decoder gave " & fmt.ToString())
        End If
        Return PianoSample.FromInterleaved(note, fmt.SampleRate, fmt.Channels, floats, floats.Length)
    End Function

    ' ---------- the speakers ----------

    Private Function OpenOutput() As Boolean
        OutputError = ""
        ' >>> shell
        ' a chosen output device (snd_device), and reopening when Windows' default changes (ComputerPiano.Device.vb)
        EnsureDeviceWatch()
        If deviceIdValue <> "" AndAlso OpenOnDevice() Then Return True
        ' <<< shell
        ' WASAPI. The mixer runs at the rate Windows mixes at (usually 48000), so Windows does not
        ' have to convert it again, which would add delay.
        Dim rate = 48000
        Try
            Using en = New MMDeviceEnumerator()
                Using dev = en.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia)
                    Using client = dev.CreateAudioClient()
                        rate = client.MixFormat.SampleRate
                    End Using
                End Using
            End Using
        Catch ex As Exception
            OutputError = "no audio device: " & ex.Message
        End Try

        ' First choice: "follow the default device". When headphones are plugged in or out, or the
        ' user picks other speakers, Windows moves the sound over by itself (Windows 10 1607 and later).
        ' Second choice: the default device as it is now (if it goes away, OnPlaybackStopped reopens).
        For Each follow In {True, False}
            Try
                Dim m = NewMixer(rate)
                Dim builder = New WasapiPlayerBuilder().WithSharedMode().WithLatency(WasapiLatencyMs).WithEventSync().WithMmcssThreadPriority("Pro Audio")
                Dim w As WasapiPlayer
                If follow Then
                    ' built on a pool thread: the player would otherwise tie its events to the UI thread,
                    ' and waiting here for an async step that needs the UI thread would freeze the app
                    builder = builder.WithDefaultDeviceStreamRouting()
                    w = Task.Run(Function() builder.BuildAsync()).GetAwaiter().GetResult()
                Else
                    w = Task.Run(Function() builder.Build()).GetAwaiter().GetResult()
                End If
                Try
                    w.Init(m)
                    AddHandler w.PlaybackStopped, AddressOf OnPlaybackStopped
                    w.Play()
                Catch
                    w.Dispose()
                    Throw
                End Try
                output = w
                mixer = m
                OutputName = "WASAPI " & w.LatencyMilliseconds & " ms" & If(follow, "", " (fixed device)")
                OutputError = ""
                Return True
            Catch ex As Exception
                OutputError &= If(OutputError = "", "", "; ") & "WASAPI" & If(follow, " (follow default)", "") & ": " & ex.Message
            End Try
        Next

        ' WaveOut: older, a little slower to respond, but it opens almost everywhere
        Try
            Dim m = NewMixer(44100)
            Dim w = New WaveOut() With {.BufferMilliseconds = WaveOutLatencyMs \ 3, .NumberOfBuffers = 3}
            Try
                w.Init(m)
                AddHandler w.PlaybackStopped, AddressOf OnPlaybackStopped
                w.Play()
            Catch
                w.Dispose()
                Throw
            End Try
            output = w
            mixer = m
            OutputName = "WaveOut " & WaveOutLatencyMs & " ms"
            OutputError = ""
            Return True
        Catch ex As Exception
            OutputError &= "; WaveOut: " & ex.Message
            OutputName = ""
            Return False
        End Try
    End Function

    Private Function NewMixer(rate As Integer) As PianoMixer
        Dim m = New PianoMixer(rate)
        m.Volume = volumeValue
        Dim s = Volatile.Read(samples)
        If s IsNot Nothing Then m.SetSamples(s)
        If pedalValue Then m.Pedal(True)
        Return m
    End Function

    Private Sub CloseOutput()
        Dim o = output
        Dim m = mixer
        If o Is Nothing Then Return
        ' a short fade first, so switching off does not cut a ringing chord with a click
        If m IsNot Nothing AndAlso o.PlaybackState = PlaybackState.Playing Then
            m.AllNotesOff()
            Thread.Sleep(40)
        End If
        mixer = Nothing
        output = Nothing
        RemoveHandler o.PlaybackStopped, AddressOf OnPlaybackStopped
        Try
            o.Stop()
        Catch
        End Try
        o.Dispose()
        OutputName = ""
    End Sub

    ' The device went away (headphones unplugged, a USB speaker switched off, the default device
    ' changed). Windows ends the stream with an error; one quiet retry on the new default device
    ' half a second later keeps the piano playing without the user doing anything.
    Private Sub OnPlaybackStopped(sender As Object, e As StoppedEventArgs)
        If e.Exception Is Nothing Then Return
        OutputError = e.Exception.Message
        If Interlocked.Exchange(restarting, 1) = 1 Then Return
        ThreadPool.QueueUserWorkItem(
            Sub(state)
                Try
                    Thread.Sleep(500)
                    SyncLock gate
                        If disposed OrElse output IsNot sender Then Return
                        CloseOutput()
                        OpenOutput()
                    End SyncLock
                Catch
                Finally
                    Interlocked.Exchange(restarting, 0)
                End Try
            End Sub)
    End Sub

End Class
