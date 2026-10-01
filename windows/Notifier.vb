Imports System.IO
Imports System.Runtime.InteropServices
Imports Microsoft.Win32

' Windows notifications, one door for the whole program: Notifier.Show(title, text).
' A real Windows 10/11 toast (it stays in the notification center), made through
' the Windows Runtime directly with a few COM calls, so the program needs no
' extra Windows SDK package. A desktop program without an installer package
' is allowed to send toasts once its name (AppUserModelID) is registered under
' HKCU\Software\Classes\AppUserModelId with a display name and an icon; no
' Start menu shortcut is needed. If anything in that chain fails, the old
' balloon of the tray icon is shown instead.
Public Enum NotifyKind
    General         ' always shown (for example the "still running" hint)
    Alarm
    Keyboard        ' the keyboard was unplugged or came back
    Update          ' a new version (sent by the updater)
    Practice        ' the daily practice reminder
    RemoteSong      ' a song started from Home Assistant or Telegram
    LessonFinished
    Errors          ' errors, and "restarted after an error"
End Enum

Public NotInheritable Class Notifier

    Public Const AppId As String = "VestaCoreLabs.Armonico"

    ' The tray icon, for the balloon fallback (set by the main window)
    Public Shared Property Tray As NotifyIcon

    ' Asked before every notification: is this kind switched on in Settings? (notify_* keys)
    Public Shared Property IsEnabled As Func(Of NotifyKind, Boolean)

    ' A command the user picked from a notification (its button, or a click on the
    ' tray balloon): "show", "diagnostics" ... handled by the main window.
    Public Shared Event ActionRequested(command As String)

    Private Shared registered As Boolean
    Private Shared toastsFailed As Boolean
    Private Shared balloonAction As String = "show"
    Private Shared balloonHooked As NotifyIcon

    Public Shared Sub Show(title As String, text As String)
        Show(NotifyKind.General, title, text)
    End Sub

    ' actionCommand: an extra button on the toast that runs this command
    ' (actionText is its caption); the toast itself opens the window.
    Public Shared Sub Show(kind As NotifyKind, title As String, text As String, Optional actionCommand As String = Nothing, Optional actionText As String = Nothing)
        If kind <> NotifyKind.General Then
            Dim check = IsEnabled
            Try
                If check IsNot Nothing AndAlso Not check(kind) Then Return
            Catch
            End Try
        End If
        AppLog.Write("Notification (" & kind.ToString() & "): " & title & " | " & text)
        Dim t = If(title, ""), b = If(text, "")
        Task.Run(Sub()
                     If Not toastsFailed AndAlso TryToast(t, b, actionCommand, actionText) Then Return
                     Balloon(t, b, actionCommand)
                 End Sub)
    End Sub

    Private Shared Sub Balloon(title As String, text As String, actionCommand As String)
        Try
            Dim tray = Notifier.Tray
            If tray Is Nothing OrElse Not tray.Visible Then Return
            If balloonHooked IsNot tray Then
                balloonHooked = tray
                AddHandler tray.BalloonTipClicked, Sub() RaiseEvent ActionRequested(balloonAction)
            End If
            balloonAction = If(String.IsNullOrEmpty(actionCommand), "show", actionCommand)
            tray.ShowBalloonTip(5000, title, If(text = "", " ", text), ToolTipIcon.Info)
        Catch
        End Try
    End Sub

    Public Shared Sub RaiseAction(command As String)
        RaiseEvent ActionRequested(command)
    End Sub

    ' ---------- registration ----------

    Public Shared Sub EnsureRegistered()
        If registered Then Return
        registered = True
        Dim iconPath = Path.Combine(AppPaths.DataDir, "armonico-notify.png")
        Try
            If Not File.Exists(iconPath) Then
                Directory.CreateDirectory(AppPaths.DataDir)
                Using ico = Brand.LoadIcon(), big As New Icon(ico, 256, 256), bmp = big.ToBitmap()
                    bmp.Save(iconPath, Drawing.Imaging.ImageFormat.Png)
                End Using
            End If
        Catch
        End Try
        Using k = Registry.CurrentUser.CreateSubKey("Software\Classes\AppUserModelId\" & AppId)
            k.SetValue("DisplayName", "Armonico")
            If File.Exists(iconPath) Then k.SetValue("IconUri", iconPath)
            k.SetValue("IconBackgroundColor", "FF13233A")
        End Using
        ' armonico: links, so a toast (and its button) can reach the running
        ' Armonico without a COM activator: Windows starts Armonico.exe
        ' --cmd "armonico:diagnostics", and SingleInstance hands it over
        Using k = Registry.CurrentUser.CreateSubKey("Software\Classes\" & Protocol)
            k.SetValue("", "URL:Armonico")
            k.SetValue("URL Protocol", "")
            Using cmd = k.CreateSubKey("shell\open\command")
                cmd.SetValue("", """" & Environment.ProcessPath & """ --cmd ""%1""")
            End Using
        End Using
    End Sub

    Public Const Protocol As String = "armonico"

    ' ---------- the Windows Runtime calls ----------

    <DllImport("combase.dll", CharSet:=CharSet.Unicode)>
    Private Shared Function WindowsCreateString(s As String, length As Integer, ByRef hstring As IntPtr) As Integer
    End Function
    <DllImport("combase.dll")>
    Private Shared Function WindowsDeleteString(hstring As IntPtr) As Integer
    End Function
    <DllImport("combase.dll")>
    Private Shared Function RoActivateInstance(classId As IntPtr, ByRef instance As IntPtr) As Integer
    End Function
    <DllImport("combase.dll")>
    Private Shared Function RoGetActivationFactory(classId As IntPtr, ByRef iid As Guid, ByRef factory As IntPtr) As Integer
    End Function

    <UnmanagedFunctionPointer(CallingConvention.StdCall)>
    Private Delegate Function FnStr(this As IntPtr, s As IntPtr) As Integer
    <UnmanagedFunctionPointer(CallingConvention.StdCall)>
    Private Delegate Function FnPtrOut(this As IntPtr, p As IntPtr, ByRef result As IntPtr) As Integer
    <UnmanagedFunctionPointer(CallingConvention.StdCall)>
    Private Delegate Function FnPtr(this As IntPtr, p As IntPtr) As Integer

    Private Shared ReadOnly IID_IXmlDocumentIO As New Guid("6cd0e74e-ee65-4489-9ebf-ca43e87ba637")
    Private Shared ReadOnly IID_IXmlDocument As New Guid("f7f3a506-1e87-42d6-bcfb-b8c809fa5494")
    Private Shared ReadOnly IID_IToastNotificationFactory As New Guid("04124b20-82c6-4229-b109-fd9ed4662b53")
    Private Shared ReadOnly IID_IToastNotificationManagerStatics As New Guid("50ac103f-d235-4598-bbef-98fe4d1a3ad4")

    ' slot 0-2 IUnknown, 3-5 IInspectable, the interface's own methods from 6
    Private Shared Function Slot(Of T As Class)(obj As IntPtr, index As Integer) As T
        Dim vtable = Marshal.ReadIntPtr(obj)
        Return Marshal.GetDelegateForFunctionPointer(Of T)(Marshal.ReadIntPtr(vtable, index * IntPtr.Size))
    End Function

    Private Shared Function HStr(s As String) As IntPtr
        Dim h As IntPtr
        Marshal.ThrowExceptionForHR(WindowsCreateString(s, s.Length, h))
        Return h
    End Function

    Private Shared Function TryToast(title As String, text As String, actionCommand As String, actionText As String) As Boolean
        If Not OperatingSystem.IsWindowsVersionAtLeast(10, 0, 10240) Then Return False
        Dim strings As New List(Of IntPtr), objects As New List(Of IntPtr)
        Try
            EnsureRegistered()
            Dim esc = Function(x As String) Security.SecurityElement.Escape(x)
            Dim actions = ""
            If Not String.IsNullOrEmpty(actionCommand) Then
                actions = "<actions><action activationType=""protocol"" content=""" & esc(If(actionText, actionCommand)) &
                          """ arguments=""" & Protocol & ":" & esc(actionCommand) & """/></actions>"
            End If
            Dim xml = "<toast activationType=""protocol"" launch=""" & Protocol & ":show""><visual><binding template=""ToastGeneric""><text>" & esc(title) &
                      "</text><text>" & esc(text) & "</text></binding></visual>" & actions & "</toast>"

            ' an XmlDocument with the toast's content
            Dim cls = HStr("Windows.Data.Xml.Dom.XmlDocument") : strings.Add(cls)
            Dim doc As IntPtr
            Marshal.ThrowExceptionForHR(RoActivateInstance(cls, doc)) : objects.Add(doc)
            Dim docIo As IntPtr
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(doc, IID_IXmlDocumentIO, docIo)) : objects.Add(docIo)
            Dim content = HStr(xml) : strings.Add(content)
            Marshal.ThrowExceptionForHR(Slot(Of FnStr)(docIo, 6)(docIo, content))           ' IXmlDocumentIO.LoadXml
            Dim docMain As IntPtr
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(doc, IID_IXmlDocument, docMain)) : objects.Add(docMain)

            ' the toast itself
            Dim clsToast = HStr("Windows.UI.Notifications.ToastNotification") : strings.Add(clsToast)
            Dim factory As IntPtr
            Marshal.ThrowExceptionForHR(RoGetActivationFactory(clsToast, IID_IToastNotificationFactory, factory)) : objects.Add(factory)
            Dim toast As IntPtr
            Marshal.ThrowExceptionForHR(Slot(Of FnPtrOut)(factory, 6)(factory, docMain, toast)) : objects.Add(toast)   ' CreateToastNotification

            ' the notifier for Armonico's registered name, and Show
            Dim clsMgr = HStr("Windows.UI.Notifications.ToastNotificationManager") : strings.Add(clsMgr)
            Dim mgr As IntPtr
            Marshal.ThrowExceptionForHR(RoGetActivationFactory(clsMgr, IID_IToastNotificationManagerStatics, mgr)) : objects.Add(mgr)
            Dim id = HStr(AppId) : strings.Add(id)
            Dim notifier As IntPtr
            Marshal.ThrowExceptionForHR(Slot(Of FnPtrOut)(mgr, 7)(mgr, id, notifier)) : objects.Add(notifier)       ' CreateToastNotifierWithId
            Marshal.ThrowExceptionForHR(Slot(Of FnPtr)(notifier, 6)(notifier, toast))                                ' IToastNotifier.Show
            Return True
        Catch ex As Exception
            toastsFailed = True
            AppLog.Write("Notification: toasts are not available here, using the tray balloon (" & ex.Message & ")")
            Return False
        Finally
            For Each o In objects
                If o <> IntPtr.Zero Then Marshal.Release(o)
            Next
            For Each s In strings
                If s <> IntPtr.Zero Then WindowsDeleteString(s)
            Next
        End Try
    End Function

End Class
