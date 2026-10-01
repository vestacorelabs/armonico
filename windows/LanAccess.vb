Imports System.Drawing.Drawing2D
Imports System.Net
Imports System.Net.NetworkInformation
Imports System.Net.Sockets
Imports ArmonicoWin.Brand
Imports ArmonicoWin.Lang
Imports QRCoder

' ============================================================================
' Phones and tablets: the lesson screen on other devices of the home network.
'
' Off by default. When it is turned on (Settings > General), LessonHost opens its door
' (ScreenGateway) on every IPv4 address of this PC, the lesson screen asks a device for
' the 6-digit code once, and this window shows the address, a QR code for it, the code,
' a button for a new code, and the status screen.
'
' Windows Firewall: the first time Armonico.exe listens on the network, Windows asks
' whether to allow it. Adding a rule without that question needs administrator rights
' (a standard account cannot add firewall rules, and its answer to the question only
' creates block rules), so Armonico relies on the standard question and explains it
' first (ExplainFirewall): choose "Private networks", then "Allow access". Only
' Armonico.exe listens on the network; python.exe never does, so the question comes
' once and names Armonico.
' ============================================================================
Public Module LanNetwork

    ' The address of this PC that a phone on the same home network most likely reaches:
    ' an interface that is up, has a default gateway, is not a virtual adapter (Hyper-V,
    ' WSL, VirtualBox, VMware, VPNs), and has a private IPv4 address. "" when there is none.
    Public Function BestAddress() As String
        Dim all = Addresses()
        Return If(all.Count > 0, all(0), "")
    End Function

    ' Every candidate, best first.
    Public Function Addresses() As List(Of String)
        Dim found As New List(Of (Ip As String, Score As Integer))
        Try
            For Each ni In NetworkInterface.GetAllNetworkInterfaces()
                If ni.OperationalStatus = OperationalStatus.Down OrElse ni.OperationalStatus = OperationalStatus.NotPresent Then Continue For
                If ni.NetworkInterfaceType = NetworkInterfaceType.Loopback OrElse
                   ni.NetworkInterfaceType = NetworkInterfaceType.Tunnel Then Continue For
                Dim props As IPInterfaceProperties
                Try
                    props = ni.GetIPProperties()
                Catch
                    Continue For
                End Try
                Dim hasGateway = props.GatewayAddresses.Any(
                    Function(g) g.Address.AddressFamily = AddressFamily.InterNetwork AndAlso Not g.Address.Equals(IPAddress.Any))
                Dim label = (ni.Name & " " & ni.Description).ToLowerInvariant()
                Dim isVirtual = {"virtual", "vethernet", "hyper-v", "wsl", "vmware", "virtualbox", "vbox", "tap-", "tap ",
                                 "tailscale", "zerotier", "wireguard", "openvpn", "loopback", "docker", "npcap"}.Any(Function(w) label.Contains(w))
                For Each ua In props.UnicastAddresses
                    Dim a = ua.Address
                    If a.AddressFamily <> AddressFamily.InterNetwork OrElse IPAddress.IsLoopback(a) Then Continue For
                    Dim b = a.GetAddressBytes()
                    If b(0) = 169 AndAlso b(1) = 254 Then Continue For            ' no DHCP answer: nobody can reach it
                    Dim score = 0
                    If hasGateway Then score += 4
                    If Not isVirtual Then score += 3
                    If IsPrivate(b) Then score += 2
                    If ni.NetworkInterfaceType = NetworkInterfaceType.Ethernet OrElse
                       ni.NetworkInterfaceType = NetworkInterfaceType.Wireless80211 Then score += 1
                    found.Add((a.ToString(), score))
                Next
            Next
        Catch
            ' no answer from the network stack: no address to show
        End Try
        If found.Count = 0 Then
            ' some network stacks list no usable interface: ask the routing table instead, the way
            ' the engine's own log line does (a UDP "connect" sends nothing)
            Try
                Using sock As New Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp)
                    sock.Connect(New IPEndPoint(IPAddress.Parse("8.8.8.8"), 53))
                    Dim a = DirectCast(sock.LocalEndPoint, IPEndPoint).Address
                    If Not IPAddress.IsLoopback(a) AndAlso Not a.Equals(IPAddress.Any) Then found.Add((a.ToString(), 0))
                End Using
            Catch
            End Try
        End If
        Return found.OrderByDescending(Function(f) f.Score).Select(Function(f) f.Ip).Distinct().ToList()
    End Function

    Private Function IsPrivate(b As Byte()) As Boolean
        Return b(0) = 10 OrElse (b(0) = 172 AndAlso b(1) >= 16 AndAlso b(1) <= 31) OrElse (b(0) = 192 AndAlso b(1) = 168)
    End Function

    ' "123456" -> "123 456", easier to read out and type.
    Public Function FormatCode(code As String) As String
        Return If(code IsNot Nothing AndAlso code.Length = 6, code.Substring(0, 3) & " " & code.Substring(3), If(code, ""))
    End Function

    ' Told once, before the first time the door opens to the network, because Windows then
    ' asks about the firewall and the wrong answer blocks every phone without saying so.
    ' Returns False when the user would rather not go on.
    Public Function ExplainFirewall(owner As IWin32Window) As Boolean
        Using f As New FirewallNotice()
            Return f.ShowDialog(owner) = DialogResult.OK
        End Using
    End Function

    ' The QR code of a text, drawn here (QRCoder, MIT): nothing goes to the internet.
    ' dark: the module color; the quiet zone of 4 modules is included.
    Public Function QrImage(text As String, sizePx As Integer, dark As Color) As Bitmap
        Using gen As New QRCodeGenerator()
            Dim data = gen.CreateQrCode(text, QRCodeGenerator.ECCLevel.M)
            Dim n = data.ModuleMatrix.Count
            Dim cell = Math.Max(1, sizePx \ n)
            Dim side = cell * n
            Dim bmp As New Bitmap(side, side)
            Using g = Graphics.FromImage(bmp), b As New SolidBrush(dark)
                g.Clear(Color.White)
                g.SmoothingMode = SmoothingMode.None
                For y = 0 To n - 1
                    Dim row = data.ModuleMatrix(y)
                    For x = 0 To n - 1
                        If row(x) Then g.FillRectangle(b, x * cell, y * cell, cell, cell)
                    Next
                Next
            End Using
            Return bmp
        End Using
    End Function

End Module
