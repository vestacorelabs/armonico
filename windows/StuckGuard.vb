' StuckGuard: a keyboard that is stuck, noticed and fixed without a button.
'
' The Linux bridge counts startups that did not find the keyboard (STUCK_COUNT, STUCK_THRESHOLD=3),
' runs a full reset on errors (full_reset_on_error: stop everything, close the ports, reopen), has
' piano_unstick.sh for a keyboard that is there but deaf and piano_reset.sh for a USB reset, and when
' nothing helps it publishes piano/status "stuck" once and a piano/alert asking for a power-cycle.
' This is the same ladder for Windows, decided here and carried out by the window (IStuckActions):
'
'   evidence   the keyboard leaves and comes back again and again (Flapping), it is listed but
'              cannot be opened (Unopenable), Windows has the device but its MIDI port is gone
'              (PortMissing), or it sent Active Sensing and then went quiet while connected (Silent)
'   step 1, 2  silent recovery: close the ports, list the devices again, reopen, send the unstick
'              messages (end of SysEx, GM System On, controllers and notes off on 16 channels)
'   step 3     once: a restart of the USB device by PnPUtil, which needs administrator rights, so
'              Windows shows one UAC prompt. Never more often than ElevationCooldown, not again for
'              DeclinedCooldown after the user said no, and not at all with AutoElevate off
'   last       piano/status "stuck", a piano/alert and a message on screen: power-cycle the keyboard
'
' When the keyboard is healthy again after an alert: piano/alert "The keyboard is back." as on Linux.
' A port held by another program is not a stuck keyboard: restarting the device would break that
' program, so it is only written to the log.
' The class has no timers and no Windows calls: the window feeds it once a second (TickAsync), and a
' test can feed it a made-up sequence with made-up times.

Public Enum StuckReason
    None
    Flapping
    Unopenable
    PortMissing
    Silent
    Manual
End Enum

Public Enum ElevationOutcome
    Done          ' PnPUtil restarted the device
    Failed        ' it ran but said no
    Declined      ' the user said no to the UAC prompt
    NoDevice      ' the keyboard could not be found among Windows' devices
End Enum

Public Interface IStuckActions
    ' Close the ports, list the devices again, reopen and send the unstick messages.
    ' True when the keyboard is connected afterwards.
    Function SilentRecoveryAsync() As Task(Of Boolean)
    ' The PnPUtil restart, with the UAC prompt.
    Function RestartDeviceElevatedAsync() As Task(Of ElevationOutcome)
    Sub PublishStatus(status As PianoStatus)
    Sub PublishAlert(text As String)
    ' The window's own message: power-cycle the keyboard.
    Sub ShowStuckMessage(reason As StuckReason)
    ' Another program holds the port: said once in the window (the log has the details)
    Sub ShowPortBusy()
    Sub Log(text As String)
End Interface

' What the window sees at one moment.
Public Structure StuckSnapshot
    Public Wanted As Boolean           ' the user wants the keyboard connected
    Public Connected As Boolean        ' the app has its port open
    Public Listed As Boolean           ' its name is in the MIDI device list
    Public PnpPresent As Boolean?      ' Windows has the USB device (Nothing = could not tell)
    Public Silent As Boolean           ' it sent Active Sensing before and has gone quiet
    Public Busy As Boolean             ' the last open failed because another program holds the port
End Structure

