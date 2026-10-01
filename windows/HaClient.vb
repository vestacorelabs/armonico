Imports System.Net
Imports System.Net.Http
Imports System.Net.NetworkInformation
Imports System.Net.Sockets
Imports System.Net.WebSockets
Imports System.Text
Imports System.Text.Json.Nodes
Imports System.Threading

' Talking to Home Assistant: the same two doors setup/ha_setup.py uses on Linux.
'   REST       https://developers.home-assistant.io/docs/api/rest  (config, states, automations, config flows)
'   WebSocket  https://developers.home-assistant.io/docs/api/websocket (users, helpers, blueprints,
'              the entity registry, and "supervisor/api", the way to the Mosquitto app)
' Both carry the same long-lived access token. The token stays in memory only.

' What went wrong, in a form the wizard can put into words.
Public Enum HaErrorKind
    Other
    TokenRefused     ' 401, or auth_invalid on the WebSocket
    Unreachable      ' nothing answers at that address
    Http             ' an answer with an error code
    NoAddress        ' no address was given or found
End Enum

Public Class HaError
    Inherits Exception

    Public ReadOnly Property Kind As HaErrorKind
    Public ReadOnly Property Status As Integer

    Public Sub New(message As String, Optional kind As HaErrorKind = HaErrorKind.Other, Optional status As Integer = 0)
        MyBase.New(message)
        Me.Kind = kind
        Me.Status = status
    End Sub
End Class

