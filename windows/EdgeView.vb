Imports System.IO
Imports System.Runtime.InteropServices
Imports Microsoft.Win32

' ============================================================================
' EdgeView: a WinForms control that shows a web page with the Microsoft Edge
' WebView2 Runtime, without the WebView2 SDK files (WebView2Loader.dll and the two
' Microsoft.Web.WebView2 assemblies, whose source is not public).
'
' The runtime is part of Windows (Windows 11, and Windows 10 with a current Edge) and
' is not shipped with Armonico. EdgeView finds it the way the SDK's loader does:
'   1. The runtime's folder is in the EdgeUpdate ClientState key of its channel
'      (value EBWebView), under HKLM for a machine install or HKCU for a user install.
'   2. In that folder, EBWebView\<x64|arm64>\EmbeddedBrowserWebView.dll makes the
'      environment (CreateWebViewEnvironmentWithOptionsInternal).
'   3. The environment makes the controller for this control's window, and the
'      controller gives the browser (ICoreWebView2).
' The same steps are taken by the open-source loader of go-webview2 (MIT, see NOTICE),
' on which this one is modeled.
'
' It does only what LessonWindow needs: navigate, a script on every page, messages
' from the page, the start of a navigation, new windows, the page title, two settings.
' Everything runs on the UI thread, as the runtime requires.
'
' Usage from the UI thread:
'     If EdgeView.AvailableVersion() Is Nothing Then ' no runtime
'     Dim web As New EdgeView() With {.Dock = DockStyle.Fill}
'     Controls.Add(web)
'     Await web.InitializeAsync(profileFolder)
'     web.Navigate(url)
' ============================================================================
Public Class EdgeView
    Inherits Control

    ' The oldest runtime that has everything EdgeView calls (the registry check)
    Private Const MinimumVersion As String = "86.0.616.0"
    ' The runtime behavior EdgeView is written for, told to the runtime as the SDK tells it its own
    Private Const TargetVersion As String = "120.0.2210.55"

    ' Stable first, then the preview channels, as the SDK's loader looks
    Private Shared ReadOnly Channels As String() = {
        "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",   ' stable (the Evergreen runtime)
        "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",   ' beta
        "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",   ' dev
        "{65C35B14-6C1D-4122-AC46-7148CC9D6497}"}   ' canary

    <UnmanagedFunctionPointer(CallingConvention.StdCall)>
    Private Delegate Function CreateEnvironmentInternal(checkRunningInstance As Integer, runtimeType As Integer,
                                                        <MarshalAs(UnmanagedType.LPWStr)> userDataFolder As String,
                                                        options As IntPtr, handler As IntPtr) As Integer

    <DllImport("kernel32.dll", CharSet:=CharSet.Unicode, SetLastError:=True)>
    Private Shared Function LoadLibraryW(path As String) As IntPtr
    End Function

    <DllImport("kernel32.dll", CharSet:=CharSet.Ansi, SetLastError:=True)>
    Private Shared Function GetProcAddress(hModule As IntPtr, name As String) As IntPtr
    End Function

    Private controller As ICoreWebView2Controller
    Private controller3 As ICoreWebView2Controller3     ' Nothing on a runtime older than 1.0.864
    Private core As ICoreWebView2
    ' The callbacks stay referenced for as long as the browser can call them
    Private ReadOnly keep As New List(Of Object)
    Private parentForm As Form

    Public Class MessageEventArgs
        Inherits EventArgs
        Public Property Source As String
        ' Nothing when the page posted something other than a string
        Public Property Message As String
    End Class

    Public Class NavigationEventArgs
        Inherits EventArgs
        Public Property Uri As String
        Public Property Cancel As Boolean
    End Class

    Public Class NewWindowEventArgs
        Inherits EventArgs
        Public Property Uri As String
        Public Property Handled As Boolean
    End Class

    Public Event WebMessageReceived As EventHandler(Of MessageEventArgs)
    Public Event NavigationStarting As EventHandler(Of NavigationEventArgs)
    Public Event NewWindowRequested As EventHandler(Of NewWindowEventArgs)
    Public Event DocumentTitleChanged As EventHandler
    ' The browser's process ended: the page is gone until the control is made again
    Public Event BrowserStopped As EventHandler

    Public Sub New()
        ' the window's own color until the page paints, so there is no gray or white flash
        BackColor = Brand.Page
    End Sub

    ' --- finding the runtime ---------------------------------------------------

    ' The version of the installed runtime, or Nothing when there is none usable.
    Public Shared Function AvailableVersion() As String
        Dim dll As String = Nothing, version As String = Nothing
        Return If(FindRuntime(dll, version), version, Nothing)
    End Function

    Private Shared Function FindRuntime(ByRef dll As String, ByRef version As String) As Boolean
        Dim arch As String
        Select Case RuntimeInformation.ProcessArchitecture
            Case Architecture.Arm64 : arch = "arm64"
            Case Architecture.X64 : arch = "x64"
            Case Architecture.X86 : arch = "x86"
            Case Else : Return False
        End Select
        For Each channel In Channels
            For Each hive In {RegistryHive.LocalMachine, RegistryHive.CurrentUser}
                Try
                    Using root = RegistryKey.OpenBaseKey(hive, RegistryView.Registry32),
                          key = root.OpenSubKey("Software\Microsoft\EdgeUpdate\ClientState\" & channel)
                        Dim folder = TryCast(key?.GetValue("EBWebView"), String)
                        If String.IsNullOrEmpty(folder) Then Continue For
                        Dim v As System.Version = Nothing
                        If Not System.Version.TryParse(Path.GetFileName(folder.TrimEnd("\"c)), v) Then Continue For
                        If v < System.Version.Parse(MinimumVersion) Then Continue For
                        Dim candidate = Path.Combine(folder, "EBWebView", arch, "EmbeddedBrowserWebView.dll")
                        If Not File.Exists(candidate) Then Continue For
                        dll = candidate
                        version = v.ToString()
                        Return True
                    End Using
                Catch
                End Try
            Next
        Next
        Return False
    End Function

    ' --- starting --------------------------------------------------------------

    ' Makes the browser inside this control. The control must already be on a form.
    ' The profile (cookies, cache) goes to userDataFolder.
    Public Async Function InitializeAsync(userDataFolder As String) As Task
        If controller IsNot Nothing Then Return
        Dim dll As String = Nothing, version As String = Nothing
        If Not FindRuntime(dll, version) Then Throw New InvalidOperationException("The WebView2 Runtime was not found.")
        Directory.CreateDirectory(userDataFolder)

        Dim hLib = LoadLibraryW(dll)
        If hLib = IntPtr.Zero Then Throw New ComponentModel.Win32Exception(Marshal.GetLastWin32Error())
        Dim entry = GetProcAddress(hLib, "CreateWebViewEnvironmentWithOptionsInternal")
        If entry = IntPtr.Zero Then Throw New EntryPointNotFoundException("CreateWebViewEnvironmentWithOptionsInternal")
        Dim create = Marshal.GetDelegateForFunctionPointer(Of CreateEnvironmentInternal)(entry)

        Dim envDone As New EnvironmentDone()
        Dim opts As New Options()
        keep.Add(envDone) : keep.Add(opts)
        Dim pOpts = Marshal.GetComInterfaceForObject(Of Options, ICoreWebView2EnvironmentOptions)(opts)
        Dim pDone = Marshal.GetComInterfaceForObject(Of EnvironmentDone, ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler)(envDone)
        Dim hr As Integer
        Try
            ' 1: as the SDK's loader passes it; 0: the installed (Evergreen) runtime
            hr = create(1, 0, userDataFolder, pOpts, pDone)
        Finally
            Marshal.Release(pOpts)
            Marshal.Release(pDone)
        End Try
        Marshal.ThrowExceptionForHR(hr)
        Dim env = Await envDone.Task

        Dim ctlDone As New ControllerDone()
        keep.Add(ctlDone)
        env.CreateCoreWebView2Controller(Handle, ctlDone)
        controller = Await ctlDone.Task
        core = controller.get_CoreWebView2()
        controller3 = TryCast(controller, ICoreWebView2Controller3)
        If controller3 IsNot Nothing Then
            Try
                ' the page is laid out at the scale WinForms uses for this window, not at the
                ' monitor's, which may differ with a system-aware app on a second monitor
                controller3.put_ShouldDetectMonitorScaleChanges(0)
                controller3.put_RasterizationScale(DeviceDpi / 96.0)
                Dim bg = BackColor
                controller3.put_DefaultBackgroundColor(CUInt(255) Or (CUInt(bg.R) << 8) Or (CUInt(bg.G) << 16) Or (CUInt(bg.B) << 24))
            Catch
            End Try
        End If

        Dim nav As New NavigationHandler(Me), win As New NewWindowHandler(Me)
        Dim msg As New MessageHandler(Me), title As New TitleHandler(Me), failed As New FailedHandler(Me)
        keep.AddRange({nav, win, msg, title, failed})
        core.add_NavigationStarting(nav)
        core.add_NewWindowRequested(win)
        core.add_WebMessageReceived(msg)
        core.add_DocumentTitleChanged(title)
        core.add_ProcessFailed(failed)

        parentForm = FindForm()
        If parentForm IsNot Nothing Then AddHandler parentForm.Move, AddressOf OnParentMoved
        SyncBounds()
        controller.put_IsVisible(If(Visible, 1, 0))
        ' the control had the focus before the browser existed: hand it on, or keys wait for a click
        If Focused OrElse ContainsFocus Then controller.MoveFocus(0)
    End Function

    ' --- what LessonWindow uses ----------------------------------------------------

    Public Sub SetSettings(devTools As Boolean, statusBar As Boolean)
        If core Is Nothing Then Return
        Dim s = core.get_Settings()
        s.put_AreDevToolsEnabled(If(devTools, 1, 0))
        s.put_IsStatusBarEnabled(If(statusBar, 1, 0))
    End Sub

    Public Function AddScriptOnDocumentCreatedAsync(javaScript As String) As Task
        If core Is Nothing Then Return Task.CompletedTask
        Dim done As New ScriptDone()
        keep.Add(done)
        core.AddScriptToExecuteOnDocumentCreated(javaScript, done)
        Return done.Task
    End Function

    Public Sub Navigate(uri As String)
        core?.Navigate(uri)
    End Sub

    Public ReadOnly Property DocumentTitle As String
        Get
            If core Is Nothing Then Return ""
            Return If(TakeString(core.get_DocumentTitle()), "")
        End Get
    End Property

    ' --- keeping the browser in the control ---------------------------------------

    Private Sub SyncBounds()
        If controller Is Nothing Then Return
        Try
            controller.put_Bounds(New RECT With {.Left = 0, .Top = 0, .Right = ClientSize.Width, .Bottom = ClientSize.Height})
        Catch
        End Try
    End Sub

    Protected Overrides Sub OnResize(e As EventArgs)
        MyBase.OnResize(e)
        SyncBounds()
    End Sub

    Protected Overrides Sub OnVisibleChanged(e As EventArgs)
        MyBase.OnVisibleChanged(e)
        Try
            controller?.put_IsVisible(If(Visible, 1, 0))
        Catch
        End Try
    End Sub

    ' The control itself takes no keys; focus passes to the page
    Protected Overrides Sub OnGotFocus(e As EventArgs)
        MyBase.OnGotFocus(e)
        Try
            controller?.MoveFocus(0)               ' COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC
        Catch
        End Try
    End Sub

    Protected Overrides Sub OnDpiChangedAfterParent(e As EventArgs)
        MyBase.OnDpiChangedAfterParent(e)
        Try
            controller3?.put_RasterizationScale(DeviceDpi / 96.0)
        Catch
        End Try
        SyncBounds()
    End Sub

    ' A new window handle (after a style change) takes the browser along
    Protected Overrides Sub OnHandleCreated(e As EventArgs)
        MyBase.OnHandleCreated(e)
        If controller Is Nothing Then Return
        Try
            controller.put_ParentWindow(Handle)
            controller.put_IsVisible(If(Visible, 1, 0))
            SyncBounds()
        Catch
        End Try
    End Sub

    Protected Overrides Sub OnHandleDestroyed(e As EventArgs)
        If controller IsNot Nothing AndAlso RecreatingHandle Then
            Try
                controller.put_IsVisible(0)
                controller.put_ParentWindow(IntPtr.Zero)
            Catch
            End Try
        End If
        MyBase.OnHandleDestroyed(e)
    End Sub

    ' Once the browser is there it paints the whole control; the control's own painting would flicker under it
    <StructLayout(LayoutKind.Sequential)>
    Private Structure PAINTSTRUCT
        Public hdc As IntPtr
        Public fErase As Integer
        Public rcPaint As RECT
        Public fRestore As Integer
        Public fIncUpdate As Integer
        <MarshalAs(UnmanagedType.ByValArray, SizeConst:=32)> Public rgbReserved As Byte()
    End Structure

    <DllImport("user32.dll")>
    Private Shared Function BeginPaint(hwnd As IntPtr, ByRef ps As PAINTSTRUCT) As IntPtr
    End Function

    <DllImport("user32.dll")>
    Private Shared Function EndPaint(hwnd As IntPtr, ByRef ps As PAINTSTRUCT) As Boolean
    End Function

    Protected Overrides Sub WndProc(ByRef m As Message)
        If m.Msg = &HF AndAlso controller IsNot Nothing Then         ' WM_PAINT
            Dim ps As New PAINTSTRUCT With {.rgbReserved = New Byte(31) {}}
            BeginPaint(m.HWnd, ps)
            EndPaint(m.HWnd, ps)
            m.Result = IntPtr.Zero
            Return
        End If
        MyBase.WndProc(m)
    End Sub

    ' Popups of the page (a select's list) follow the window
    Private Sub OnParentMoved(sender As Object, e As EventArgs)
        Try
            controller?.NotifyParentWindowPositionChanged()
        Catch
        End Try
    End Sub

    Protected Overrides Sub Dispose(disposing As Boolean)
        If disposing Then
            If parentForm IsNot Nothing Then RemoveHandler parentForm.Move, AddressOf OnParentMoved
            Try
                controller?.Close()
            Catch
            End Try
            Try
                If core IsNot Nothing Then Marshal.ReleaseComObject(core)
                If controller IsNot Nothing Then Marshal.ReleaseComObject(controller)
            Catch
            End Try
            core = Nothing
            controller = Nothing
            controller3 = Nothing
            keep.Clear()
        End If
        MyBase.Dispose(disposing)
    End Sub

    Friend Sub RaiseNavigationStarting(e As NavigationEventArgs)
        RaiseEvent NavigationStarting(Me, e)
    End Sub
    Friend Sub RaiseNewWindowRequested(e As NewWindowEventArgs)
        RaiseEvent NewWindowRequested(Me, e)
    End Sub
    Friend Sub RaiseWebMessageReceived(e As MessageEventArgs)
        RaiseEvent WebMessageReceived(Me, e)
    End Sub
    Friend Sub RaiseDocumentTitleChanged()
        RaiseEvent DocumentTitleChanged(Me, EventArgs.Empty)
    End Sub
    Friend Sub RaiseBrowserStopped()
        RaiseEvent BrowserStopped(Me, EventArgs.Empty)
    End Sub

    ' --- the runtime's callbacks --------------------------------------------------

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class Options
        Implements ICoreWebView2EnvironmentOptions, ICoreWebView2EnvironmentOptions2

        Private Shared Function Give(value As String, ByRef p As IntPtr) As Integer
            p = Marshal.StringToCoTaskMemUni(value)
            Return 0
        End Function

        Public Function get_AdditionalBrowserArguments(ByRef value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.get_AdditionalBrowserArguments
            Return Give("", value)
        End Function
        Public Function put_AdditionalBrowserArguments(value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.put_AdditionalBrowserArguments
            Return 0
        End Function
        Public Function get_Language(ByRef value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.get_Language
            Return Give("", value)
        End Function
        Public Function put_Language(value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.put_Language
            Return 0
        End Function
        Public Function get_TargetCompatibleBrowserVersion(ByRef value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.get_TargetCompatibleBrowserVersion
            Return Give(TargetVersion, value)
        End Function
        Public Function put_TargetCompatibleBrowserVersion(value As IntPtr) As Integer Implements ICoreWebView2EnvironmentOptions.put_TargetCompatibleBrowserVersion
            Return 0
        End Function
        Public Function get_AllowSingleSignOnUsingOSPrimaryAccount(ByRef allow As Integer) As Integer Implements ICoreWebView2EnvironmentOptions.get_AllowSingleSignOnUsingOSPrimaryAccount
            allow = 0
            Return 0
        End Function
        Public Function put_AllowSingleSignOnUsingOSPrimaryAccount(allow As Integer) As Integer Implements ICoreWebView2EnvironmentOptions.put_AllowSingleSignOnUsingOSPrimaryAccount
            Return 0
        End Function
        Public Function get_ExclusiveUserDataFolderAccess(ByRef value As Integer) As Integer Implements ICoreWebView2EnvironmentOptions2.get_ExclusiveUserDataFolderAccess
            value = 0
            Return 0
        End Function
        Public Function put_ExclusiveUserDataFolderAccess(value As Integer) As Integer Implements ICoreWebView2EnvironmentOptions2.put_ExclusiveUserDataFolderAccess
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class EnvironmentDone
        Implements ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler
        Private ReadOnly done As New TaskCompletionSource(Of ICoreWebView2Environment)(TaskCreationOptions.RunContinuationsAsynchronously)
        Public ReadOnly Property Task As Task(Of ICoreWebView2Environment)
            Get
                Return done.Task
            End Get
        End Property
        Public Function Invoke(errorCode As Integer, result As ICoreWebView2Environment) As Integer Implements ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler.Invoke
            If errorCode < 0 OrElse result Is Nothing Then
                done.TrySetException(If(Marshal.GetExceptionForHR(errorCode), New COMException("The WebView2 environment was not created.")))
            Else
                done.TrySetResult(result)
            End If
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class ControllerDone
        Implements ICoreWebView2CreateCoreWebView2ControllerCompletedHandler
        Private ReadOnly done As New TaskCompletionSource(Of ICoreWebView2Controller)(TaskCreationOptions.RunContinuationsAsynchronously)
        Public ReadOnly Property Task As Task(Of ICoreWebView2Controller)
            Get
                Return done.Task
            End Get
        End Property
        Public Function Invoke(errorCode As Integer, result As ICoreWebView2Controller) As Integer Implements ICoreWebView2CreateCoreWebView2ControllerCompletedHandler.Invoke
            If errorCode < 0 OrElse result Is Nothing Then
                done.TrySetException(If(Marshal.GetExceptionForHR(errorCode), New COMException("The WebView2 controller was not created.")))
            Else
                done.TrySetResult(result)
            End If
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class ScriptDone
        Implements ICoreWebView2AddScriptToExecuteOnDocumentCreatedCompletedHandler
        Private ReadOnly done As New TaskCompletionSource(Of Boolean)(TaskCreationOptions.RunContinuationsAsynchronously)
        Public ReadOnly Property Task As Task
            Get
                Return done.Task
            End Get
        End Property
        Public Function Invoke(errorCode As Integer, result As String) As Integer Implements ICoreWebView2AddScriptToExecuteOnDocumentCreatedCompletedHandler.Invoke
            If errorCode < 0 Then
                done.TrySetException(If(Marshal.GetExceptionForHR(errorCode), New COMException("The script was not added.")))
            Else
                done.TrySetResult(True)
            End If
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class NavigationHandler
        Implements ICoreWebView2NavigationStartingEventHandler
        Private ReadOnly owner As EdgeView
        Public Sub New(view As EdgeView)
            owner = view
        End Sub
        Public Function Invoke(sender As ICoreWebView2, args As ICoreWebView2NavigationStartingEventArgs) As Integer Implements ICoreWebView2NavigationStartingEventHandler.Invoke
            Try
                Dim e As New NavigationEventArgs With {.Uri = If(TakeString(args.get_Uri()), "")}
                owner.RaiseNavigationStarting(e)
                If e.Cancel Then args.put_Cancel(1)
            Catch
            End Try
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class NewWindowHandler
        Implements ICoreWebView2NewWindowRequestedEventHandler
        Private ReadOnly owner As EdgeView
        Public Sub New(view As EdgeView)
            owner = view
        End Sub
        Public Function Invoke(sender As ICoreWebView2, args As ICoreWebView2NewWindowRequestedEventArgs) As Integer Implements ICoreWebView2NewWindowRequestedEventHandler.Invoke
            Try
                Dim e As New NewWindowEventArgs With {.Uri = If(TakeString(args.get_Uri()), "")}
                owner.RaiseNewWindowRequested(e)
                If e.Handled Then args.put_Handled(1)
            Catch
            End Try
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class MessageHandler
        Implements ICoreWebView2WebMessageReceivedEventHandler
        Private ReadOnly owner As EdgeView
        Public Sub New(view As EdgeView)
            owner = view
        End Sub
        Public Function Invoke(sender As ICoreWebView2, args As ICoreWebView2WebMessageReceivedEventArgs) As Integer Implements ICoreWebView2WebMessageReceivedEventHandler.Invoke
            Try
                Dim e As New MessageEventArgs With {.Source = If(TakeString(args.get_Source()), "")}
                Try
                    e.Message = TakeString(args.TryGetWebMessageAsString())
                Catch                                  ' not a string (E_INVALIDARG)
                End Try
                owner.RaiseWebMessageReceived(e)
            Catch
            End Try
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class TitleHandler
        Implements ICoreWebView2DocumentTitleChangedEventHandler
        Private ReadOnly owner As EdgeView
        Public Sub New(view As EdgeView)
            owner = view
        End Sub
        Public Function Invoke(sender As ICoreWebView2, args As Object) As Integer Implements ICoreWebView2DocumentTitleChangedEventHandler.Invoke
            Try
                owner.RaiseDocumentTitleChanged()
            Catch
            End Try
            Return 0
        End Function
    End Class

    <ComVisible(True), ClassInterface(ClassInterfaceType.None)>
    Private NotInheritable Class FailedHandler
        Implements ICoreWebView2ProcessFailedEventHandler
        Private ReadOnly owner As EdgeView
        Public Sub New(view As EdgeView)
            owner = view
        End Sub
        Public Function Invoke(sender As ICoreWebView2, args As ICoreWebView2ProcessFailedEventArgs) As Integer Implements ICoreWebView2ProcessFailedEventHandler.Invoke
            Try
                ' only the browser process takes the page with it; a page or helper process restarts by itself
                If args.get_ProcessFailedKind() = 0 Then owner.RaiseBrowserStopped()
            Catch
            End Try
            Return 0
        End Function
    End Class

End Class
