Imports System.IO
Imports System.Text

' A small rolling log: %LOCALAPPDATA%\Armonico\logs\armonico.log, at most
' 1 MB per file and three files (armonico.log, .1, .2). The diagnostics file
' packs these, so a problem can be looked at after it happened.
Public NotInheritable Class AppLog

    Public Shared ReadOnly LogDir As String = Path.Combine(AppPaths.DataDir, "logs")
    Public Shared ReadOnly LogFile As String = Path.Combine(LogDir, "armonico.log")
    Private Const MaxBytes As Long = 1_000_000
    Private Const Keep As Integer = 3
    Private Shared ReadOnly gate As New Object()

    ' Every line, after it was written (the live log listens). Raised on the writer's thread.
    Public Shared Event Written(text As String)

    Public Shared Sub Write(text As String)
        If text Is Nothing Then Return
        SyncLock gate
            Try
                Directory.CreateDirectory(LogDir)
                Dim info As New FileInfo(LogFile)
                If info.Exists AndAlso info.Length > MaxBytes Then Roll()
                File.AppendAllText(LogFile, $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {text}{Environment.NewLine}", New UTF8Encoding(False))
            Catch
                ' a log must never break the program
            End Try
        End SyncLock
        Try
            RaiseEvent Written(text)
        Catch
            ' nor may a listener
        End Try
    End Sub

    ' armonico.log -> .1 -> .2; the oldest falls off
    Private Shared Sub Roll()
        For i = Keep - 1 To 1 Step -1
            Dim src = If(i = 1, LogFile, LogFile & "." & (i - 1).ToString())
            Dim dst = LogFile & "." & i.ToString()
            If File.Exists(src) Then File.Move(src, dst, True)
        Next
    End Sub

    Public Shared Function Files() As List(Of String)
        Dim list As New List(Of String)
        If File.Exists(LogFile) Then list.Add(LogFile)
        For i = 1 To Keep - 1
            Dim f = LogFile & "." & i.ToString()
            If File.Exists(f) Then list.Add(f)
        Next
        Return list
    End Function

End Class