Public Class HaClient
    Implements IDisposable

    Public ReadOnly Property Url As String
    Private ReadOnly token As String
    Private ReadOnly http As HttpClient
    Private ws As ClientWebSocket
    Private nextId As Integer
    ' One WebSocket call at a time: the answers are matched by id, and the reader is not shared.
    Private ReadOnly gate As New SemaphoreSlim(1, 1)

    Public Sub New(address As String, accessToken As String, Optional handler As HttpMessageHandler = Nothing)
        Url = NormalizeUrl(address)
        token = DedupeToken(If(accessToken, "").Trim())
        If token = "" Then Throw New HaError("The access token is empty", HaErrorKind.TokenRefused)
        http = If(handler Is Nothing, New HttpClient(), New HttpClient(handler))
        http.Timeout = Timeout.InfiniteTimeSpan      ' every call sets its own
    End Sub

    ' ---------------------------------------------------------------- addresses

    ' 192.168.1.5 and homeassistant.local become http://...:8123. A full address stays as typed.
    Public Shared Function NormalizeUrl(raw As String) As String
        raw = If(raw, "").Trim().TrimEnd("/"c)
        If raw = "" Then Throw New HaError("The Home Assistant address is empty")
        Dim bare = Not raw.Contains("://")
        If bare Then raw = "http://" & raw
        Dim u As Uri = Nothing
        If Not Uri.TryCreate(raw, UriKind.Absolute, u) OrElse (u.Scheme <> "http" AndAlso u.Scheme <> "https") OrElse u.Host = "" Then
            Throw New HaError("The address must look like http://192.168.1.5:8123")
        End If
        ' only a bare address gets the default port (Uri reports 80 when none was typed)
        If bare AndAlso u.IsDefaultPort Then Return "http://" & u.Host & ":8123"
        Return raw
    End Function

    ' A bare address is tried on 8123, Home Assistant's own port, and then on port 80,
    ' where a proxy in front of it answers. A full address is used as typed.
    Public Shared Function Candidates(raw As String) As List(Of String)
        raw = If(raw, "").Trim().TrimEnd("/"c)
        Dim first = NormalizeUrl(raw)
        If raw.Contains("://") Then Return New List(Of String) From {first}
        Return New List(Of String) From {first, "http://" & New Uri(first).Host}
    End Function

    ' A token pasted two or more times in a row is the same token repeated: keep one copy.
    Public Shared Function DedupeToken(t As String) As String
        For n = 8 To 2 Step -1
            If t.Length Mod n <> 0 Then Continue For
            Dim part = t.Length \ n
            If part >= 40 AndAlso String.Concat(Enumerable.Repeat(t.Substring(0, part), n)) = t Then Return t.Substring(0, part)
        Next
        Return t
    End Function

    Public ReadOnly Property Host As String
        Get
            Return New Uri(Url).Host
        End Get
    End Property

    ' ---------------------------------------------------------------- REST

    Public Async Function RestAsync(method As String, path As String, Optional body As JsonNode = Nothing,
                                    Optional timeoutSeconds As Integer = 30, Optional ct As CancellationToken = Nothing) As Task(Of JsonNode)
        Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
            cts.CancelAfter(TimeSpan.FromSeconds(timeoutSeconds))
            Using req As New HttpRequestMessage(New HttpMethod(method), Url & path)
                req.Headers.Authorization = New Headers.AuthenticationHeaderValue("Bearer", token)
                If body IsNot Nothing Then req.Content = New StringContent(body.ToJsonString(), Encoding.UTF8, "application/json")
                Dim resp As HttpResponseMessage
                Try
                    resp = Await http.SendAsync(req, cts.Token).ConfigureAwait(False)
                Catch ex As OperationCanceledException When Not ct.IsCancellationRequested
                    Throw New HaError($"Cannot reach Home Assistant at {Url}: no answer in {timeoutSeconds} s", HaErrorKind.Unreachable)
                Catch ex As HttpRequestException
                    Throw New HaError($"Cannot reach Home Assistant at {Url}: {ex.Message}", HaErrorKind.Unreachable)
                End Try
                Using resp
                    Dim text = Await resp.Content.ReadAsStringAsync(cts.Token).ConfigureAwait(False)
                    If resp.StatusCode = HttpStatusCode.Unauthorized Then
                        Throw New HaError("Home Assistant refused the token. Create a new one, and copy it whole", HaErrorKind.TokenRefused, 401)
                    End If
                    If Not resp.IsSuccessStatusCode Then
                        Dim detail = If(text.Length > 300, text.Substring(0, 300), text)
                        Throw New HaError($"Home Assistant answered {CInt(resp.StatusCode)} to {method} {path}: {detail}", HaErrorKind.Http, CInt(resp.StatusCode))
                    End If
                    If String.IsNullOrWhiteSpace(text) Then Return Nothing
                    Try
                        Return JsonNode.Parse(text)
                    Catch ex As Text.Json.JsonException
                        Throw New HaError($"Home Assistant answered {method} {path} with something that is not JSON (is this Home Assistant?)", HaErrorKind.Http, CInt(resp.StatusCode))
                    End Try
                End Using
            End Using
        End Using
    End Function

    ' ---------------------------------------------------------------- WebSocket

    Public Async Function CallAsync(type As String, Optional fields As JsonObject = Nothing,
                                    Optional waitSeconds As Integer = 120, Optional ct As CancellationToken = Nothing) As Task(Of JsonNode)
        Await gate.WaitAsync(ct).ConfigureAwait(False)
        Try
            Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
                cts.CancelAfter(TimeSpan.FromSeconds(waitSeconds))
                Try
                    If ws Is Nothing OrElse ws.State <> WebSocketState.Open Then Await ConnectWsAsync(cts.Token).ConfigureAwait(False)
                    nextId += 1
                    Dim id = nextId
                    Dim msg As New JsonObject From {{"id", id}, {"type", type}}
                    If fields IsNot Nothing Then
                        For Each kv In fields
                            msg(kv.Key) = If(kv.Value Is Nothing, Nothing, kv.Value.DeepClone())
                        Next
                    End If
                    Await SendWsAsync(msg.ToJsonString(), cts.Token).ConfigureAwait(False)
                    Do
                        Dim answer = JsonNode.Parse(Await ReceiveWsAsync(cts.Token).ConfigureAwait(False))
                        If Num(answer, "id") <> id OrElse Str(answer, "type") <> "result" Then Continue Do
                        If Not Bool(answer, "success") Then
                            Dim message = Str(answer?("error"), "message")
                            Throw New HaError(type & ": " & If(message = "", "failed", message))
                        End If
                        Return answer("result")
                    Loop
                Catch ex As OperationCanceledException When Not ct.IsCancellationRequested
                    DropWs()
                    Throw New HaError($"{type}: no answer from Home Assistant in {waitSeconds} s", HaErrorKind.Unreachable)
                Catch ex As WebSocketException
                    DropWs()
                    Throw New HaError($"The WebSocket connection to Home Assistant failed: {ex.Message}", HaErrorKind.Unreachable)
                End Try
            End Using
        Finally
            gate.Release()
        End Try
    End Function

    ' The Supervisor's own API, reached through Home Assistant (Home Assistant OS and Supervised only).
    Public Function SupervisorAsync(endpoint As String, Optional method As String = "get", Optional timeoutSeconds As Integer = 300,
                                    Optional data As JsonObject = Nothing, Optional ct As CancellationToken = Nothing) As Task(Of JsonNode)
        Dim body As New JsonObject From {{"endpoint", endpoint}, {"method", method}, {"timeout", timeoutSeconds}}
        If data IsNot Nothing Then body("data") = data
        Return CallAsync("supervisor/api", body, timeoutSeconds + 10, ct)
    End Function

    Private Async Function ConnectWsAsync(ct As CancellationToken) As Task
        DropWs()
        Dim u As New Uri(Url)
        Dim wsUrl = If(u.Scheme = "https", "wss", "ws") & "://" & u.Authority & "/api/websocket"
        Dim c As New ClientWebSocket()
        Try
            Await c.ConnectAsync(New Uri(wsUrl), ct).ConfigureAwait(False)
        Catch ex As Exception When TypeOf ex Is WebSocketException OrElse TypeOf ex Is HttpRequestException
            c.Dispose()
            Throw New HaError($"Cannot open Home Assistant's WebSocket API at {wsUrl}: {ex.Message}", HaErrorKind.Unreachable)
        End Try
        ws = c
        Dim first = JsonNode.Parse(Await ReceiveWsAsync(ct).ConfigureAwait(False))
        If Str(first, "type") <> "auth_required" Then Throw New HaError("Home Assistant did not ask for authentication")
        Await SendWsAsync(New JsonObject From {{"type", "auth"}, {"access_token", token}}.ToJsonString(), ct).ConfigureAwait(False)
        Dim reply = JsonNode.Parse(Await ReceiveWsAsync(ct).ConfigureAwait(False))
        If Str(reply, "type") <> "auth_ok" Then
            DropWs()
            Throw New HaError("Home Assistant refused the token. Create a new one, and copy it whole", HaErrorKind.TokenRefused, 401)
        End If
    End Function

    Private Function SendWsAsync(text As String, ct As CancellationToken) As Task
        Return ws.SendAsync(New ArraySegment(Of Byte)(Encoding.UTF8.GetBytes(text)), WebSocketMessageType.Text, True, ct)
    End Function

    ' One whole message: Home Assistant splits big answers (the entity registry) into several frames.
    Private Async Function ReceiveWsAsync(ct As CancellationToken) As Task(Of String)
        Dim buffer(65535) As Byte
        Using all As New IO.MemoryStream()
            Do
                Dim r = Await ws.ReceiveAsync(New ArraySegment(Of Byte)(buffer), ct).ConfigureAwait(False)
                If r.MessageType = WebSocketMessageType.Close Then
                    DropWs()
                    Throw New HaError("Home Assistant closed the connection", HaErrorKind.Unreachable)
                End If
                all.Write(buffer, 0, r.Count)
                If r.EndOfMessage Then Return Encoding.UTF8.GetString(all.ToArray())
            Loop
        End Using
    End Function

    Private Sub DropWs()
        If ws Is Nothing Then Return
        Try
            ws.Abort()
            ws.Dispose()
        Catch
        End Try
        ws = Nothing
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        DropWs()
        http.Dispose()
    End Sub

    ' ---------------------------------------------------------------- JSON helpers

    Public Shared Function Str(n As JsonNode, key As String) As String
        Dim v = TryCast(n, JsonObject)?(key)
        If v Is Nothing Then Return ""
        Dim jv = TryCast(v, JsonValue)
        If jv Is Nothing Then Return v.ToJsonString()
        Dim s As String = Nothing
        If jv.TryGetValue(s) Then Return s
        Return jv.ToJsonString()
    End Function

    Public Shared Function Num(n As JsonNode, key As String) As Long
        Dim jv = TryCast(TryCast(n, JsonObject)?(key), JsonValue)
        If jv Is Nothing Then Return 0
        Dim l As Long
        If jv.TryGetValue(l) Then Return l
        Dim i As Integer
        If jv.TryGetValue(i) Then Return i
        Dim d As Double
        If jv.TryGetValue(d) Then Return CLng(d)
        Return 0
    End Function

    Public Shared Function Bool(n As JsonNode, key As String) As Boolean
        Dim jv = TryCast(TryCast(n, JsonObject)?(key), JsonValue)
        Dim b As Boolean
        Return jv IsNot Nothing AndAlso jv.TryGetValue(b) AndAlso b
    End Function

    Public Shared Function Items(n As JsonNode) As IEnumerable(Of JsonNode)
        Dim a = TryCast(n, JsonArray)
        If a Is Nothing Then Return Array.Empty(Of JsonNode)()
        Return a.Where(Function(x) x IsNot Nothing)
    End Function

