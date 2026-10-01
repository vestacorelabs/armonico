Imports System.IO
Imports System.Net
Imports System.Net.Sockets
Imports System.Net.WebSockets
Imports System.Security.Cryptography
Imports System.Text
Imports System.Threading

' ============================================================================
' ScreenGateway: the one door to the lesson screen, inside Armonico.exe.
'
' The lesson engine (python.exe) always listens on 127.0.0.1 only. Everything that
' shows its pages, the app's own lesson window included, comes in through here:
'
'   http://127.0.0.1:<Port>/           this PC (always)
'   http://<this PC on the LAN>:<Port>/ phones and tablets, only while LanOpen is True
'
' What it does with a connection:
'   - an ordinary request is passed on to the engine unchanged, with one header put
'     first: X-Forwarded-For with the address of the device that asked. The engine runs
'     with LESSON_PROXIED=1 and LESSON_LOCAL_OPEN=1, so this PC needs no code, and every
'     phone needs the 6-digit code and is slowed down on its own address after wrong ones.
'     Any X-Forwarded-For the device sent itself is removed.
'   - the status screen (screen/piano-status.html) reads the engine's /api/status-stream,
'     an ordinary request like the rest, so it comes through the same way.
'   - a websocket is answered here and joined to LocalBroker's plain MQTT port. The status
'     screen spoke MQTT over websockets before it read the engine's stream; the broker
'     still asks for its password.
'
' Why the door is here and not in python.exe: only one program listens on the network,
' so Windows Firewall asks once, about "Armonico", and not also about "Python".
'
' The engine answers HTTP/1.0 and closes after every answer, so one connection carries
' one request, and passing it on needs no HTTP parsing beyond the first lines.
'
' Threading: everything runs on the thread pool. Properties are safe from any thread.
' ============================================================================
Public NotInheritable Class ScreenGateway
    Implements IDisposable

    ' The Linux screen's port first, so a phone's bookmark looks the same on both, then a few
    ' near it, then any free one.
    Public Shared ReadOnly PreferredPorts As Integer() = {8099, 8100, 8101, 8102, 8103, 8104}

    Private Const MaxHead As Integer = 32 * 1024
    Private Const MaxClients As Integer = 64
    Private Const HeadTimeoutMs As Integer = 15000
    Private Const WsGuid As String = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    Public Event LogMessage(text As String)

    Private ReadOnly gate As New Object()
    Private ReadOnly slots As New SemaphoreSlim(MaxClients, MaxClients)
    Private listener As TcpListener
    Private cts As CancellationTokenSource
    Private _port As Integer
    Private _lan As Boolean
    Private _enginePort As Integer
    Private _brokerPort As Integer

    ' ---- State ----

    Public ReadOnly Property Port As Integer
        Get
            Return Volatile.Read(_port)
        End Get
    End Property

    ' True while the door also listens on the LAN (every IPv4 address of this PC).
    Public ReadOnly Property LanOpen As Boolean
        Get
            Return _lan AndAlso IsRunning
        End Get
    End Property

    Public ReadOnly Property IsRunning As Boolean
        Get
            SyncLock gate
                Return listener IsNot Nothing
            End SyncLock
        End Get
    End Property

    ' The engine's own port on 127.0.0.1. 0 while it is not running: requests get 503.
    Public Property EnginePort As Integer
        Get
            Return Volatile.Read(_enginePort)
        End Get
        Set(value As Integer)
            Volatile.Write(_enginePort, value)
        End Set
    End Property

    ' LocalBroker's plain MQTT port on 127.0.0.1, for the status screen's websocket.
    Public Property BrokerPort As Integer
        Get
            Return Volatile.Read(_brokerPort)
        End Get
        Set(value As Integer)
            Volatile.Write(_brokerPort, value)
        End Set
    End Property

    ' ---- Starting, stopping, opening to the LAN ----

    ' Starts listening. lan = False: 127.0.0.1 only. Throws when no port can be had.
    Public Sub Start(lan As Boolean)
        SyncLock gate
            If listener IsNot Nothing Then Return
            Bind(lan, Nothing)
        End SyncLock
    End Sub

    ' Opens or closes the door to the LAN. The port stays the same when it can, so the
    ' address on the phone and in the app keeps working. Returns False (and stays as it
    ' was) when the new listener could not be opened.
    Public Function SetLan(lan As Boolean) As Boolean
        SyncLock gate
            If listener Is Nothing Then
                _lan = lan
                Return True
            End If
            If lan = _lan Then Return True
            Dim old = _port
            StopListener()
            Try
                Bind(lan, old)
                Return True
            Catch ex As Exception
                Log("Screen door: could not " & If(lan, "open to the network", "close to the network") & ": " & ex.Message)
                Try
                    Bind(Not lan, old)
                Catch
                End Try
                Return False
            End Try
        End SyncLock
    End Function

    Public Sub [Stop]()
        SyncLock gate
            StopListener()
        End SyncLock
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        [Stop]()
    End Sub

    ' Caller holds gate. sameAs: try that port first (a rebind keeps the address).
    Private Sub Bind(lan As Boolean, sameAs As Integer?)
        Dim tries As New List(Of Integer)
        If sameAs.HasValue AndAlso sameAs.Value > 0 Then tries.Add(sameAs.Value)
        tries.AddRange(PreferredPorts)
        tries.Add(0)
        Dim lastError As Exception = Nothing
        For Each p In tries.Distinct()
            Dim l As New TcpListener(If(lan, IPAddress.Any, IPAddress.Loopback), p)
            ' no other program may bind the same port on a more specific address and steal
            ' the connections meant for this one
            l.ExclusiveAddressUse = True
            Try
                l.Start(64)
            Catch ex As SocketException
                lastError = ex
                Continue For
            End Try
            listener = l
            _lan = lan
            Volatile.Write(_port, DirectCast(l.LocalEndpoint, IPEndPoint).Port)
            cts = New CancellationTokenSource()
            Dim token = cts.Token
            Task.Run(Function() AcceptLoopAsync(l, token))
            Log($"Screen door: listening on {If(lan, "every network address", "127.0.0.1")}, port {_port}")
            Return
        Next
        Throw New InvalidOperationException("The lesson screen could not get a port", lastError)
    End Sub

    Private Sub StopListener()
        If listener Is Nothing Then Return
        Try
            cts.Cancel()
        Catch
        End Try
        Try
            listener.Stop()
        Catch
        End Try
        listener = Nothing
    End Sub

    Private Async Function AcceptLoopAsync(l As TcpListener, token As CancellationToken) As Task
        Do While Not token.IsCancellationRequested
            Dim client As TcpClient
            Try
                client = Await l.AcceptTcpClientAsync(token).ConfigureAwait(False)
            Catch ex As OperationCanceledException
                Exit Do
            Catch ex As ObjectDisposedException
                Exit Do
            Catch ex As SocketException
                If token.IsCancellationRequested Then Exit Do
                Continue Do
            End Try
            If Not slots.Wait(0) Then
                client.Dispose()                  ' too many at once: this one is dropped
                Continue Do
            End If
            Dim unused = Task.Run(Async Function()
                                      Try
                                          Await HandleAsync(client).ConfigureAwait(False)
                                      Catch
                                          ' one broken connection is nobody else's problem
                                      Finally
                                          client.Dispose()
                                          slots.Release()
                                      End Try
                                  End Function)
        Loop
    End Function

    ' ========================================================================
    ' One connection
    ' ========================================================================

    Private Async Function HandleAsync(client As TcpClient) As Task
        client.NoDelay = True
        Dim stream = client.GetStream()
        Dim head = Await ReadHeadAsync(stream).ConfigureAwait(False)
        If head Is Nothing Then Return

        Dim req = ParseHead(head.Value.Head)
        If req Is Nothing Then
            Await AnswerAsync(stream, "400 Bad Request").ConfigureAwait(False)
            Return
        End If
        Dim remote = RemoteAddress(client)

        If String.Equals(req.Header("upgrade"), "websocket", StringComparison.OrdinalIgnoreCase) Then
            Await WebSocketAsync(stream, req).ConfigureAwait(False)
            Return
        End If

        Dim engine = EnginePort
        If engine = 0 Then
            Await AnswerAsync(stream, "503 Service Unavailable").ConfigureAwait(False)
            Return
        End If
        Using upstream As New TcpClient()
            upstream.NoDelay = True
            If Not Await ConnectLocalAsync(upstream, engine).ConfigureAwait(False) Then
                Await AnswerAsync(stream, "502 Bad Gateway").ConfigureAwait(False)
                Return
            End If
            Dim up = upstream.GetStream()
            Dim rewritten = Encoding.Latin1.GetBytes(BuildForwardHead(req, remote))
            Await up.WriteAsync(rewritten).ConfigureAwait(False)
            If head.Value.Extra.Length > 0 Then Await up.WriteAsync(head.Value.Extra).ConfigureAwait(False)

            ' the rest of the body goes up while the answer comes down; the engine closes
            ' its side after answering. Then this side is closed gently: FIN first, and the
            ' device's own close awaited a moment, so the end of the answer is never cut off
            ' by a reset (which a pending read cancelled under it can cause).
            Dim upload = PumpAsync(stream, up, CancellationToken.None, Sub() ShutdownSend(upstream))
            Dim download = PumpAsync(up, stream, CancellationToken.None, Nothing)
            Await Task.WhenAny(download, Task.Delay(TimeSpan.FromMinutes(10))).ConfigureAwait(False)
            ShutdownSend(client)
            Await Task.WhenAny(upload, Task.Delay(3000)).ConfigureAwait(False)
        End Using
    End Function

    Private Shared Async Function ConnectLocalAsync(c As TcpClient, port As Integer) As Task(Of Boolean)
        Try
            Using t As New CancellationTokenSource(3000)
                Await c.ConnectAsync(IPAddress.Loopback, port, t.Token).ConfigureAwait(False)
            End Using
            Return True
        Catch
            Return False
        End Try
    End Function

    Private Shared Sub ShutdownSend(c As TcpClient)
        Try
            c.Client.Shutdown(SocketShutdown.Send)
        Catch
        End Try
    End Sub

    Private Shared Async Function PumpAsync(source As Stream, target As Stream, token As CancellationToken, onEnd As Action) As Task
        Dim buffer(16383) As Byte
        Try
            Do
                Dim n = Await source.ReadAsync(buffer.AsMemory(), token).ConfigureAwait(False)
                If n <= 0 Then Exit Do
                Await target.WriteAsync(buffer.AsMemory(0, n), token).ConfigureAwait(False)
            Loop
        Catch
        End Try
        onEnd?.Invoke()
    End Function

    Private Shared Async Function AnswerAsync(stream As Stream, status As String) As Task
        Dim text = $"HTTP/1.0 {status}{vbCrLf}Content-Length: 0{vbCrLf}Connection: close{vbCrLf}{vbCrLf}"
        Try
            Await stream.WriteAsync(Encoding.ASCII.GetBytes(text)).ConfigureAwait(False)
        Catch
        End Try
    End Function

    ' The address of the device, as the engine should see it: plain IPv4 when it is one.
    Private Shared Function RemoteAddress(client As TcpClient) As String
        Try
            Dim ep = DirectCast(client.Client.RemoteEndPoint, IPEndPoint)
            Dim a = ep.Address
            If a.IsIPv4MappedToIPv6 Then a = a.MapToIPv4()
            Return a.ToString()
        Catch
            Return "0.0.0.0"
        End Try
    End Function

    ' ========================================================================
    ' The request head
    ' ========================================================================

    Friend NotInheritable Class RequestHead
        Public RequestLine As String = ""
        Public ReadOnly Lines As New List(Of String)               ' header lines, as sent
        Private ReadOnly values As New Dictionary(Of String, String)(StringComparer.OrdinalIgnoreCase)

        Public Function Header(name As String) As String
            Dim v As String = Nothing
            Return If(values.TryGetValue(name, v), v, "")
        End Function

        Public Sub Add(line As String)
            Lines.Add(line)
            Dim colon = line.IndexOf(":"c)
            If colon <= 0 OrElse line(0) = " "c OrElse line(0) = vbTab(0) Then Return
            Dim name = line.Substring(0, colon).Trim()
            If Not values.ContainsKey(name) Then values(name) = line.Substring(colon + 1).Trim()
        End Sub
    End Class

    ' Reads up to the blank line. Nothing when the device sent junk, too much, or too slowly.
    Private Shared Async Function ReadHeadAsync(stream As Stream) As Task(Of (Head As String, Extra As Byte())?)
        Dim buffer(MaxHead - 1) As Byte
        Dim filled = 0
        Using t As New CancellationTokenSource(HeadTimeoutMs)
            Try
                Do While filled < buffer.Length
                    Dim n = Await stream.ReadAsync(buffer.AsMemory(filled), t.Token).ConfigureAwait(False)
                    If n <= 0 Then Return Nothing
                    Dim from = Math.Max(0, filled - 3)
                    filled += n
                    Dim stopAt = IndexOfBlankLine(buffer, from, filled)
                    If stopAt >= 0 Then
                        Dim head = Encoding.Latin1.GetString(buffer, 0, stopAt)
                        Dim extra = buffer.AsSpan(stopAt + 4, filled - stopAt - 4).ToArray()
                        Return (head, extra)
                    End If
                Loop
            Catch
                Return Nothing
            End Try
        End Using
        Return Nothing
    End Function

    Private Shared Function IndexOfBlankLine(b As Byte(), from As Integer, count As Integer) As Integer
        For i = from To count - 4
            If b(i) = 13 AndAlso b(i + 1) = 10 AndAlso b(i + 2) = 13 AndAlso b(i + 3) = 10 Then Return i
        Next
        Return -1
    End Function

    ' Lines are split on LF alone too, the way Python reads them, so a header hidden behind
    ' a bare LF is seen (and an X-Forwarded-For among them removed) here as well.
    Friend Shared Function ParseHead(head As String) As RequestHead
        Dim rows = head.Split(ChrW(10)).Select(Function(row) row.TrimEnd(ChrW(13))).ToList()
        If rows.Count = 0 Then Return Nothing
        Dim first = rows(0).Split(" "c)
        If first.Length <> 3 OrElse Not first(2).StartsWith("HTTP/", StringComparison.Ordinal) Then Return Nothing
        If first(0).Length = 0 OrElse Not first(0).All(Function(c) c >= "A"c AndAlso c <= "Z"c) Then Return Nothing
        Dim r As New RequestHead With {.RequestLine = rows(0)}
        For i = 1 To rows.Count - 1
            If rows(i).Length > 0 Then r.Add(rows(i))
        Next
        Return r
    End Function

    ' The head the engine gets: our X-Forwarded-For first, the device's own removed (with
    ' any folded continuation of it).
    Friend Shared Function BuildForwardHead(req As RequestHead, remote As String) As String
        Dim sb As New StringBuilder()
        sb.Append(req.RequestLine).Append(vbCrLf)
        sb.Append("X-Forwarded-For: ").Append(remote).Append(vbCrLf)
        Dim dropping = False
        For Each line In req.Lines
            Dim folded = line.Length > 0 AndAlso (line(0) = " "c OrElse line(0) = vbTab(0))
            If folded Then
                If Not dropping Then sb.Append(line).Append(vbCrLf)
                Continue For
            End If
            Dim colon = line.IndexOf(":"c)
            Dim name = If(colon > 0, line.Substring(0, colon).Trim(), "")
            dropping = name.Equals("X-Forwarded-For", StringComparison.OrdinalIgnoreCase) OrElse
                       name.Equals("Forwarded", StringComparison.OrdinalIgnoreCase) OrElse
                       name.Equals("X-Real-IP", StringComparison.OrdinalIgnoreCase)
            If Not dropping Then sb.Append(line).Append(vbCrLf)
        Next
        sb.Append(vbCrLf)
        Return sb.ToString()
    End Function

    ' ========================================================================
    ' The status screen's websocket, joined to the broker
    ' ========================================================================

    Private Async Function WebSocketAsync(stream As NetworkStream, req As RequestHead) As Task
        Dim key = req.Header("sec-websocket-key")
        If key = "" OrElse Not req.RequestLine.StartsWith("GET ", StringComparison.Ordinal) Then
            Await AnswerAsync(stream, "400 Bad Request").ConfigureAwait(False)
            Return
        End If
        ' a page from another site may not open it (cross-site websocket)
        If Not SameOrigin(req.Header("origin"), req.Header("host")) Then
            Await AnswerAsync(stream, "403 Forbidden").ConfigureAwait(False)
            Return
        End If
        Dim broker = BrokerPort
        If broker = 0 Then
            Await AnswerAsync(stream, "503 Service Unavailable").ConfigureAwait(False)
            Return
        End If

        Using upstream As New TcpClient()
            upstream.NoDelay = True
            If Not Await ConnectLocalAsync(upstream, broker).ConfigureAwait(False) Then
                Await AnswerAsync(stream, "502 Bad Gateway").ConfigureAwait(False)
                Return
            End If

            Dim offered = req.Header("sec-websocket-protocol").Split(","c).Select(Function(s) s.Trim()).Where(Function(s) s <> "").ToList()
            Dim chosen = If(offered.Contains("mqtt"), "mqtt", If(offered.Contains("mqttv3.1"), "mqttv3.1", Nothing))
            Dim answer As New StringBuilder()
            answer.Append("HTTP/1.1 101 Switching Protocols").Append(vbCrLf)
            answer.Append("Upgrade: websocket").Append(vbCrLf)
            answer.Append("Connection: Upgrade").Append(vbCrLf)
            answer.Append("Sec-WebSocket-Accept: ").Append(AcceptKey(key)).Append(vbCrLf)
            If chosen IsNot Nothing Then answer.Append("Sec-WebSocket-Protocol: ").Append(chosen).Append(vbCrLf)
            answer.Append(vbCrLf)
            Await stream.WriteAsync(Encoding.ASCII.GetBytes(answer.ToString())).ConfigureAwait(False)

            Using ws = WebSocket.CreateFromStream(stream, New WebSocketCreationOptions With {
                    .IsServer = True, .SubProtocol = chosen, .KeepAliveInterval = TimeSpan.FromSeconds(30)})
                Dim mqtt = upstream.GetStream()
                Using stopper As New CancellationTokenSource()
                    Dim toBroker = WsToTcpAsync(ws, mqtt, stopper.Token)
                    Dim toPage = TcpToWsAsync(mqtt, ws, stopper.Token)
                    Await Task.WhenAny(toBroker, toPage).ConfigureAwait(False)
                    stopper.Cancel()
                    Try
                        If ws.State = WebSocketState.Open Then
                            Using t As New CancellationTokenSource(1000)
                                Await ws.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", t.Token).ConfigureAwait(False)
                            End Using
                        End If
                    Catch
                    End Try
                End Using
            End Using
        End Using
    End Function

    Private Shared Async Function WsToTcpAsync(ws As WebSocket, tcp As Stream, token As CancellationToken) As Task
        Dim buffer(16383) As Byte
        Try
            Do
                Dim r = Await ws.ReceiveAsync(buffer.AsMemory(), token).ConfigureAwait(False)
                If r.MessageType = WebSocketMessageType.Close Then Exit Do
                If r.Count > 0 Then Await tcp.WriteAsync(buffer.AsMemory(0, r.Count), token).ConfigureAwait(False)
            Loop
        Catch
        End Try
    End Function

    Private Shared Async Function TcpToWsAsync(tcp As Stream, ws As WebSocket, token As CancellationToken) As Task
        Dim buffer(16383) As Byte
        Try
            Do
                Dim n = Await tcp.ReadAsync(buffer.AsMemory(), token).ConfigureAwait(False)
                If n <= 0 Then Exit Do
                Await ws.SendAsync(buffer.AsMemory(0, n), WebSocketMessageType.Binary, True, token).ConfigureAwait(False)
            Loop
        Catch
        End Try
    End Function

    Friend Shared Function AcceptKey(key As String) As String
        Return Convert.ToBase64String(SHA1.HashData(Encoding.ASCII.GetBytes(key.Trim() & WsGuid)))
    End Function

    ' No Origin (not a browser) is fine; a browser's must name the address it asked.
    Friend Shared Function SameOrigin(origin As String, host As String) As Boolean
        If String.IsNullOrEmpty(origin) Then Return True
        Dim u As Uri = Nothing
        If Not Uri.TryCreate(origin, UriKind.Absolute, u) Then Return False
        Dim h = host.Trim().ToLowerInvariant()
        Dim a = u.Authority.ToLowerInvariant()
        If a = h Then Return True
        ' a browser leaves the port out of Origin when it is the scheme's default
        Return u.IsDefaultPort AndAlso (h = a & ":80" OrElse h = a & ":443")
    End Function

    Private Sub Log(text As String)
        RaiseEvent LogMessage(text)
    End Sub

End Class
