Imports ArmonicoWin.Lang
Imports System.IO
Imports System.IO.Compression
Imports System.Net
Imports System.Net.Http
Imports System.Net.Http.Headers
Imports System.Security.Cryptography
Imports System.Text.Json
Imports System.Text.RegularExpressions
Imports System.Threading

' Updates from the GitHub releases of vestacorelabs/armonico, the same releases the Linux
' version updates from. Nothing is installed without the user's click:
'
'   Start()               the background check: about 60 seconds after start when the last
'                         check is more than a day old, then once a day. A newer version
'                         raises UpdateAvailable and nothing else; the window shows a dot.
'   CheckAsync()          the "Check now" button: asks GitHub and returns an UpdateInfo
'   ApplyAsync(info)      the "Update" button: downloads the right file, checks it against
'                         SHA256SUMS-windows.txt, and starts the update. Returns True when
'                         Armonico must now close (the caller then runs Application.Exit()).
'
' Its settings live in armonico.ini through the two functions given to New, so MainForm stays
' the only writer of that file: last_update_check, update_etag, update_notified (the version
' the tray balloon was shown for) and update_auto (0 turns the background check off).
'
' Which file: an installed copy (unins000.exe next to Armonico.exe) takes the installer and
' runs it silently; the installer closes Armonico, installs and starts it again. A portable
' copy takes the portable ZIP: the running Armonico.exe is renamed (Windows allows renaming a
' running program, not overwriting it), the new files are copied in, and the new copy is
' started with --updated, which waits for this one to close (see Program.vb).
'
' The engine's own "update" button (lessons/piano_game.py, /update) ends up here too, through
' whoever owns LessonHost. WriteStatusFile writes the status the engine's page reads.
Public Enum UpdateState
    Idle
    Checking
    Downloading
    Verifying
    Installing
    Done
    Failed
End Enum

Public Enum UpdateKind
    None
    Installer
    Portable
End Enum

Public NotInheritable Class UpdateInfo
    Public Property CurrentVersion As String = ""
    Public Property LatestVersion As String = ""     ' "1.1", from the tag "v1.1"
    Public Property Tag As String = ""
    Public Property IsNewer As Boolean
    Public Property ReleaseName As String = ""
    Public Property ReleaseNotes As String = ""      ' the release text, Markdown as written
    Public Property ReleaseUrl As String = ""        ' the release page, for "what's new"
    Public Property Kind As UpdateKind
    Public Property AssetName As String = ""
    Public Property AssetUrl As String = ""
    Public Property AssetSize As Long
    Public Property ChecksumUrl As String = ""
    ' Empty when the check worked. Otherwise one plain sentence to show as it is: GitHub
    ' unreachable, the hourly limit reached, a release without a Windows build, and so on.
    Public Property Problem As String = ""

    ' True when there is something newer and everything needed to install it is there.
    Public ReadOnly Property CanApply As Boolean
        Get
            Return IsNewer AndAlso Problem = "" AndAlso AssetUrl <> "" AndAlso ChecksumUrl <> ""
        End Get
    End Property
End Class

