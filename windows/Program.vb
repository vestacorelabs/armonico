Imports System.Threading

' Entry point. Only one copy of Armonico may run, because a MIDI
' input port on Windows can be opened by one program at a time.
'
' Switches:
'   --tray      start hidden next to the clock (the "start with Windows" entry uses it)
'   --exit      ask the running copy to close, wait for it, and quit. Used by the
'               installer, the uninstaller and scripts. Exit code 0 = nothing runs now.
'   --updated   started by the updater: wait for the old copy to finish closing
'               instead of reporting "already running", then tidy up after the update
'   --backup <folder>  write the backup ZIP (settings, shortcuts, progress) there and quit;
'               the uninstaller uses it (AppStart.RunBackupSwitch)
'   --after <pid>  wait for that copy to end first (Restore, or a restart after a crash)
'   --cmd lesson|stop|playlast|diagnostics  handed to the running copy (SingleInstance)
Module Program

    Public Const MutexName As String = "VestaCoreLabs.Armonico"
    ' Setting this event makes the running copy close the way "Exit" in the tray menu does.
    ' The installer sets it directly (installer\armonico.iss), so both stay in step.
    Public Const ExitEventName As String = "VestaCoreLabs.Armonico.Exit"

    <STAThread>
    Function Main() As Integer
        Dim args = Environment.GetCommandLineArgs()
        Dim has = Function(s As String) args.Any(Function(a) a.Equals(s, StringComparison.OrdinalIgnoreCase))

        If has("--exit") Then Return AskRunningCopyToExit(TimeSpan.FromSeconds(15))
        ' >>> shell
        ' "--backup <folder>" (used by the uninstaller): write the backup ZIP there and end
        Dim backupCode = AppStart.RunBackupSwitch(args)
        If backupCode >= 0 Then Return backupCode
        AppStart.WaitForPrevious(args)     ' after Restore or a crash restarts Armonico
        CrashGuard.Install()
        ' <<< shell

        Dim firstCopy As Boolean
        Using guard As New Mutex(True, MutexName, firstCopy)
            If Not firstCopy AndAlso has("--updated") Then firstCopy = WaitForMutex(guard, TimeSpan.FromSeconds(20))
            If Not firstCopy Then
                ' >>> shell
                ' the running copy gets this start's command (or "show") and comes to the front
                If SingleInstance.SendToRunning(SingleInstance.CommandFrom(args.Skip(1))) Then Return 0
                ' <<< shell
                Lang.Hebrew = SavedLanguageIsHebrew()
                Application.EnableVisualStyles()
                BrandMessage.Show(Lang.T("already_running"), "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Information)
                Return 1
            End If
            If has("--updated") Then Updater.CleanUpAfterUpdate()
            Application.SetHighDpiMode(HighDpiMode.SystemAware)
            Application.EnableVisualStyles()
            Application.SetCompatibleTextRenderingDefault(False)
            ' >>> shell
            ' "--tray" (start with Windows) respects start_mode=tray|window
            Dim hidden = AppStart.StartHidden(args)
            ' <<< shell
            Dim form As New MainForm(hidden)
            ' The form's controls exist now, so this thread has a WinForms context to post to.
            Dim ui = SynchronizationContext.Current
            Using exitSignal As New EventWaitHandle(False, EventResetMode.AutoReset, ExitEventName)
                Dim waiter = ThreadPool.RegisterWaitForSingleObject(exitSignal,
                    Sub(state, timedOut) ui.Post(Sub(o) Application.Exit(), Nothing), Nothing, Timeout.Infinite, True)
                Application.Run(form)
                waiter.Unregister(Nothing)
            End Using
            guard.ReleaseMutex()       ' a copy started by the updater may be waiting for it
            Return 0
        End Using
    End Function

    ' The language of the window (ui_lang in armonico.ini), or Windows' own on a first run,
    ' for the one message shown before the window exists
    Private Function SavedLanguageIsHebrew() As Boolean
        Try
            If IO.File.Exists(AppPaths.SettingsFile) Then
                For Each row In IO.File.ReadAllLines(AppPaths.SettingsFile)
                    If row.StartsWith("ui_lang=", StringComparison.OrdinalIgnoreCase) Then Return row.Substring(8).Trim() = "he"
                Next
            End If
        Catch
        End Try
        Return Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName = "he"
    End Function

    ' Application.Exit closes the main window with CloseReason.ApplicationExitCall, which
    ' MainForm treats like "Exit" in the tray menu: settings saved, engine and MQTT stopped.
    Private Function AskRunningCopyToExit(wait As TimeSpan) As Integer
        Dim signal As EventWaitHandle = Nothing
        If Not EventWaitHandle.TryOpenExisting(ExitEventName, signal) Then
            Return If(IsRunning(), 1, 0)
        End If
        Using signal
            signal.Set()
        End Using
        Dim until = DateTime.UtcNow + wait
        While DateTime.UtcNow < until
            If Not IsRunning() Then Return 0
            Thread.Sleep(200)
        End While
        Return 1
    End Function

    Private Function IsRunning() As Boolean
        Dim m As Mutex = Nothing
        If Not Mutex.TryOpenExisting(MutexName, m) Then Return False
        m.Dispose()
        Return True
    End Function

    Private Function WaitForMutex(guard As Mutex, wait As TimeSpan) As Boolean
        Try
            Return guard.WaitOne(wait)
        Catch ex As AbandonedMutexException
            Return True       ' the old copy ended without releasing it; it is ours now
        End Try
    End Function

End Module