Public Class StuckGuard

    Public Enum Stages
        Idle
        Settling       ' a recovery step was taken, waiting to see whether it helped
        GaveUp         ' the alert went out; waiting for the keyboard to be fine again
    End Enum

    ' ---- the rules ----
    Public Property FlapWindow As TimeSpan = TimeSpan.FromMinutes(2)
    Public Property FlapThreshold As Integer = 3
    Public Property OpenFailThreshold As Integer = 3
    Public Property PortMissingAfter As TimeSpan = TimeSpan.FromSeconds(10)
    Public Property SettleTime As TimeSpan = TimeSpan.FromSeconds(8)
    Public Property SettleAfterRestart As TimeSpan = TimeSpan.FromSeconds(20)
    Public Property SilentAttempts As Integer = 2
    ' After the alert, the keyboard has to be fine this long (no leaving) before "it is back".
    Public Property RecoverAfter As TimeSpan = TimeSpan.FromSeconds(30)
    Public Property ElevationCooldown As TimeSpan = TimeSpan.FromMinutes(30)
    Public Property DeclinedCooldown As TimeSpan = TimeSpan.FromHours(6)
    Public Property AutoElevate As Boolean = True

    ' Kept by the window in armonico.ini, so the limits hold across restarts of the app.
    Public Property LastElevation As DateTime?
    Public Property DeclinedUntil As DateTime?

    Public ReadOnly Property Stage As Stages
        Get
            Return _stage
        End Get
    End Property

    Public ReadOnly Property Reason As StuckReason
        Get
            Return _reason
        End Get
    End Property

    Private ReadOnly actions As IStuckActions
    Private _stage As Stages = Stages.Idle
    Private _reason As StuckReason = StuckReason.None
    Private ReadOnly losses As New List(Of DateTime)
    Private openFailures As Integer
    Private portMissingSince As DateTime?
    Private stepsTaken As Integer
    Private triesDone As Integer
    Private elevationTried As Boolean
    Private settleUntil As DateTime
    Private alerted As Boolean
    Private busyLogged As Boolean
    Private running As Boolean
    Private healthySince As DateTime?

    Public Sub New(actions As IStuckActions)
        Me.actions = actions
    End Sub

    ' ---- what the window reports ----

    Public Sub NoteLost(now As DateTime)
        losses.Add(now)
        losses.RemoveAll(Function(t) now - t > FlapWindow)
        healthySince = Nothing
    End Sub

    Public Sub NoteOpenFailed(now As DateTime)
        openFailures += 1
    End Sub

    Public Sub NoteConnected(now As DateTime)
        openFailures = 0
        busyLogged = False
        portMissingSince = Nothing
    End Sub

    ' /pianoreset (Telegram or MQTT): the silent recovery at once. A request from far away never
    ' brings up a UAC prompt, because nobody may be at the PC to answer it.
    Public Async Function RequestResetAsync(now As DateTime) As Task(Of Boolean)
        If running Then Return False
        running = True
        Try
            StartIncident(StuckReason.Manual)
            elevationTried = True
            Await NextStepAsync(now).ConfigureAwait(True)
            Return True
        Finally
            running = False
        End Try
    End Function

    ' ---- once a second ----

    Public Async Function TickAsync(now As DateTime, s As StuckSnapshot) As Task
        If running Then Return
        running = True
        Try
            If Not s.Wanted Then
                ' the user disconnected on purpose: nothing is stuck
                If _stage <> Stages.Idle Then Clear()
                Return
            End If
            Select Case _stage
                Case Stages.Idle
                    Dim r = Detect(now, s)
                    If r <> StuckReason.None Then
                        StartIncident(r)
                        Await NextStepAsync(now).ConfigureAwait(True)
                    End If
                Case Stages.Settling
                    If now < settleUntil Then Return
                    If Healthy(s) AndAlso Not FlappingNow(now) Then
                        Resolve(s)
                    Else
                        Await NextStepAsync(now).ConfigureAwait(True)
                    End If
                Case Stages.GaveUp
                    ' a keyboard that comes and goes is "fine" for a second now and then: it has to
                    ' stay fine for RecoverAfter before the all-clear
                    If Not Healthy(s) Then
                        healthySince = Nothing
                    ElseIf Not healthySince.HasValue Then
                        healthySince = now
                    ElseIf now - healthySince.Value >= RecoverAfter Then
                        Resolve(s)
                    End If
            End Select
        Finally
            running = False
        End Try
    End Function

    ' ---- inside ----

    Private Function Detect(now As DateTime, s As StuckSnapshot) As StuckReason
        If FlappingNow(now) Then Return StuckReason.Flapping
        If openFailures >= OpenFailThreshold Then
            If Not s.Busy Then Return StuckReason.Unopenable
            If Not busyLogged Then
                busyLogged = True
                actions.Log("Keyboard: another program holds its MIDI port, so it cannot be opened here. Close that program (a DAW, another piano app)")
                actions.ShowPortBusy()
            End If
        End If
        If Not s.Listed AndAlso s.PnpPresent = True Then
            If Not portMissingSince.HasValue Then portMissingSince = now
            If now - portMissingSince.Value >= PortMissingAfter Then Return StuckReason.PortMissing
        Else
            portMissingSince = Nothing
        End If
        If s.Connected AndAlso s.Silent Then Return StuckReason.Silent
        Return StuckReason.None
    End Function

    Private Function FlappingNow(now As DateTime) As Boolean
        Return losses.Where(Function(t) now - t <= FlapWindow).Count() >= FlapThreshold
    End Function

    Private Shared Function Healthy(s As StuckSnapshot) As Boolean
        Return s.Connected AndAlso s.Listed AndAlso Not s.Silent
    End Function

    Private Sub StartIncident(r As StuckReason)
        _reason = r
        stepsTaken = 0
        triesDone = 0
        elevationTried = False
        actions.Log("Keyboard: " & Describe(r) & ". Recovering by itself")
    End Sub

    Private Async Function NextStepAsync(now As DateTime) As Task
        stepsTaken += 1
        ' the evidence so far is used up: what follows has to show up again by itself
        losses.Clear()
        openFailures = 0
        portMissingSince = Nothing
        If stepsTaken <= SilentAttempts Then
            actions.PublishStatus(PianoStatus.Resetting)
            actions.Log($"Keyboard: silent recovery {stepsTaken} of {SilentAttempts} (close the ports, list the devices again, reopen, unstick)")
            triesDone += 1
            Dim back = Await actions.SilentRecoveryAsync().ConfigureAwait(True)
            actions.Log("Keyboard: silent recovery " & If(back, "reopened the keyboard", "could not reopen it"))
            _stage = Stages.Settling
            settleUntil = now + SettleTime
            Return
        End If
        If Not elevationTried Then
            elevationTried = True
            Dim why = ElevationBlockedBy(now)
            If why = "" Then
                actions.PublishStatus(PianoStatus.Resetting)
                actions.Log("Keyboard: restarting the USB device with PnPUtil (Windows asks for permission once)")
                Dim outcome = Await actions.RestartDeviceElevatedAsync().ConfigureAwait(True)
                If outcome <> ElevationOutcome.NoDevice Then triesDone += 1
                actions.Log("Keyboard: device restart: " & outcome.ToString())
                If outcome <> ElevationOutcome.NoDevice Then LastElevation = now
                If outcome = ElevationOutcome.Declined Then DeclinedUntil = now + DeclinedCooldown
                If outcome = ElevationOutcome.Done Then
                    _stage = Stages.Settling
                    settleUntil = now + SettleAfterRestart
                    Return
                End If
            Else
                actions.Log("Keyboard: no device restart (" & why & ")")
            End If
        End If
        GiveUp()
    End Function

    ' "" when a UAC prompt may be shown now, otherwise why not.
    Public Function ElevationBlockedBy(now As DateTime) As String
        If Not AutoElevate Then Return "turned off in Settings"
        If DeclinedUntil.HasValue AndAlso now < DeclinedUntil.Value Then Return "declined earlier, not asking again before " & DeclinedUntil.Value.ToString("HH:mm")
        If LastElevation.HasValue AndAlso now - LastElevation.Value < ElevationCooldown Then Return "one was tried at " & LastElevation.Value.ToString("HH:mm")
        Return ""
    End Function

    Private Sub GiveUp()
        _stage = Stages.GaveUp
        healthySince = Nothing
        If alerted Then Return
        alerted = True
        actions.PublishStatus(PianoStatus.Stuck)
        ' the bridge's own words, so a Home Assistant automation written for Linux matches
        actions.PublishAlert($"The keyboard has not come back after {Math.Max(1, triesDone)} tries. If it is on, it is probably stuck: turn it off, wait a few seconds and turn it on again (or replug its USB cable).")
        actions.Log("Keyboard stuck (" & Describe(_reason) & "), likely needs a power-cycle")
        actions.ShowStuckMessage(_reason)
    End Sub

    Private Sub Resolve(s As StuckSnapshot)
        If alerted Then
            actions.PublishAlert("The keyboard is back.")
            actions.Log("Keyboard recovered from the stuck state")
        Else
            actions.Log("Keyboard: recovered (" & Describe(_reason) & ")")
        End If
        If s.Connected Then actions.PublishStatus(PianoStatus.Online)
        Clear()
    End Sub

    Private Sub Clear()
        _stage = Stages.Idle
        _reason = StuckReason.None
        alerted = False
        stepsTaken = 0
        triesDone = 0
        elevationTried = False
        losses.Clear()
        openFailures = 0
        portMissingSince = Nothing
    End Sub

    Public Shared Function Describe(r As StuckReason) As String
        Select Case r
            Case StuckReason.Flapping : Return "it keeps disconnecting and coming back"
            Case StuckReason.Unopenable : Return "it is listed but its port cannot be opened"
            Case StuckReason.PortMissing : Return "Windows has the USB device but its MIDI port is gone"
            Case StuckReason.Silent : Return "it stopped sending while connected"
            Case StuckReason.Manual : Return "a reset was asked for"
            Case Else : Return "nothing"
        End Select
    End Function

End Class
