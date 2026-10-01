Imports System.IO
Imports System.Net
Imports System.Net.Http
Imports System.Net.Sockets
Imports System.Net.WebSockets
Imports System.Reflection
Imports System.Text
Imports System.Text.Json
Imports System.Threading
Imports ArmonicoWin

' Runs the lesson engine the way Armonico does and checks, over real sockets:
'   1. LAN off: only 127.0.0.1 answers, this PC needs no code, python.exe is on 127.0.0.1
'   2. the status screen: page, login with a token, the engine's stream through the door, live notes
'   3. the update hand-off (offer, check, request, status)
'   4. LAN on: the LAN address answers, a request without the code gets 401, the right
'      code gives a pass, 127.0.0.1 still needs none, python.exe still only on 127.0.0.1
'   5. the fullscreen rules (FullscreenController, and LessonWindow itself)
'   6. the QR code (written to qr.png for an outside decoder)
Module Program

    Private failures As Integer
    Private ReadOnly log As New List(Of String)

    Sub Check(ok As Boolean, what As String)
        Console.WriteLine(If(ok, "PASS ", "FAIL ") & what)
        If Not ok Then failures += 1
    End Sub

    <STAThread>
    Function Main(args As String()) As Integer
        Application.SetHighDpiMode(HighDpiMode.SystemAware)
        If args.Length > 0 AndAlso args(0) = "--shots" Then Return Shots()
        If args.Length > 0 AndAlso args(0) = "--serve" Then Return Serve(If(args.Length > 1, CInt(args(1)), 120), args.Contains("--lan"))
        Try
            FullscreenChecks()
            Using host As New LessonHost()
                AddHandler host.LogMessage, Sub(t)
                                                SyncLock log
                                                    log.Add(t)
                                                End SyncLock
                                            End Sub
                host.Start(36, 96, "en")
                Dim until = DateTime.UtcNow.AddSeconds(120)
                Do While host.State <> LessonEngineState.Running AndAlso DateTime.UtcNow < until
                    Thread.Sleep(250)
                Loop
                Check(host.State = LessonEngineState.Running, "engine running (" & host.State.ToString() & ")")
                If host.State = LessonEngineState.Running Then
                    EngineChecks(host)
                    LessonWindowCheck(host)
                End If
                host.Stop()
            End Using
            QrCheck()
        Catch ex As Exception
            Check(False, "unexpected: " & ex.ToString())
        End Try
        SyncLock log
            File.WriteAllLines("lesson-tests.log", log)
        End SyncLock
        Console.WriteLine(If(failures = 0, "ALL PASSED", failures & " FAILED"))
        Return If(failures = 0, 0, 1)
    End Function

    ' Starts the engine and its door and waits, for probing from outside (curl, a browser).
    Function Serve(seconds As Integer, lan As Boolean) As Integer
        Using host As New LessonHost()
            AddHandler host.LogMessage, Sub(t) Console.WriteLine(t)
            host.SetLanAccess(lan)
            host.Start(36, 96, "en")
            Dim until = DateTime.UtcNow.AddSeconds(seconds)
            Dim said = False
            Do While DateTime.UtcNow < until
                If Not said AndAlso host.State = LessonEngineState.Running Then
                    said = True
                    Console.WriteLine("READY " & host.Url & " lan=" & host.LanUrl & " code=" & host.ScreenCode)
                End If
                If said Then host.MidiIn(&H90, 60 + DateTime.UtcNow.Second Mod 12, 90)
                Thread.Sleep(1000)
            Loop
            host.Stop()
        End Using
        Return 0
    End Function

    ' Pictures of the two "Phones and tablets" windows, English and Hebrew, LAN on.
    Function Shots() As Integer
        Brand.LoadFonts()
        Using host As New LessonHost()
            host.SetLanAccess(True)
            host.Start(36, 96, "en")
            Dim until = DateTime.UtcNow.AddSeconds(90)
            Do While host.State <> LessonEngineState.Running AndAlso DateTime.UtcNow < until
                Thread.Sleep(250)
            Loop
            For Each he In {False, True}
                Lang.Hebrew = he
                Dim tag = If(he, "he", "en")
                Using d As New LanAccessDialog(host)
                    d.Show() : Application.DoEvents() : Thread.Sleep(300) : Application.DoEvents()
                    Using bmp As New Bitmap(d.Width, d.Height)
                        d.DrawToBitmap(bmp, New Rectangle(0, 0, d.Width, d.Height))
                        bmp.Save($"lan-{tag}.png")
                    End Using
                    d.Close()
                End Using
                Using f As New FirewallNotice()
                    f.Show() : Application.DoEvents() : Thread.Sleep(200) : Application.DoEvents()
                    Using bmp As New Bitmap(f.Width, f.Height)
                        f.DrawToBitmap(bmp, New Rectangle(0, 0, f.Width, f.Height))
                        bmp.Save($"fw-{tag}.png")
                    End Using
                    f.Close()
                End Using
            Next
            host.Stop()
        End Using
        Return 0
    End Function

    ' ---------------------------------------------------------------- engine
    Sub EngineChecks(host As LessonHost)
        Dim local = host.Url
        Dim port = New Uri(local).Port
        Dim enginePort = EnginePortFromLog()
        Console.WriteLine($"door {local}  engine port {enginePort}  LAN address {LanNetwork.BestAddress()}")
        Check(LogHas("Lesson screen: http://127.0.0.1:"), "engine log names 127.0.0.1, not a LAN address")

        ' 1. LAN off
        Check(Not host.LanAccess AndAlso host.LanUrl = "", "LAN off by default")
        Check(ReadText(Path.Combine(AppPaths.DataDir, "code_enabled")).Trim() = "off", "code off while LAN is off")
        Check(HttpGet(local & "api/overview").Status = 200, "this PC reads without a code")
        Dim lan = LanNetwork.BestAddress()
        If lan <> "" Then
            Check(Not CanConnect(lan, port), $"LAN off: {lan}:{port} refuses")
            Check(Not CanConnect(lan, enginePort), $"python.exe not on {lan}:{enginePort}")
        Else
            Check(False, "no LAN address found to test with")
        End If

        ' 2. status screen
        Dim page = HttpGet(host.StatusUrl)
        Check(page.Status = 200 AndAlso page.Body.Contains("api/status-stream"), "status page served (the Linux page, reading the engine's stream)")
        Dim login = HttpGet(local & "api/status-login")
        Check(login.Status = 200 AndAlso login.Body.Contains("""prefix"": """ & Topics.Root & "/"""), "status login gives a token for " & Topics.Root & "/")
        StatusStreamCheck(host, "127.0.0.1", port, TokenOf(login.Body))

        ' 3. updates
        UpdateChecks(host, local)

        ' 4. LAN on
        Check(host.SetLanAccess(True), "LAN switch on")
        Check(host.LanAccess AndAlso host.LanUrl <> "", "LAN address shown: " & host.LanUrl)
        Check(ReadText(Path.Combine(AppPaths.DataDir, "code_enabled")).Trim() = "on", "code on with LAN")
        Check(New Uri(host.Url).Port = port, "same port after opening to the LAN")
        If lan <> "" Then
            Dim base = $"http://{lan}:{port}/"
            Check(HttpGet(base).Status = 200, "LAN: the page itself loads (it asks for the code)")
            Check(HttpPost(base & "code/new", "{}").Status = 401, "LAN: POST without the code gets 401")
            Check(HttpGet(base & "api/overview").Status = 401, "LAN: read without the code gets 401")
            Check(HttpGet(base & "api/status-login").Status = 401, "LAN: broker login without the code gets 401")
            Check(HttpPost(base & "code", "{""code"": ""000000""}", spoof:="127.0.0.1").Status <> 200 OrElse host.ScreenCode = "000000", "LAN: a forged X-Forwarded-For does not count")
            Dim good = HttpPost(base & "code", "{""code"": """ & host.ScreenCode & """}")
            Check(good.Status = 200 AndAlso good.Cookie.Contains("armonico_pass="), "LAN: the right code gives a pass")
            Dim cookie = good.Cookie.Split(";"c)(0)
            Check(HttpGet(base & "api/overview", cookie).Status = 200, "LAN: with the pass it reads")
            Check(HttpGet(local & "api/overview").Status = 200, "this PC still needs no code with LAN on")
            Check(Not CanConnect(lan, enginePort), "LAN on: python.exe still not on the LAN")
            Dim old = host.ScreenCode
            Dim fresh = host.NewScreenCode()
            Check(fresh <> old AndAlso fresh.Length = 6, "new code drawn")
            Check(HttpPost(base & "code", "{""code"": """ & old & """}").Status = 401, "LAN: the old code is refused")
            Dim lanLogin = HttpGet(base & "api/status-login", cookie)
            StatusStreamCheck(host, lan, port, TokenOf(lanLogin.Body))
        End If
        Check(host.SetLanAccess(False), "LAN switch off")
        If lan <> "" Then Check(Not CanConnect(lan, port), "LAN off again: refuses")
        Check(HttpGet(local & "api/overview").Status = 200, "this PC still served after closing")
        Check(ReadText(Path.Combine(AppPaths.DataDir, "edit-mode")) = "" AndAlso
              Not File.Exists(Path.Combine(AppPaths.DataDir, "edit-mode")), "no edit-mode flag")
        Dim pageHtml = HttpGet(local).Body
        Check(pageHtml.Contains("const EDIT_ALLOWED = false"), "edit tools not offered on the page")
    End Sub

    ' The status screen reads the engine's /api/status-stream (server-sent events) through the
    ' door, with the token /api/status-login gave it.
    Sub StatusStreamCheck(host As LessonHost, address As String, port As Integer, token As String)
        Check(token <> "", $"status token given ({address})")
        Dim url = $"http://{address}:{port}/api/status-stream?t=" & Uri.EscapeDataString(token)
        Dim seen As New StringBuilder()
        Using client As New HttpClient() With {.Timeout = Timeout.InfiniteTimeSpan}
            Try
                Using cts As New CancellationTokenSource(6000)
                    Using answer = client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, cts.Token).GetAwaiter().GetResult()
                        Check(answer.StatusCode = HttpStatusCode.OK, $"status stream open ({address})")
                        Using stream = answer.Content.ReadAsStream(cts.Token)
                            host.MidiIn(&H90, 60, 100)
                            host.Mirror(Topics.Root & "/play/status", "playing", True)
                            Dim buffer(4095) As Byte
                            Do While Not (seen.ToString().Contains("notes") AndAlso seen.ToString().Contains("playing"))
                                Dim n = stream.ReadAsync(buffer.AsMemory(), cts.Token).AsTask().GetAwaiter().GetResult()
                                If n <= 0 Then Exit Do
                                seen.Append(Encoding.UTF8.GetString(buffer, 0, n))
                            Loop
                        End Using
                    End Using
                End Using
            Catch ex As Exception When TypeOf ex.GetBaseException() Is OperationCanceledException OrElse TypeOf ex.GetBaseException() Is IOException
            End Try
        End Using
        Dim text = seen.ToString()
        Check(text.Contains(Topics.Root & "/notes") AndAlso text.Contains("60"), $"live note reached the status screen ({address})")
        Check(text.Contains(Topics.Root & "/play/status"), $"the app's own state reached it ({address})")
        Check(HttpGet($"http://{address}:{port}/api/status-stream?t=wrong").Status = 401, $"a stream without the right token gets 401 ({address})")
    End Sub

    Function TokenOf(json As String) As String
        Try
            Using d = JsonDocument.Parse(json)
                Dim t As JsonElement
                If d.RootElement.TryGetProperty("token", t) Then Return t.GetString()
            End Using
        Catch
        End Try
        Return ""
    End Function

    Sub UpdateChecks(host As LessonHost, local As String)
        Dim requested As String = Nothing
        Dim checkedCount = 0
        AddHandler host.UpdateRequested, Sub(v) requested = v
        AddHandler host.UpdateCheckRequested, Sub()
                                                  Interlocked.Increment(checkedCount)
                                                  host.SetUpdateOffer("9.9", "")
                                              End Sub
        host.SetUpdateOffer("0.0.1", "")
        Dim u = HttpGet(local & "api/update")
        Check(u.Body.Contains("""via"": ""app""") AndAlso u.Body.Contains("""available"": false"), "update: no newer version, via app")
        Check(u.Body.Contains("""version"": """ & host.AppVersion & """"), "footer version is the app's (" & host.AppVersion & ")")
        Dim forced = HttpGet(local & "api/update?force")
        Check(checkedCount >= 1 AndAlso forced.Body.Contains("""latest"": ""9.9""") AndAlso forced.Body.Contains("""available"": true"), "update: 'check' asks the app and shows its answer")
        Dim r = HttpPost(local & "update", "{}")
        Check(r.Status = 202, "update: install accepted (" & r.Status & " " & r.Body & ")")
        Dim until = DateTime.UtcNow.AddSeconds(4)
        Do While requested Is Nothing AndAlso DateTime.UtcNow < until
            Thread.Sleep(100)
        Loop
        Check(requested = "9.9", "update: UpdateRequested raised with 9.9")
        host.SetUpdateStatus("running", "Downloading 9.9")
        Check(HttpGet(local & "api/update").Body.Contains("Downloading 9.9"), "update: the state reaches the screen")
        host.SetUpdateStatus("failed", "The download was damaged")
        Check(Not File.Exists(Path.Combine(AppPaths.DataDir, "update-request")), "update: request cleared after failure")
        host.SetUpdateStatus("", "")
        host.SetUpdateOffer("0.0.1", "")
    End Sub

    ' ---------------------------------------------------------------- windows
    Sub FullscreenChecks()
        Check(FullscreenController.Decide(False, Keys.F11) = FullscreenAction.Toggle, "rule: F11 in a window enters")
        Check(FullscreenController.Decide(True, Keys.F11) = FullscreenAction.Toggle, "rule: F11 in fullscreen leaves")
        Check(FullscreenController.Decide(True, Keys.Escape) = FullscreenAction.LeaveAndPass, "rule: Esc leaves fullscreen, page still gets it")
        Check(FullscreenController.Decide(False, Keys.Escape) = FullscreenAction.None, "rule: Esc in a window does nothing")
        Check(FullscreenController.Decide(True, Keys.F11 Or Keys.Shift) = FullscreenAction.None, "rule: Shift+F11 does nothing")
        Check(FullscreenController.Decide(True, Keys.A) = FullscreenAction.None, "rule: other keys do nothing")

        Using f As New Form() With {.StartPosition = FormStartPosition.Manual}
            Dim scr = Screen.PrimaryScreen
            Dim def = FullscreenController.DefaultWindow(scr)
            f.Bounds = def
            Dim c As New FullscreenController(f, def)
            f.Show()
            Application.DoEvents()
            c.Enter()
            Application.DoEvents()
            Check(c.IsFullscreen AndAlso f.FormBorderStyle = FormBorderStyle.None AndAlso f.Bounds = scr.Bounds, $"enter: borderless, whole screen incl. taskbar ({f.Bounds} = {scr.Bounds})")
            Check(c.HandleKey(Keys.F11) AndAlso Not c.IsFullscreen AndAlso f.FormBorderStyle = FormBorderStyle.Sizable, "F11: an ordinary window")
            Check(f.Bounds.Size = def.Size, $"F11: back to the window size ({f.Bounds.Size})")
            Check(Not c.HandleKey(Keys.Escape) AndAlso Not c.IsFullscreen, "Esc in a window: nothing")
            Check(c.HandleKey(Keys.F11) AndAlso c.IsFullscreen AndAlso f.Bounds = scr.Bounds, "F11: fullscreen again")
            Check(Not c.HandleKey(Keys.Escape) AndAlso Not c.IsFullscreen AndAlso f.FormBorderStyle = FormBorderStyle.Sizable, "Esc: leaves fullscreen, key passed on")
        End Using
    End Sub

    Sub LessonWindowCheck(host As LessonHost)
        Using owner As New Form() With {.ShowInTaskbar = False}
            owner.Show()
            LessonWindow.ShowFor(host, owner)
            Dim until = DateTime.UtcNow.AddSeconds(3)
            Do While DateTime.UtcNow < until
                Application.DoEvents()
                Thread.Sleep(20)
            Loop
            Dim w = Application.OpenForms.OfType(Of LessonWindow)().FirstOrDefault()
            Check(w IsNot Nothing, "lesson window opened")
            If w Is Nothing Then Return
            Dim scr = Screen.FromControl(owner)
            Check(w.IsFullscreen AndAlso w.FormBorderStyle = FormBorderStyle.None AndAlso w.Bounds = scr.Bounds, $"lesson window opens fullscreen ({w.Bounds})")
            Dim pck = GetType(LessonWindow).GetMethod("ProcessCmdKey", BindingFlags.Instance Or BindingFlags.NonPublic)
            Dim m = Message.Create(w.Handle, &H100, New IntPtr(Keys.F11), IntPtr.Zero)
            Dim handled = CBool(pck.Invoke(w, New Object() {m, Keys.F11}))
            Application.DoEvents()
            Check(handled AndAlso Not w.IsFullscreen AndAlso w.FormBorderStyle = FormBorderStyle.Sizable, "lesson window: F11 gives a window")
            handled = CBool(pck.Invoke(w, New Object() {m, Keys.F11}))
            Application.DoEvents()
            Check(w.IsFullscreen, "lesson window: F11 back to fullscreen")
            handled = CBool(pck.Invoke(w, New Object() {m, Keys.Escape}))
            Application.DoEvents()
            Check(Not handled AndAlso Not w.IsFullscreen, "lesson window: Esc leaves fullscreen, page still gets Esc")
            w.Close()
            Application.DoEvents()
            LessonWindow.ShowFor(host, owner)
            Application.DoEvents()
            Thread.Sleep(300)
            Application.DoEvents()
            Dim again = Application.OpenForms.OfType(Of LessonWindow)().FirstOrDefault()
            Check(again IsNot Nothing AndAlso again.IsFullscreen, "lesson window: opens fullscreen again (nothing remembered)")
            again?.Close()
        End Using
    End Sub

    Sub QrCheck()
        Dim url = "http://192.168.1.20:8099/"
        Using bmp = LanNetwork.QrImage(url, 240, Color.Black)
            bmp.Save("qr.png", Drawing.Imaging.ImageFormat.Png)
            Check(bmp.Width > 100, "QR drawn (qr.png) for " & url)
        End Using
    End Sub

    ' ---------------------------------------------------------------- helpers
    Structure Answer
        Public Status As Integer
        Public Body As String
        Public Cookie As String
    End Structure

    Private ReadOnly client As New HttpClient(New HttpClientHandler With {.UseCookies = False, .UseProxy = False}) With {.Timeout = TimeSpan.FromSeconds(15)}

    Function HttpGet(url As String, Optional cookie As String = Nothing) As Answer
        Dim req As New HttpRequestMessage(HttpMethod.Get, url)
        If cookie IsNot Nothing Then req.Headers.Add("Cookie", cookie)
        Return Send(req)
    End Function

    Function HttpPost(url As String, json As String, Optional spoof As String = Nothing) As Answer
        Dim req As New HttpRequestMessage(HttpMethod.Post, url) With {.Content = New StringContent(json, Encoding.UTF8, "application/json")}
        If spoof IsNot Nothing Then req.Headers.Add("X-Forwarded-For", spoof)
        Return Send(req)
    End Function

    Function Send(req As HttpRequestMessage) As Answer
        Try
            Using r = client.Send(req)
                Dim cookie = If(r.Headers.Contains("Set-Cookie"), String.Join(";", r.Headers.GetValues("Set-Cookie")), "")
                Return New Answer With {.Status = CInt(r.StatusCode), .Body = r.Content.ReadAsStringAsync().Result, .Cookie = cookie}
            End Using
        Catch ex As Exception
            Return New Answer With {.Status = -1, .Body = ex.GetBaseException().Message, .Cookie = ""}
        End Try
    End Function

    Function CanConnect(address As String, port As Integer) As Boolean
        If port <= 0 Then Return False
        Using c As New TcpClient()
            Try
                Return c.ConnectAsync(address, port).Wait(1500) AndAlso c.Connected
            Catch
                Return False
            End Try
        End Using
    End Function

    Function LogHas(part As String) As Boolean
        SyncLock log
            Return log.Any(Function(l) l.Contains(part))
        End SyncLock
    End Function

    Function EnginePortFromLog() As Integer
        SyncLock log
            For Each l In log
                Dim i = l.IndexOf("Lesson screen: http://")
                If i >= 0 Then
                    Dim u As Uri = Nothing
                    If Uri.TryCreate(l.Substring(i + 15).Trim(), UriKind.Absolute, u) Then Return u.Port
                End If
            Next
        End SyncLock
        Return 0
    End Function

    Function ReadText(p As String) As String
        Try
            Return File.ReadAllText(p)
        Catch
            Return ""
        End Try
    End Function

    Function PassOf(json As String) As String
        Try
            Using d = JsonDocument.Parse(json)
                Return d.RootElement.GetProperty("pass").GetString()
            End Using
        Catch
            Return "?"
        End Try
    End Function

    Function UserOf(json As String) As String
        Try
            Using d = JsonDocument.Parse(json)
                Return d.RootElement.GetProperty("user").GetString()
            End Using
        Catch
            Return "?"
        End Try
    End Function

    ' A minimal MQTT 3.1.1 client: just enough to log in and subscribe.
    Function MqttConnect(user As String, pass As String) As Byte()
        Dim body As New List(Of Byte)
        body.AddRange(Str("MQTT")) : body.Add(4) : body.Add(&HC2) : body.Add(0) : body.Add(30)
        body.AddRange(Str("lesson-tests")) : body.AddRange(Str(user)) : body.AddRange(Str(pass))
        Return Packet(&H10, body)
    End Function

    Function MqttSubscribe(topic As String) As Byte()
        Dim body As New List(Of Byte) From {0, 1}
        body.AddRange(Str(topic)) : body.Add(0)
        Return Packet(&H82, body)
    End Function

    Function Str(s As String) As Byte()
        Dim b = Encoding.UTF8.GetBytes(s)
        Dim r As New List(Of Byte) From {CByte(b.Length >> 8), CByte(b.Length And &HFF)}
        r.AddRange(b)
        Return r.ToArray()
    End Function

    Function Packet(kind As Byte, body As List(Of Byte)) As Byte()
        Dim r As New List(Of Byte) From {kind}
        Dim n = body.Count
        Do
            Dim d = n Mod 128
            n \= 128
            r.Add(CByte(If(n > 0, d Or 128, d)))
        Loop While n > 0
        r.AddRange(body)
        Return r.ToArray()
    End Function

    Sub Send(ws As ClientWebSocket, data As Byte())
        ws.SendAsync(New ArraySegment(Of Byte)(data), WebSocketMessageType.Binary, True, CancellationToken.None).Wait(3000)
    End Sub

    ' Cancelling a ClientWebSocket read aborts the socket, so one reader runs per socket and
    ' Receive waits on what it collected.
    Private ReadOnly inbox As New Dictionary(Of ClientWebSocket, Concurrent.BlockingCollection(Of Byte()))

    Function Receive(ws As ClientWebSocket, ms As Integer) As Byte()
        Dim q As Concurrent.BlockingCollection(Of Byte()) = Nothing
        SyncLock inbox
            If Not inbox.TryGetValue(ws, q) Then
                q = New Concurrent.BlockingCollection(Of Byte())()
                inbox(ws) = q
                Dim box = q
                Task.Run(Async Function()
                             Dim buf(65535) As Byte
                             Try
                                 Do While ws.State = WebSocketState.Open
                                     Dim r = Await ws.ReceiveAsync(New ArraySegment(Of Byte)(buf), CancellationToken.None)
                                     If r.MessageType = WebSocketMessageType.Close Then Exit Do
                                     box.Add(buf.Take(r.Count).ToArray())
                                 Loop
                             Catch
                             End Try
                         End Function)
            End If
        End SyncLock
        Dim got As Byte() = Nothing
        Return If(q.TryTake(got, ms), got, Array.Empty(Of Byte)())
    End Function

End Module
