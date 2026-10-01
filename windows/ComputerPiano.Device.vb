Imports System.Threading
Imports NAudio.CoreAudioApi
Imports NAudio.Wave

' Which speakers the computer sound uses (snd_device in armonico.ini):
' "" = Windows' default device, following it when it changes, or the ID of
' one WASAPI output device. Windows tells about a new default device through
' IMMNotificationClient; the output is then opened again on the new one.
Partial Public Class ComputerPiano

    Private deviceIdValue As String = ""
    Private watcher As MMDeviceNotificationClient
    Private watchEnumerator As MMDeviceEnumerator

    Public ReadOnly Property DeviceId As String
        Get
            Return deviceIdValue
        End Get
    End Property

    ' (ID, name) of every active output device, for the settings list
    Public Shared Function OutputDevices() As List(Of KeyValuePair(Of String, String))
        Dim list As New List(Of KeyValuePair(Of String, String))
        Try
            Using en As New MMDeviceEnumerator()
                For Each d In en.EnumerateAudioEndPoints(DataFlow.Render, DeviceState.Active)
                    list.Add(New KeyValuePair(Of String, String)(d.ID, d.FriendlyName))
                    d.Dispose()
                Next
            End Using
        Catch
        End Try
        Return list
    End Function

    ' Switches the speakers; a running piano is opened again on the new device
    Public Sub SetDevice(id As String)
        id = If(id, "")
        SyncLock gate
            If id = deviceIdValue Then Return
            deviceIdValue = id
            If disposed OrElse output Is Nothing Then Return
            CloseOutput()
            OpenOutput()
        End SyncLock
    End Sub

    ' Called at the start of OpenOutput
    Private Sub EnsureDeviceWatch()
        If watcher IsNot Nothing Then Return
        Try
            watchEnumerator = New MMDeviceEnumerator()
            ' False: the events come on Windows' audio thread, not the window's; they only queue work
            watcher = watchEnumerator.CreateNotificationClient(False)
            AddHandler watcher.DefaultDeviceChanged,
                Sub(sender, e)
                    ' only the multimedia output default matters, and only when following the default
                    If e.Flow = DataFlow.Render AndAlso e.Role = Role.Multimedia AndAlso deviceIdValue = "" Then ReopenSoon()
                End Sub
            AddHandler watcher.DeviceStateChanged,
                Sub(sender, e)
                    ' the chosen device came back: move to it again
                    If deviceIdValue <> "" AndAlso e.DeviceId = deviceIdValue AndAlso e.NewState = DeviceState.Active Then ReopenSoon()
                End Sub
        Catch
            watcher = Nothing
        End Try
    End Sub

    ' The chosen device, when one is chosen and present. False: use the default way.
    Private Function OpenOnDevice() As Boolean
        Try
            Using en As New MMDeviceEnumerator()
                Dim dev = en.GetDevice(deviceIdValue)
                If dev Is Nothing OrElse dev.State <> DeviceState.Active Then Return False
                Dim rate = 48000
                Try
                    Using client = dev.CreateAudioClient()
                        rate = client.MixFormat.SampleRate
                    End Using
                Catch
                End Try
                Dim m = NewMixer(rate)
                Dim builder = New WasapiPlayerBuilder().WithSharedMode().WithLatency(WasapiLatencyMs).WithEventSync().WithMmcssThreadPriority("Pro Audio").WithDevice(dev)
                Dim w = Task.Run(Function() builder.Build()).GetAwaiter().GetResult()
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
                OutputName = "WASAPI " & w.LatencyMilliseconds & " ms (" & dev.FriendlyName & ")"
                OutputError = ""
                Return True
            End Using
        Catch ex As Exception
            OutputError = "chosen device: " & ex.Message
            Return False
        End Try
    End Function

    ' Off the audio thread (Windows does not allow audio calls inside the callback)
    Private Sub ReopenSoon()
        ThreadPool.QueueUserWorkItem(
            Sub(state)
                Try
                    Thread.Sleep(300)
                    SyncLock gate
                        If disposed OrElse output Is Nothing Then Return
                        CloseOutput()
                        OpenOutput()
                    End SyncLock
                Catch
                End Try
            End Sub)
    End Sub

End Class

Partial Public Class ComputerSoundAdapter

    ' "" = Windows' default device
    Public Sub SetOutputDevice(id As String)
        Try
            piano.SetDevice(id)
        Catch
        End Try
    End Sub

End Class
