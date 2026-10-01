Imports System.Runtime.InteropServices

' The Jump List: right-click on Armonico's taskbar button shows tasks
' ("Start a lesson", "Stop", "Play last song"). Each task starts Armonico.exe
' with "--cmd <name>"; the copy that is already running gets the command
' through SingleInstance and does it. WPF has a JumpList class, but a WinForms
' program talks to the shell's own COM interface (ICustomDestinationList).
Public NotInheritable Class JumpList

    <ComImport, Guid("6332debf-87b5-4670-90c0-5e57b408a49e"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Private Interface ICustomDestinationList
        Sub SetAppID(<MarshalAs(UnmanagedType.LPWStr)> appId As String)
        Sub BeginList(ByRef minSlots As UInteger, ByRef riid As Guid, <MarshalAs(UnmanagedType.Interface)> ByRef removed As Object)
        Sub AppendCategory(<MarshalAs(UnmanagedType.LPWStr)> category As String, array As IObjectArray)
        Sub AppendKnownCategory(category As Integer)
        Sub AddUserTasks(array As IObjectArray)
        Sub CommitList()
        Sub GetRemovedDestinations(ByRef riid As Guid, <MarshalAs(UnmanagedType.Interface)> ByRef removed As Object)
        Sub DeleteList(<MarshalAs(UnmanagedType.LPWStr)> appId As String)
        Sub AbortList()
    End Interface

    <ComImport, Guid("92ca9dcd-5622-4bba-a805-5e9f541bd8c9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Private Interface IObjectArray
        Sub GetCount(ByRef count As UInteger)
        Sub GetAt(index As UInteger, ByRef riid As Guid, <MarshalAs(UnmanagedType.Interface)> ByRef obj As Object)
    End Interface

    <ComImport, Guid("5632b1a4-e38a-400a-928a-d4cd63230295"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Private Interface IObjectCollection
        ' IObjectArray
        Sub GetCount(ByRef count As UInteger)
        Sub GetAt(index As UInteger, ByRef riid As Guid, <MarshalAs(UnmanagedType.Interface)> ByRef obj As Object)
        ' IObjectCollection
        Sub AddObject(<MarshalAs(UnmanagedType.Interface)> obj As Object)
        Sub AddFromArray(source As IObjectArray)
        Sub RemoveObjectAt(index As UInteger)
        Sub Clear()
    End Interface

    <ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Private Interface IShellLinkW
        Sub GetPath(<MarshalAs(UnmanagedType.LPWStr)> file As Text.StringBuilder, max As Integer, data As IntPtr, flags As UInteger)
        Sub GetIDList(ByRef pidl As IntPtr)
        Sub SetIDList(pidl As IntPtr)
        Sub GetDescription(<MarshalAs(UnmanagedType.LPWStr)> name As Text.StringBuilder, max As Integer)
        Sub SetDescription(<MarshalAs(UnmanagedType.LPWStr)> name As String)
        Sub GetWorkingDirectory(<MarshalAs(UnmanagedType.LPWStr)> dir As Text.StringBuilder, max As Integer)
        Sub SetWorkingDirectory(<MarshalAs(UnmanagedType.LPWStr)> dir As String)
        Sub GetArguments(<MarshalAs(UnmanagedType.LPWStr)> args As Text.StringBuilder, max As Integer)
        Sub SetArguments(<MarshalAs(UnmanagedType.LPWStr)> args As String)
        Sub GetHotkey(ByRef hotkey As UShort)
        Sub SetHotkey(hotkey As UShort)
        Sub GetShowCmd(ByRef show As Integer)
        Sub SetShowCmd(show As Integer)
        Sub GetIconLocation(<MarshalAs(UnmanagedType.LPWStr)> path As Text.StringBuilder, max As Integer, ByRef index As Integer)
        Sub SetIconLocation(<MarshalAs(UnmanagedType.LPWStr)> path As String, index As Integer)
        Sub SetRelativePath(<MarshalAs(UnmanagedType.LPWStr)> path As String, reserved As UInteger)
        Sub Resolve(hwnd As IntPtr, flags As UInteger)
        Sub SetPath(<MarshalAs(UnmanagedType.LPWStr)> file As String)
    End Interface

    <StructLayout(LayoutKind.Sequential, Pack:=4)>
    Private Structure PropertyKey
        Public fmtid As Guid
        Public pid As UInteger
    End Structure

    ' PROPVARIANT holding a string (VT_LPWSTR = 31): type at 0, the pointer at 8
    <StructLayout(LayoutKind.Explicit, Size:=24)>
    Private Structure PropVariant
        <FieldOffset(0)> Public vt As UShort
        <FieldOffset(8)> Public pointer As IntPtr
    End Structure

    <ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)>
    Private Interface IPropertyStore
        Sub GetCount(ByRef count As UInteger)
        Sub GetAt(index As UInteger, ByRef key As PropertyKey)
        Sub GetValue(ByRef key As PropertyKey, ByRef value As PropVariant)
        Sub SetValue(ByRef key As PropertyKey, ByRef value As PropVariant)
        Sub Commit()
    End Interface

    Private Shared ReadOnly CLSID_DestinationList As New Guid("77f10cf0-3db5-4966-b520-b7c54fd35ed6")
    Private Shared ReadOnly CLSID_EnumerableObjectCollection As New Guid("2d3468c1-36a7-43b6-ac24-d3f02fd9607a")
    Private Shared ReadOnly CLSID_ShellLink As New Guid("00021401-0000-0000-C000-000000000046")

    Private Shared Function Create(Of T)(clsid As Guid) As T
        Return CType(Activator.CreateInstance(Type.GetTypeFromCLSID(clsid, True)), T)
    End Function

    ' A task: Armonico.exe --cmd <command>, shown with the given title
    Private Shared Function MakeTask(title As String, command As String) As IShellLinkW
        Dim exe = Environment.ProcessPath
        Dim link = Create(Of IShellLinkW)(CLSID_ShellLink)
        link.SetPath(exe)
        link.SetArguments("--cmd " & command)
        link.SetIconLocation(exe, 0)
        link.SetDescription(title)
        ' the text in the list is the link's System.Title property
        Dim store = CType(link, IPropertyStore)
        Dim key As New PropertyKey With {.fmtid = New Guid("F29F85E0-4FF9-1068-AB91-08002B27B3D9"), .pid = 2}
        Dim pv As New PropVariant With {.vt = 31, .pointer = Marshal.StringToCoTaskMemUni(title)}
        Try
            store.SetValue(key, pv)
            store.Commit()
        Finally
            Marshal.FreeCoTaskMem(pv.pointer)
        End Try
        Return link
    End Function

    ' Builds the list again (also after the language changes). Never throws:
    ' without a taskbar (or under Wine) there simply is no Jump List.
    Public Shared Sub Update()
        Try
            Dim list = Create(Of ICustomDestinationList)(CLSID_DestinationList)
            Dim slots As UInteger
            Dim iid = GetType(IObjectArray).GUID
            Dim removed As Object = Nothing
            list.BeginList(slots, iid, removed)
            Dim tasks = Create(Of IObjectCollection)(CLSID_EnumerableObjectCollection)
            tasks.AddObject(MakeTask(Lang.T("jl_lesson"), "lesson"))
            tasks.AddObject(MakeTask(Lang.T("jl_playlast"), "playlast"))
            tasks.AddObject(MakeTask(Lang.T("jl_stop"), "stop"))
            list.AddUserTasks(CType(tasks, IObjectArray))
            list.CommitList()
        Catch ex As Exception
            AppLog.Write("Jump list: not available (" & ex.Message & ")")
        End Try
    End Sub

End Class
