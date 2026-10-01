Imports System.IO

' An error nobody caught: it is written to the log, and Armonico starts again
' by itself with "--recovered" (the alarm and the shortcuts should not stay
' dead until someone notices). At most 3 restarts in 10 minutes; after that it
' stops, so a fault at start-up cannot turn into an endless loop.
Public NotInheritable Class CrashGuard

    Private Shared ReadOnly HistoryFile As String = Path.Combine(AppPaths.DataDir, "crashes.txt")
    Private Const MaxRestarts As Integer = 3
    Private Shared ReadOnly Window As TimeSpan = TimeSpan.FromMinutes(10)
    Private Shared handling As Integer

    Public Shared Sub Install()
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException)
        AddHandler Application.ThreadException, Sub(s, e) Handle(e.Exception)
        AddHandler AppDomain.CurrentDomain.UnhandledException, Sub(s, e) Handle(TryCast(e.ExceptionObject, Exception))
    End Sub

    Public Shared ReadOnly Property Recovered As Boolean
        Get
            Return Environment.GetCommandLineArgs().Any(Function(a) a.Equals("--recovered", StringComparison.OrdinalIgnoreCase))
        End Get
    End Property

    ' Set when the user chose Exit (or an update closes Armonico): an error while closing does not start it again
    Public Shared Property Closing As Boolean

    Private Shared Sub Handle(ex As Exception)
        If Threading.Interlocked.Exchange(handling, 1) = 1 Then Return
        AppLog.Write("CRASH: " & If(ex?.ToString(), "unknown error"))
        PianoLink.PanicAll()        ' first: a song cut by the crash must not leave notes sounding
        Dim restart = False
        Try
            Dim now = DateTime.Now
            Dim recent As New List(Of DateTime)
            If File.Exists(HistoryFile) Then
                For Each l In File.ReadAllLines(HistoryFile)
                    Dim t As DateTime
                    If DateTime.TryParse(l, Globalization.CultureInfo.InvariantCulture, Globalization.DateTimeStyles.None, t) AndAlso now - t < Window Then recent.Add(t)
                Next
            End If
            restart = recent.Count < MaxRestarts AndAlso Not Closing
            recent.Add(now)
            File.WriteAllLines(HistoryFile, recent.Select(Function(t) t.ToString("o", Globalization.CultureInfo.InvariantCulture)))
        Catch
        End Try
        If restart Then
            Try
                Dim psi As New ProcessStartInfo(Environment.ProcessPath) With {.UseShellExecute = False}
                psi.ArgumentList.Add("--recovered")
                psi.ArgumentList.Add("--after")
                psi.ArgumentList.Add(Environment.ProcessId.ToString())
                ' a hidden Armonico comes back hidden
                Dim main = Application.OpenForms.Cast(Of Form)().FirstOrDefault()
                If main Is Nothing OrElse Not main.Visible Then psi.ArgumentList.Add("--tray")
                Process.Start(psi)
                AppLog.Write("CRASH: starting again")
            Catch e2 As Exception
                AppLog.Write("CRASH: could not start again: " & e2.Message)
            End Try
        Else
            AppLog.Write("CRASH: too many restarts in 10 minutes, staying closed")
            Try
                BrandMessage.Show(Lang.T("crash_stop"), "Armonico", MessageBoxButtons.OK, MessageBoxIcon.Error)
            Catch
            End Try
        End If
        Environment.Exit(1)
    End Sub

End Class
