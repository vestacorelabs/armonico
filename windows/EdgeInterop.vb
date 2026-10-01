Imports System.Runtime.InteropServices

' ============================================================================
' EdgeInterop: the COM interfaces of the Microsoft Edge WebView2 Runtime that
' EdgeView uses, declared by hand so that no WebView2 SDK file ships with Armonico.
'
' Only the methods EdgeView calls are named; the others keep their place in the
' vtable as Unused slots, because COM finds a method by its position. The order and
' the IIDs follow the published WebView2 interface definitions (WebView2.idl).
' Strings that the runtime returns are allocated with CoTaskMemAlloc, so they come
' back as IntPtr and EdgeInterop.TakeString reads and frees them.
' ============================================================================
Friend Module EdgeInterop

    <StructLayout(LayoutKind.Sequential)>
    Friend Structure RECT
        Public Left As Integer
        Public Top As Integer
        Public Right As Integer
        Public Bottom As Integer
    End Structure

    ' Reads a string the runtime allocated, and frees it.
    Friend Function TakeString(p As IntPtr) As String
        If p = IntPtr.Zero Then Return Nothing
        Try
            Return Marshal.PtrToStringUni(p)
        Finally
            Marshal.FreeCoTaskMem(p)
        End Try
    End Function

    <ComImport, Guid("b96d755e-0319-4e92-a296-23436f46a1fc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2Environment
        Sub CreateCoreWebView2Controller(parentWindow As IntPtr, handler As ICoreWebView2CreateCoreWebView2ControllerCompletedHandler)
    End Interface

    <ComImport, Guid("4d00c0d1-9434-4eb6-8078-8697a560334f"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2Controller
        Function get_IsVisible() As Integer
        Sub put_IsVisible(isVisible As Integer)
        Function get_Bounds() As RECT
        Sub put_Bounds(bounds As RECT)
        Sub Unused4()
        Sub Unused5()
        Sub Unused6()
        Sub Unused7()
        Sub Unused8()
        Sub MoveFocus(reason As Integer)
        Sub Unused10()
        Sub Unused11()
        Sub Unused12()
        Sub Unused13()
        Sub Unused14()
        Sub Unused15()
        Sub Unused16()
        Sub Unused17()
        Sub Unused18()
        Sub put_ParentWindow(parentWindow As IntPtr)
        Sub NotifyParentWindowPositionChanged()
        Sub Close()
        Function get_CoreWebView2() As ICoreWebView2
    End Interface

    ' ICoreWebView2Controller3 (runtime 1.0.864 and later), with its two base interfaces' slots
    ' repeated: ICoreWebView2Controller (23) and ICoreWebView2Controller2 (2)
    <ComImport, Guid("f9614724-5d2b-41dc-aef7-73d62b51543b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2Controller3
        Sub B0() : Sub B1() : Sub B2() : Sub B3() : Sub B4() : Sub B5() : Sub B6() : Sub B7()
        Sub B8() : Sub B9() : Sub B10() : Sub B11() : Sub B12() : Sub B13() : Sub B14() : Sub B15()
        Sub B16() : Sub B17() : Sub B18() : Sub B19() : Sub B20() : Sub B21() : Sub B22()
        Sub B23()
        ' COREWEBVIEW2_COLOR {A, R, G, B}, one byte each: A | R << 8 | G << 16 | B << 24
        Sub put_DefaultBackgroundColor(argb As UInteger)
        Function get_RasterizationScale() As Double
        Sub put_RasterizationScale(scale As Double)
        Function get_ShouldDetectMonitorScaleChanges() As Integer
        Sub put_ShouldDetectMonitorScaleChanges(value As Integer)
    End Interface

    <ComImport, Guid("76eceacb-0462-4d94-ac83-423a6793775e"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2
        Function get_Settings() As ICoreWebView2Settings
        Function get_Source() As IntPtr
        Sub Navigate(<MarshalAs(UnmanagedType.LPWStr)> uri As String)
        Sub Unused3()
        Function add_NavigationStarting(handler As ICoreWebView2NavigationStartingEventHandler) As Long
        Sub Unused5()
        Sub Unused6()
        Sub Unused7()
        Sub Unused8()
        Sub Unused9()
        Sub Unused10()
        Sub Unused11()
        Sub Unused12()
        Sub Unused13()
        Sub Unused14()
        Sub Unused15()
        Sub Unused16()
        Sub Unused17()
        Sub Unused18()
        Sub Unused19()
        Sub Unused20()
        Sub Unused21()
        Function add_ProcessFailed(handler As ICoreWebView2ProcessFailedEventHandler) As Long
        Sub Unused23()
        Sub AddScriptToExecuteOnDocumentCreated(<MarshalAs(UnmanagedType.LPWStr)> javaScript As String, handler As ICoreWebView2AddScriptToExecuteOnDocumentCreatedCompletedHandler)
        Sub Unused25()
        Sub Unused26()
        Sub Unused27()
        Sub Unused28()
        Sub Unused29()
        Sub Unused30()
        Function add_WebMessageReceived(handler As ICoreWebView2WebMessageReceivedEventHandler) As Long
        Sub Unused32()
        Sub Unused33()
        Sub Unused34()
        Sub Unused35()
        Sub Unused36()
        Sub Unused37()
        Sub Unused38()
        Sub Unused39()
        Sub Unused40()
        Function add_NewWindowRequested(handler As ICoreWebView2NewWindowRequestedEventHandler) As Long
        Sub Unused42()
        Function add_DocumentTitleChanged(handler As ICoreWebView2DocumentTitleChangedEventHandler) As Long
        Sub Unused44()
        Function get_DocumentTitle() As IntPtr
    End Interface

    <ComImport, Guid("e562e4f0-d7fa-43ac-8d71-c05150499f00"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2Settings
        Sub Unused0()
        Sub Unused1()
        Sub Unused2()
        Sub Unused3()
        Sub Unused4()
        Sub Unused5()
        Function get_IsStatusBarEnabled() As Integer
        Sub put_IsStatusBarEnabled(enabled As Integer)
        Function get_AreDevToolsEnabled() As Integer
        Sub put_AreDevToolsEnabled(enabled As Integer)
    End Interface

    <ComImport, Guid("5b495469-e119-438a-9b18-7604f25f2e49"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2NavigationStartingEventArgs
        Function get_Uri() As IntPtr
        Sub Unused1()
        Sub Unused2()
        Sub Unused3()
        Function get_Cancel() As Integer
        Sub put_Cancel(cancel As Integer)
    End Interface

    <ComImport, Guid("34acb11c-fc37-4418-9132-f9c21d1eafb9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2NewWindowRequestedEventArgs
        Function get_Uri() As IntPtr
        Sub Unused1()
        Sub Unused2()
        Sub put_Handled(handled As Integer)
    End Interface

    <ComImport, Guid("0f99a40c-e962-4207-9e92-e3d542eff849"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2WebMessageReceivedEventArgs
        Function get_Source() As IntPtr
        Function get_WebMessageAsJson() As IntPtr
        Function TryGetWebMessageAsString() As IntPtr
    End Interface

    ' Options handed to the runtime when the environment is made (EdgeView.Options)
    <ComImport, Guid("2fde08a8-1e9a-4766-8c05-95a9ceb9d1c5"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2EnvironmentOptions
        <PreserveSig> Function get_AdditionalBrowserArguments(ByRef value As IntPtr) As Integer
        <PreserveSig> Function put_AdditionalBrowserArguments(value As IntPtr) As Integer
        <PreserveSig> Function get_Language(ByRef value As IntPtr) As Integer
        <PreserveSig> Function put_Language(value As IntPtr) As Integer
        <PreserveSig> Function get_TargetCompatibleBrowserVersion(ByRef value As IntPtr) As Integer
        <PreserveSig> Function put_TargetCompatibleBrowserVersion(value As IntPtr) As Integer
        <PreserveSig> Function get_AllowSingleSignOnUsingOSPrimaryAccount(ByRef allow As Integer) As Integer
        <PreserveSig> Function put_AllowSingleSignOnUsingOSPrimaryAccount(allow As Integer) As Integer
    End Interface

    <ComImport, Guid("ff85c98a-1ba7-4a6b-90c8-2b752c89e9e2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2EnvironmentOptions2
        <PreserveSig> Function get_ExclusiveUserDataFolderAccess(ByRef value As Integer) As Integer
        <PreserveSig> Function put_ExclusiveUserDataFolderAccess(value As Integer) As Integer
    End Interface

    ' Callbacks that EdgeView implements. The runtime calls them on the UI thread.
    <ComImport, Guid("4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler
        <PreserveSig> Function Invoke(errorCode As Integer, result As ICoreWebView2Environment) As Integer
    End Interface

    <ComImport, Guid("6c4819f3-c9b7-4260-8127-c9f5bde7f68c"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2CreateCoreWebView2ControllerCompletedHandler
        <PreserveSig> Function Invoke(errorCode As Integer, result As ICoreWebView2Controller) As Integer
    End Interface

    <ComImport, Guid("b99369f3-9b11-47b5-bc6f-8e7895fcea17"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2AddScriptToExecuteOnDocumentCreatedCompletedHandler
        <PreserveSig> Function Invoke(errorCode As Integer, <MarshalAs(UnmanagedType.LPWStr)> result As String) As Integer
    End Interface

    <ComImport, Guid("9adbe429-f36d-432b-9ddc-f8881fbd76e3"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2NavigationStartingEventHandler
        <PreserveSig> Function Invoke(sender As ICoreWebView2, args As ICoreWebView2NavigationStartingEventArgs) As Integer
    End Interface

    <ComImport, Guid("d4c185fe-c81c-4989-97af-2d3fa7ab5651"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2NewWindowRequestedEventHandler
        <PreserveSig> Function Invoke(sender As ICoreWebView2, args As ICoreWebView2NewWindowRequestedEventArgs) As Integer
    End Interface

    <ComImport, Guid("57213f19-00e6-49fa-8e07-898ea01ecbd2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2WebMessageReceivedEventHandler
        <PreserveSig> Function Invoke(sender As ICoreWebView2, args As ICoreWebView2WebMessageReceivedEventArgs) As Integer
    End Interface

    <ComImport, Guid("8155a9a4-1474-4a86-8cae-151b0fa6b8ca"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2ProcessFailedEventArgs
        Function get_ProcessFailedKind() As Integer      ' 0: the browser process exited
    End Interface

    <ComImport, Guid("79e0aea4-990b-42d9-aa1d-0fcc2e5bc7f1"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2ProcessFailedEventHandler
        <PreserveSig> Function Invoke(sender As ICoreWebView2, args As ICoreWebView2ProcessFailedEventArgs) As Integer
    End Interface

    <ComImport, Guid("f5f2b923-953e-4042-9f95-f3a118e1afd4"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Friend Interface ICoreWebView2DocumentTitleChangedEventHandler
        <PreserveSig> Function Invoke(sender As ICoreWebView2, <MarshalAs(UnmanagedType.IUnknown)> args As Object) As Integer
    End Interface

End Module
