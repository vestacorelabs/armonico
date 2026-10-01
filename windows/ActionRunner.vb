Imports System.IO
Imports System.Threading
Imports ArmonicoWin.Lang

' Runs the actions of a shortcut, one after another, away from the window's
' thread. Every action has a time limit; an action that fails or runs out of
' time is written to the log and the next one still runs. Nothing here ever
' throws back at the caller: a broken webhook must never stop the piano.

' What the actions may ask of the app. The window implements it (ActionsGlue.vb)
' and moves each call to its own thread itself.
Public Interface IActionHost
    ' "" when the song started, otherwise why not
    Function ActPlaySong(song As String) As String
    Sub ActStopPlayback()
    Function ActStartLesson(song As String, openWindow As Boolean) As String
    Function ActOpenLessons(inBrowser As Boolean) As String
    Function ActSendTelegramAsync(text As String) As Task(Of String)
    Function ActPublishMqtt(topic As String, payload As String, retain As Boolean) As String
    Sub ActNotify(title As String, text As String)
    ' the switch in Settings for "Run a command"
    ReadOnly Property ActAllowCommands As Boolean
    Sub ActLog(text As String, isError As Boolean)
End Interface

' What one run knows: who fired it, and the words that fill {shortcut}, {keys}, {time}
Public Class ActionContext
    Public Property Host As IActionHost
    Public Property ShortcutName As String = ""
    Public Property Keys As String = ""
    Public Property IsTest As Boolean

    Public Function Expand(s As String) As String
        If String.IsNullOrEmpty(s) Then Return ""
        Return s.Replace("{shortcut}", ShortcutName).Replace("{keys}", Keys).
                 Replace("{time}", DateTime.Now.ToString("HH:mm")).Replace("{date}", DateTime.Now.ToString("yyyy-MM-dd"))
    End Function
End Class

Public Class ActionRunner

    Private ReadOnly host As IActionHost
    Private ReadOnly running As New HashSet(Of String)(StringComparer.Ordinal)
    Private ReadOnly gate As New Object()

    Public Sub New(host As IActionHost)
        Me.host = host
    End Sub

    ' Starts the list and returns at once. A shortcut whose previous run is
    ' still going (a long Wait, a slow webhook) is not started a second time.
    ' remote: started by name from Telegram or MQTT, not played on the piano. Then
    ' "Run a command" is skipped: commands run only for whoever is at the piano.
    Public Sub RunShortcut(name As String, keys As String, actions As IList(Of ShortcutAction), Optional remote As Boolean = False)
        If actions Is Nothing OrElse actions.Count = 0 Then Return
        If remote AndAlso actions.Any(Function(a) a.Kind = ActionKind.RunCommand) Then
            host.ActLog(T("act_l_cmd_remote", name), False)
            actions = actions.Where(Function(a) a.Kind <> ActionKind.RunCommand).ToList()
            If actions.Count = 0 Then Return
        End If
        SyncLock gate
            If running.Contains(name) Then
                host.ActLog(T("act_l_busy", name), False)
                Return
            End If
            running.Add(name)
        End SyncLock
        Dim list = actions.ToList()
        Task.Run(Async Function()
                     Try
                         Dim ctx As New ActionContext With {.Host = host, .ShortcutName = name, .Keys = keys}
                         For Each a In list
                             Await RunOneCoreAsync(a, ctx).ConfigureAwait(False)
                         Next
                     Finally
                         SyncLock gate
                             running.Remove(name)
                         End SyncLock
                     End Try
                 End Function)
    End Sub

    ' The editor's Test button: one action, right now. Returns "" when it
    ' worked, otherwise the reason, for the editor to show.
    Public Function TestAsync(action As ShortcutAction, name As String, keys As String) As Task(Of String)
        Dim ctx As New ActionContext With {.Host = host, .ShortcutName = name, .Keys = keys, .IsTest = True}
        Return Task.Run(Async Function()
                            ' keys go to the window in front, which during a test is the
                            ' editor itself: a short pause lets the user click elsewhere first
                            If action.Kind = ActionKind.SendKeys Then Await Task.Delay(3000).ConfigureAwait(False)
                            Return Await RunOneCoreAsync(action, ctx).ConfigureAwait(False)
                        End Function)
    End Function

    Private Async Function RunOneCoreAsync(a As ShortcutAction, ctx As ActionContext) As Task(Of String)
        Dim limit = Math.Max(1000, a.TimeoutMs())
        Using cts As New CancellationTokenSource(limit)
            Try
                ' Task.Run also guards against an action that blocks before it returns its task
                Dim work = Task.Run(Function() a.ExecuteAsync(ctx, cts.Token))
                Await work.WaitAsync(TimeSpan.FromMilliseconds(limit)).ConfigureAwait(False)
                host.ActLog($"{ctx.ShortcutName}: {a.Summary()}", False)
                Return ""
            Catch ex As TimeoutException
                Return Report(a, ctx, T("act_e_timeout", limit \ 1000))
            Catch ex As OperationCanceledException
                Return Report(a, ctx, T("act_e_timeout", limit \ 1000))
            Catch ex As Exception
                Return Report(a, ctx, ex.Message)
            End Try
        End Using
    End Function

    Private Function Report(a As ShortcutAction, ctx As ActionContext, message As String) As String
        Try
            host.ActLog(T("act_l_failed", ctx.ShortcutName, a.Summary(), message), True)
        Catch
        End Try
        Return message
    End Function

End Class

' %LOCALAPPDATA%\Armonico\actions.log: what every action did, for when something
' did not happen and the reason is needed. Kept small: past 512 KB the old part
' moves to actions.log.old.
Public NotInheritable Class ActionLog
    Private Shared ReadOnly gate As New Object()
    Public Shared ReadOnly FilePath As String = Path.Combine(AppPaths.DataDir, "actions.log")

    Public Shared Sub Write(text As String, isError As Boolean)
        SyncLock gate
            Try
                If File.Exists(FilePath) AndAlso New FileInfo(FilePath).Length > 512 * 1024 Then
                    File.Move(FilePath, FilePath & ".old", True)
                End If
                File.AppendAllText(FilePath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") & If(isError, "  ERROR  ", "  ") & text & Environment.NewLine)
            Catch
            End Try
        End SyncLock
    End Sub
End Class