End Class

' ===========================================================================
' Finding Home Assistant on the network, like setup/find_ha.py.
'
' Home Assistant announces itself over mDNS as _home-assistant._tcp.local, and the TXT
' record carries the version, the location name and the address it wants to be opened at.
' Windows' own mDNS responder may hold UDP port 5353, so the question is sent from an
' ordinary port: a "legacy unicast" query (RFC 6762, 6.7), which responders answer
' directly to that port. A Home Assistant on this PC (Docker) answers on 127.0.0.1:8123,
' and homeassistant.local is tried by name as the last resort.
' Nothing here throws: a search that finds nothing returns an empty list.
' ===========================================================================
Public Class HaFound
    Public Property Url As String = ""
    Public Property Host As String = ""
    Public Property Name As String = ""
    Public Property Version As String = ""
    Public Property Where As String = ""       ' local, network or name
    Public Property Broker As Boolean          ' something answers on 1883 there

    Public Overrides Function ToString() As String
        Dim parts As New List(Of String) From {Url}
        If Name <> "" Then parts.Add(Name)
        If Version <> "" Then parts.Add(Version)
        Return String.Join("  ·  ", parts)
    End Function
End Class

Public NotInheritable Class HaFinder

    Public Const Service As String = "_home-assistant._tcp.local"
    Public Shared Property BrowseTime As TimeSpan = TimeSpan.FromSeconds(3)
    ' tests point these somewhere else
    Public Shared Property LocalPort As Integer = 8123
    Public Shared Property MdnsTarget As New IPEndPoint(IPAddress.Parse("224.0.0.251"), 5353)
    Public Shared Property NameToTry As String = "homeassistant.local"

    Public Shared Async Function FindAsync(Optional ct As CancellationToken = Nothing) As Task(Of List(Of HaFound))
        Dim found As New List(Of HaFound)
        Try
            If Await PortOpenAsync("127.0.0.1", LocalPort, 700).ConfigureAwait(False) Then
                found.Add(New HaFound With {.Url = $"http://127.0.0.1:{LocalPort}", .Host = "127.0.0.1", .Where = "local"})
            End If
            For Each f In Await BrowseAsync(ct).ConfigureAwait(False)
                If Not found.Any(Function(x) x.Url = f.Url) Then found.Add(f)
            Next
            If found.Count = 0 AndAlso NameToTry <> "" Then
                Dim byName = Await ByNameAsync(ct).ConfigureAwait(False)
                If byName IsNot Nothing Then found.Add(byName)
            End If
            For Each f In found
                f.Broker = Await PortOpenAsync(f.Host, 1883, 1500).ConfigureAwait(False)
            Next
        Catch ex As OperationCanceledException
        Catch
        End Try
        Return found
    End Function

    Public Shared Async Function PortOpenAsync(host As String, port As Integer, ms As Integer) As Task(Of Boolean)
        Try
            Using c As New TcpClient()
                Using cts As New CancellationTokenSource(ms)
                    Await c.ConnectAsync(host, port, cts.Token).ConfigureAwait(False)
                    Return True
                End Using
            End Using
        Catch
            Return False
        End Try
    End Function

    Private Shared Async Function ByNameAsync(ct As CancellationToken) As Task(Of HaFound)
        Try
            Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
                cts.CancelAfter(2500)
                Dim addrs = Await Dns.GetHostAddressesAsync(NameToTry, cts.Token).ConfigureAwait(False)
                Dim ip = addrs.FirstOrDefault(Function(a) a.AddressFamily = AddressFamily.InterNetwork)
                If ip Is Nothing Then Return Nothing
                If Not Await PortOpenAsync(ip.ToString(), 8123, 1500).ConfigureAwait(False) Then Return Nothing
                Return New HaFound With {.Url = $"http://{ip}:8123", .Host = ip.ToString(), .Where = "name"}
            End Using
        Catch
            Return Nothing
        End Try
    End Function

    ' One question on every network card, then every answer that arrives in BrowseTime.
    Private Shared Async Function BrowseAsync(ct As CancellationToken) As Task(Of List(Of HaFound))
        Dim result As New List(Of HaFound)
        Dim clients As New List(Of UdpClient)
        Try
            Dim locals As New List(Of IPAddress)
            Try
                For Each nic In NetworkInterface.GetAllNetworkInterfaces()
                    If nic.OperationalStatus <> OperationalStatus.Up OrElse nic.NetworkInterfaceType = NetworkInterfaceType.Loopback Then Continue For
                    For Each a In nic.GetIPProperties().UnicastAddresses
                        If a.Address.AddressFamily = AddressFamily.InterNetwork Then locals.Add(a.Address)
                    Next
                Next
            Catch
            End Try
            If locals.Count = 0 OrElse MdnsTarget.Address.Equals(IPAddress.Loopback) Then locals = New List(Of IPAddress) From {IPAddress.Any}
            Dim query = BuildQuery(Service)
            For Each local In locals
                Try
                    Dim u As New UdpClient(New IPEndPoint(local, 0))
                    clients.Add(u)
                    Await u.SendAsync(query, query.Length, MdnsTarget).ConfigureAwait(False)
                Catch
                End Try
            Next
            Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
                cts.CancelAfter(BrowseTime)
                Dim tasks = clients.Select(Function(c) ListenAsync(c, result, cts.Token)).ToArray()
                Await Task.WhenAll(tasks).ConfigureAwait(False)
            End Using
        Finally
            For Each c In clients
                c.Dispose()
            Next
        End Try
        Return result
    End Function

    Private Shared Async Function ListenAsync(c As UdpClient, result As List(Of HaFound), ct As CancellationToken) As Task
        Try
            Do
                Dim r = Await c.ReceiveAsync(ct).ConfigureAwait(False)
                For Each f In ParseAnswer(r.Buffer, r.RemoteEndPoint.Address)
                    SyncLock result
                        If Not result.Any(Function(x) x.Url = f.Url) Then result.Add(f)
                    End SyncLock
                Next
            Loop
        Catch
            ' the time is up, or the socket closed
        End Try
    End Function

    ' A DNS question for the PTR records of the service, with the "unicast response" bit set.
    Public Shared Function BuildQuery(name As String) As Byte()
        Dim b As New List(Of Byte) From {0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0}
        WriteName(b, name)
        b.AddRange({0, 12, &H80, 1})       ' type PTR, class IN with the QU bit
        Return b.ToArray()
    End Function

    Public Shared Sub WriteName(b As List(Of Byte), name As String)
        For Each label In name.TrimEnd("."c).Split("."c)
            Dim bytes = Encoding.UTF8.GetBytes(label)
            b.Add(CByte(bytes.Length))
            b.AddRange(bytes)
        Next
        b.Add(0)
    End Sub

    ' Every Home Assistant described in one mDNS answer. A broken packet gives an empty list.
    Public Shared Function ParseAnswer(p As Byte(), sender As IPAddress) As List(Of HaFound)
        Dim found As New List(Of HaFound)
        Try
            If p.Length < 12 Then Return found
            Dim qd = p(4) * 256 + p(5)
            Dim total = (p(6) * 256 + p(7)) + (p(8) * 256 + p(9)) + (p(10) * 256 + p(11))
            Dim pos = 12
            For i = 1 To qd
                ReadName(p, pos)
                pos += 4
            Next
            Dim instances As New List(Of String)
            Dim srv As New Dictionary(Of String, (Port As Integer, Target As String))(StringComparer.OrdinalIgnoreCase)
            Dim txt As New Dictionary(Of String, Dictionary(Of String, String))(StringComparer.OrdinalIgnoreCase)
            Dim a As New Dictionary(Of String, String)(StringComparer.OrdinalIgnoreCase)
            For i = 1 To total
                Dim name = ReadName(p, pos)
                Dim type = p(pos) * 256 + p(pos + 1)
                Dim len = p(pos + 8) * 256 + p(pos + 9)
                Dim data = pos + 10
                pos = data + len
                If pos > p.Length Then Exit For
                Select Case type
                    Case 12          ' PTR
                        If name.TrimEnd("."c).Equals(Service, StringComparison.OrdinalIgnoreCase) Then
                            Dim d = data
                            instances.Add(ReadName(p, d))
                        End If
                    Case 33          ' SRV: priority, weight, port, target
                        Dim d = data + 6
                        srv(name) = (p(data + 4) * 256 + p(data + 5), ReadName(p, d))
                    Case 16          ' TXT: length-prefixed key=value strings
                        Dim props As New Dictionary(Of String, String)(StringComparer.OrdinalIgnoreCase)
                        Dim d = data
                        Do While d < data + len
                            Dim l = p(d)
                            Dim s = Encoding.UTF8.GetString(p, d + 1, l)
                            Dim eq = s.IndexOf("="c)
                            If eq > 0 Then props(s.Substring(0, eq)) = s.Substring(eq + 1)
                            d += 1 + l
                        Loop
                        txt(name) = props
                    Case 1           ' A
                        If len = 4 Then a(name) = $"{p(data)}.{p(data + 1)}.{p(data + 2)}.{p(data + 3)}"
                End Select
            Next
            ' an answer may carry the SRV and TXT without the PTR (it answers a known instance)
            For Each k In srv.Keys
                If Not instances.Contains(k, StringComparer.OrdinalIgnoreCase) AndAlso k.ToLowerInvariant().Contains("_home-assistant._tcp") Then instances.Add(k)
            Next
            For Each inst In instances
                Dim port = 8123
                Dim host = sender?.ToString()
                Dim s As (Port As Integer, Target As String) = Nothing
                If srv.TryGetValue(inst, s) Then
                    port = s.Port
                    Dim ip As String = Nothing
                    If a.TryGetValue(s.Target, ip) Then host = ip
                End If
                Dim props As Dictionary(Of String, String) = Nothing
                If Not txt.TryGetValue(inst, props) Then props = New Dictionary(Of String, String)
                Dim url As String = ""
                For Each key In {"base_url", "internal_url"}
                    Dim v As String = Nothing
                    If props.TryGetValue(key, v) AndAlso (v.StartsWith("http://") OrElse v.StartsWith("https://")) Then url = v.TrimEnd("/"c) : Exit For
                Next
                If url = "" Then url = $"http://{host}:{port}"
                Dim f As New HaFound With {.Url = url, .Host = host, .Where = "network"}
                Dim val As String = Nothing
                If props.TryGetValue("version", val) Then f.Version = val
                If props.TryGetValue("location_name", val) Then f.Name = val
                If Uri.TryCreate(url, UriKind.Absolute, Nothing) Then f.Host = New Uri(url).Host
                found.Add(f)
            Next
        Catch
            ' a damaged packet: whatever was found so far
        End Try
        Return found
    End Function

    ' A DNS name, following compression pointers (with a limit, so a bad packet cannot loop).
    Private Shared Function ReadName(p As Byte(), ByRef pos As Integer) As String
        Dim labels As New List(Of String)
        Dim jumped = False
        Dim i = pos
        Dim hops = 0
        Do
            Dim l = p(i)
            If l = 0 Then
                i += 1
                Exit Do
            End If
            If (l And &HC0) = &HC0 Then
                Dim target = (l And &H3F) * 256 + p(i + 1)
                If Not jumped Then pos = i + 2
                jumped = True
                i = target
                hops += 1
                If hops > 20 Then Exit Do
                Continue Do
            End If
            labels.Add(Encoding.UTF8.GetString(p, i + 1, l))
            i += 1 + l
        Loop
        If Not jumped Then pos = i
        Return String.Join(".", labels)
    End Function

End Class
