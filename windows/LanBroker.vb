Imports System.ComponentModel
Imports System.Net
Imports System.Net.NetworkInformation
Imports System.Net.Sockets
Imports System.Security.Cryptography
Imports System.Text
Imports MQTTnet.Protocol
Imports MQTTnet.Server

' ============================================================================
' LanBroker: Armonico's own MQTT broker for the home network, for a Home Assistant
' that has no broker (Container or Core without Mosquitto). Off by default; the
' Home Assistant wizard turns it on, and a switch on the Smart home page turns it off.
'
' It is not LocalBroker: that one serves only the lesson engine, on 127.0.0.1 and a
' random port and password for every run. This one listens on port 1883 of every
' network card, with one fixed login (kept encrypted in armonico.ini), so Home
' Assistant can reach it; the app's own MqttLink connects to it on 127.0.0.1 like
' to any broker. Retained messages live in memory while the app runs, and the app
' and the lesson engine publish theirs again when they connect.
'
' Windows Firewall blocks port 1883 from other computers until a rule allows it.
' FirewallRule adds one, for the Private profile only (home networks, not cafés),
' with netsh as administrator: one UAC prompt.
' ============================================================================
Public Class LanBroker
    Implements IDisposable

    Public Property Port As Integer = 1883
    Public Property Username As String = "armonico"
    Public Property Password As String = ""
    Private server As MqttServer

    Public ReadOnly Property IsRunning As Boolean
        Get
            Return server IsNot Nothing AndAlso server.IsStarted
        End Get
    End Property

    Public Shared Function NewPassword() As String
        Return RandomNumberGenerator.GetHexString(24, True)
    End Function

    ' Throws when the port is taken (another broker on this PC).
    Public Async Function StartAsync() As Task
        If IsRunning Then Return
        If String.IsNullOrEmpty(Password) Then Throw New InvalidOperationException("no password set")
        Dim factory As New MqttServerFactory()
        Dim options = factory.CreateServerOptionsBuilder() _
            .WithDefaultEndpoint() _
            .WithDefaultEndpointBoundIPAddress(IPAddress.Any) _
            .WithDefaultEndpointBoundIPV6Address(IPAddress.None) _
            .WithDefaultEndpointPort(Port) _
            .Build()
        Dim s = factory.CreateMqttServer(options)
        AddHandler s.ValidatingConnectionAsync, AddressOf OnValidating
        Try
            Await s.StartAsync().ConfigureAwait(False)
        Catch
            s.Dispose()
            Throw
        End Try
        server = s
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

    Private Function OnValidating(e As ValidatingConnectionEventArgs) As Task
        Dim userOk = String.Equals(e.UserName, Username, StringComparison.Ordinal)
        Dim passOk = CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(If(e.Password, "")), Encoding.UTF8.GetBytes(Password))
        If Not (userOk AndAlso passOk) Then e.ReasonCode = MqttConnectReasonCode.BadUserNameOrPassword
        Return Task.CompletedTask
    End Function

    ' The address Home Assistant should use: the IPv4 address of the card that has a
    ' default gateway (the home network), else the first private one.
    Public Shared Function LanAddress() As String
        Try
            Dim best As String = Nothing
            For Each nic In NetworkInterface.GetAllNetworkInterfaces()
                If nic.OperationalStatus <> OperationalStatus.Up OrElse nic.NetworkInterfaceType = NetworkInterfaceType.Loopback Then Continue For
                Dim props = nic.GetIPProperties()
                Dim v4 = props.UnicastAddresses.FirstOrDefault(Function(a) a.Address.AddressFamily = AddressFamily.InterNetwork)
                If v4 Is Nothing Then Continue For
                If props.GatewayAddresses.Any(Function(g) g.Address.AddressFamily = AddressFamily.InterNetwork AndAlso Not g.Address.Equals(IPAddress.Any)) Then
                    Return v4.Address.ToString()
                End If
                If best Is Nothing Then best = v4.Address.ToString()
            Next
            Return If(best, "127.0.0.1")
        Catch
            Return "127.0.0.1"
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

' The Windows Firewall rule for the LAN broker.
Public NotInheritable Class FirewallRule

    Public Const RuleName As String = "Armonico MQTT"

    Public Shared Function AddArguments(port As Integer) As String
        Return $"advfirewall firewall add rule name=""{RuleName}"" dir=in action=allow protocol=TCP localport={port} profile=private"
    End Function

    Private Shared Function NetshPath() As String
        Dim windir = Environment.GetFolderPath(Environment.SpecialFolder.Windows)
        If Environment.Is64BitOperatingSystem AndAlso Not Environment.Is64BitProcess Then Return IO.Path.Combine(windir, "Sysnative", "netsh.exe")
        Return IO.Path.Combine(windir, "System32", "netsh.exe")
    End Function

    ' Reading the rules needs no administrator. netsh answers 0 when the rule exists.
    Public Shared Function Exists() As Boolean
        Try
            Dim psi As New ProcessStartInfo(NetshPath(), $"advfirewall firewall show rule name=""{RuleName}""") With {
                .UseShellExecute = False, .CreateNoWindow = True, .RedirectStandardOutput = True}
            Using p = Process.Start(psi)
                p.StandardOutput.ReadToEnd()
                If Not p.WaitForExit(5000) Then Return False
                Return p.ExitCode = 0
            End Using
        Catch
            Return False
        End Try
    End Function

    ' One UAC prompt. True when the rule was added.
    Public Shared Async Function AddElevatedAsync(port As Integer) As Task(Of ElevationOutcome)
        Dim psi As New ProcessStartInfo(NetshPath(), AddArguments(port)) With {
            .UseShellExecute = True, .Verb = "runas", .WindowStyle = ProcessWindowStyle.Hidden}
        Try
            Using p = Process.Start(psi)
                If p Is Nothing Then Return ElevationOutcome.Failed
                Using cts As New Threading.CancellationTokenSource(TimeSpan.FromMinutes(2))
                    Await p.WaitForExitAsync(cts.Token).ConfigureAwait(False)
                End Using
                Return If(p.ExitCode = 0, ElevationOutcome.Done, ElevationOutcome.Failed)
            End Using
        Catch ex As Win32Exception When ex.NativeErrorCode = 1223
            Return ElevationOutcome.Declined
        Catch
            Return ElevationOutcome.Failed
        End Try
    End Function

End Class
