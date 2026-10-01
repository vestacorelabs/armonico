' ============================================================================
' Topics: the root of every MQTT topic this app reads and writes.
'
' Each kind of Armonico has a root of its own, so one broker can carry several pianos
' without mixing them (docs/mqtt.md): piano/ for a regular Linux install, pianoDevice/
' for the Armonico Pi, pianoAndroid/ for the Android app, and pianoWindows/ here. The
' lesson engine inside the app takes the same root from ARMONICO_WINDOWS=yes
' (lessons/piano_topics.py), and the Home Assistant package the app sends is made for
' it (HomeAssistant/piano.json, from setup/ha_setup.py).
' ============================================================================
' A class and not a module: a module's members are visible everywhere without its name, and
' VB is not case sensitive, so a local variable called root would become this constant.
Public NotInheritable Class Topics
    Public Const Root As String = "pianoWindows"

    Private Sub New()
    End Sub
End Class
