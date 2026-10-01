#!/usr/bin/env python3
"""Writes windows/SongTitles.vb from lessons/song_titles.py, so the Windows app names songs with the
same table and rule as the lesson screen, the status screen, the Armonico Pi and the Android app.
Run after changing song_titles.py. With --check it only reports whether SongTitles.vb is current (CI)."""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "lessons"))
import song_titles  # noqa: E402

OUT = HERE.parent / "SongTitles.vb"


def vb(s):
    return '"' + s.replace('"', '""') + '"'


def text():
    rows = ",\n".join(f"        {{{vb(k)}, {vb(v)}}}" for k, v in sorted(song_titles.TITLES.items()))
    small = ", ".join(vb(w) for w in sorted(song_titles.SMALL))
    return f"""Imports System.Text.RegularExpressions

' ============================================================================
' SongTitles: a song's name as people write it ("fur_elise" -> "Für Elise").
' Made by tools/make-song-titles.py from lessons/song_titles.py, the one table the
' lesson screen, the status screen, the Armonico Pi and the Android app use. Do not
' edit by hand; run the script after changing song_titles.py.
' ============================================================================
Public Module SongTitles

    Private ReadOnly Titles As New Dictionary(Of String, String) From {{
{rows}
    }}

    Private ReadOnly Small As New HashSet(Of String) From {{{small}}}

    ' The real title of a song the project ships, else title case with the small words kept small.
    Public Function Title(name As String) As String
        Dim s = If(name, "").Trim()
        If s = "" Then Return ""
        Dim key = Regex.Replace(s, "[\\s-]+", "_").ToLowerInvariant()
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
"""


if __name__ == "__main__":
    t = text()
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text(encoding="utf-8") == t
        print("SongTitles.vb is current" if ok else "SongTitles.vb is out of date: run windows/tools/make-song-titles.py")
        sys.exit(0 if ok else 1)
    OUT.write_text(t, encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)} ({len(song_titles.TITLES)} titles)")