Public Class Updater
    Implements IDisposable

    Public Const Repo As String = "vestacorelabs/armonico"
    Public Const ChecksumAsset As String = "SHA256SUMS-windows.txt"
    ' Armonico-Setup-1.1-x64.exe, Armonico-Portable-1.1-arm64.zip and so on
    Private Shared ReadOnly InstallerPattern As String = $"^Armonico-Setup-[0-9.]+-{Arch}\.exe$"
    Private Shared ReadOnly PortablePattern As String = $"^Armonico-Portable-[0-9.]+-{Arch}\.zip$"
    Private Shared ReadOnly CheckEvery As TimeSpan = TimeSpan.FromHours(24)

    ' ARMONICO_UPDATE_URL points the check at another address, for testing against a copy
    ' of the API answer. Normal use never sets it.
    Private Shared ReadOnly LatestUrl As String =
        If(Environment.GetEnvironmentVariable("ARMONICO_UPDATE_URL"),
           $"https://api.github.com/repos/{Repo}/releases/latest")

    Private Shared ReadOnly CacheFile As String = Path.Combine(AppPaths.DataDir, "update-check.json")
    Private Shared ReadOnly DownloadDir As String = Path.Combine(AppPaths.DataDir, "updates")

    Public Event StateChanged(state As UpdateState, message As String)
    Public Event ProgressChanged(percent As Integer)
    ' A newer version that can be installed. FirstNotice is True once per version: the moment
    ' for the one tray balloon. Raised by the background check and by CheckAsync.
    Public Event UpdateAvailable(info As UpdateInfo, firstNotice As Boolean)
    ' After every check, the daily one included, newer or not (on the UI thread). The lesson
    ' screen's footer is kept up to date from it.
    Public Event Checked(info As UpdateInfo)

    Private ReadOnly http As HttpClient
    Private ReadOnly busy As New SemaphoreSlim(1, 1)
    Private ReadOnly ui As SynchronizationContext
    Private ReadOnly getSetting As Func(Of String, String)
    Private ReadOnly setSetting As Action(Of String, String)
    Private WithEvents timer As System.Windows.Forms.Timer

    ' The newest UpdateInfo that can be installed, or Nothing. Drives the dot on Settings.
    Public ReadOnly Property Available As UpdateInfo

    ' Create it on the UI thread: events are raised there, so handlers can touch controls.
    ' getSetting returns "" for a missing key; setSetting stores and saves.
    Public Sub New(getSetting As Func(Of String, String), setSetting As Action(Of String, String))
        Me.getSetting = getSetting
        Me.setSetting = setSetting
        ui = If(SynchronizationContext.Current, New SynchronizationContext())
        http = New HttpClient(New HttpClientHandler With {.AutomaticDecompression = DecompressionMethods.All}) With {
            .Timeout = TimeSpan.FromMinutes(10)
        }
        http.DefaultRequestHeaders.UserAgent.Add(New ProductInfoHeaderValue("Armonico", CurrentVersion))
        http.DefaultRequestHeaders.UserAgent.Add(New ProductInfoHeaderValue("(Windows)"))
    End Sub

    ' ---------------- what is running ----------------

    ' The version shared with the Linux version, from the repository's VERSION file at build
    ' time (ArmonicoWin.vbproj puts it in the assembly).
    Public Shared ReadOnly Property CurrentVersion As String
        Get
            Dim v = Application.ProductVersion
            Dim plus = v.IndexOf("+"c)
            Return If(plus >= 0, v.Substring(0, plus), v)
        End Get
    End Property

    ' The build for this processor. By the processor of Windows, not of this program: an x64
    ' copy running emulated on an ARM computer moves to the native arm64 build.
    Public Shared ReadOnly Property Arch As String
        Get
            Return If(Runtime.InteropServices.RuntimeInformation.OSArchitecture = Runtime.InteropServices.Architecture.Arm64, "arm64", "x64")
        End Get
    End Property

    ' Installed for all users (Program Files): the update then needs administrator approval.
    Public Shared ReadOnly Property IsPerMachine As Boolean
        Get
            Dim dir = AppContext.BaseDirectory
            For Each root In {Environment.SpecialFolder.ProgramFiles, Environment.SpecialFolder.ProgramFilesX86}
                Dim pf = Environment.GetFolderPath(root)
                If pf <> "" AndAlso dir.StartsWith(pf.TrimEnd("\"c) & "\", StringComparison.OrdinalIgnoreCase) Then Return True
            Next
            Return False
        End Get
    End Property

    ' The installer leaves its uninstaller next to Armonico.exe; a portable copy has none.
    Public Shared ReadOnly Property IsInstalled As Boolean
        Get
            Return File.Exists(Path.Combine(AppContext.BaseDirectory, "unins000.exe"))
        End Get
    End Property

    ' ---------------- settings of the updater itself ----------------

    ' Whether Armonico looks for a new version once a day by itself (on unless update_auto=0).
    ' A check sends GitHub nothing but the request: this connection's address and "Armonico/1.0".
    Public Property AutoCheck As Boolean
        Get
            Return getSetting("update_auto") <> "0"
        End Get
        Set(value As Boolean)
            setSetting("update_auto", If(value, "1", "0"))
        End Set
    End Property

    Public ReadOnly Property LastCheck As DateTime?
        Get
            Dim t As DateTime
            If DateTime.TryParse(getSetting("last_update_check"), Globalization.CultureInfo.InvariantCulture,
                                 Globalization.DateTimeStyles.AdjustToUniversal Or Globalization.DateTimeStyles.AssumeUniversal, t) Then Return t
            Return Nothing
        End Get
    End Property

    ' ---------------- the background check ----------------

    Public Sub Start()
        If timer IsNot Nothing Then Return
        timer = New System.Windows.Forms.Timer With {.Interval = 60 * 1000}     ' the first look, a minute after start
        timer.Start()
    End Sub

    Private Async Sub timer_Tick(sender As Object, e As EventArgs) Handles timer.Tick
        timer.Interval = 60 * 60 * 1000                                  ' then hourly: is a day over?
        If Not AutoCheck Then Return
        Dim last = LastCheck
        If last.HasValue AndAlso DateTime.UtcNow - last.Value < CheckEvery AndAlso DateTime.UtcNow >= last.Value Then Return
        Try
            Await CheckAsync()
        Catch
        End Try
    End Sub

    ' ---------------- checking ----------------

    ' The "Check now" button. Never throws: a failure comes back in UpdateInfo.Problem.
    Public Async Function CheckAsync(Optional ct As CancellationToken = Nothing) As Task(Of UpdateInfo)
        Dim info As New UpdateInfo With {.CurrentVersion = CurrentVersion}
        Raise(UpdateState.Checking, T("upd_checking"))
        Try
            Dim body = Await GetLatestAsync(ct)
            ReadRelease(body, info)
            setSetting("last_update_check", DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", Globalization.CultureInfo.InvariantCulture))
        Catch ex As OperationCanceledException When ct.IsCancellationRequested
            Throw
        Catch ex As UpdateProblem
            info.Problem = ex.Message
        Catch ex As Exception
            info.Problem = T("upd_noanswer", ex.Message)
        End Try
        _Available = If(info.CanApply, info, Nothing)
        If info.Problem <> "" Then
            Raise(UpdateState.Failed, info.Problem)
        ElseIf info.IsNewer Then
            Raise(UpdateState.Idle, T("upd_available", info.LatestVersion))
            Dim first = getSetting("update_notified") <> info.LatestVersion
            If first Then setSetting("update_notified", info.LatestVersion)
            ui.Post(Sub(o) RaiseEvent UpdateAvailable(info, first), Nothing)
        Else
            Raise(UpdateState.Idle, T("upd_newest"))
        End If
        ui.Post(Sub(o) RaiseEvent Checked(info), Nothing)
        Return info
    End Function

    ' GitHub allows 60 questions an hour per address without a login. The answer is kept with
    ' its ETag, and asking again with If-None-Match costs nothing when nothing changed (304).
    Private Async Function GetLatestAsync(ct As CancellationToken) As Task(Of String)
        Using req As New HttpRequestMessage(HttpMethod.Get, LatestUrl)
            req.Headers.Accept.ParseAdd("application/vnd.github+json")
            req.Headers.Add("X-GitHub-Api-Version", "2022-11-28")
            Dim etag = getSetting("update_etag")
            Dim cached = ReadCachedBody()
            If etag <> "" AndAlso cached <> "" Then req.Headers.TryAddWithoutValidation("If-None-Match", etag)
            Using cts = CancellationTokenSource.CreateLinkedTokenSource(ct)
                cts.CancelAfter(TimeSpan.FromSeconds(20))
                Using resp = Await http.SendAsync(req, cts.Token)
                    Select Case resp.StatusCode
                        Case HttpStatusCode.NotModified
                            Return cached
                        Case HttpStatusCode.NotFound
                            Throw New UpdateProblem(T("upd_no_release"))
                        Case HttpStatusCode.Forbidden, HttpStatusCode.TooManyRequests
                            Throw New UpdateProblem(RateLimitText(resp))
                    End Select
                    If Not resp.IsSuccessStatusCode Then
                        Throw New UpdateProblem(T("upd_http", $"{CInt(resp.StatusCode)} {resp.ReasonPhrase}"))
                    End If
                    Dim body = Await resp.Content.ReadAsStringAsync(cts.Token)
                    Dim newTag = If(resp.Headers.ETag?.ToString(), "")
                    WriteCachedBody(body)
                    setSetting("update_etag", newTag)
                    Return body
                End Using
            End Using
        End Using
    End Function

    Private Shared Function RateLimitText(resp As HttpResponseMessage) As String
        Dim values As IEnumerable(Of String) = Nothing
        Dim reset As Long
        If resp.Headers.TryGetValues("X-RateLimit-Reset", values) AndAlso Long.TryParse(values.FirstOrDefault(), reset) Then
            Dim at = DateTimeOffset.FromUnixTimeSeconds(reset).ToLocalTime()
            Return T("upd_rate_at", at.ToString("HH:mm"))
        End If
        Return T("upd_rate")
    End Function

    Private Shared Sub ReadRelease(body As String, info As UpdateInfo)
        Using doc = JsonDocument.Parse(body)
            Dim root = doc.RootElement
            info.Tag = Str(root, "tag_name")
            info.LatestVersion = info.Tag.TrimStart("v"c, "V"c)
            info.ReleaseName = Str(root, "name")
            info.ReleaseNotes = Str(root, "body")
            info.ReleaseUrl = Str(root, "html_url")
            If Not IsVersion(info.LatestVersion) Then
                Throw New UpdateProblem(T("upd_badtag", info.Tag))
            End If
            info.IsNewer = CompareVersions(info.LatestVersion, info.CurrentVersion) > 0
            If Not info.IsNewer Then Return

            info.Kind = If(IsInstalled, UpdateKind.Installer, UpdateKind.Portable)
            Dim wanted = If(info.Kind = UpdateKind.Installer, InstallerPattern, PortablePattern)
            Dim assets As JsonElement
            If root.TryGetProperty("assets", assets) AndAlso assets.ValueKind = JsonValueKind.Array Then
                For Each a In assets.EnumerateArray()
                    Dim name = Str(a, "name")
                    Dim url = Str(a, "browser_download_url")
                    If name = ChecksumAsset Then info.ChecksumUrl = url
                    If Regex.IsMatch(name, wanted) Then
                        info.AssetName = name
                        info.AssetUrl = url
                        Dim size As JsonElement
                        If a.TryGetProperty("size", size) AndAlso size.ValueKind = JsonValueKind.Number Then info.AssetSize = size.GetInt64()
                    End If
                Next
            End If
            If info.AssetUrl = "" Then
                info.Problem = T("upd_nowin", info.LatestVersion)
            ElseIf info.ChecksumUrl = "" Then
                info.Problem = T("upd_nosums", info.LatestVersion, ChecksumAsset)
            End If
        End Using
    End Sub

    Private Shared Function Str(e As JsonElement, name As String) As String
        Dim v As JsonElement
        If e.TryGetProperty(name, v) AndAlso v.ValueKind = JsonValueKind.String Then Return v.GetString()
        Return ""
    End Function

    ' ---------------- versions ----------------

    ' The rule of VERSION and of the Linux updater: numbers separated by dots, compared one by
    ' one, a missing number counting as 0 (1.0 = 1.0.0 < 1.0.1 < 1.1).
    Public Shared Function IsVersion(v As String) As Boolean
        Return Regex.IsMatch(If(v, ""), "^[0-9]+(\.[0-9]+){0,3}$")
    End Function

    Public Shared Function CompareVersions(a As String, b As String) As Integer
        Dim pa = Parts(a), pb = Parts(b)
        For i = 0 To Math.Max(pa.Count, pb.Count) - 1
            Dim x = If(i < pa.Count, pa(i), 0), y = If(i < pb.Count, pb(i), 0)
            If x <> y Then Return x.CompareTo(y)
        Next
        Return 0
    End Function

    Private Shared Function Parts(v As String) As List(Of Integer)
        Dim result As New List(Of Integer)
        For Each m As Match In Regex.Matches(If(v, ""), "\d+")
            Dim n As Integer
            result.Add(If(Integer.TryParse(m.Value, n), n, 0))
            If result.Count = 4 Then Exit For
        Next
        Return result
    End Function

    ' ---------------- installing ----------------

    ' Downloads, verifies and starts the update. True means: close Armonico now.
    ' False means nothing was changed, and StateChanged said why.
    Public Async Function ApplyAsync(info As UpdateInfo, Optional ct As CancellationToken = Nothing) As Task(Of Boolean)
        If info Is Nothing OrElse Not info.CanApply Then
            Raise(UpdateState.Failed, If(info?.Problem, T("upd_nothing")))
            Return False
        End If
        If Not Await busy.WaitAsync(0, ct) Then Return False
        Try
            Dim downloaded = Await DownloadAsync(info, ct)
            Raise(UpdateState.Installing, T("upd_installing", info.LatestVersion))
            If info.Kind = UpdateKind.Installer Then
                StartInstaller(downloaded)
            Else
                SwapPortable(downloaded)
            End If
            Raise(UpdateState.Done, T("upd_done", info.LatestVersion))
            Return True
        Catch ex As OperationCanceledException When ct.IsCancellationRequested
            Raise(UpdateState.Idle, T("upd_cancelled"))
            Return False
        Catch ex As UpdateProblem
            Raise(UpdateState.Failed, ex.Message)
            Return False
        Catch ex As Exception
            Raise(UpdateState.Failed, T("upd_failed", ex.Message))
            Return False
        Finally
            busy.Release()
        End Try
    End Function

    Private Async Function DownloadAsync(info As UpdateInfo, ct As CancellationToken) As Task(Of String)
        ' only one update's files are ever kept
        Try
            If Directory.Exists(DownloadDir) Then Directory.Delete(DownloadDir, True)
        Catch
        End Try
        Directory.CreateDirectory(DownloadDir)

        Raise(UpdateState.Downloading, T("upd_downloading", info.AssetName))
        Dim sums = Await http.GetStringAsync(info.ChecksumUrl, ct)
        Dim want = ExpectedHash(sums, info.AssetName)
        If want = "" Then Throw New UpdateProblem(T("upd_notlisted", ChecksumAsset, info.AssetName))

        Dim target = Path.Combine(DownloadDir, info.AssetName)
        Dim part = target & ".part"
        Using resp = Await http.GetAsync(info.AssetUrl, HttpCompletionOption.ResponseHeadersRead, ct)
            If Not resp.IsSuccessStatusCode Then Throw New UpdateProblem(T("upd_dlfailed", CInt(resp.StatusCode)))
            Dim total = If(resp.Content.Headers.ContentLength, info.AssetSize)
            Using src = Await resp.Content.ReadAsStreamAsync(ct),
                  dst As New FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None)
                Dim buf(81919) As Byte
                Dim done As Long = 0, lastPercent = -1
                Do
                    Dim n = Await src.ReadAsync(buf.AsMemory(), ct)
                    If n = 0 Then Exit Do
                    Await dst.WriteAsync(buf.AsMemory(0, n), ct)
                    done += n
                    If total > 0 Then
                        Dim p = CInt(Math.Min(100, done * 100 \ total))
                        If p <> lastPercent Then lastPercent = p : RaiseProgress(p)
                    End If
                Loop
            End Using
        End Using

        Raise(UpdateState.Verifying, T("upd_verifying"))
        Dim got As String
        Using f = File.OpenRead(part)
            got = Convert.ToHexString(Await SHA256.HashDataAsync(f, ct)).ToLowerInvariant()
        End Using
        If got <> want Then
            File.Delete(part)
            Throw New UpdateProblem(T("upd_mismatch"))
        End If
        File.Move(part, target, True)
        Return target
    End Function

    ' sha256sum format: "<64 hex>  <name>" (a "*" before the name marks binary mode).
    Friend Shared Function ExpectedHash(sums As String, assetName As String) As String
        For Each line In sums.Split({vbCr, vbLf}, StringSplitOptions.RemoveEmptyEntries)
            Dim m = Regex.Match(line.Trim(), "^([0-9a-fA-F]{64})\s+\*?(.+)$")
            If m.Success AndAlso m.Groups(2).Value.Trim() = assetName Then Return m.Groups(1).Value.ToLowerInvariant()
        Next
        Return ""
    End Function

    ' The installer closes Armonico itself (it sets the exit event, see Program.vb) and starts
    ' it again because of /RELAUNCH. It keeps the scope of the copy that runs now: a per-user
    ' copy updates without a prompt, an all-users copy asks Windows for administrator approval.
    Private Shared Sub StartInstaller(setup As String)
        Dim log = Path.Combine(DownloadDir, "install.log")
        Dim perMachine = IsPerMachine
        Dim args = String.Join(" ", {"/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH",
                                     If(perMachine, "/ALLUSERS", "/CURRENTUSER"), $"""/LOG={log}"""})
        Dim psi As New ProcessStartInfo(setup, args) With {.WorkingDirectory = DownloadDir}
        If perMachine Then
            psi.UseShellExecute = True
            psi.Verb = "runas"
        End If
        Try
            Process.Start(psi)?.Dispose()
        Catch ex As ComponentModel.Win32Exception When ex.NativeErrorCode = 1223
            Throw New UpdateProblem(T("upd_uac"))        ' the UAC prompt was answered No
        End Try
    End Sub

    ' The portable ZIP holds one folder with Armonico.exe and its files. Data is not in that
    ' folder (it is in %LOCALAPPDATA%\Armonico), so every file in it can be replaced.
    Private Shared Sub SwapPortable(zip As String)
        Dim appDir = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar)
        Dim exe = Environment.ProcessPath
        Dim unpacked = Path.Combine(DownloadDir, "unpacked")
        ZipFile.ExtractToDirectory(zip, unpacked, True)
        Dim newExe = Directory.GetFiles(unpacked, "Armonico.exe", SearchOption.AllDirectories).
                     OrderBy(Function(f) f.Length).FirstOrDefault()
        If newExe Is Nothing Then Throw New UpdateProblem(T("upd_nozipexe"))
        Dim newDir = Path.GetDirectoryName(newExe)

        Dim probe = Path.Combine(appDir, ".armonico-write-test")
        Try
            File.WriteAllText(probe, "")
            File.Delete(probe)
        Catch ex As Exception
            Throw New UpdateProblem(T("upd_readonly", appDir))
        End Try

        ' Windows refuses to overwrite a running program but lets it be renamed.
        Dim old = exe & ".old"
        Try
            If File.Exists(old) Then File.Delete(old)
        Catch
            old = exe & "." & DateTime.Now.Ticks.ToString() & ".old"
        End Try
        File.Move(exe, old)
        Try
            For Each f In Directory.GetFiles(newDir, "*", SearchOption.AllDirectories)
                Dim rel = Path.GetRelativePath(newDir, f)
                Dim dest = Path.Combine(appDir, rel)
                Directory.CreateDirectory(Path.GetDirectoryName(dest))
                File.Copy(f, dest, True)
            Next
        Catch
            ' put the running version back, so the folder still starts
            Try
                If File.Exists(exe) Then File.Delete(exe)
                File.Move(old, exe)
            Catch
            End Try
            Throw
        End Try

        Dim psi As New ProcessStartInfo(exe) With {.UseShellExecute = False, .WorkingDirectory = appDir}
        psi.ArgumentList.Add("--updated")
        Process.Start(psi)?.Dispose()
    End Sub

    ' Program.vb calls this when started with --updated: removes the renamed old program and
    ' the downloaded files. Errors are ignored; the next update tries again.
    ' The old program may still be ending for a few seconds after it let go of the mutex, and
    ' Windows keeps its file locked until then, so this keeps trying in the background.
    Public Shared Sub CleanUpAfterUpdate()
        Task.Run(Async Function()
                     For attempt = 1 To 40
                         Dim left = 0
                         Try
                             For Each f In Directory.GetFiles(AppContext.BaseDirectory, "Armonico.exe*.old")
                                 Try
                                     File.Delete(f)
                                 Catch
                                     left += 1
                                 End Try
                             Next
                             If Directory.Exists(DownloadDir) Then Directory.Delete(DownloadDir, True)
                         Catch
                             left += 1
                         End Try
                         If left = 0 Then Return
                         Await Task.Delay(500)
                     Next
                 End Function)
    End Sub

    ' ---------------- the engine's update status ----------------

    ' The status file in the format setup/update.sh writes on Linux and the lesson page reads:
    ' {"state": "running" | "done" | "failed", "message": "...", "time": <unix seconds>}
    Public Shared Sub WriteStatusFile(path As String, state As UpdateState, message As String)
        Dim s As String
        Select Case state
            Case UpdateState.Done : s = "done"
            Case UpdateState.Failed : s = "failed"
            Case Else : s = "running"
        End Select
        Dim json = JsonSerializer.Serialize(New Dictionary(Of String, Object) From {
            {"state", s}, {"message", message}, {"time", DateTimeOffset.UtcNow.ToUnixTimeSeconds()}})
        Try
            Dim tmp = path & ".tmp"
            File.WriteAllText(tmp, json & vbLf)
            File.Move(tmp, path, True)
        Catch
        End Try
    End Sub

    ' ---------------- small helpers ----------------

    Private Sub Raise(state As UpdateState, message As String)
        ui.Post(Sub(o) RaiseEvent StateChanged(state, message), Nothing)
    End Sub

    Private Sub RaiseProgress(percent As Integer)
        ui.Post(Sub(o) RaiseEvent ProgressChanged(percent), Nothing)
    End Sub

    ' The last answer from GitHub, so a 304 (nothing changed) can be read again.
    Private Shared Function ReadCachedBody() As String
        Try
            Return If(File.Exists(CacheFile), File.ReadAllText(CacheFile), "")
        Catch
            Return ""
        End Try
    End Function

    Private Shared Sub WriteCachedBody(body As String)
        Try
            Directory.CreateDirectory(AppPaths.DataDir)
            File.WriteAllText(CacheFile, body)
        Catch
        End Try
    End Sub

    Public Sub Dispose() Implements IDisposable.Dispose
        timer?.Dispose()
        http.Dispose()
        busy.Dispose()
    End Sub

    Private NotInheritable Class UpdateProblem
        Inherits Exception
        Public Sub New(message As String)
            MyBase.New(message)
        End Sub
    End Class

End Class
