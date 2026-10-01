Imports System.Text.RegularExpressions

' ============================================================================
' SongTitles: a song's name as people write it ("fur_elise" -> "Für Elise").
' Made by tools/make-song-titles.py from lessons/song_titles.py, the one table the
' lesson screen, the status screen, the Armonico Pi and the Android app use. Do not
' edit by hand; run the script after changing song_titles.py.
' ============================================================================
Public Module SongTitles

    Private ReadOnly Titles As New Dictionary(Of String, String) From {
        {"au_clair_de_la_lune", "Au clair de la lune"},
        {"bella_ciao", "Bella Ciao"},
        {"eine_kleine_nachtmusik", "Eine kleine Nachtmusik"},
        {"frere_jacques", "Frère Jacques"},
        {"fur_elise", "Für Elise"},
        {"go_tell_aunt_rhody", "Go Tell Aunt Rhody"},
        {"hatikva", "Hatikvah"},
        {"hot_cross_buns", "Hot Cross Buns"},
        {"jingle_bells", "Jingle Bells"},
        {"london_bridge", "London Bridge"},
        {"mary_had_a_little_lamb", "Mary Had a Little Lamb"},
        {"minuet_in_g", "Minuet in G"},
        {"ode_to_joy", "Ode to Joy"},
        {"old_macdonald", "Old MacDonald"},
        {"rondo_alla_turca", "Rondo alla Turca"},
        {"this_old_man", "This Old Man"},
        {"twinkle_twinkle", "Twinkle, Twinkle, Little Star"},
        {"yonatan_hakatan", "Yonatan HaKatan"}
    }

    Private ReadOnly Small As New HashSet(Of String) From {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to"}

    ' The real title of a song the project ships, else title case with the small words kept small.
    Public Function Title(name As String) As String
        Dim s = If(name, "").Trim()
        If s = "" Then Return ""
        Dim key = Regex.Replace(s, "[\s-]+", "_").ToLowerInvariant()
        Dim known As String = Nothing
        If Titles.TryGetValue(key, known) Then Return known
        s = Regex.Replace(s, "([a-z])([A-Z])", "$1 $2").Replace("_", " ")
        Dim words = s.Split(" "c, StringSplitOptions.RemoveEmptyEntries)
        For i = 0 To words.Length - 1
            Dim w = words(i)
            Dim ascii = w.All(Function(c) AscW(c) < 128)
            If Char.IsUpper(w(0)) OrElse Not ascii Then Continue For
            If i > 0 AndAlso Small.Contains(w.ToLowerInvariant()) Then Continue For
            words(i) = Char.ToUpperInvariant(w(0)) & w.Substring(1)
        Next
        Return String.Join(" ", words)
    End Function

End Module
