Imports System.Buffers
Imports System.IO
Imports System.Reflection
Imports System.Security.Cryptography
Imports System.Text
Imports System.Text.Json
Imports System.Text.Json.Nodes
Imports System.Text.RegularExpressions
Imports System.Threading
Imports MQTTnet
Imports MQTTnet.Adapter
Imports MQTTnet.Formatter
Imports MQTTnet.Protocol

' The work behind the Home Assistant wizard: setup/ha_setup.py of the Linux version, in VB.
' Ported rather than run through the lesson engine's Python because that Python has no PyYAML
' and no zeroconf, it is only unpacked when lessons start (and some builds have no engine at
' all), and a port lets every step report into the wizard as it happens.
'
'   BrokerAsync     the Mosquitto app installed and running, a Home Assistant user for the
'                   piano that the broker really accepts, the MQTT integration
'   PackageAsync    the helpers, the 5 automations (with the admin secret in them), the 3
'                   blueprints, and the 28 sensors announced by MQTT discovery
'   TelegramConnectAsync   only when Home Assistant should run the bot instead of the app
'
' Nothing in Home Assistant is replaced without a copy first: an automation that was edited in
' Home Assistant, the Mosquitto app's settings and a piano user that is deleted are written to
' %LOCALAPPDATA%\Armonico\ha-backup\<date-time>\ (the Linux version's keep_edited / backup_dir).
' The package is the Linux one, converted to JSON by tools/ha-package/make-ha-json.py: the topics
' of the Windows app are the same by design, so Home Assistant cannot tell the two apart.

Public Enum HaLine
    Ok
    Warn
    Fail
    Info
End Enum

Public Class HaBrokerResult
    Public Property Host As String = ""
    Public Property Port As Integer = 1883
    Public Property User As String = ""
    Public Property Pass As String = ""
    Public Property Ok As Boolean
    Public Property Reason As String = ""
    ' Something to tell, though the broker works (the firewall rule of the built-in broker is missing).
    Public Property Note As String = ""
End Class

' Copies of what is about to change in Home Assistant, and a list of what was done.
Public Class HaBackup

    Public ReadOnly Property Folder As String
    Public ReadOnly Property Used As Boolean
        Get
            Return Directory.Exists(Folder)
        End Get
    End Property

    Public Sub New(root As String)
        Folder = Path.Combine(root, DateTime.Now.ToString("yyyyMMdd-HHmmss"))
    End Sub

    Public Sub Save(fileName As String, content As JsonNode)
        Try
            Directory.CreateDirectory(Folder)
            Dim opts As New JsonSerializerOptions With {.WriteIndented = True, .Encoder = Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping}
            File.WriteAllText(Path.Combine(Folder, fileName), If(content Is Nothing, "null", content.ToJsonString(opts)), Encoding.UTF8)
        Catch
        End Try
    End Sub

    Public Sub Note(text As String)
        Try
            Directory.CreateDirectory(Folder)
            File.AppendAllText(Path.Combine(Folder, "changes.txt"), DateTime.Now.ToString("HH:mm:ss") & "  " & text & Environment.NewLine, Encoding.UTF8)
        Catch
        End Try
    End Sub

End Class

