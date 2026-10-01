Imports System.Buffers
Imports System.Net
Imports System.Net.Sockets
Imports System.Security.Cryptography
Imports System.Text
Imports MQTTnet
Imports MQTTnet.Protocol
Imports MQTTnet.Server

' ============================================================================
' LocalBroker: a tiny MQTT broker inside Armonico.exe, only for the lesson engine.
'
' The lesson engine (lessons/piano_game.py, the same file as on Linux) talks MQTT,
' so it needs a broker even when the user has no Home Assistant. This one:
'   - listens on 127.0.0.1 only, on a free port picked at start, so no other
'     computer can ever reach it (no IPv6 listener: the engine dials 127.0.0.1, and
'     some PCs have IPv6 turned off, where binding ::1 fails);
'   - accepts exactly one username/password, random for every run, handed to the
'     engine through its environment, so another program on this PC cannot join;
'   - lets the app publish into it directly (Inject) and see everything the engine
'     publishes (MessagePublished), without a client connection of its own.
'
' The user's own broker (Home Assistant, set up in MqttLink) is not replaced:
' LessonHost relays the lesson topics between the two. See LessonHost.vb.
'
' Threading: MessagePublished is raised on a broker thread.
' ============================================================================
Public Class LocalBroker
    Implements IDisposable

    ' Raised for every message a connected client (the engine) publishes.
    Public Event MessagePublished(topic As String, payload As Byte(), retain As Boolean)

    Private Const AppClientId As String = "armonico-app"
    Private server As MqttServer

    Public ReadOnly Property Port As Integer
    Public ReadOnly Property Username As String = "engine"
    Public ReadOnly Property Password As String = Convert.ToHexString(RandomNumberGenerator.GetBytes(24))

    Public ReadOnly Property IsRunning As Boolean
        Get
            Return server IsNot Nothing AndAlso server.IsStarted
        End Get
    End Property

    ' Starts the broker on a free loopback port. Throws if it cannot listen.
    Public Async Function StartAsync() As Task
        If server IsNot Nothing Then Return
        Dim lastError As Exception = Nothing
        ' A port found free can be taken in the instant before the broker binds it,
        ' so a few attempts with a new port each time.
        For attempt = 1 To 5
            Dim candidate = FreeLoopbackPort()
            Dim factory As New MqttServerFactory()
            Dim options = factory.CreateServerOptionsBuilder() _
                .WithDefaultEndpoint() _
                .WithDefaultEndpointBoundIPAddress(IPAddress.Loopback) _
                .WithDefaultEndpointBoundIPV6Address(IPAddress.None) _
                .WithDefaultEndpointPort(candidate) _
                .Build()
            Dim s = factory.CreateMqttServer(options)
            AddHandler s.ValidatingConnectionAsync, AddressOf OnValidating
            AddHandler s.InterceptingPublishAsync, AddressOf OnPublish
            Try
                Await s.StartAsync().ConfigureAwait(False)
                _Port = candidate
                server = s
                Return
            Catch ex As Exception
                lastError = ex
                s.Dispose()
            End Try
        Next
        Throw New InvalidOperationException("The lesson broker could not listen on 127.0.0.1", lastError)
    End Function

    Public Async Function StopAsync() As Task
        Dim s = server
        server = Nothing
        If s Is Nothing Then Return
        Try
            Await s.StopAsync().ConfigureAwait(False)
        Catch
        End Try
        s.Dispose()
    End Function

    ' Publishes a message as if a client had sent it. Thread safe, never throws.
    ' Retained messages stay on the broker for clients that subscribe later.
    Public Sub Inject(topic As String, payload As String, retain As Boolean)
        Dim s = server
        If s Is Nothing OrElse Not s.IsStarted Then Return
        Dim msg = New MqttApplicationMessageBuilder() _
            .WithTopic(topic) _
            .WithPayload(Encoding.UTF8.GetBytes(If(payload, ""))) _
            .WithQualityOfServiceLevel(MqttQualityOfServiceLevel.AtMostOnce) _
            .WithRetainFlag(retain) _
            .Build()
        Try
            ' Fire and forget: the broker queues it; the caller (often the MIDI thread) never waits.
            Dim t = s.InjectApplicationMessage(New InjectedMqttApplicationMessage(msg) With {.SenderClientId = AppClientId})
        Catch
        End Try
    End Sub

    Private Function OnValidating(e As ValidatingConnectionEventArgs) As Task
        Dim userOk = String.Equals(e.UserName, Username, StringComparison.Ordinal)
        Dim passOk = CryptographicOperations.FixedTimeEquals(
            Encoding.UTF8.GetBytes(If(e.Password, "")), Encoding.UTF8.GetBytes(Password))
        If Not (userOk AndAlso passOk) Then e.ReasonCode = MqttConnectReasonCode.BadUserNameOrPassword
        Return Task.CompletedTask
    End Function

    Private Function OnPublish(e As InterceptingPublishEventArgs) As Task
        ' Messages the app injected itself are not echoed back to it.
        If e.ClientId = AppClientId Then Return Task.CompletedTask
        Try
            Dim m = e.ApplicationMessage
            RaiseEvent MessagePublished(m.Topic, m.Payload.ToArray(), m.Retain)
        Catch
            ' a bug in a handler must not break the broker
        End Try
        Return Task.CompletedTask
    End Function

    Private Shared Function FreeLoopbackPort() As Integer
        Dim l As New TcpListener(IPAddress.Loopback, 0)
        l.Start()
        Try
            Return DirectCast(l.LocalEndpoint, IPEndPoint).Port
        Finally
            l.Stop()
        End Try
    End Function

    Public Sub Dispose() Implements IDisposable.Dispose
        Try
            StopAsync().Wait(2000)
        Catch
        End Try
        GC.SuppressFinalize(Me)
    End Sub

End Class
