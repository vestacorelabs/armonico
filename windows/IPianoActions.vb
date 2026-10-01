' What the Telegram bot is allowed to ask the piano side to do.
'
' Why an interface: the bot only knows "there is something that can play a song
' or list shortcuts". It never touches PianoLink, SongPlayer or Shortcuts itself.
' That keeps the bot testable with a fake (see the console test), and lets the
' form decide how each action really happens.
'
' Threading: the bot calls these methods from a background thread, never from the
' UI thread. The class that implements this interface (the form) must marshal to
' the UI thread itself, for example with Control.Invoke, before touching controls
' or anything that is not thread safe.
Public Interface IPianoActions

    ' Ready-made text for /pianostatus (keyboard, player, alarm, last shortcut).
    Function GetStatusText() As String

    ' Song names without the .mid extension. An empty filter means all songs.
    Function ListSongs(filter As String) As IReadOnlyList(Of String)

    ' Starts a song. "source" says who asked, for example "Telegram",
    ' so the status can show who started it.
    Function Play(song As String, source As String) As PlayResult

    ' Stops the alarm and any song. "reason" is shown as "Stopped by".
    Sub StopAll(reason As String)

    ' Saved shortcuts: name -> notes as text, for example "60 62 64".
    Function ListShortcuts() As IReadOnlyDictionary(Of String, String)

    ' Starts learning mode for one shortcut. The chat ID is kept so that the app
    ' can answer that chat later with TelegramBot.SendMessageAsync when the
    ' sequence is saved or the learning times out.
    ' Returns "" when learning started, otherwise a short reason for the user.
    Function StartLearn(name As String, chatId As Long) As String

    ' Saves a shortcut from MIDI note numbers that the bot already checked
    ' (0 to 127, at least one). Returns "" on success, otherwise a short reason
    ' for the user, for example a duplicate sequence or a reserved key.
    Function AddShortcut(name As String, notes As IReadOnlyList(Of Integer)) As String

    ' False when no shortcut has that name.
    Function DeleteShortcut(name As String) As Boolean

    ' False when nothing was being learned.
    Function CancelLearn() As Boolean

    ' A lesson command (lesson, lessons, lessonstop, getmidi) for the lesson engine.
    ' Returns "" when the engine took it (its answer is sent to the chat later),
    ' otherwise a short reason, for example that lessons are still starting.
    Function LessonCommand(action As String, chatId As Long, args As String) As String

End Interface

' /pianoreset and the live log (/showlog, /stoplog). Kept apart from IPianoActions, like
' IShortcutRunner, so a class that does not have them still works with the bot: the bot then
' answers that the command is not available. Called from the bot's thread.
Public Interface IPianoMaintenance

    ' Starts the full recovery of the keyboard (StuckGuard, the same as "reset" on
    ' piano/shortcut/cmd). Returns the first answer; the result is sent to the chat when it ends.
    Function RequestReset(chatId As Long) As String

    ' Turns the live log on in this chat (isOn) or off everywhere. Returns the answer.
    Function SetLiveLog(chatId As Long, isOn As Boolean) As String

End Interface

' The possible outcomes of Play, so the bot can answer with the same wording
' as the Linux bridge without knowing how the player works inside.
Public Enum PlayResult
    Started
    NotFound
    AlarmRinging
    AlreadyPlaying
    NotConnected
    Failed          ' the file could not be played
    LessonRunning   ' a lesson is using the keyboard
End Enum