Public Class HaSetup

    Public Event Line(kind As HaLine, text As String)

    ' The app's own Home Assistant user and broker login, as setup/ha_setup.py names them for
    ' pianoWindows/ (LOGINS): each piano has its own, so setting one up never replaces another's
    Public Const PianoDisplay As String = "Armonico Windows App"
    Public Const Mosquitto As String = "core_mosquitto"
    Public Const PianoUser As String = "armonicowindows"
    Public Const SecretPlaceholder As String = "__ARMONICO_ADMIN_SECRET__"

    Public ReadOnly Property Ha As HaClient
    Public ReadOnly Property Backup As HaBackup

    ' The MQTT port of the Mosquitto app. Changed only by tests.
    Public Property BrokerPort As Integer = 1883
    ' Every wait goes through here, so a test does not sit through minutes of them.
    Public Property Delay As Func(Of TimeSpan, CancellationToken, Task) = Function(t, c) Task.Delay(t, c)
    ' "ok", or the broker's reason for refusing. A real MQTT login by default.
    Public Property BrokerLogin As Func(Of String, Integer, String, String, CancellationToken, Task(Of String)) = AddressOf MqttLoginAsync
    ' Sends retained messages (the sensors' discovery). A real MQTT connection by default.
    Public Property Publish As Func(Of HaBrokerResult, IList(Of KeyValuePair(Of String, String)), CancellationToken, Task) = AddressOf MqttPublishAsync
    Public Property EntityWait As TimeSpan = TimeSpan.FromSeconds(40)
    Public Property FlowWait As TimeSpan = TimeSpan.FromSeconds(90)
    Public Property BotWait As TimeSpan = TimeSpan.FromSeconds(40)

    Public Sub New(client As HaClient, backupRoot As String)
        Ha = client
        Backup = New HaBackup(backupRoot)
    End Sub

    Private Sub Say(kind As HaLine, key As String, ParamArray args As Object())
        RaiseEvent Line(kind, Lang.T(key, args))
    End Sub

    Private Function Wait(seconds As Double, ct As CancellationToken) As Task
        Return Delay(TimeSpan.FromSeconds(seconds), ct)
    End Function

    ' ------------------------------------------------------------------ connecting

    ' The address as typed, then the alternatives (8123, then 80). Returns the client that
    ' answered and Home Assistant's /api/config, or throws the last error.
    Public Shared Async Function ConnectAsync(address As String, token As String, Optional handler As Net.Http.HttpMessageHandler = Nothing,
                                              Optional ct As CancellationToken = Nothing) As Task(Of (Client As HaClient, Config As JsonNode))
        Dim lastError As HaError = Nothing
        Dim candidates = HaClient.Candidates(address)
        If candidates.Count = 0 Then Throw New HaError(Lang.T("ha_e_noaddress"), HaErrorKind.NoAddress)
        For Each candidate In candidates
            Dim c As New HaClient(candidate, token, handler)
            Try
                Dim cfg = Await c.RestAsync("GET", "/api/config", Nothing, 15, ct).ConfigureAwait(False)
                Return (c, cfg)
            Catch ex As HaError
                c.Dispose()
                lastError = ex
                If ex.Kind = HaErrorKind.TokenRefused Then Exit For      ' the address is right, the token is not
            Catch
                c.Dispose()                 ' cancelled, or anything else: no client is left open
                Throw
            End Try
        Next
        Throw If(lastError, New HaError("Home Assistant could not be reached", HaErrorKind.Unreachable))
    End Function

    ' ------------------------------------------------------------------ the broker

    ' The Mosquitto app's details, or Nothing when this Home Assistant has no Supervisor
    ' (Container or Core: no apps, so the broker is the user's own).
    Public Async Function MosquittoInfoAsync(Optional ct As CancellationToken = Nothing) As Task(Of JsonNode)
        Try
            Return Await Ha.SupervisorAsync($"/addons/{Mosquitto}/info", ct:=ct).ConfigureAwait(False)
        Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
            Return Nothing
        End Try
    End Function

    ' Mosquitto app installed and running, a user for the piano, the MQTT integration.
    ' Returns Nothing when there are no apps.
    Public Async Function BrokerAsync(Optional ct As CancellationToken = Nothing) As Task(Of HaBrokerResult)
        Dim info = Await MosquittoInfoAsync(ct).ConfigureAwait(False)
        If info Is Nothing Then
            Say(HaLine.Fail, "ha_no_apps")
            Return Nothing
        End If
        Backup.Save("mosquitto-app.json", New JsonObject From {
            {"state", info("state")?.DeepClone()}, {"version", info("version")?.DeepClone()}, {"boot", info("boot")?.DeepClone()},
            {"network", info("network")?.DeepClone()}, {"options", info("options")?.DeepClone()}})
        If HaClient.Str(info, "state") = "" OrElse HaClient.Str(info, "version") = "" Then
            Say(HaLine.Info, "ha_installing_mosquitto")
            Await Ha.SupervisorAsync($"/addons/{Mosquitto}/install", "post", 600, ct:=ct).ConfigureAwait(False)
            Backup.Note("installed the Mosquitto broker app")
            info = Await Ha.SupervisorAsync($"/addons/{Mosquitto}/info", ct:=ct).ConfigureAwait(False)
        End If
        If HaClient.Str(info, "state") <> "started" Then
            Await Ha.SupervisorAsync($"/addons/{Mosquitto}/start", "post", 120, ct:=ct).ConfigureAwait(False)
            Backup.Note("started the Mosquitto broker app")
            Say(HaLine.Ok, "ha_mosquitto_running")
        Else
            Say(HaLine.Ok, "ha_mosquitto_was_running")
        End If
        If HaClient.Str(info, "boot") <> "auto" Then
            Try
                Await Ha.SupervisorAsync($"/addons/{Mosquitto}/options", "post", 60, New JsonObject From {{"boot", "auto"}}, ct).ConfigureAwait(False)
                Backup.Note("Mosquitto app: start on boot")
            Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
            End Try
        End If

        Dim login = Await ProvisionLoginAsync(ct).ConfigureAwait(False)
        login.Host = Ha.Host
        login.Port = BrokerPort
        If Not login.Ok Then
            Say(HaLine.Warn, "ha_login_refused", login.Reason)
            Return login
        End If
        Say(HaLine.Ok, "ha_login_ok", login.User)
        If Not Await MqttEntryExistsAsync(ct).ConfigureAwait(False) Then
            Say(HaLine.Info, "ha_connecting_mqtt")
            Await ConnectHaMqttAsync(login.User, login.Pass, ct).ConfigureAwait(False)
        End If
        If Await MqttEntryExistsAsync(ct).ConfigureAwait(False) Then
            Say(HaLine.Ok, "ha_mqtt_ok")
        Else
            Say(HaLine.Warn, "ha_mqtt_manual")
        End If
        Return login
    End Function

    ' The Supervisor remembers the last password that worked for a user name and refuses a new
    ' one for the same name at once; the broker keeps that refusal for 5 minutes. So the cache is
    ' cleared before every attempt, a fresh password is used each time, and after four attempts a
    ' numbered name. The whole story is in ha_setup.py, next to LOGIN_VARIANTS.
    Private Shared ReadOnly LoginNames As String() = {PianoUser, PianoUser, PianoUser, PianoUser, PianoUser & "2", PianoUser & "3"}

    Private Async Function ProvisionLoginAsync(ct As CancellationToken) As Task(Of HaBrokerResult)
        Await Wait(20, ct).ConfigureAwait(False)       ' the app's login check needs a moment after a (re)start
        Dim result As New HaBrokerResult With {.Reason = "no answer"}
        For attempt = 1 To LoginNames.Length
            result.User = LoginNames(attempt - 1)
            result.Pass = RandomNumberGenerator.GetHexString(24, True)
            Await ClearLoginCacheAsync(ct).ConfigureAwait(False)
            Try
                Await MakePianoUserAsync(result.User, result.Pass, ct).ConfigureAwait(False)
            Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
                Say(HaLine.Info, "ha_login_attempt", attempt, LoginNames.Length, result.User, ex.Message)
                Continue For
            End Try
            Await Wait(3, ct).ConfigureAwait(False)
            result.Reason = Await BrokerLogin(Ha.Host, BrokerPort, result.User, result.Pass, ct).ConfigureAwait(False)
            Say(HaLine.Info, "ha_login_attempt", attempt, LoginNames.Length, result.User,
                If(result.Reason = "ok", Lang.T("ha_broker_accepts"), result.Reason))
            If result.Reason = "ok" Then
                result.Ok = True
                Return result
            End If
            Await Wait(12, ct).ConfigureAwait(False)
        Next
        Try
            Return Await LocalLoginAsync(ct).ConfigureAwait(False)
        Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
            Say(HaLine.Info, "ha_local_login_failed", ex.Message)
            Return result
        End Try
    End Function

    Private Async Function ClearLoginCacheAsync(ct As CancellationToken) As Task(Of Boolean)
        Try
            Await Ha.SupervisorAsync("/auth/cache", "delete", 30, ct:=ct).ConfigureAwait(False)
            Return True
        Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
            Return False          ' an install without a Supervisor has no such cache
        End Try
    End Function

    ' The piano's own Home Assistant user. A person's account is never touched: only a user this
    ' setup made before (same display name, not an administrator, not the owner) is replaced,
    ' and its record goes to the backup first.
    Private Async Function MakePianoUserAsync(username As String, password As String, ct As CancellationToken) As Task
        For Each old In HaClient.Items(Await Ha.CallAsync("config/auth/list", ct:=ct).ConfigureAwait(False))
            Dim groups = HaClient.Items(old("group_ids")).Select(Function(g) g.ToString()).ToList()
            If HaClient.Str(old, "name") = PianoDisplay AndAlso Not HaClient.Bool(old, "system_generated") AndAlso
               Not HaClient.Bool(old, "is_owner") AndAlso Not groups.Contains("system-admin") Then
                Backup.Save($"user-{HaClient.Str(old, "id")}.json", old.DeepClone())
                Backup.Note($"deleted the earlier piano user {HaClient.Str(old, "id")}")
                Await Ha.CallAsync("config/auth/delete", New JsonObject From {{"user_id", HaClient.Str(old, "id")}}, ct:=ct).ConfigureAwait(False)
            End If
        Next
        Dim created = Await Ha.CallAsync("config/auth/create", New JsonObject From {
            {"name", PianoDisplay}, {"group_ids", New JsonArray("system-users")}}, ct:=ct).ConfigureAwait(False)
        Dim userId = HaClient.Str(created?("user"), "id")
        Await Ha.CallAsync("config/auth_provider/homeassistant/create", New JsonObject From {
            {"user_id", userId}, {"username", username}, {"password", password}}, ct:=ct).ConfigureAwait(False)
        Backup.Note($"created the piano user {username} ({userId})")
    End Function

    ' The Mosquitto app's own "logins" option, checked by the broker itself. Setting it restarts the app.
    Private Async Function LocalLoginAsync(ct As CancellationToken) As Task(Of HaBrokerResult)
        Dim result As New HaBrokerResult With {.User = PianoUser & "local", .Pass = RandomNumberGenerator.GetHexString(24, True), .Reason = "no answer"}
        Dim info = Await Ha.SupervisorAsync($"/addons/{Mosquitto}/info", ct:=ct).ConfigureAwait(False)
        Dim options = If(TryCast(info("options")?.DeepClone(), JsonObject), New JsonObject())
        Dim logins As New JsonArray()
        For Each x In HaClient.Items(options("logins"))
            If Not HaClient.Str(x, "username").StartsWith(PianoUser) Then logins.Add(x.DeepClone())
        Next
        logins.Add(New JsonObject From {{"username", result.User}, {"password", result.Pass}})
        options("logins") = logins
        Say(HaLine.Info, "ha_local_login")
        Await Ha.SupervisorAsync($"/addons/{Mosquitto}/options", "post", 60, New JsonObject From {{"options", options}}, ct).ConfigureAwait(False)
        Await Ha.SupervisorAsync($"/addons/{Mosquitto}/restart", "post", 240, ct:=ct).ConfigureAwait(False)
        Backup.Note("Mosquitto app: added the login " & result.User)
        Await Wait(10, ct).ConfigureAwait(False)
        For attempt = 1 To 6
            result.Reason = Await BrokerLogin(Ha.Host, BrokerPort, result.User, result.Pass, ct).ConfigureAwait(False)
            Say(HaLine.Info, "ha_local_attempt", attempt, If(result.Reason = "ok", Lang.T("ha_broker_accepts"), result.Reason))
            If result.Reason = "ok" Then
                result.Ok = True
                Return result
            End If
            Await Wait(10, ct).ConfigureAwait(False)
        Next
        Return result
    End Function

    Public Async Function MqttEntryExistsAsync(Optional ct As CancellationToken = Nothing) As Task(Of Boolean)
        Return HaClient.Items(Await Ha.RestAsync("GET", "/api/config/config_entries/entry", ct:=ct).ConfigureAwait(False)).
            Any(Function(e) HaClient.Str(e, "domain") = "mqtt")
    End Function

    ' The MQTT integration, first the way the interface adds it (deterministic, and Home
    ' Assistant's answer can be shown), then the app's own discovered "Configure" card.
    Private Async Function ConnectHaMqttAsync(username As String, password As String, ct As CancellationToken) As Task(Of Boolean)
        For attempt = 1 To 3
            If Await MqttEntryExistsAsync(ct).ConfigureAwait(False) Then Return True
            Dim detail As String
            Try
                detail = Await AddMqttByHandAsync(username, password, "core-mosquitto", 1883, ct).ConfigureAwait(False)
            Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
                detail = ex.Message
            End Try
            If detail = "" Then
                Backup.Note("added the MQTT integration")
                Return True
            End If
            Say(HaLine.Info, "ha_mqtt_attempt", attempt, detail)
            Await Wait(5, ct).ConfigureAwait(False)
        Next
        Say(HaLine.Info, "ha_mqtt_card")
        Dim deadline = DateTime.UtcNow + FlowWait
        Do While DateTime.UtcNow < deadline AndAlso Not Await MqttEntryExistsAsync(ct).ConfigureAwait(False)
            Dim flows As New List(Of JsonNode)
            Try
                flows = HaClient.Items(Await Ha.CallAsync("config_entries/flow/progress", ct:=ct).ConfigureAwait(False)).
                    Where(Function(f) HaClient.Str(f, "handler") = "mqtt").ToList()
            Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
            End Try
            If flows.Count > 0 Then
                Try
                    Dim stepAnswer = Await Ha.RestAsync("POST", "/api/config/config_entries/flow/" & HaClient.Str(flows(0), "flow_id"), New JsonObject(), ct:=ct).ConfigureAwait(False)
                    If HaClient.Str(stepAnswer, "type") = "create_entry" Then Return True
                Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
                End Try
            End If
            Await Wait(6, ct).ConfigureAwait(False)
        Loop
        Return Await MqttEntryExistsAsync(ct).ConfigureAwait(False)
    End Function

    ' Returns "" when the integration was created, otherwise what Home Assistant answered.
    Public Async Function AddMqttByHandAsync(username As String, password As String, broker As String, port As Integer, ct As CancellationToken) As Task(Of String)
        Dim flow = Await Ha.RestAsync("POST", "/api/config/config_entries/flow", New JsonObject From {{"handler", "mqtt"}, {"show_advanced_options", False}}, ct:=ct).ConfigureAwait(False)
        For i = 1 To 6
            Dim kind = HaClient.Str(flow, "type")
            If kind = "create_entry" Then Return ""
            If kind = "abort" Then Return Lang.T("ha_e_abort", HaClient.Str(flow, "reason"))
            Dim flowId = HaClient.Str(flow, "flow_id")
            If kind = "" OrElse flowId = "" Then Return "unexpected answer: " & Clip(flow?.ToJsonString(), 150)
            Dim url = "/api/config/config_entries/flow/" & flowId
            If kind = "menu" Then
                Dim options = HaClient.Items(flow("menu_options")).Select(Function(o) o.ToString()).ToList()
                flow = Await Ha.RestAsync("POST", url, New JsonObject From {{"next_step_id", If(options.Contains("broker"), "broker", options.FirstOrDefault())}}, 20, ct).ConfigureAwait(False)
                Continue For
            End If
            Dim schema = HaClient.Items(flow("data_schema")).ToList()
            If schema.Any(Function(f) HaClient.Str(f, "name") = "broker") Then
                Dim payload As New JsonObject From {{"broker", broker}, {"port", port}, {"username", username}, {"password", password}}
                ' Home Assistant 2026.9 added a section "other_settings" with two required settings
                ' (set_client_cert, set_ca_cert). A broker on port 1883 has neither.
                For Each f In schema
                    If HaClient.Str(f, "type") <> "expandable" Then Continue For
                    Dim section As New JsonObject()
                    For Each subField In HaClient.Items(f("schema"))
                        If HaClient.Bool(subField, "required") Then section(HaClient.Str(subField, "name")) = PlainValue(HaClient.Str(subField, "name"), subField)
                    Next
                    payload(HaClient.Str(f, "name")) = section
                Next
                For tries = 1 To 4
                    Try
                        flow = Await Ha.RestAsync("POST", url, payload, 40, ct).ConfigureAwait(False)
                        Exit For
                    Catch ex As HaError When ex.Kind = HaErrorKind.Http
                        If Not AddMissingKeys(payload, ex.Message) Then Throw
                    End Try
                Next
            Else
                flow = Await Ha.RestAsync("POST", url, New JsonObject(), 20, ct).ConfigureAwait(False)
            End If
            Dim errors = TryCast(flow?("errors"), JsonObject)
            If errors IsNot Nothing AndAlso errors.Count > 0 Then Return Lang.T("ha_e_mqtt_connect", broker, port, errors.ToJsonString())
        Next
        Return If(HaClient.Str(flow, "type") = "create_entry", "", "the setup did not finish: " & Clip(flow?.ToJsonString(), 150))
    End Function

    ' "required key not provided at 'section.key'": that key is added with its plain value.
    Private Shared Function AddMissingKeys(payload As JsonObject, message As String) As Boolean
        Dim text = message.Replace("\'", "'")
        Dim added = False
        For Each m As Match In Regex.Matches(text, "required key not provided at '([a-z_]+)\.([a-z_]+)'")
            Dim section = TryCast(payload(m.Groups(1).Value), JsonObject)
            If section Is Nothing Then
                section = New JsonObject()
                payload(m.Groups(1).Value) = section
            End If
            If Not section.ContainsKey(m.Groups(2).Value) Then
                section(m.Groups(2).Value) = PlainValue(m.Groups(2).Value, Nothing)
                added = True
            End If
        Next
        Dim whole = Regex.Matches(text, """errors"":\{""([a-z_]+)"":""required key not provided""").Cast(Of Match)().
            Concat(Regex.Matches(text, "required key not provided at '([a-z_]+)'").Cast(Of Match)())
        For Each m In whole
            If Not payload.ContainsKey(m.Groups(1).Value) Then
                payload(m.Groups(1).Value) = New JsonObject()
                added = True
            End If
        Next
        Return added
    End Function

    ' The plain value of a setting that has to be given, for a broker without certificates.
    Private Shared Function PlainValue(name As String, field As JsonNode) As JsonNode
        If name = "set_client_cert" Then Return JsonValue.Create(False)
        If name = "set_ca_cert" Then Return JsonValue.Create("off")
        Dim obj = TryCast(field, JsonObject)
        If obj IsNot Nothing AndAlso obj.ContainsKey("default") Then Return obj("default")?.DeepClone()
        If HaClient.Str(field, "type") = "boolean" Then Return JsonValue.Create(False)
        Dim options = HaClient.Items(obj?("options")).ToList()
        If options.Count > 0 Then
            Dim values = options.Select(Function(o) If(TypeOf o Is JsonObject, HaClient.Str(o, "value"), o.ToString())).ToList()
            Return JsonValue.Create(If(values.Contains("off"), "off", values(0)))
        End If
        Return JsonValue.Create("")
    End Function

    ' ------------------------------------------------------------------ the package

    ' piano.json with the admin secret in place of its one !secret. An automation saved through
    ' the API is plain data and cannot point at secrets.yaml, so the value itself goes in.
    Public Shared Function LoadPackage(adminSecret As String) As JsonObject
        Dim text = ReadResource("Armonico.ha.piano.json")
        If text Is Nothing Then Throw New HaError(Lang.T("ha_e_nopackage"))
        Dim escaped = JsonEncodedText.Encode(If(adminSecret, ""), Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping).ToString()
        Return CType(JsonNode.Parse(text.Replace(SecretPlaceholder, escaped)), JsonObject)
    End Function

    ' The blueprints as (file name, YAML text), sent to Home Assistant as they are.
    Public Shared Function Blueprints() As List(Of KeyValuePair(Of String, String))
        Dim list As New List(Of KeyValuePair(Of String, String))
        Dim asm = Assembly.GetExecutingAssembly()
        For Each res In asm.GetManifestResourceNames().Where(Function(n) n.StartsWith("Armonico.ha.blueprint_")).OrderBy(Function(n) n)
            list.Add(New KeyValuePair(Of String, String)(res.Substring("Armonico.ha.".Length), ReadResource(res)))
        Next
        Return list
    End Function

    Private Shared Function ReadResource(name As String) As String
        Using s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name)
            If s Is Nothing Then Return Nothing
            Using r As New StreamReader(s, Encoding.UTF8)
                Return r.ReadToEnd()
            End Using
        End Using
    End Function

    ' Helpers, automations, blueprints and sensors. The sensors are announced through the broker
    ' (MQTT discovery), so mqtt must be a login that broker accepts.
    Public Async Function PackageAsync(mqtt As HaBrokerResult, adminSecret As String, Optional ct As CancellationToken = Nothing) As Task(Of Boolean)
        Dim pkg = LoadPackage(adminSecret)
        If String.IsNullOrEmpty(adminSecret) Then Say(HaLine.Warn, "ha_no_secret")
        Dim allOk = True

        ' the helpers: skipped when they exist
        Dim states = HaClient.Items(Await Ha.RestAsync("GET", "/api/states", ct:=ct).ConfigureAwait(False)).
            Select(Function(s) HaClient.Str(s, "entity_id")).ToHashSet()
        Dim made = 0, kept = 0
        For Each domain In {"input_boolean", "input_text", "input_datetime"}
            Dim group = TryCast(pkg(domain), JsonObject)
            If group Is Nothing Then Continue For
            For Each kv In group
                If states.Contains(domain & "." & kv.Key) Then
                    kept += 1
                    Continue For
                End If
                ' the id comes from the name, as with a helper made in the interface: "Armonico Windows Alarm Stop" -> armonico_windows_alarm_stop
                Await Ha.CallAsync(domain & "/create", CType(kv.Value.DeepClone(), JsonObject), ct:=ct).ConfigureAwait(False)
                Backup.Note($"created the helper {domain}.{kv.Key}")
                made += 1
            Next
        Next
        Say(HaLine.Ok, "ha_helpers", made, kept)

        ' the automations: written under their own ids, so a second run replaces them
        Dim autos = HaClient.Items(pkg("automation")).ToList()
        Dim saved = 0
        For Each auto In autos
            Dim id = HaClient.Str(auto, "id")
            saved += Await KeepEditedAsync(auto, ct).ConfigureAwait(False)
            Await Ha.RestAsync("POST", "/api/config/automation/config/" & id, auto.DeepClone(), ct:=ct).ConfigureAwait(False)
            Backup.Note("saved the automation " & id)
        Next
        If saved > 0 Then Say(HaLine.Ok, "ha_autos_kept", saved, Backup.Folder)
        Await Wait(3, ct).ConfigureAwait(False)
        Dim loaded = HaClient.Items(Await Ha.RestAsync("GET", "/api/states", ct:=ct).ConfigureAwait(False)).
            Count(Function(s) HaClient.Str(s, "entity_id").StartsWith("automation.armonico_windows_"))
        If loaded >= autos.Count Then
            Say(HaLine.Ok, "ha_autos_ok", loaded)
        Else
            Say(HaLine.Warn, "ha_autos_not_loaded", autos.Count, loaded)
            allOk = False
        End If

        ' the blueprints
        Dim prints = Blueprints()
        For Each bp In prints
            Await Ha.CallAsync("blueprint/save", New JsonObject From {
                {"domain", "automation"}, {"path", Topics.Root & "/" & bp.Key}, {"yaml", bp.Value}, {"allow_override", True}}, ct:=ct).ConfigureAwait(False)
            Backup.Note("saved the blueprint piano/" & bp.Key)
        Next
        Say(HaLine.Ok, "ha_blueprints", prints.Count)

        ' the sensors, through the broker
        Dim sensors = HaClient.Items(pkg("mqtt")?("sensor")).ToList()
        Dim messages As New List(Of KeyValuePair(Of String, String))
        For Each s In sensors
            Dim o = CType(s.DeepClone(), JsonObject)
            ' The device is called "Armonico Windows", and Home Assistant puts it in front of the name,
            ' so the name drops its own "Armonico Windows " and default_entity_id keeps sensor.<unique_id>.
            Const deviceName As String = "Armonico Windows "
            Dim name = HaClient.Str(o, "name")
            If name.StartsWith(deviceName) Then o("name") = name.Substring(deviceName.Length)
            o("default_entity_id") = "sensor." & HaClient.Str(o, "unique_id")
            messages.Add(New KeyValuePair(Of String, String)($"homeassistant/sensor/{HaClient.Str(o, "unique_id")}/config", o.ToJsonString()))
        Next
        Try
            Await Publish(mqtt, messages, ct).ConfigureAwait(False)
        Catch ex As Exception When Not TypeOf ex Is OperationCanceledException
            Say(HaLine.Fail, "ha_discovery_failed", ex.Message)
            Return False
        End Try
        Dim fixedIds = Await FixEntityIdsAsync(sensors, ct).ConfigureAwait(False)
        If fixedIds.Done = fixedIds.Total Then
            Say(HaLine.Ok, "ha_sensors_ok", fixedIds.Total)
        Else
            Say(HaLine.Warn, "ha_sensors_some", fixedIds.Total, fixedIds.Done)
            allOk = False
        End If
        Return allOk
    End Function

    ' An automation that was changed in Home Assistant since it was saved is copied to the backup first.
    Private Async Function KeepEditedAsync(auto As JsonNode, ct As CancellationToken) As Task(Of Integer)
        Dim id = HaClient.Str(auto, "id")
        Dim old As JsonNode
        Try
            old = Await Ha.RestAsync("GET", "/api/config/automation/config/" & id, ct:=ct).ConfigureAwait(False)
        Catch ex As HaError When ex.Kind = HaErrorKind.Http
            Return 0                 ' not there yet (a first run)
        End Try
        Dim a = TryCast(old?.DeepClone(), JsonObject), b = TryCast(auto.DeepClone(), JsonObject)
        If a Is Nothing OrElse b Is Nothing Then Return 0
        a.Remove("id") : b.Remove("id")
        If JsonNode.DeepEquals(a, b) Then Return 0
        Backup.Save($"automation-{id}.json", old)
        Return 1
    End Function

    ' Home Assistant keeps the id an entity was first registered with, and older versions ignore
    ' default_entity_id, so the ids the automations use are set directly once the sensors are in.
    Private Async Function FixEntityIdsAsync(sensors As List(Of JsonNode), ct As CancellationToken) As Task(Of (Done As Integer, Total As Integer))
        Dim want = sensors.ToDictionary(Function(s) HaClient.Str(s, "unique_id"), Function(s) "sensor." & HaClient.Str(s, "unique_id"))
        Dim done As New HashSet(Of String)
        Dim deadline = DateTime.UtcNow + EntityWait
        Do While DateTime.UtcNow < deadline AndAlso done.Count < want.Count
            For Each e In HaClient.Items(Await Ha.CallAsync("config/entity_registry/list", ct:=ct).ConfigureAwait(False))
                Dim uid = HaClient.Str(e, "unique_id")
                If HaClient.Str(e, "platform") <> "mqtt" OrElse Not want.ContainsKey(uid) OrElse done.Contains(uid) Then Continue For
                If HaClient.Str(e, "entity_id") = want(uid) Then
                    done.Add(uid)
                    Continue For
                End If
                Try
                    Await Ha.CallAsync("config/entity_registry/update", New JsonObject From {
                        {"entity_id", HaClient.Str(e, "entity_id")}, {"new_entity_id", want(uid)}}, ct:=ct).ConfigureAwait(False)
                    Backup.Note($"renamed {HaClient.Str(e, "entity_id")} to {want(uid)}")
                    done.Add(uid)
                Catch ex As HaError When ex.Kind <> HaErrorKind.TokenRefused
                    ' the wanted id is taken: left as it is, and reported
                End Try
            Next
            If done.Count < want.Count Then Await Wait(2, ct).ConfigureAwait(False)
        Loop
        Return (done.Count, want.Count)
    End Function

    ' ------------------------------------------------------------------ Telegram in Home Assistant

    ' The Telegram bots Home Assistant already runs: (entry id, title, state).
    Public Async Function TelegramEntriesAsync(Optional ct As CancellationToken = Nothing) As Task(Of List(Of (Id As String, Title As String, State As String)))
        Return HaClient.Items(Await Ha.RestAsync("GET", "/api/config/config_entries/entry", ct:=ct).ConfigureAwait(False)).
            Where(Function(e) HaClient.Str(e, "domain") = "telegram_bot").
            Select(Function(e) (HaClient.Str(e, "entry_id"), HaClient.Str(e, "title"), HaClient.Str(e, "state"))).ToList()
    End Function

    ' The Telegram bot integration in polling mode, with the chats that may use it (they are
    ' sub-entries of the bot's entry). Only when Home Assistant should run the bot: two programs
    ' reading one bot make Telegram answer 409 to one of them.
    Public Async Function TelegramConnectAsync(token As String, chats As IList(Of Long), Optional endpoint As String = Nothing,
                                               Optional ct As CancellationToken = Nothing) As Task(Of (Ok As Boolean, Info As String))
        Dim flow = Await Ha.RestAsync("POST", "/api/config/config_entries/flow", New JsonObject From {{"handler", "telegram_bot"}, {"show_advanced_options", False}}, 60, ct).ConfigureAwait(False)
        If HaClient.Str(flow, "type") = "abort" Then Return (False, Lang.T("ha_e_abort", HaClient.Str(flow, "reason")))
        Dim payload As New JsonObject()
        For Each f In HaClient.Items(flow("data_schema"))
            Dim name = HaClient.Str(f, "name")
            If name = "platform" Then
                payload(name) = "polling"            ' needs no address from outside
            ElseIf name = "api_key" Then
                payload(name) = token
            ElseIf HaClient.Str(f, "type") = "expandable" Then
                Dim section As New JsonObject()
                For Each subField In HaClient.Items(f("schema"))
                    Dim subName = HaClient.Str(subField, "name")
                    If subName = "api_endpoint" AndAlso Not String.IsNullOrEmpty(endpoint) Then
                        section(subName) = endpoint
                    ElseIf HaClient.Bool(subField, "required") OrElse TryCast(subField, JsonObject).ContainsKey("default") Then
                        section(subName) = PlainValue(subName, subField)
                    End If
                Next
                payload(name) = section
            End If
        Next
        Dim result As JsonNode = Nothing
        For tries = 1 To 3
            Try
                result = Await Ha.RestAsync("POST", "/api/config/config_entries/flow/" & HaClient.Str(flow, "flow_id"), payload, 120, ct).ConfigureAwait(False)
                Exit For
            Catch ex As HaError When ex.Kind = HaErrorKind.Http
                If Not AddMissingKeys(payload, ex.Message) Then Return (False, ex.Message)
            End Try
        Next
        If result Is Nothing Then Return (False, "Home Assistant did not take the bot")
        Dim entryId As String
        If HaClient.Str(result, "type") = "abort" Then
            Dim reason = HaClient.Str(result, "reason")
            If reason <> "already_configured" Then Return (False, Lang.T("ha_e_abort", reason))
            Dim found = Await TelegramEntriesAsync(ct).ConfigureAwait(False)
            If found.Count <> 1 Then Return (False, Lang.T("ha_e_tg_many"))
            entryId = found(0).Id
            Say(HaLine.Ok, "ha_tg_already")
        ElseIf TryCast(result("errors"), JsonObject)?.Count > 0 Then
            Return (False, "Home Assistant refused the bot: " & result("errors").ToJsonString())
        Else
            entryId = HaClient.Str(result("result"), "entry_id")
            If entryId = "" Then Return (False, "unexpected answer: " & Clip(result.ToJsonString(), 150))
            Backup.Note("added the Telegram bot integration " & entryId)
            Say(HaLine.Ok, "ha_tg_added", HaClient.Str(result, "title"))
        End If
        ' the chats can only be added to a bot that is running
        Dim deadline = DateTime.UtcNow + BotWait
        Dim running = False
        Do While DateTime.UtcNow < deadline
            If (Await TelegramEntriesAsync(ct).ConfigureAwait(False)).Any(Function(e) e.Id = entryId AndAlso e.State = "loaded") Then running = True : Exit Do
            Await Wait(2, ct).ConfigureAwait(False)
        Loop
        If Not running Then Return (False, Lang.T("ha_e_tg_notstarted"))
        For Each chat In chats
            Dim subFlow = Await Ha.RestAsync("POST", "/api/config/config_entries/subentries/flow",
                New JsonObject From {{"handler", New JsonArray(entryId, "allowed_chat_ids")}}, 60, ct).ConfigureAwait(False)
            If HaClient.Str(subFlow, "type") = "abort" Then Return (False, $"Home Assistant stopped adding the chat {chat}: {HaClient.Str(subFlow, "reason")}")
            Dim done = Await Ha.RestAsync("POST", "/api/config/config_entries/subentries/flow/" & HaClient.Str(subFlow, "flow_id"),
                New JsonObject From {{"chat_id", chat}}, 60, ct).ConfigureAwait(False)
            If TryCast(done?("errors"), JsonObject)?.Count > 0 Then
                Return (False, Lang.T("ha_e_tg_nochat", chat, done("errors").ToJsonString()))
            End If
            Backup.Note($"allowed the chat {chat} in Home Assistant's Telegram bot")
            Say(HaLine.Ok, "ha_tg_chat", If(HaClient.Str(done, "title") <> "", HaClient.Str(done, "title"), chat.ToString()))
        Next
        Dim have = (Await Ha.RestAsync("GET", "/api/config/config_entries/entry", ct:=ct).ConfigureAwait(False))
        Dim count = HaClient.Items(have).Where(Function(e) HaClient.Str(e, "entry_id") = entryId).Select(Function(e) HaClient.Num(e, "num_subentries")).FirstOrDefault()
        If count < chats.Count Then Return (False, $"Only {count} of {chats.Count} chats are in Home Assistant")
        Return (True, entryId)
    End Function

    ' ------------------------------------------------------------------ MQTT

    Public Shared Async Function MqttLoginAsync(host As String, port As Integer, user As String, pass As String, ct As CancellationToken) As Task(Of String)
        Using c = New MqttClientFactory().CreateMqttClient()
            Dim o = New MqttClientOptionsBuilder().WithTcpServer(host, port).WithClientId("armonico-ha-check-" & Environment.ProcessId) _
                .WithProtocolVersion(MqttProtocolVersion.V311).WithCredentials(user, pass).WithTimeout(TimeSpan.FromSeconds(10)).Build()
            Try
                Dim r = Await c.ConnectAsync(o, ct).ConfigureAwait(False)
                If r.ResultCode <> MqttClientConnectResultCode.Success Then Return r.ResultCode.ToString()
                Await c.DisconnectAsync().ConfigureAwait(False)
                Return "ok"
            Catch ex As MqttConnectingFailedException
                Return ex.Message      ' names the reason, for example NotAuthorized
            Catch ex As OperationCanceledException When ct.IsCancellationRequested
                Throw
            Catch ex As Exception
                Return $"no answer on {host}:{port} ({ex.Message})"
            End Try
        End Using
    End Function

    Public Shared Async Function MqttPublishAsync(target As HaBrokerResult, messages As IList(Of KeyValuePair(Of String, String)), ct As CancellationToken) As Task
        Using c = New MqttClientFactory().CreateMqttClient()
            Dim b = New MqttClientOptionsBuilder().WithTcpServer(target.Host, target.Port).WithClientId("armonico-ha-setup-" & Environment.ProcessId) _
                .WithProtocolVersion(MqttProtocolVersion.V311).WithTimeout(TimeSpan.FromSeconds(30))
            If target.User <> "" Then b = b.WithCredentials(target.User, target.Pass)
            Await c.ConnectAsync(b.Build(), ct).ConfigureAwait(False)
            For Each m In messages
                Await c.PublishAsync(New MqttApplicationMessageBuilder().WithTopic(m.Key).WithPayload(Encoding.UTF8.GetBytes(m.Value)) _
                    .WithQualityOfServiceLevel(MqttQualityOfServiceLevel.AtLeastOnce).WithRetainFlag(True).Build(), ct).ConfigureAwait(False)
            Next
            Await c.DisconnectAsync().ConfigureAwait(False)
        End Using
    End Function

    ' The retained values of some topics on a broker, read for a moment. Used to notice another
    ' piano (a Raspberry Pi with the Linux bridge) already on this broker: the topics are fixed
    ' to piano/, so two of them in one Home Assistant would mix their messages.
    Public Shared Async Function PeekRetainedAsync(target As HaBrokerResult, topics As IEnumerable(Of String), wait As TimeSpan,
                                                   Optional ct As CancellationToken = Nothing) As Task(Of Dictionary(Of String, String))
        Dim found As New Dictionary(Of String, String)
        Using c = New MqttClientFactory().CreateMqttClient()
            AddHandler c.ApplicationMessageReceivedAsync,
                Function(e)
                    If e.ApplicationMessage.Retain Then
                        SyncLock found
                            found(e.ApplicationMessage.Topic) = Encoding.UTF8.GetString(e.ApplicationMessage.Payload.ToArray())
                        End SyncLock
                    End If
                    Return Task.CompletedTask
                End Function
            Dim b = New MqttClientOptionsBuilder().WithTcpServer(target.Host, target.Port).WithClientId("armonico-ha-peek-" & Environment.ProcessId) _
                .WithProtocolVersion(MqttProtocolVersion.V311).WithTimeout(TimeSpan.FromSeconds(10))
            If target.User <> "" Then b = b.WithCredentials(target.User, target.Pass)
            Try
                Await c.ConnectAsync(b.Build(), ct).ConfigureAwait(False)
                Dim sb = New MqttClientSubscribeOptionsBuilder()
                For Each t In topics
                    sb = sb.WithTopicFilter(t, MqttQualityOfServiceLevel.AtMostOnce)
                Next
                Await c.SubscribeAsync(sb.Build(), ct).ConfigureAwait(False)
                Await Task.Delay(wait, ct).ConfigureAwait(False)
                Await c.DisconnectAsync().ConfigureAwait(False)
            Catch ex As OperationCanceledException When ct.IsCancellationRequested
                Throw
            Catch
                ' not reachable: nothing to tell
            End Try
        End Using
        SyncLock found
            Return New Dictionary(Of String, String)(found)
        End SyncLock
    End Function

    ' Another piano on the broker: the Linux bridge publishes piano/port (the ALSA port, retained),
    ' which the Windows app never does; or piano/status is retained "online" while this app is
    ' not connected to that broker.
    Public Shared Function OtherPianoSeen(retained As Dictionary(Of String, String), appUsesThisBroker As Boolean) As Boolean
        If retained.ContainsKey(Topics.Root & "/port") AndAlso retained(Topics.Root & "/port").Trim() <> "" Then Return True
        Dim status As String = Nothing
        Return Not appUsesThisBroker AndAlso retained.TryGetValue(Topics.Root & "/status", status) AndAlso status.Trim() = "online"
    End Function

    Private Shared Function Clip(s As String, n As Integer) As String
        s = If(s, "")
        Return If(s.Length > n, s.Substring(0, n), s)
    End Function

End Class
