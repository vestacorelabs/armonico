Imports System.ComponentModel
Imports System.Runtime.InteropServices
Imports System.Text
Imports Microsoft.Win32

' Windows' side of a stuck keyboard: which Plug and Play device a MIDI port belongs to, a restart
' of that device with PnPUtil, and whether Windows MIDI Services is in charge of MIDI.
'
' PnPUtil ships with Windows. "pnputil /restart-device <instance ID>" exists since Windows 10
' version 2004, and like every PnPUtil command that changes a device it runs as administrator
' (https://learn.microsoft.com/windows-hardware/drivers/devtest/pnputil-command-syntax), so it is
' started with the "runas" verb: one UAC prompt. The device is found with SetupAPI, which any user
' may read: the MEDIA class (where USB MIDI keyboards live), matched by name with the MIDI port.

Public Class PnpMatch
    Public Property InstanceId As String = ""     ' the device that matched, e.g. USB\VID_0499&PID_1617&MI_00\6&...
    Public Property Name As String = ""
    Public Property RestartId As String = ""      ' what PnPUtil restarts: the whole USB device when the match is one of its interfaces
End Class

Public NotInheritable Class PnpDevice

    Private Shared ReadOnly MediaClass As New Guid("4d36e96c-e325-11ce-bfc1-08002be10318")
    Private Const DIGCF_PRESENT As Integer = 2
    Private Const SPDRP_DEVICEDESC As Integer = 0
    Private Const SPDRP_FRIENDLYNAME As Integer = 12

    <StructLayout(LayoutKind.Sequential)>
    Private Structure SP_DEVINFO_DATA
        Public cbSize As Integer
        Public ClassGuid As Guid
        Public DevInst As Integer
        Public Reserved As IntPtr
    End Structure

    <DllImport("setupapi.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function SetupDiGetClassDevsW(ByRef classGuid As Guid, enumerator As String, hwnd As IntPtr, flags As Integer) As IntPtr
    End Function

    <DllImport("setupapi.dll", SetLastError:=True)>
    Private Shared Function SetupDiEnumDeviceInfo(set1 As IntPtr, index As Integer, ByRef data As SP_DEVINFO_DATA) As Boolean
    End Function

    <DllImport("setupapi.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function SetupDiGetDeviceInstanceIdW(set1 As IntPtr, ByRef data As SP_DEVINFO_DATA, id As StringBuilder, size As Integer, ByRef required As Integer) As Boolean
    End Function

    <DllImport("setupapi.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function SetupDiGetDeviceRegistryPropertyW(set1 As IntPtr, ByRef data As SP_DEVINFO_DATA, prop As Integer, ByRef regType As Integer,
                                                              buffer As Byte(), size As Integer, ByRef required As Integer) As Boolean
    End Function

    <DllImport("setupapi.dll")>
    Private Shared Function SetupDiDestroyDeviceInfoList(set1 As IntPtr) As Boolean
    End Function

    <DllImport("cfgmgr32.dll")>
    Private Shared Function CM_Get_Parent(ByRef parent As Integer, devInst As Integer, flags As Integer) As Integer
    End Function

    <DllImport("cfgmgr32.dll", CharSet:=CharSet.Unicode)>
    Private Shared Function CM_Get_Device_IDW(devInst As Integer, buffer As StringBuilder, size As Integer, flags As Integer) As Integer
    End Function

    ' The media devices Windows has right now: (instance id, name, parent instance id).
    Public Shared Function MediaDevices() As List(Of (Id As String, Name As String, Parent As String))
        Dim list As New List(Of (Id As String, Name As String, Parent As String))
        Dim g = MediaClass
        Dim h = SetupDiGetClassDevsW(g, Nothing, IntPtr.Zero, DIGCF_PRESENT)
        If h = New IntPtr(-1) OrElse h = IntPtr.Zero Then Return list
        Try
            Dim i = 0
            Do
                Dim d As New SP_DEVINFO_DATA With {.cbSize = Marshal.SizeOf(Of SP_DEVINFO_DATA)()}
                If Not SetupDiEnumDeviceInfo(h, i, d) Then Exit Do
                i += 1
                Dim sb As New StringBuilder(512)
                Dim need = 0
                If Not SetupDiGetDeviceInstanceIdW(h, d, sb, sb.Capacity, need) Then Continue Do
                Dim name = Prop(h, d, SPDRP_FRIENDLYNAME)
                If name = "" Then name = Prop(h, d, SPDRP_DEVICEDESC)
                Dim parent = ""
                Dim p = 0
                If CM_Get_Parent(p, d.DevInst, 0) = 0 Then
                    Dim pb As New StringBuilder(512)
                    If CM_Get_Device_IDW(p, pb, pb.Capacity, 0) = 0 Then parent = pb.ToString()
                End If
                list.Add((sb.ToString(), name, parent))
            Loop
        Finally
            SetupDiDestroyDeviceInfoList(h)
        End Try
        Return list
    End Function

    Private Shared Function Prop(h As IntPtr, ByRef d As SP_DEVINFO_DATA, which As Integer) As String
        Dim buf(1023) As Byte
        Dim regType = 0, need = 0
        If Not SetupDiGetDeviceRegistryPropertyW(h, d, which, regType, buf, buf.Length, need) Then Return ""
        Return Encoding.Unicode.GetString(buf, 0, Math.Max(0, need)).TrimEnd(ChrW(0))
    End Function

    ' The device a MIDI port name belongs to, or Nothing. Windows cuts MIDI port names to 31
    ' characters and puts "2- " in front of a second device with the same name, so the comparison
    ' is loose; a USB device wins over anything else.
    Public Shared Function FindForMidiName(midiName As String, Optional devices As List(Of (Id As String, Name As String, Parent As String)) = Nothing) As PnpMatch
        If String.IsNullOrWhiteSpace(midiName) Then Return Nothing
        Try
            If devices Is Nothing Then devices = MediaDevices()
        Catch
            Return Nothing          ' not Windows, or SetupAPI unavailable
        End Try
        Dim want = CleanName(midiName)
        Dim hits = devices.Where(Function(d)
                                     Dim n = CleanName(d.Name)
                                     Return n <> "" AndAlso (n.StartsWith(want, StringComparison.OrdinalIgnoreCase) OrElse
                                                             want.StartsWith(n, StringComparison.OrdinalIgnoreCase) OrElse
                                                             n.Contains(want, StringComparison.OrdinalIgnoreCase))
                                 End Function).
            OrderByDescending(Function(d) d.Id.StartsWith("USB\", StringComparison.OrdinalIgnoreCase)).ToList()
        If hits.Count = 0 Then Return Nothing
        Dim best = hits(0)
        ' an interface of a composite USB device (…&MI_00): the whole device is restarted, which is
        ' the closest thing to the Linux USB reset (piano_reset.sh)
        Dim target = best.Id
        If best.Id.Contains("&MI_", StringComparison.OrdinalIgnoreCase) AndAlso best.Parent.StartsWith("USB\", StringComparison.OrdinalIgnoreCase) Then target = best.Parent
        Return New PnpMatch With {.InstanceId = best.Id, .Name = best.Name, .RestartId = target}
    End Function

    Private Shared Function CleanName(n As String) As String
        n = If(n, "").Trim()
        Dim m = Text.RegularExpressions.Regex.Match(n, "^\d+-\s*")
        If m.Success Then n = n.Substring(m.Length)
        Return n
    End Function

    ' ---- PnPUtil ----

    Public Shared Function PnpUtilPath() As String
        Dim windir = Environment.GetFolderPath(Environment.SpecialFolder.Windows)
        ' a 32-bit process would be sent to SysWOW64, which has no pnputil.exe
        If Environment.Is64BitOperatingSystem AndAlso Not Environment.Is64BitProcess Then Return IO.Path.Combine(windir, "Sysnative", "pnputil.exe")
        Return IO.Path.Combine(windir, "System32", "pnputil.exe")
    End Function

    ' The command line PnPUtil gets. The instance id has "&" in it, so it is quoted.
    Public Shared Function RestartArguments(instanceId As String) As String
        If String.IsNullOrWhiteSpace(instanceId) OrElse instanceId.Contains(""""c) Then Throw New ArgumentException("not a device instance id")
        Return "/restart-device """ & instanceId & """"
    End Function

    ' Runs PnPUtil as administrator (one UAC prompt) and waits for it, at most two minutes.
    Public Shared Async Function RestartElevatedAsync(instanceId As String) As Task(Of ElevationOutcome)
        Dim psi As New ProcessStartInfo(PnpUtilPath(), RestartArguments(instanceId)) With {
            .UseShellExecute = True, .Verb = "runas", .WindowStyle = ProcessWindowStyle.Hidden}
        Try
            Using p = Process.Start(psi)
                If p Is Nothing Then Return ElevationOutcome.Failed
                Using cts As New Threading.CancellationTokenSource(TimeSpan.FromMinutes(2))
                    Await p.WaitForExitAsync(cts.Token).ConfigureAwait(False)
                End Using
                ' 3010: done, a reboot would finish it; for a USB device the restart already happened
                Return If(p.ExitCode = 0 OrElse p.ExitCode = 3010, ElevationOutcome.Done, ElevationOutcome.Failed)
            End Using
        Catch ex As Win32Exception When ex.NativeErrorCode = 1223      ' ERROR_CANCELLED: "No" on the UAC prompt
            Return ElevationOutcome.Declined
        Catch
            Return ElevationOutcome.Failed
        End Try
    End Function

    ' ---- Windows MIDI Services ----

    ' Windows 11 (2026) can carry MIDI through Windows MIDI Services: the service "midisrv"
    ' (Windows MIDI Service) and wdmaud2.drv in Drivers32. Its ports are multi-client, so another
    ' program holding the keyboard is no longer a reason for "cannot open". Only logged.
    ' https://devblogs.microsoft.com/windows-music-dev/windows-midi-services-rollout-known-issues-and-workarounds/
    Public Shared Function MidiServicesPresent() As Boolean
        Try
            Using svc = Registry.LocalMachine.OpenSubKey("SYSTEM\CurrentControlSet\Services\midisrv")
                If svc Is Nothing Then Return False
            End Using
            Using drv = Registry.LocalMachine.OpenSubKey("SOFTWARE\Microsoft\Windows NT\CurrentVersion\Drivers32")
                If drv Is Nothing Then Return False
                Return drv.GetValueNames().Any(Function(n) String.Equals(TryCast(drv.GetValue(n), String), "wdmaud2.drv", StringComparison.OrdinalIgnoreCase))
            End Using
        Catch
            Return False
        End Try
    End Function

End Class
