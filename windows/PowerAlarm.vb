Imports System.Runtime.InteropServices

' The alarm and a sleeping computer (alarm_power in armonico.ini):
'   wake  - a Windows wake timer wakes the computer 2 minutes before the alarm
'   awake - while the alarm is on, the computer does not go to sleep (the screen may turn off)
'   both  - both of the above
'   off   - nothing; the alarm only rings if the computer happens to be awake
'
' Why a waitable timer and not a Task Scheduler task with "wake to run":
' the timer lives inside Armonico, needs no admin rights, leaves nothing
' behind in Windows when Armonico is removed, and is moved at once when the
' alarm time changes. The alarm itself is played by Armonico anyway, so a
' timer that only exists while Armonico runs is exactly as long as needed.
' Windows only honors it when "Allow wake timers" is enabled in the power
' plan, and many laptops with Modern Standby (S0) ignore it on battery.
Public NotInheritable Class PowerAlarm

    Public Enum Modes
        Wake
        Awake
        Both
        Off
    End Enum

    Private Const TIMER_ALL_ACCESS As UInteger = &H1F0003UI
    Private Const ES_CONTINUOUS As UInteger = &H80000000UI
    Private Const ES_SYSTEM_REQUIRED As UInteger = &H1UI

    <DllImport("kernel32.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function CreateWaitableTimerExW(attributes As IntPtr, name As String, flags As UInteger, access As UInteger) As IntPtr
    End Function
    <DllImport("kernel32.dll", SetLastError:=True)>
    Private Shared Function SetWaitableTimer(timer As IntPtr, ByRef dueTime As Long, period As Integer, completion As IntPtr, arg As IntPtr, resumeSystem As Boolean) As Boolean
    End Function
    <DllImport("kernel32.dll")>
    Private Shared Function CancelWaitableTimer(timer As IntPtr) As Boolean
    End Function
    <DllImport("kernel32.dll")>
    Private Shared Function CloseHandle(h As IntPtr) As Boolean
    End Function
    <DllImport("kernel32.dll")>
    Private Shared Function SetThreadExecutionState(flags As UInteger) As UInteger
    End Function

    Private Shared timer As IntPtr
    Private Shared armedFor As DateTime?
    Private Shared keepingAwake As Boolean
    Private Shared holding As Boolean       ' around the alarm minute and while it rings, whatever the mode

    Public Shared Function Parse(s As String) As Modes
        Select Case If(s, "").Trim().ToLowerInvariant()
            Case "awake" : Return Modes.Awake
            Case "both" : Return Modes.Both
            Case "off" : Return Modes.Off
            Case Else : Return Modes.Wake
        End Select
    End Function

    Public Shared Function Text(m As Modes) As String
        Return {"wake", "awake", "both", "off"}(CInt(m))
    End Function

    ' The next time the alarm will ring: today if still ahead, otherwise tomorrow
    Public Shared Function NextRing(alarmTime As TimeSpan) As DateTime
        Dim t = DateTime.Today.Add(New TimeSpan(alarmTime.Hours, alarmTime.Minutes, 0))
        If t <= DateTime.Now Then t = t.AddDays(1)
        Return t
    End Function

    ' Called whenever the alarm, its time or the mode changes, and once a minute
    ' (so after the alarm rang, tomorrow's wake-up gets set).
    ' Must be called from one thread (the window's), which also owns the
    ' "stay awake" request: Windows ties that request to the calling thread.
    Public Shared Sub Apply(mode As Modes, alarmOn As Boolean, alarmTime As TimeSpan)
        Dim wantWake = alarmOn AndAlso (mode = Modes.Wake OrElse mode = Modes.Both)
        Dim wantAwake = alarmOn AndAlso (mode = Modes.Awake OrElse mode = Modes.Both)

        If wantWake Then
            Dim wakeAt = NextRing(alarmTime).AddMinutes(-2)
            If wakeAt <= DateTime.Now.AddSeconds(5) Then wakeAt = NextRing(alarmTime)   ' less than 2 minutes left: wake at the alarm itself
            If Not armedFor.HasValue OrElse armedFor.Value <> wakeAt Then Arm(wakeAt)
        ElseIf armedFor.HasValue Then
            Disarm()
        End If

        If wantAwake <> keepingAwake Then
            keepingAwake = wantAwake
            Try
                SetThreadExecutionState(If(wantAwake OrElse holding, ES_CONTINUOUS Or ES_SYSTEM_REQUIRED, ES_CONTINUOUS))
                AppLog.Write(If(wantAwake, "Power: keeping the computer awake while the alarm is on", "Power: the computer may sleep again"))
            Catch
            End Try
        End If
    End Sub

    ' After a wake timer with nobody at the computer, Windows sleeps again after about 2 minutes.
    ' The window holds it awake from just before the alarm until the alarm is stopped.
    ' Same thread rule as Apply.
    Public Shared Sub HoldAwake(isOn As Boolean)
        If isOn = holding Then Return
        holding = isOn
        Try
            SetThreadExecutionState(If(isOn OrElse keepingAwake, ES_CONTINUOUS Or ES_SYSTEM_REQUIRED, ES_CONTINUOUS))
            AppLog.Write(If(isOn, "Power: holding the computer awake for the alarm", "Power: alarm hold released"))
        Catch
        End Try
    End Sub

    Private Shared Sub Arm(wakeAt As DateTime)
        Try
            If timer = IntPtr.Zero Then timer = CreateWaitableTimerExW(IntPtr.Zero, Nothing, 0, TIMER_ALL_ACCESS)
            If timer = IntPtr.Zero Then Return
            ' a positive due time is an absolute moment in UTC FILETIME units
            Dim due = wakeAt.ToUniversalTime().ToFileTimeUtc()
            If SetWaitableTimer(timer, due, 0, IntPtr.Zero, IntPtr.Zero, True) Then
                armedFor = wakeAt
                AppLog.Write($"Power: wake timer set for {wakeAt:yyyy-MM-dd HH:mm}")
            Else
                AppLog.Write("Power: the wake timer could not be set (error " & Marshal.GetLastWin32Error().ToString() & ")")
            End If
        Catch ex As Exception
            AppLog.Write("Power: " & ex.Message)
        End Try
    End Sub

    Private Shared Sub Disarm()
        armedFor = Nothing
        Try
            If timer <> IntPtr.Zero Then CancelWaitableTimer(timer)
            AppLog.Write("Power: wake timer cleared")
        Catch
        End Try
    End Sub

    Public Shared Sub Shutdown()
        Disarm()
        If timer <> IntPtr.Zero Then CloseHandle(timer) : timer = IntPtr.Zero
        If keepingAwake OrElse holding Then
            keepingAwake = False
            holding = False
            Try
                SetThreadExecutionState(ES_CONTINUOUS)
            Catch
            End Try
        End If
    End Sub

    ' Opens Power Options > "Change advanced power settings", where
    ' "Sleep > Allow wake timers" lives
    Public Shared Sub OpenPowerOptions()
        Try
            Process.Start(New ProcessStartInfo("control.exe", "powercfg.cpl,,3") With {.UseShellExecute = True})
        Catch
            Try
                Process.Start(New ProcessStartInfo("control.exe", "powercfg.cpl") With {.UseShellExecute = True})
            Catch
            End Try
        End Try
    End Sub

End Class
