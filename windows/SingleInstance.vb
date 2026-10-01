Imports System.IO
Imports System.IO.Pipes
Imports System.Runtime.InteropServices
Imports System.Threading

' Only one Armonico runs (see Program.vb). A second start does not open a
' second window: it hands its command line to the running copy through a
' named pipe and ends. A plain start says "show" (the window comes to the
' front); the Jump List tasks say "--cmd lesson", "--cmd stop" or "--cmd playlast".
Public NotInheritable Class SingleInstance

    Public Const PipeName As String = "VestaCoreLabs.Armonico.cmd"

    <DllImport("user32.dll")>
    Private Shared Function AllowSetForegroundWindow(processId As Integer) As Boolean
    End Function

    ' "--cmd stop" -> "stop"; nothing -> "show"
    Public Shared Function CommandFrom(args As IEnumerable(Of String)) As String
        Dim list = args.ToList()
        For i = 0 To list.Count - 2
            If list(i).Equals("--cmd", StringComparison.OrdinalIgnoreCase) Then Return Clean(list(i + 1))
        Next
        Return "show"
    End Function

    ' "armonico:diagnostics/" (from a toast) -> "diagnostics"; only known words pass
    Public Shared ReadOnly Known As String() = {"show", "lesson", "stop", "playlast", "diagnostics"}

    Public Shared Function Clean(raw As String) As String
        Dim c = If(raw, "").Trim().Trim(""""c).ToLowerInvariant()
        If c.StartsWith(Notifier.Protocol & ":") Then c = c.Substring(Notifier.Protocol.Length + 1)
        c = c.Trim("/"c, " "c)
        Return If(Known.Contains(c), c, "show")
    End Function

    ' Second copy: send the command. False when the running copy did not answer.
    Public Shared Function SendToRunning(command As String) As Boolean
        Try
            ' this copy was just started by the user, so it may let the other one take the front
            AllowSetForegroundWindow(-1)
            Using client As New NamedPipeClientStream(".", PipeName, PipeDirection.Out)
                client.Connect(2000)
                Using w As New StreamWriter(client)
                    w.WriteLine(command)
                    w.Flush()
                End Using
            End Using
            Return True
        Catch
            Return False
        End Try
    End Function

    ' First copy: listen for commands; each one is handed to the callback
    ' (on the listening thread, the receiver moves it to the window's thread).
    Public Shared Sub Listen(onCommand As Action(Of String), stopToken As CancellationToken)
        Dim t As New Thread(Sub() ListenLoop(onCommand, stopToken)) With {.IsBackground = True, .Name = "Armonico command pipe"}
        t.Start()
    End Sub

    Private Shared Sub ListenLoop(onCommand As Action(Of String), stopToken As CancellationToken)
        Do While Not stopToken.IsCancellationRequested
            Try
                ' CurrentUserOnly: only this Windows user's programs may send commands
                Using server As New NamedPipeServerStream(PipeName, PipeDirection.In, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous Or PipeOptions.CurrentUserOnly)
                    server.WaitForConnectionAsync(stopToken).GetAwaiter().GetResult()
                    Using r As New StreamReader(server)
                        Dim line = r.ReadLine()
                        If line IsNot Nothing AndAlso line.Length <= 64 Then onCommand(Clean(line))
                    End Using
                End Using
            Catch ex As OperationCanceledException
                Return
            Catch ex As Exception
                AppLog.Write("Command pipe: " & ex.Message)
                Thread.Sleep(500)
            End Try
        Loop
    End Sub

End Class
